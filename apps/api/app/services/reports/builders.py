"""Calcul des rapports. Chaque fonction reçoit (db, tenant, params) et renvoie un ReportResult.

Conventions de l'application : montants en HTG, jours à l'heure d'Haïti,
CA = ventes POS terminées + délivrances sur ordonnance (totaux après remises).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.dispensing import Dispensing, DispensingLine
from app.models.finance import CashMovement, CashSession
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.pos import CashRegister, PosPayment, PosSale, PosSaleLine
from app.models.procurement import GoodsReceipt, GoodsReceiptLine, PurchaseOrder
from app.models.product import Product
from app.models.stock import StockItem, StockMovement
from app.models.supplier import Supplier
from app.models.user import User
from app.models.warehouse import Warehouse
from app.services import cash_service
from app.services.dashboard_service import (
    _daily_series,
    _day_start,
    _disp_filters,
    _expiry_counts,
    _item_names,
    _payment_mix,
    _revenue_between,
    _sale_filters,
    _stock_value,
    _stockouts,
    _top_products,
    current_rate,
)
from app.services.pricing_service import local_today
from app.services.reports.engine import Column, Kpi, ReportError, ReportResult, Section

METHOD_LABELS = {
    "cash": "Espèces", "card": "Carte bancaire", "mobile": "Mobile money (MonCash / NatCash)",
    "insurance": "Tiers payant (assurances)", "dispensing_patient": "Délivrances : part patient",
}
ATC_GROUPS = {
    "A": "A - Voies digestives et métabolisme", "B": "B - Sang et organes hématopoïétiques",
    "C": "C - Système cardio-vasculaire", "D": "D - Dermatologie", "G": "G - Système génito-urinaire",
    "H": "H - Hormones systémiques", "J": "J - Anti-infectieux généraux", "L": "L - Antinéoplasiques",
    "M": "M - Muscle et squelette", "N": "N - Système nerveux", "P": "P - Antiparasitaires",
    "R": "R - Système respiratoire", "S": "S - Organes sensoriels", "V": "V - Divers",
}


def _f(v) -> float:
    return float(v or 0)


def _d(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _period(p: dict) -> tuple[date, date]:
    return p["date_from"], p["date_to"]


def _pct(a: float, b: float) -> float | None:
    return round(a / b * 100, 1) if b else None


def _growth(cur: float, prev: float) -> float | None:
    return round((cur - prev) / prev * 100, 1) if prev else None


def _wh_name(db: Session, wid) -> str | None:
    if not wid:
        return None
    w = db.get(Warehouse, wid)
    if not w:
        raise ReportError("Entrepôt introuvable")
    return w.name


def _scope(db: Session, wid) -> str:
    name = _wh_name(db, wid)
    return f" - {name}" if name else " - toutes les pharmacies"


def _users(db: Session) -> dict:
    return dict(db.execute(select(User.id, User.full_name)).all())


def _sales_lines_by_item(db, t, wid, start, end) -> dict:
    agg: dict = defaultdict(lambda: {"quantity": 0.0, "revenue": 0.0})
    for it, iid, q, rev in db.execute(
        select(PosSaleLine.item_type, PosSaleLine.item_id, func.sum(PosSaleLine.quantity),
               func.sum(PosSaleLine.line_total))
        .join(PosSale, PosSale.id == PosSaleLine.sale_id)
        .where(*_sale_filters(t, wid), PosSale.sold_at >= start, PosSale.sold_at < end)
        .group_by(PosSaleLine.item_type, PosSaleLine.item_id)
    ):
        agg[(it, iid)]["quantity"] += _f(q)
        agg[(it, iid)]["revenue"] += _f(rev)
    return agg


def _ranked(db, t, agg: dict, limit: int) -> list[dict]:
    top = sorted(agg.items(), key=lambda kv: kv[1]["revenue"], reverse=True)[:limit]
    names = _item_names(db, t, {k for k, _ in top})
    return [{"rank": i + 1, "name": names.get(k, {}).get("name", "Article inconnu"),
             "type": "Médicament" if k[0] == "medication" else "Produit",
             "quantity": round(v["quantity"], 3), "revenue": round(v["revenue"], 2)}
            for i, (k, v) in enumerate(top)]


TOP_COLS = [Column("rank", "#", "int"), Column("name", "Article"), Column("type", "Type"),
            Column("quantity", "Quantité", "qty"), Column("revenue", "CA", "money")]


# ================================================================ 1.1 Ventes journalières

def daily_sales(db: Session, tenant, p: dict) -> ReportResult:
    t, day, wid = tenant.id, p["date"], p.get("warehouse_id")
    start, end = _day_start(day), _day_start(day + timedelta(days=1))
    revenue, tickets = _revenue_between(db, t, wid, start, end)
    pos_n, discounts = db.execute(
        select(func.count(PosSale.id), func.coalesce(func.sum(PosSale.discount), 0))
        .where(*_sale_filters(t, wid), PosSale.sold_at >= start, PosSale.sold_at < end)).one()
    disp_n = db.scalar(select(func.count(Dispensing.id)).where(
        *_disp_filters(t, wid), Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)) or 0

    void_f = [PosSale.tenant_id == t, PosSale.deleted_at.is_(None), PosSale.status != "completed",
              PosSale.sold_at >= start, PosSale.sold_at < end]
    if wid:
        void_f.append(PosSale.warehouse_id == wid)
    users = _users(db)
    voided = [{"number": s.sale_number, "time": s.sold_at.astimezone(start.tzinfo).strftime("%H:%M"),
               "status": "Annulée" if s.status == "voided" else s.status, "total": _f(s.total),
               "cashier": users.get(s.cashier_id, "-")}
              for s in db.scalars(select(PosSale).where(*void_f).order_by(PosSale.sold_at))]

    mix = _payment_mix(db, t, wid, start, end)
    total_mix = sum(m["amount"] for m in mix)
    payments = [{"method": METHOD_LABELS.get(m["method"], m["method"]), "amount": m["amount"],
                 "share": _pct(m["amount"], total_mix)} for m in mix]

    top_pos = _ranked(db, t, _sales_lines_by_item(db, t, wid, start, end), 10)
    disp_agg: dict = defaultdict(lambda: {"quantity": 0.0, "revenue": 0.0})
    for iid, q, rev in db.execute(
        select(DispensingLine.item_id, func.sum(DispensingLine.quantity),
               func.sum(DispensingLine.quantity * DispensingLine.unit_price))
        .join(Dispensing, Dispensing.id == DispensingLine.dispensing_id)
        .where(*_disp_filters(t, wid), DispensingLine.item_type == "medication",
               Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
        .group_by(DispensingLine.item_id)
    ):
        disp_agg[("medication", iid)] = {"quantity": _f(q), "revenue": _f(rev)}
    top_disp = _ranked(db, t, disp_agg, 10)

    sess_f = [CashSession.closed_at >= start, CashSession.closed_at < end, CashSession.status == "closed"]
    if wid:
        sess_f.append(CashSession.warehouse_id == wid)
    regs = dict(db.execute(select(CashRegister.id, CashRegister.name)).all())
    sessions = [{"register": regs.get(s.register_id, "-"), "cashier": users.get(s.opened_by, "-"),
                 "closed_at": s.closed_at.astimezone(start.tzinfo).strftime("%H:%M"),
                 "expected": _f(s.expected_cash), "counted": _f(s.counted_cash), "difference": _f(s.difference)}
                for s in db.scalars(select(CashSession).where(*sess_f).order_by(CashSession.closed_at))]
    gap = round(sum(s["difference"] for s in sessions), 2)

    detail = []
    pay_by_sale: dict = defaultdict(list)
    for sid, m in db.execute(
        select(PosPayment.sale_id, PosPayment.method).join(PosSale, PosSale.id == PosPayment.sale_id)
        .where(*_sale_filters(t, wid), PosSale.sold_at >= start, PosSale.sold_at < end)
    ):
        pay_by_sale[sid].append(METHOD_LABELS.get(m, m).split(" (")[0])
    for s in db.scalars(select(PosSale).where(*_sale_filters(t, wid), PosSale.sold_at >= start,
                                              PosSale.sold_at < end).order_by(PosSale.sold_at)):
        detail.append({"channel": "Vente POS", "number": s.sale_number,
                       "time": s.sold_at.astimezone(start.tzinfo).strftime("%H:%M"),
                       "subtotal": _f(s.subtotal), "taxes": _f(s.taxes), "discount": _f(s.discount),
                       "total": _f(s.total), "payment": ", ".join(sorted(set(pay_by_sale[s.id]))) or "-"})
    for d in db.scalars(select(Dispensing).where(*_disp_filters(t, wid), Dispensing.dispensed_at >= start,
                                                 Dispensing.dispensed_at < end).order_by(Dispensing.dispensed_at)):
        detail.append({"channel": "Délivrance", "number": str(d.id)[:8].upper(),
                       "time": d.dispensed_at.astimezone(start.tzinfo).strftime("%H:%M"),
                       "subtotal": _f(d.total_amount), "taxes": 0.0, "discount": 0.0, "total": _f(d.total_amount),
                       "payment": "Tiers payant + patient" if _f(d.insurance_covered) else "Patient"})
    detail.sort(key=lambda r: r["time"])

    rate = current_rate(db, t, day)["htg_per_usd"]
    return ReportResult(
        title="Ventes journalières",
        subtitle=f"Journée du {_d(day)}{_scope(db, wid)}",
        kpis=[
            Kpi("Chiffre d'affaires TTC", round(revenue, 2), hint=f"environ {revenue / rate:,.0f} USD".replace(",", " ")
                if rate else None),
            Kpi("Transactions", tickets, "int", hint=f"{pos_n} ventes POS, {disp_n} délivrances"),
            Kpi("Panier moyen", round(revenue / tickets, 2) if tickets else None),
            Kpi("Remises accordées", round(_f(discounts), 2)),
            Kpi("Ventes annulées", len(voided), "int", tone="warn" if voided else None),
            Kpi("Écart de caisse", gap, hint=f"{len(sessions)} clôture(s) ce jour",
                tone="bad" if abs(gap) > cash_service.DIFFERENCE_TOLERANCE else "ok" if sessions else None),
        ],
        sections=[
            Section("Répartition par mode de paiement",
                    [Column("method", "Mode de paiement"), Column("amount", "Montant", "money"),
                     Column("share", "Part", "pct")], payments,
                    totals={"method": "Total", "amount": round(total_mix, 2)}),
            Section("Top 10 des articles vendus en caisse", TOP_COLS, top_pos),
            Section("Top 10 des médicaments délivrés sur ordonnance", TOP_COLS, top_disp),
            Section("Ventes annulées", [Column("number", "N° vente"), Column("time", "Heure"),
                                        Column("status", "Statut"), Column("cashier", "Caissier"),
                                        Column("total", "Montant", "money")], voided),
            Section("Clôtures de caisse du jour",
                    [Column("register", "Caisse"), Column("cashier", "Caissier"), Column("closed_at", "Clôture"),
                     Column("expected", "Attendu", "money"), Column("counted", "Compté", "money"),
                     Column("difference", "Écart", "money")], sessions),
            Section("Détail des tickets (export comptable)",
                    [Column("channel", "Canal"), Column("number", "Numéro"), Column("time", "Heure"),
                     Column("subtotal", "Sous-total", "money"), Column("taxes", "Taxes", "money"),
                     Column("discount", "Remise", "money"), Column("total", "Total", "money"),
                     Column("payment", "Paiement")], detail, in_pdf=False, primary=True,
                    totals={"channel": "Total", "total": round(sum(r["total"] for r in detail), 2)}),
        ],
        notes=["Le détail ticket par ticket figure dans les exports Excel et CSV.",
               "Montants en gourdes (HTG). Équivalent USD au taux du jour saisi dans le tableau de bord."],
    )



# ================================================================ 1.3 Z de caisse

def z_report(db: Session, tenant, p: dict) -> ReportResult:
    sid = p.get("session_id")
    if sid:
        s = db.get(CashSession, sid)
        if not s:
            raise ReportError("Session de caisse introuvable")
    else:
        s = db.scalar(select(CashSession).order_by(CashSession.status.asc(),  # closed avant open
                                                   CashSession.closed_at.desc().nulls_last(),
                                                   CashSession.opened_at.desc()).limit(1))
        if not s:
            raise ReportError("Aucune session de caisse enregistrée")
    users = _users(db)
    reg = db.get(CashRegister, s.register_id)
    wh = db.get(Warehouse, s.warehouse_id) if s.warehouse_id else None
    summ = cash_service.summary(db, s)
    tz = _day_start(local_today()).tzinfo
    is_closed = s.status == "closed"

    def hm(dt):
        return dt.astimezone(tz).strftime("%d/%m/%Y %H:%M") if dt else "-"

    ident = [
        {"k": "Caisse", "v": reg.name if reg else "-"},
        {"k": "Pharmacie / entrepôt", "v": wh.name if wh else "-"},
        {"k": "Ouverte par", "v": users.get(s.opened_by, "-")},
        {"k": "Ouverture", "v": hm(s.opened_at)},
        {"k": "Clôturée par", "v": users.get(s.closed_by, "-") if is_closed else "Session encore ouverte"},
        {"k": "Clôture", "v": hm(s.closed_at) if is_closed else "-"},
        {"k": "Référence de session", "v": str(s.id)},
    ]
    payments = [{"method": METHOD_LABELS.get(m["method"], m["method"]), "amount": m["amount"]}
                for m in summ["payments"]]
    moves = [{"time": hm(m.created_at), "direction": "Entrée" if m.direction == "in" else "Sortie",
              "reason": m.reason, "amount": _f(m.amount), "by": users.get(m.created_by, "-")}
             for m in db.scalars(select(CashMovement).where(CashMovement.session_id == s.id)
                                 .order_by(CashMovement.created_at))]
    counted = _f(s.counted_cash) if is_closed else None
    diff = _f(s.difference) if is_closed else None
    recon = [
        {"k": "Fonds de caisse initial", "v": _f(s.opening_float)},
        {"k": "Encaissements en espèces (ventes)",
         "v": next((m["amount"] for m in summ["payments"] if m["method"] == "cash"), 0.0)},
        {"k": "Entrées d'espèces", "v": summ["cash_in"]},
        {"k": "Sorties d'espèces", "v": -summ["cash_out"] if summ["cash_out"] else 0.0},
        {"k": "Espèces attendues", "v": summ["expected_cash"]},
        {"k": "Espèces comptées", "v": counted},
        {"k": "Écart", "v": diff},
    ]
    title = "Z de caisse" if is_closed else "X de caisse (provisoire)"
    notes = []
    if not is_closed:
        notes.append("Session encore ouverte : ce relevé X est provisoire. Le Z définitif s'obtient après la clôture.")
    if is_closed and s.notes:
        notes.append(f"Justification saisie à la clôture : {s.notes}")
    if is_closed and diff is not None and abs(diff) > cash_service.DIFFERENCE_TOLERANCE:
        notes.append(f"Écart supérieur à la tolérance de {cash_service.DIFFERENCE_TOLERANCE:g} HTG.")
    return ReportResult(
        title=title,
        subtitle=f"{reg.name if reg else 'Caisse'} - session du {hm(s.opened_at)[:10]}",
        kpis=[
            Kpi("Ventes encaissées", summ["sales_total"], hint=f"{summ['sales_count']} ticket(s)"),
            Kpi("Ventes annulées", summ["voided_count"], "int", tone="warn" if summ["voided_count"] else None),
            Kpi("Espèces attendues", summ["expected_cash"]),
            Kpi("Écart de clôture", diff,
                tone=None if diff is None else "bad" if abs(diff) > cash_service.DIFFERENCE_TOLERANCE else "ok"),
        ],
        sections=[
            Section("Identification", [Column("k", "Rubrique"), Column("v", "Valeur")], ident),
            Section("Totaux par mode de paiement", [Column("method", "Mode"), Column("amount", "Montant", "money")],
                    payments, totals={"method": "Total", "amount": summ["sales_total"]}),
            Section("Rapprochement des espèces", [Column("k", "Rubrique"), Column("v", "Montant", "money")], recon),
            Section("Entrées et sorties d'espèces",
                    [Column("time", "Heure"), Column("direction", "Sens"), Column("reason", "Motif"),
                     Column("by", "Par"), Column("amount", "Montant", "money")], moves, primary=True),
        ],
        notes=notes,
        signatures=["Caissier", "Superviseur"],
    )


# ================================================================ 3.1 Executive summary

def _patient_top(db, t, start, end, limit=5) -> list[dict]:
    agg: dict = defaultdict(float)
    for pid, total in db.execute(
        select(PosSale.patient_id, func.sum(PosSale.total))
        .where(*_sale_filters(t, None), PosSale.patient_id.isnot(None), PosSale.sold_at >= start,
               PosSale.sold_at < end).group_by(PosSale.patient_id)
    ):
        agg[pid] += _f(total)
    for pid, total in db.execute(
        select(Dispensing.patient_id, func.sum(Dispensing.total_amount))
        .where(*_disp_filters(t, None), Dispensing.patient_id.isnot(None), Dispensing.dispensed_at >= start,
               Dispensing.dispensed_at < end).group_by(Dispensing.patient_id)
    ):
        agg[pid] += _f(total)
    top = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    pts = {p.id: p for p in db.scalars(select(Patient).where(Patient.id.in_([k for k, _ in top])))} if top else {}
    out = []
    for i, (pid, total) in enumerate(top):
        pt = pts.get(pid)
        label = f"{pt.first_name[:1]}. {pt.last_name[:1]}." if pt else "Inconnu"
        ref = (pt.external_id or str(pt.id)[:8].upper()) if pt else "-"
        out.append({"rank": i + 1, "patient": label, "ref": ref, "revenue": round(total, 2)})
    return out


def _supplier_top(db, first, last, limit=5) -> list[dict]:
    rows = db.execute(
        select(Supplier.name, func.sum(GoodsReceiptLine.quantity_received * GoodsReceiptLine.unit_cost),
               func.count(func.distinct(GoodsReceipt.id)))
        .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.receipt_id)
        .join(PurchaseOrder, PurchaseOrder.id == GoodsReceipt.purchase_order_id)
        .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
        .where(GoodsReceipt.received_at >= first, GoodsReceipt.received_at <= last)
        .group_by(Supplier.name).order_by(func.sum(GoodsReceiptLine.quantity_received
                                                   * GoodsReceiptLine.unit_cost).desc()).limit(limit)
    ).all()
    return [{"rank": i + 1, "supplier": n, "amount": round(_f(a), 2), "receipts": int(c)}
            for i, (n, a, c) in enumerate(rows)]


def _shift_year(d: date, years: int = -1) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:
        return d.replace(year=d.year + years, day=28)


def executive_summary(db: Session, tenant, p: dict) -> ReportResult:
    from app.services.ai import insights
    from app.services.finance_service import period_summary

    t = tenant.id
    first, last = _period(p)
    ps = period_summary(db, t, first, last)
    k = ps["kpis"]
    start, end = _day_start(first), _day_start(last + timedelta(days=1))
    span = (last - first).days + 1
    prev_first, prev_last = first - timedelta(days=span), first - timedelta(days=1)
    prev_rev, _ = _revenue_between(db, t, None, _day_start(prev_first), _day_start(prev_last + timedelta(days=1)))
    n1_rev, _ = _revenue_between(db, t, None, _day_start(_shift_year(first)),
                                 _day_start(_shift_year(last) + timedelta(days=1)))
    today = local_today()
    stock_value = _stock_value(db, t, None)
    soon, expired = _expiry_counts(db, t, None, today)
    ruptures = _stockouts(db, t, None)

    top_products = [{"rank": i + 1, "name": r["name"], "type": "Médicament" if r["item_type"] == "medication"
                     else "Produit", "quantity": r["quantity"], "revenue": r["revenue"]}
                    for i, r in enumerate(_top_products(db, t, None, start, end, limit=5))]
    reo = insights.reorder_suggestions(db)
    exp = insights.expiry_risks(db)
    ano = [a for a in insights.anomalies(db) if a["items"]]
    alerts = [{"level": {"critical": "Critique", "serious": "Important", "warning": "À surveiller"}.get(a["severity"],
                                                                                                      a["severity"]),
               "alert": a["title"], "detail": f"{len(a['items'])} cas - {a['detail']}"} for a in ano]
    if expired:
        alerts.insert(0, {"level": "Critique", "alert": "Lots périmés encore en stock",
                          "detail": f"{expired} lot(s) à retirer de la vente"})
    forecast = [
        {"k": "Articles en rupture (couverture nulle)", "v": sum(1 for r in reo if r["urgency"] == "rupture")},
        {"k": "Articles critiques (couverture < délai fournisseur)", "v": sum(1 for r in reo if r["urgency"] == "critique")},
        {"k": "Articles à commander dans les 14 jours", "v": sum(1 for r in reo if r["urgency"] == "a_prevoir")},
        {"k": "Budget de réapprovisionnement suggéré (HTG)", "v": round(sum(r["est_cost"] or 0 for r in reo), 2)},
        {"k": "Valeur à risque de péremption, 180 j (HTG)", "v": round(sum(r["at_risk_value"] or 0 for r in exp), 2)},
    ]
    margin_pct = k["gross_margin_pct"]
    return ReportResult(
        title="Synthèse de direction",
        subtitle=f"Période du {_d(first)} au {_d(last)} ({span} jours) - toutes les pharmacies",
        kpis=[
            Kpi("Chiffre d'affaires TTC", k["revenue"]),
            Kpi("Croissance vs période précédente", _growth(k["revenue"], prev_rev), "pct",
                hint=f"{_d(prev_first)} - {_d(prev_last)}"),
            Kpi("Croissance vs N-1", _growth(k["revenue"], n1_rev), "pct",
                hint="Pas d'historique N-1" if not n1_rev else None),
            Kpi("Marge brute", k["gross_margin"], hint=f"{margin_pct:.1f} % du CA HT".replace(".", ",") if margin_pct is not None else None),
            Kpi("Dépenses", k["expenses"]),
            Kpi("Résultat net simplifié", k["net_result"], tone="ok" if k["net_result"] >= 0 else "bad"),
            Kpi("Valeur du stock (coût)", round(stock_value, 2)),
            Kpi("Ruptures / périmés", f"{ruptures} / {expired}", "text",
                hint=f"{soon} lot(s) expirent sous 30 jours", tone="bad" if expired else None),
        ],
        sections=[
            Section("Top 5 des articles", TOP_COLS, top_products),
            Section("Top 5 des patients (initiales)", [Column("rank", "#", "int"), Column("patient", "Patient"),
                                                       Column("ref", "Référence"), Column("revenue", "CA", "money")],
                    _patient_top(db, t, start, end),
                    note="Initiales seulement : données de santé, diffusion restreinte."),
            Section("Top 5 des fournisseurs (réceptions)",
                    [Column("rank", "#", "int"), Column("supplier", "Fournisseur"),
                     Column("receipts", "Réceptions", "int"), Column("amount", "Montant reçu", "money")],
                    _supplier_top(db, first, last)),
            Section("Encaissements par mode de paiement",
                    [Column("method", "Mode"), Column("amount", "Montant", "money")],
                    [{"method": METHOD_LABELS.get(m["method"], m["method"]), "amount": m["amount"]}
                     for m in ps["payments"]]),
            Section("Alertes", [Column("level", "Niveau"), Column("alert", "Alerte"), Column("detail", "Détail")],
                    alerts, primary=True),
            Section("Prévisions Pharmacy AI (14 jours)", [Column("k", "Indicateur"), Column("v", "Valeur", "qty")],
                    forecast, note="Suggestions de l'IA : toute commande reste validée par un responsable."),
        ],
        notes=["Résultat net simplifié = marge brute - dépenses saisies. Ce n'est pas un compte de résultat comptable.",
               "Le CA de la période N-1 n'est comparé que si l'historique existe dans l'application."],
    )


# ================================================================ 2.4 Valorisation du stock

def stock_valuation(db: Session, tenant, p: dict) -> ReportResult:
    t, wid = tenant.id, p.get("warehouse_id")
    today = local_today()
    as_of = p.get("as_of") or today
    if as_of > today:
        raise ReportError("La date de valorisation ne peut pas être dans le futur")
    f = [StockItem.tenant_id == t]
    if wid:
        f.append(StockItem.warehouse_id == wid)
    qty: dict = defaultdict(float)  # (warehouse, batch) -> quantité
    for w, b, q in db.execute(select(StockItem.warehouse_id, StockItem.batch_id, func.sum(StockItem.quantity))
                              .where(*f).group_by(StockItem.warehouse_id, StockItem.batch_id)):
        qty[(w, b)] += _f(q)
    if as_of < today:
        mf = [StockMovement.performed_at >= _day_start(as_of + timedelta(days=1))]
        if wid:
            mf.append(StockMovement.warehouse_id == wid)
        for w, b, q in db.execute(select(StockMovement.warehouse_id, StockMovement.batch_id,
                                         func.sum(StockMovement.quantity))
                                  .where(*mf).group_by(StockMovement.warehouse_id, StockMovement.batch_id)):
            qty[(w, b)] -= _f(q)
    batch_ids = {b for _, b in qty}
    batches = {b.id: b for b in db.scalars(select(Batch).where(Batch.id.in_(batch_ids)))} if batch_ids else {}
    meds = {m.id: m for m in db.scalars(select(Medication).where(
        Medication.id.in_({b.item_id for b in batches.values() if b.item_type == "medication"})))}
    prods = {x.id: x for x in db.scalars(select(Product).where(
        Product.id.in_({b.item_id for b in batches.values() if b.item_type == "product"})))}
    whs = {w.id: w for w in db.scalars(select(Warehouse))}

    by_wh: dict = defaultdict(lambda: {"qty": 0.0, "value": 0.0, "lots": 0, "items": set(), "no_cost": 0})
    by_cat: dict = defaultdict(lambda: {"qty": 0.0, "value": 0.0, "items": set()})
    by_item: dict = defaultdict(lambda: {"qty": 0.0, "value": 0.0})
    expiring_value = expired_value = 0.0
    for (w, b), q in qty.items():
        if q <= 0.0005:
            continue
        bt = batches.get(b)
        if not bt:
            continue
        cost = _f(bt.unit_cost)
        v = q * cost
        key = (bt.item_type, bt.item_id)
        e = by_wh[w]
        e["qty"] += q; e["value"] += v; e["lots"] += 1; e["items"].add(key)
        if bt.unit_cost is None:
            e["no_cost"] += 1
        if bt.item_type == "medication":
            m = meds.get(bt.item_id)
            atc = (m.atc_code or "").strip()[:1].upper() if m else ""
            cat = ATC_GROUPS.get(atc, "Médicaments sans code ATC")
            name = f"{m.name} {m.strength or ''}".strip() if m else "?"
        else:
            x = prods.get(bt.item_id)
            cat = f"Parapharmacie - {x.category}" if x and x.category else "Parapharmacie - sans catégorie"
            name = x.name if x else "?"
        c = by_cat[cat]
        c["qty"] += q; c["value"] += v; c["items"].add(key)
        it = by_item[(key, name)]
        it["qty"] += q; it["value"] += v
        days = (bt.expiry_date - as_of).days
        if days < 0:
            expired_value += v
        elif days <= 90:
            expiring_value += v

    total_value = sum(e["value"] for e in by_wh.values())
    total_qty = sum(e["qty"] for e in by_wh.values())
    # Rotation : valeur du stock / coût des ventes journalier moyen sur 90 jours
    series = _daily_series(db, t, wid, as_of - timedelta(days=89), as_of)
    daily_cogs = sum(d["cost"] for d in series) / 90
    rotation = round(total_value / daily_cogs) if daily_cogs else None

    wh_rows = []
    for w, e in sorted(by_wh.items(), key=lambda kv: -kv[1]["value"]):
        wh_series = _daily_series(db, t, w, as_of - timedelta(days=89), as_of) if not wid else series
        wc = sum(d["cost"] for d in wh_series) / 90
        wh_rows.append({"warehouse": whs[w].name if w in whs else "?", "items": len(e["items"]), "lots": e["lots"],
                        "qty": round(e["qty"], 3), "value": round(e["value"], 2),
                        "share": _pct(e["value"], total_value), "rotation": round(e["value"] / wc) if wc else None,
                        "stockouts": _stockouts(db, t, w) if as_of == today else None})
    cat_rows = [{"category": c, "items": len(e["items"]), "qty": round(e["qty"], 3), "value": round(e["value"], 2),
                 "share": _pct(e["value"], total_value)}
                for c, e in sorted(by_cat.items(), key=lambda kv: -kv[1]["value"])]
    item_rows = [{"rank": i + 1, "name": name, "qty": round(e["qty"], 3), "value": round(e["value"], 2),
                  "share": _pct(e["value"], total_value)}
                 for i, ((_, name), e) in enumerate(sorted(by_item.items(), key=lambda kv: -kv[1]["value"]))]
    item_cols = [Column("rank", "#", "int"), Column("name", "Article"), Column("qty", "Quantité", "qty"),
                 Column("value", "Valeur", "money"), Column("share", "Part", "pct")]
    no_cost = sum(e["no_cost"] for e in by_wh.values())
    notes = ["Valorisation au coût d'achat du lot (coût unitaire saisi à la réception).",
             "Rotation = valeur du stock / coût moyen des ventes par jour sur les 90 jours précédents."]
    if as_of < today:
        notes.append(f"Stock au {_d(as_of)} reconstitué à partir du stock actuel et des mouvements enregistrés depuis.")
    if no_cost:
        notes.append(f"{no_cost} lot(s) sans coût d'achat : valorisés à 0.")
    return ReportResult(
        title="Valorisation du stock",
        subtitle=f"Stock au {_d(as_of)}{_scope(db, wid)}",
        kpis=[
            Kpi("Valeur du stock au coût", round(total_value, 2)),
            Kpi("Quantité totale", round(total_qty, 3), "qty",
                hint=f"{len({k for e in by_wh.values() for k in e['items']})} article(s)"),
            Kpi("Rotation", rotation, "days", hint="Jours de ventes couverts"),
            Kpi("Ruptures", _stockouts(db, t, wid) if as_of == today else None, "int",
                hint=None if as_of == today else "Seulement pour le jour même"),
            Kpi("Valeur expirant sous 90 jours", round(expiring_value, 2), tone="warn" if expiring_value else None),
            Kpi("Valeur déjà périmée", round(expired_value, 2), tone="bad" if expired_value else None),
        ],
        sections=[
            Section("Par entrepôt / pharmacie",
                    [Column("warehouse", "Entrepôt"), Column("items", "Articles", "int"), Column("lots", "Lots", "int"),
                     Column("qty", "Quantité", "qty"), Column("value", "Valeur", "money"),
                     Column("share", "Part", "pct"), Column("rotation", "Rotation", "days"),
                     Column("stockouts", "Ruptures", "int")], wh_rows,
                    totals={"warehouse": "Total", "qty": round(total_qty, 3), "value": round(total_value, 2)}),
            Section("Par classe thérapeutique (ATC) et catégorie",
                    [Column("category", "Classe / catégorie"), Column("items", "Articles", "int"),
                     Column("qty", "Quantité", "qty"), Column("value", "Valeur", "money"),
                     Column("share", "Part", "pct")], cat_rows),
            Section("25 premiers articles par valeur", item_cols, item_rows[:25],
                    note="Liste complète dans les exports Excel et CSV."),
            Section("Tous les articles", item_cols, item_rows, in_pdf=False, primary=True),
        ],
        notes=notes,
    )


# ================================================================ 3.6 Performance réseau

def network_performance(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    first, last = _period(p)
    span = (last - first).days + 1
    today = local_today()
    whs = db.scalars(select(Warehouse).where(Warehouse.deleted_at.is_(None), Warehouse.is_active.is_(True))
                     .order_by(Warehouse.name)).all()
    if not whs:
        raise ReportError("Aucun entrepôt actif")
    rows = []
    for w in whs:
        series = _daily_series(db, t, w.id, first, last)
        revenue = sum(d["revenue"] for d in series)
        tickets = sum(d["tickets"] for d in series)
        net = sum(d["net_revenue"] for d in series)
        cost = sum(d["cost"] for d in series)
        sv = _stock_value(db, t, w.id)
        exp_value = _f(db.scalar(
            select(func.coalesce(func.sum(StockItem.quantity * func.coalesce(Batch.unit_cost, 0)), 0))
            .join(Batch, Batch.id == StockItem.batch_id)
            .where(StockItem.warehouse_id == w.id, StockItem.quantity > 0, Batch.deleted_at.is_(None),
                   Batch.expiry_date <= today + timedelta(days=90))))
        rows.append({
            "warehouse": w.name, "type": {"main": "Officine", "reserve": "Dépôt", "ambulatory": "Ambulatoire"}
            .get(w.type, w.type), "revenue": round(revenue, 2), "tickets": tickets,
            "basket": round(revenue / tickets, 2) if tickets else None,
            "margin": round(net - cost, 2), "margin_pct": _pct(net - cost, net),
            "stock_value": round(sv, 2), "rotation": round(sv / (cost / span)) if cost else None,
            "stockouts": _stockouts(db, t, w.id), "expiring_value": round(exp_value, 2),
        })
    total_rev = sum(r["revenue"] for r in rows)
    selling = [r for r in rows if r["revenue"] > 0]
    rows.sort(key=lambda r: -r["revenue"])
    for i, r in enumerate(rows):
        r["rank"] = i + 1
        r["share"] = _pct(r["revenue"], total_rev)
        r["status"] = ""
    if len(selling) >= 2:
        rows[0]["status"] = "Meilleure performance"
        worst = min(selling, key=lambda r: r["revenue"])
        worst["status"] = "Plus faible CA"
    for r in rows:
        if r["stockouts"] >= 5 and not r["status"]:
            r["status"] = "Ruptures à traiter"
    total_margin = sum(r["margin"] for r in rows)
    best_margin = max((r for r in rows if r["margin_pct"] is not None), key=lambda r: r["margin_pct"], default=None)
    return ReportResult(
        title="Performance du réseau",
        subtitle=f"Période du {_d(first)} au {_d(last)} - {len(rows)} établissement(s)",
        landscape=True,
        kpis=[
            Kpi("CA du réseau", round(total_rev, 2)),
            Kpi("Marge brute du réseau", round(total_margin, 2)),
            Kpi("Établissements actifs", len(rows), "int", hint=f"{len(selling)} avec des ventes"),
            Kpi("Meilleure marge", best_margin["margin_pct"] if best_margin else None, "pct",
                hint=best_margin["warehouse"] if best_margin else None),
            Kpi("Ruptures (réseau)", sum(r["stockouts"] for r in rows), "int"),
            Kpi("Valeur expirant sous 90 jours", round(sum(r["expiring_value"] for r in rows), 2)),
        ],
        sections=[
            Section("Classement des établissements",
                    [Column("rank", "#", "int"), Column("warehouse", "Établissement"), Column("type", "Type"),
                     Column("revenue", "CA", "money"), Column("share", "Part", "pct"),
                     Column("tickets", "Tickets", "int"), Column("basket", "Panier", "money"),
                     Column("margin", "Marge brute", "money"), Column("margin_pct", "Marge", "pct"),
                     Column("stock_value", "Stock", "money"), Column("rotation", "Rotation", "days"),
                     Column("stockouts", "Ruptures", "int"), Column("expiring_value", "Expire < 90 j", "money"),
                     Column("status", "Repère")], rows, primary=True,
                    totals={"warehouse": "Réseau", "revenue": round(total_rev, 2),
                            "margin": round(total_margin, 2)}),
        ],
        notes=["Un établissement = un entrepôt actif (officine, dépôt central ou point ambulatoire).",
               "Coût opérationnel par établissement : pas encore disponible, les dépenses ne sont pas ventilées "
               "par pharmacie.",
               "Rotation = valeur du stock / coût des ventes journalier sur la période."],
    )

