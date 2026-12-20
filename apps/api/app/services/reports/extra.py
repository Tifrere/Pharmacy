"""Rapports ajoutés au catalogue le 2026-12-20 (les 12 rapports auparavant « prévus »).

Mêmes conventions que builders.py : montants en HTG, jours à l'heure d'Haïti,
patients désignés par leurs initiales sauf dans les rapports dont c'est l'objet
(rappel de lot : patients à contacter ; export des données d'un patient).
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.batch import Batch
from app.models.controlled import ControlledRegister
from app.models.dispensing import Dispensing, DispensingLine
from app.models.inventory import PhysicalInventory, PhysicalInventoryLine
from app.models.medication import Medication
from app.models.patient import Patient
from app.models.pharmacovigilance import AdverseEvent
from app.models.pos import PosPayment, PosSale, PosSaleLine
from app.models.prescription import Prescription, PrescriptionLine
from app.models.procurement import GoodsReceipt, GoodsReceiptLine, PurchaseOrder, PurchaseOrderLine
from app.models.return_disposal import Disposal, Return, ReturnLine
from app.models.safety import Allergy, SafetyCheck
from app.models.stock import StockItem
from app.models.supplier import Supplier
from app.models.transfer import Transfer, TransferLine
from app.models.warehouse import Warehouse
from app.models.whatsapp import WhatsappConversation, WhatsappMessage, WhatsappRequest
from app.services.dashboard_service import (
    _daily_series,
    _day_start,
    _disp_filters,
    _item_names,
    _sale_filters,
)
from app.services.pricing_service import local_today
from app.services.reports.builders import _d, _f, _growth, _pct, _period, _scope, _users
from app.services.reports.engine import Column, Kpi, ReportError, ReportResult, Section

RX_STATUS = {"received": "Reçue", "validated": "Validée", "partially_dispensed": "Délivrée en partie",
             "dispensed": "Délivrée", "rejected": "Rejetée", "expired": "Expirée"}
PO_STATUS = {"draft": "Brouillon", "sent": "Envoyée", "partial": "Reçue en partie", "received": "Reçue",
             "cancelled": "Annulée"}
TR_STATUS = {"draft": "Brouillon", "in_transit": "En transit", "received": "Reçu", "cancelled": "Annulé"}
AE_SEVERITY = {"mild": "Légère", "moderate": "Modérée", "severe": "Grave", "fatal": "Fatale"}
AE_STATUS = {"draft": "Brouillon", "submitted": "Transmise", "acknowledged": "Accusé de réception",
             "closed": "Clôturée"}
CHECK_TYPE = {"allergy": "Allergie", "interaction": "Interaction", "controlled": "Réglementé"}
CHECK_RESULT = {"pass": "Conforme", "warn": "Avertissement", "block": "Bloquant"}
WA_KIND = {"reservation": "Réservation", "renewal": "Renouvellement", "callback": "Rappel"}
WA_REQ_STATUS = {"pending": "En attente", "approved": "Acceptée", "rejected": "Refusée"}
WA_AUTHOR = {"customer": "Client", "ai": "Assistant IA", "staff": "Équipe", "system": "Système"}
DISPOSITION = {"restock": "Remis en stock", "quarantine": "Quarantaine", "destroy": "Destruction",
               "return_supplier": "Retour fournisseur"}
WH_TYPE = {"main": "Officine", "reserve": "Dépôt", "ambulatory": "Ambulatoire"}


# ---------------------------------------------------------------- utilitaires

def _bounds(first: date, last: date):
    return _day_start(first), _day_start(last + timedelta(days=1))


def _local(dt: datetime | None, tz) -> str | None:
    return dt.astimezone(tz).isoformat() if dt else None


def _stamp(dt: datetime | None, tz) -> str:
    return dt.astimezone(tz).strftime("%d/%m/%Y %H:%M") if dt else "-"


def _hhmm(dt: datetime | None, tz) -> str:
    return dt.astimezone(tz).strftime("%H:%M") if dt else "-"


def _initials(p: Patient | None) -> str:
    if not p:
        return "-"
    return f"{(p.first_name or ' ')[0]}. {(p.last_name or ' ')[0]}.".upper()


def _patients(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    return {p.id: p for p in db.scalars(select(Patient).where(Patient.id.in_(ids)))}


def _whs(db: Session) -> dict:
    return dict(db.execute(select(Warehouse.id, Warehouse.name)).all())


def _names(db, t, keys) -> dict:
    return {k: v.get("name", "Article inconnu") for k, v in _item_names(db, t, set(keys)).items()}


def _controlled_meds(db: Session) -> set:
    return set(db.scalars(select(Medication.id).where(Medication.is_controlled.is_(True))))


def _mask_phone(phone: str | None) -> str:
    if not phone:
        return "-"
    digits = phone.strip()
    return f"{digits[:4]} •••• {digits[-4:]}" if len(digits) > 8 else digits


def _lots(db: Session, ids) -> dict:
    ids = {i for i in ids if i}
    return dict(db.execute(select(Batch.id, Batch.lot_number).where(Batch.id.in_(ids))).all()) if ids else {}


def _avg(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


# ================================================================ 1.x Délivrance d'ordonnances

def dispensing_daily(db: Session, tenant, p: dict) -> ReportResult:
    t, day, wid = tenant.id, p["date"], p.get("warehouse_id")
    start, end = _bounds(day, day)
    tz = start.tzinfo
    users = _users(db)

    received = db.scalar(select(func.count(Prescription.id)).where(
        Prescription.deleted_at.is_(None), Prescription.created_at >= start, Prescription.created_at < end)) or 0
    validated = db.scalar(select(func.count(Prescription.id)).where(
        Prescription.deleted_at.is_(None), Prescription.validated_at >= start, Prescription.validated_at < end)) or 0
    rejected_rx = db.scalars(select(Prescription).where(
        Prescription.deleted_at.is_(None), Prescription.status == "rejected",
        Prescription.updated_at >= start, Prescription.updated_at < end)).all()

    disps = db.scalars(select(Dispensing).where(*_disp_filters(t, wid), Dispensing.dispensed_at >= start,
                                                Dispensing.dispensed_at < end).order_by(Dispensing.dispensed_at)).all()
    disp_ids = [d.id for d in disps]
    lines = db.scalars(select(DispensingLine).where(DispensingLine.dispensing_id.in_(disp_ids))).all() if disp_ids else []
    rx_ids = {d.prescription_id for d in disps if d.prescription_id} | {r.id for r in rejected_rx}
    rxs = {r.id: r for r in db.scalars(select(Prescription).where(Prescription.id.in_(rx_ids)))} if rx_ids else {}
    rx_lines = {pl.id: pl for pl in db.scalars(select(PrescriptionLine).where(
        PrescriptionLine.prescription_id.in_(rx_ids)))} if rx_ids else {}
    pats = _patients(db, {d.patient_id for d in disps} | {r.patient_id for r in rxs.values()})
    names = _names(db, t, {(ln.item_type, ln.item_id) for ln in lines}
                   | {("medication", pl.medication_id) for pl in rx_lines.values()})
    whs = _whs(db)

    lots = _lots(db, {ln.batch_id for ln in lines})
    by_disp: dict = defaultdict(list)
    for ln in lines:
        by_disp[ln.dispensing_id].append(ln)

    detail, subst, controlled = [], [], []
    for d in disps:
        ls = by_disp[d.id]
        rx = rxs.get(d.prescription_id)
        detail.append({
            "time": _hhmm(d.dispensed_at, tz), "number": str(d.id)[:8].upper(),
            "patient": _initials(pats.get(d.patient_id)),
            "prescriber": (rx.prescriber_name if rx else None) or "-",
            "pharmacy": whs.get(d.warehouse_id, "-"), "lines": len(ls),
            "controlled": sum(1 for ln in ls if ln.controlled_flag),
            "total": _f(d.total_amount), "insurance": _f(d.insurance_covered), "patient_paid": _f(d.patient_paid),
            "pharmacist": users.get(d.dispensed_by, "-"),
        })
        for ln in ls:
            pl = rx_lines.get(ln.prescription_line_id)
            if pl and ln.item_type == "medication" and ln.item_id != pl.medication_id:
                subst.append({"time": _hhmm(d.dispensed_at, tz), "number": str(d.id)[:8].upper(),
                              "prescribed": names.get(("medication", pl.medication_id), "-"),
                              "dispensed": names.get((ln.item_type, ln.item_id), "-"),
                              "allowed": "Oui" if pl.substitution_allowed else "Non",
                              "pharmacist": users.get(d.dispensed_by, "-")})
            if ln.controlled_flag:
                controlled.append({"time": _hhmm(d.dispensed_at, tz), "number": str(d.id)[:8].upper(),
                                   "item": names.get((ln.item_type, ln.item_id), "-"),
                                   "lot": ln.lot_number or lots.get(ln.batch_id, "-"),
                                   "quantity": _f(ln.quantity), "patient": _initials(pats.get(d.patient_id)),
                                   "prescriber": (rx.prescriber_name if rx else None) or "-",
                                   "pharmacist": users.get(d.dispensed_by, "-")})

    checks = db.scalars(select(SafetyCheck).where(SafetyCheck.dispensing_id.in_(disp_ids))).all() if disp_ids else []
    alerts = [c for c in checks if c.result in ("warn", "block")]
    check_rows = [{"number": str(c.dispensing_id)[:8].upper(), "type": CHECK_TYPE.get(c.check_type, c.check_type),
                   "result": CHECK_RESULT.get(c.result, c.result), "detail": _check_detail(c),
                   "overridden": "Oui" if c.acknowledged_at else "Non",
                   "by": users.get(c.acknowledged_by, "-")} for c in alerts]

    backlog = db.scalars(select(Prescription).where(
        Prescription.deleted_at.is_(None), Prescription.status.in_(["received", "validated", "partially_dispensed"]),
        Prescription.created_at < end).order_by(Prescription.created_at)).all()
    bpats = _patients(db, {r.patient_id for r in backlog})
    backlog_rows = [{"received": _local(r.created_at, tz), "patient": _initials(bpats.get(r.patient_id)),
                     "prescriber": r.prescriber_name or "-", "status": RX_STATUS.get(r.status, r.status),
                     "age": (day - r.created_at.astimezone(tz).date()).days} for r in backlog]
    rejected_rows = [{"issued": r.issued_date.isoformat(), "patient": _initials(pats.get(r.patient_id)),
                      "prescriber": r.prescriber_name or "-", "notes": r.notes or "-"} for r in rejected_rx]

    total = sum(r["total"] for r in detail)
    return ReportResult(
        title="Délivrance d'ordonnances",
        subtitle=f"Journée du {_d(day)}{_scope(db, wid)}",
        landscape=True,
        kpis=[
            Kpi("Ordonnances reçues", received, "int"),
            Kpi("Ordonnances validées", validated, "int"),
            Kpi("Délivrances", len(disps), "int", hint=f"{len(lines)} ligne(s), " + f"{total:,.0f} HTG".replace(",", " ")),
            Kpi("Rejetées", len(rejected_rx), "int", tone="warn" if rejected_rx else None),
            Kpi("Substitutions", len(subst), "int",
                tone="bad" if any(s["allowed"] == "Non" for s in subst) else None),
            Kpi("Alertes de sécurité", len(alerts), "int",
                hint=f"{sum(1 for c in alerts if c.acknowledged_at)} passée(s) outre",
                tone="warn" if alerts else "ok"),
            Kpi("Lignes réglementées", len(controlled), "int"),
            Kpi("Ordonnances en attente", len(backlog), "int", tone="warn" if backlog else None),
        ],
        sections=[
            Section("Délivrances de la journée",
                    [Column("time", "Heure"), Column("number", "N°"), Column("patient", "Patient"),
                     Column("prescriber", "Prescripteur"), Column("pharmacy", "Pharmacie"),
                     Column("lines", "Lignes", "int"), Column("controlled", "Réglementées", "int"),
                     Column("total", "Total", "money"), Column("insurance", "Tiers payant", "money"),
                     Column("patient_paid", "Part patient", "money"), Column("pharmacist", "Pharmacien")],
                    detail, primary=True,
                    totals={"time": "Total", "total": round(total, 2),
                            "insurance": round(sum(r["insurance"] for r in detail), 2),
                            "patient_paid": round(sum(r["patient_paid"] for r in detail), 2)}),
            Section("Substitutions", [Column("time", "Heure"), Column("number", "Délivrance"),
                                      Column("prescribed", "Prescrit"), Column("dispensed", "Délivré"),
                                      Column("allowed", "Substitution autorisée"), Column("pharmacist", "Pharmacien")],
                    subst, note="Substitution décidée et validée par le pharmacien ; l'IA n'en propose jamais."),
            Section("Contrôles de sécurité (alertes)",
                    [Column("number", "Délivrance"), Column("type", "Type"), Column("result", "Niveau"),
                     Column("detail", "Détail"), Column("overridden", "Passé outre"), Column("by", "Par")],
                    check_rows),
            Section("Médicaments réglementés délivrés",
                    [Column("time", "Heure"), Column("number", "Délivrance"), Column("item", "Médicament"),
                     Column("lot", "Lot"), Column("quantity", "Quantité", "qty"), Column("patient", "Patient"),
                     Column("prescriber", "Prescripteur"), Column("pharmacist", "Pharmacien")], controlled),
            Section("Ordonnances rejetées", [Column("issued", "Émise le", "date"), Column("patient", "Patient"),
                                             Column("prescriber", "Prescripteur"), Column("notes", "Motif / notes")],
                    rejected_rows),
            Section("Ordonnances en attente en fin de journée",
                    [Column("received", "Reçue le", "datetime"), Column("patient", "Patient"),
                     Column("prescriber", "Prescripteur"), Column("status", "Statut"),
                     Column("age", "Attente", "days")], backlog_rows),
        ],
        notes=["Patients désignés par leurs initiales.",
               "Les ordonnances n'étant pas rattachées à une pharmacie, les compteurs reçues / validées / rejetées "
               "et la liste d'attente portent sur tout le réseau ; le filtre pharmacie s'applique aux délivrances."],
        signatures=["Pharmacien responsable"],
    )


def _check_detail(c: SafetyCheck) -> str:
    d = c.details or {}
    if not d:
        return "Aucune alerte" if c.result == "pass" else "-"
    if c.check_type == "allergy":
        sev = AE_SEVERITY.get(d.get("severity"), d.get("severity") or "?").lower()
        return f"{d.get('medication_name', '?')} : allergie {d.get('allergen', '?')} ({sev})"
    if c.check_type == "interaction":
        sev = {"contraindicated": "contre-indication"}.get(d.get("severity"), AE_SEVERITY.get(d.get("severity"), ""))
        return (d.get("description") or f"Interaction {sev.lower()}").strip()
    if c.check_type == "controlled":
        return f"{d.get('name', '?')} : médicament réglementé"
    return "-"


# ================================================================ 1.x Activité WhatsApp

def whatsapp_daily(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    msgs = db.scalars(select(WhatsappMessage).where(WhatsappMessage.created_at >= start,
                                                    WhatsappMessage.created_at < end)
                      .order_by(WhatsappMessage.conversation_id, WhatsappMessage.created_at)).all()
    conv_ids = {m.conversation_id for m in msgs}
    convs = {c.id: c for c in db.scalars(select(WhatsappConversation).where(
        WhatsappConversation.id.in_(conv_ids)))} if conv_ids else {}
    new_convs = db.scalar(select(func.count(WhatsappConversation.id)).where(
        WhatsappConversation.created_at >= start, WhatsappConversation.created_at < end)) or 0
    reqs = db.scalars(select(WhatsappRequest).where(WhatsappRequest.created_at >= start,
                                                    WhatsappRequest.created_at < end)).all()

    by_conv: dict = defaultdict(list)
    for m in msgs:
        by_conv[m.conversation_id].append(m)
    delays, conv_rows = [], []
    auto_only = 0
    for cid, ms in by_conv.items():
        c = convs.get(cid)
        answered_by = {m.author for m in ms if m.direction == "out" and m.status == "sent"}
        if "ai" in answered_by and "staff" not in answered_by:
            auto_only += 1
        pending_in = None
        for m in ms:
            if m.direction == "in":
                pending_in = pending_in or m.created_at
            elif m.status == "sent" and pending_in:
                delays.append((m.created_at - pending_in).total_seconds() / 60)
                pending_in = None
        conv_rows.append({
            "contact": (c.contact_name if c else None) or "-", "phone": _mask_phone(c.wa_phone if c else None),
            "in": sum(1 for m in ms if m.direction == "in"),
            "ai": sum(1 for m in ms if m.author == "ai" and m.status == "sent"),
            "staff": sum(1 for m in ms if m.author == "staff" and m.status == "sent"),
            "status": {"ai": "Assistant", "human": "Équipe", "closed": "Close"}.get(c.status, c.status) if c else "-",
            "handoff": (c.handoff_reason if c else None) or "-",
            "last": _local(ms[-1].created_at, tz),
        })
    conv_rows.sort(key=lambda r: r["last"] or "", reverse=True)

    by_day: dict = defaultdict(lambda: {"in": 0, "ai": 0, "staff": 0, "convs": set()})
    for m in msgs:
        d = m.created_at.astimezone(tz).date()
        by_day[d]["convs"].add(m.conversation_id)
        if m.direction == "in":
            by_day[d]["in"] += 1
        elif m.status == "sent" and m.author in ("ai", "staff"):
            by_day[d][m.author] += 1
    day_rows = [{"day": d.isoformat(), "convs": len(v["convs"]), "in": v["in"], "ai": v["ai"], "staff": v["staff"]}
                for d, v in sorted(by_day.items())]

    author_rows = []
    counts: dict = defaultdict(lambda: defaultdict(int))
    for m in msgs:
        counts[m.author][m.status] += 1
    for a, st in counts.items():
        author_rows.append({"author": WA_AUTHOR.get(a, a), "sent": st.get("sent", 0) + st.get("received", 0),
                            "draft": st.get("draft", 0), "rejected": st.get("rejected", 0),
                            "failed": st.get("failed", 0)})
    req_rows = []
    agg: dict = defaultdict(lambda: defaultdict(int))
    for r in reqs:
        agg[r.kind][r.status] += 1
        agg[r.kind]["rx"] += int(r.needs_prescription)
    for k, st in agg.items():
        req_rows.append({"kind": WA_KIND.get(k, k), "pending": st["pending"], "approved": st["approved"],
                         "rejected": st["rejected"], "rx": st["rx"],
                         "total": st["pending"] + st["approved"] + st["rejected"]})

    handoffs = sum(1 for c in convs.values() if c.status == "human")
    active = len(by_conv)
    return ReportResult(
        title="Activité WhatsApp",
        subtitle=f"Du {_d(first)} au {_d(last)}" if first != last else f"Journée du {_d(first)}",
        kpis=[
            Kpi("Conversations actives", active, "int", hint=f"{new_convs} nouvelle(s)"),
            Kpi("Messages reçus", sum(1 for m in msgs if m.direction == "in"), "int"),
            Kpi("Réponses de l'assistant", sum(1 for m in msgs if m.author == "ai" and m.status == "sent"), "int"),
            Kpi("Réponses de l'équipe", sum(1 for m in msgs if m.author == "staff" and m.status == "sent"), "int"),
            Kpi("Taux de réponse automatique", _pct(auto_only, active), "pct",
                hint="Conversations traitées par l'assistant seul"),
            Kpi("Transferts au pharmacien", handoffs, "int", tone="warn" if handoffs else None),
            Kpi("Délai moyen de réponse", _avg(delays), "qty", hint="minutes"),
            Kpi("Demandes créées", len(reqs), "int",
                hint=f"{sum(1 for r in reqs if r.status == 'pending')} en attente"),
        ],
        sections=[
            Section("Activité par jour", [Column("day", "Jour", "date"), Column("convs", "Conversations", "int"),
                                          Column("in", "Reçus", "int"), Column("ai", "Assistant", "int"),
                                          Column("staff", "Équipe", "int")], day_rows),
            Section("Messages par auteur", [Column("author", "Auteur"), Column("sent", "Envoyés / reçus", "int"),
                                            Column("draft", "Brouillons", "int"),
                                            Column("rejected", "Refusés", "int"), Column("failed", "Échecs", "int")],
                    author_rows),
            Section("Demandes (réservations, renouvellements, rappels)",
                    [Column("kind", "Type"), Column("total", "Total", "int"), Column("pending", "En attente", "int"),
                     Column("approved", "Acceptées", "int"), Column("rejected", "Refusées", "int"),
                     Column("rx", "Avec ordonnance", "int")], req_rows),
            Section("Conversations", [Column("contact", "Contact"), Column("phone", "Numéro"),
                                      Column("in", "Reçus", "int"), Column("ai", "Assistant", "int"),
                                      Column("staff", "Équipe", "int"), Column("status", "Prise en charge"),
                                      Column("handoff", "Motif du transfert"), Column("last", "Dernier message", "datetime")],
                    conv_rows, primary=True),
        ],
        notes=["Numéros masqués. Délai de réponse : entre le premier message client sans réponse et la réponse envoyée.",
               "Les demandes de médicaments sur ordonnance sont toujours validées par un pharmacien."],
    )


# ================================================================ 2.x Achats et fournisseurs

def procurement(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    first, last = _period(p)
    today = local_today()
    orders = db.scalars(select(PurchaseOrder).where(PurchaseOrder.deleted_at.is_(None),
                                                    PurchaseOrder.order_date >= first, PurchaseOrder.order_date <= last)
                        .order_by(PurchaseOrder.order_date)).all()
    oids = [o.id for o in orders]
    sups = dict(db.execute(select(Supplier.id, Supplier.name)).all())
    po_lines = db.scalars(select(PurchaseOrderLine).where(PurchaseOrderLine.purchase_order_id.in_(oids))).all() if oids else []
    receipts = db.scalars(select(GoodsReceipt).where(GoodsReceipt.purchase_order_id.in_(oids))).all() if oids else []
    rids = [r.id for r in receipts]
    r_lines = db.scalars(select(GoodsReceiptLine).where(GoodsReceiptLine.receipt_id.in_(rids))).all() if rids else []
    names = _names(db, t, {(ln.item_type, ln.item_id) for ln in po_lines})

    first_receipt: dict = {}
    for r in receipts:
        if r.purchase_order_id not in first_receipt or r.received_at < first_receipt[r.purchase_order_id]:
            first_receipt[r.purchase_order_id] = r.received_at
    received_value: dict = defaultdict(float)
    rec_of_order = {r.id: r.purchase_order_id for r in receipts}
    for rl in r_lines:
        received_value[rec_of_order[rl.receipt_id]] += _f(rl.quantity_received) * _f(rl.unit_cost)

    status_rows: dict = defaultdict(lambda: {"n": 0, "amount": 0.0})
    sup_rows: dict = {}
    order_rows, late = [], []
    for o in orders:
        status_rows[o.status]["n"] += 1
        status_rows[o.status]["amount"] += _f(o.total_amount)
        s = sup_rows.setdefault(o.supplier_id, {"supplier": sups.get(o.supplier_id, "-"), "orders": 0,
                                                "amount": 0.0, "received": 0.0, "lead": [], "on_time": 0,
                                                "with_expected": 0, "partial": 0})
        fr = first_receipt.get(o.id)
        lead = (fr - o.order_date).days if fr else None
        if o.status != "cancelled":
            s["orders"] += 1
            s["amount"] += _f(o.total_amount)
            s["received"] += received_value[o.id]
            if lead is not None:
                s["lead"].append(lead)
            if fr and o.expected_date:
                s["with_expected"] += 1
                s["on_time"] += int(fr <= o.expected_date)
            s["partial"] += int(o.status == "partial")
        is_late = o.status in ("sent", "partial") and o.expected_date and o.expected_date < today
        order_rows.append({"number": o.order_number, "date": o.order_date.isoformat(),
                           "supplier": sups.get(o.supplier_id, "-"), "status": PO_STATUS.get(o.status, o.status),
                           "expected": o.expected_date.isoformat() if o.expected_date else None,
                           "received_on": fr.isoformat() if fr else None, "lead": lead,
                           "amount": _f(o.total_amount), "received": round(received_value[o.id], 2),
                           "late": "En retard" if is_late else ""})
        if is_late:
            late.append(order_rows[-1])
    suppliers = sorted(({**v, "lead": _avg(v["lead"]), "on_time": _pct(v["on_time"], v["with_expected"]),
                         "amount": round(v["amount"], 2), "received": round(v["received"], 2)}
                        for v in sup_rows.values() if v["orders"]), key=lambda r: -r["amount"])

    pol = {ln.id: ln for ln in po_lines}
    order_of_line = {ln.id: ln.purchase_order_id for ln in po_lines}
    onum = {o.id: o.order_number for o in orders}
    price_rows = []
    for rl in r_lines:
        pl = pol.get(rl.purchase_order_line_id)
        if not pl or not _f(pl.unit_cost):
            continue
        diff = _f(rl.unit_cost) - _f(pl.unit_cost)
        if abs(diff) >= 0.005:
            price_rows.append({"order": onum.get(order_of_line[pl.id], "-"),
                               "item": names.get((pl.item_type, pl.item_id), "-"),
                               "ordered_cost": _f(pl.unit_cost), "received_cost": _f(rl.unit_cost),
                               "diff_pct": _pct(diff, _f(pl.unit_cost)),
                               "impact": round(diff * _f(rl.quantity_received), 2)})
    price_rows.sort(key=lambda r: -abs(r["impact"]))
    qty_rows = [{"order": onum.get(ln.purchase_order_id, "-"), "item": names.get((ln.item_type, ln.item_id), "-"),
                 "ordered": _f(ln.quantity_ordered), "received": _f(ln.quantity_received),
                 "missing": round(_f(ln.quantity_ordered) - _f(ln.quantity_received), 3)}
                for ln in po_lines
                if _f(ln.quantity_received) < _f(ln.quantity_ordered)
                and next((o.status for o in orders if o.id == ln.purchase_order_id), "") in ("partial", "received")]

    active = [o for o in orders if o.status != "cancelled"]
    total = sum(_f(o.total_amount) for o in active)
    leads = [r["lead"] for r in order_rows if r["lead"] is not None]
    return ReportResult(
        title="Achats et fournisseurs",
        subtitle=f"Commandes du {_d(first)} au {_d(last)}",
        landscape=True,
        kpis=[
            Kpi("Commandes passées", len(active), "int", hint=f"{len(orders) - len(active)} annulée(s)"),
            Kpi("Montant commandé", round(total, 2)),
            Kpi("Montant reçu", round(sum(received_value[o.id] for o in active), 2)),
            Kpi("Délai moyen de livraison", _avg(leads), "days"),
            Kpi("Commandes en retard", len(late), "int", tone="bad" if late else "ok"),
            Kpi("Écarts de prix à la réception", len(price_rows), "int", tone="warn" if price_rows else None),
        ],
        sections=[
            Section("Commandes par statut", [Column("status", "Statut"), Column("n", "Commandes", "int"),
                                             Column("amount", "Montant", "money")],
                    [{"status": PO_STATUS.get(k, k), "n": v["n"], "amount": round(v["amount"], 2)}
                     for k, v in status_rows.items()]),
            Section("Fournisseurs", [Column("supplier", "Fournisseur"), Column("orders", "Commandes", "int"),
                                     Column("amount", "Commandé", "money"), Column("received", "Reçu", "money"),
                                     Column("lead", "Délai moyen", "days"), Column("on_time", "À l'heure", "pct"),
                                     Column("partial", "Partielles", "int")], suppliers),
            Section("Commandes en retard", [Column("number", "Commande"), Column("supplier", "Fournisseur"),
                                            Column("date", "Passée le", "date"), Column("expected", "Attendue le", "date"),
                                            Column("amount", "Montant", "money")], late),
            Section("Écarts de prix (réception / commande)",
                    [Column("order", "Commande"), Column("item", "Article"),
                     Column("ordered_cost", "Coût commandé", "money"), Column("received_cost", "Coût reçu", "money"),
                     Column("diff_pct", "Écart", "pct"), Column("impact", "Impact", "money")], price_rows),
            Section("Reliquats (quantités non livrées)",
                    [Column("order", "Commande"), Column("item", "Article"), Column("ordered", "Commandé", "qty"),
                     Column("received", "Reçu", "qty"), Column("missing", "Manque", "qty")], qty_rows),
            Section("Détail des commandes",
                    [Column("number", "Commande"), Column("date", "Date", "date"), Column("supplier", "Fournisseur"),
                     Column("status", "Statut"), Column("expected", "Attendue", "date"),
                     Column("received_on", "1re réception", "date"), Column("lead", "Délai", "days"),
                     Column("amount", "Montant", "money"), Column("received", "Reçu", "money"),
                     Column("late", "Retard")], order_rows, in_pdf=False, primary=True,
                    totals={"number": "Total", "amount": round(sum(r["amount"] for r in order_rows), 2)}),
        ],
        notes=["Délai de livraison = première réception - date de commande.",
               "« À l'heure » : part des commandes reçues au plus tard à la date attendue (si renseignée)."],
    )


# ================================================================ 2.x Transferts entre établissements

def transfers(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    first, last = _period(p)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    now = datetime.now(tz)
    trs = db.scalars(select(Transfer).where(Transfer.deleted_at.is_(None), Transfer.created_at >= start,
                                            Transfer.created_at < end).order_by(Transfer.created_at)).all()
    tids = [x.id for x in trs]
    lines = db.scalars(select(TransferLine).where(TransferLine.transfer_id.in_(tids))).all() if tids else []
    whs = _whs(db)
    users = _users(db)
    ctrl = _controlled_meds(db)
    names = _names(db, t, {(ln.item_type, ln.item_id) for ln in lines})
    batches = {b.id: b for b in db.scalars(select(Batch).where(Batch.id.in_({ln.batch_id for ln in lines})))} \
        if lines else {}
    by_tr: dict = defaultdict(list)
    for ln in lines:
        by_tr[ln.transfer_id].append(ln)

    def value(ln, qty):
        b = batches.get(ln.batch_id)
        return qty * _f(b.unit_cost if b else 0)

    rows, routes, gaps, ctrl_rows, stuck = [], {}, [], [], []
    status_n: dict = defaultdict(int)
    for x in trs:
        ls = by_tr[x.id]
        status_n[x.status] += 1
        src, dst = whs.get(x.from_warehouse_id, "-"), whs.get(x.to_warehouse_id, "-")
        val = sum(value(ln, _f(ln.quantity)) for ln in ls)
        rows.append({"date": _local(x.created_at, tz), "route": f"{src} → {dst}", "type":
                     "Interne" if x.type == "internal" else "Entre établissements",
                     "status": TR_STATUS.get(x.status, x.status), "lines": len(ls),
                     "quantity": round(sum(_f(ln.quantity) for ln in ls), 3), "value": round(val, 2),
                     "shipped": _local(x.shipped_at, tz), "received": _local(x.received_at, tz),
                     "by": users.get(x.requested_by, "-")})
        if x.status != "cancelled":
            r = routes.setdefault((src, dst), {"route": f"{src} → {dst}", "n": 0, "quantity": 0.0, "value": 0.0})
            r["n"] += 1
            r["quantity"] += sum(_f(ln.quantity) for ln in ls)
            r["value"] += val
        if x.status == "in_transit" and x.shipped_at and (now - x.shipped_at).days >= 3:
            stuck.append({"route": f"{src} → {dst}", "shipped": _local(x.shipped_at, tz),
                          "days": (now - x.shipped_at).days, "value": round(val, 2)})
        for ln in ls:
            b = batches.get(ln.batch_id)
            if x.status == "received" and abs(_f(ln.quantity_received) - _f(ln.quantity)) > 1e-6:
                gaps.append({"route": f"{src} → {dst}", "item": names.get((ln.item_type, ln.item_id), "-"),
                             "lot": b.lot_number if b else "-", "sent": _f(ln.quantity),
                             "received": _f(ln.quantity_received),
                             "gap": round(_f(ln.quantity_received) - _f(ln.quantity), 3),
                             "value": round(value(ln, _f(ln.quantity_received) - _f(ln.quantity)), 2)})
            if ln.item_type == "medication" and ln.item_id in ctrl and x.status != "cancelled":
                ctrl_rows.append({"date": _local(x.shipped_at or x.created_at, tz), "route": f"{src} → {dst}",
                                  "item": names.get((ln.item_type, ln.item_id), "-"), "lot": b.lot_number if b else "-",
                                  "quantity": _f(ln.quantity), "received": _f(ln.quantity_received),
                                  "status": TR_STATUS.get(x.status, x.status)})
    for r in routes.values():
        r["quantity"] = round(r["quantity"], 3)
        r["value"] = round(r["value"], 2)
    return ReportResult(
        title="Transferts entre établissements",
        subtitle=f"Transferts créés du {_d(first)} au {_d(last)}",
        landscape=True,
        kpis=[
            Kpi("Transferts", len(trs), "int", hint=", ".join(f"{n} {TR_STATUS.get(s, s).lower()}"
                                                              for s, n in status_n.items()) or None),
            Kpi("Valeur transférée (coût)", round(sum(r["value"] for r in routes.values()), 2)),
            Kpi("Écarts à la réception", len(gaps), "int", tone="bad" if gaps else "ok"),
            Kpi("En transit depuis 3 jours ou plus", len(stuck), "int", tone="warn" if stuck else None),
            Kpi("Lignes réglementées", len(ctrl_rows), "int"),
        ],
        sections=[
            Section("Par trajet", [Column("route", "Trajet"), Column("n", "Transferts", "int"),
                                   Column("quantity", "Quantité", "qty"), Column("value", "Valeur", "money")],
                    sorted(routes.values(), key=lambda r: -r["value"])),
            Section("Écarts à la réception", [Column("route", "Trajet"), Column("item", "Article"),
                                              Column("lot", "Lot"), Column("sent", "Envoyé", "qty"),
                                              Column("received", "Reçu", "qty"), Column("gap", "Écart", "qty"),
                                              Column("value", "Valeur", "money")], gaps),
            Section("Transferts bloqués en transit", [Column("route", "Trajet"), Column("shipped", "Expédié le", "datetime"),
                                                      Column("days", "Depuis", "days"), Column("value", "Valeur", "money")],
                    stuck),
            Section("Médicaments réglementés transférés",
                    [Column("date", "Date", "datetime"), Column("route", "Trajet"), Column("item", "Médicament"),
                     Column("lot", "Lot"), Column("quantity", "Envoyé", "qty"), Column("received", "Reçu", "qty"),
                     Column("status", "Statut")], ctrl_rows),
            Section("Détail des transferts",
                    [Column("date", "Créé le", "datetime"), Column("route", "Trajet"), Column("type", "Type"),
                     Column("status", "Statut"), Column("lines", "Lignes", "int"), Column("quantity", "Quantité", "qty"),
                     Column("value", "Valeur", "money"), Column("shipped", "Expédié", "datetime"),
                     Column("received", "Reçu", "datetime"), Column("by", "Demandé par")], rows,
                    in_pdf=False, primary=True),
        ],
        notes=["Valeur au coût d'achat du lot."],
        signatures=["Superviseur réseau"],
    )


# ================================================================ 2.x Écarts d'inventaire

def inventory_discrepancies(db: Session, tenant, p: dict) -> ReportResult:
    t, wid = tenant.id, p.get("warehouse_id")
    first, last = _period(p)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    f = [PhysicalInventory.deleted_at.is_(None), PhysicalInventory.status == "validated",
         PhysicalInventory.validated_at >= start, PhysicalInventory.validated_at < end]
    if wid:
        f.append(PhysicalInventory.warehouse_id == wid)
    invs = db.scalars(select(PhysicalInventory).where(*f).order_by(PhysicalInventory.validated_at)).all()
    iids = [i.id for i in invs]
    lines = db.scalars(select(PhysicalInventoryLine).where(PhysicalInventoryLine.inventory_id.in_(iids))).all() \
        if iids else []
    batches = {b.id: b for b in db.scalars(select(Batch).where(Batch.id.in_({ln.batch_id for ln in lines})))} \
        if lines else {}
    names = _names(db, t, {(ln.item_type, ln.item_id) for ln in lines})
    whs = _whs(db)
    users = _users(db)
    inv_of = {i.id: i for i in invs}

    per_inv: dict = defaultdict(lambda: {"lines": 0, "counted": 0, "theo": 0.0, "count_v": 0.0, "plus": 0.0,
                                         "minus": 0.0, "with_gap": 0})
    gap_rows = []
    for ln in lines:
        cost = _f(batches[ln.batch_id].unit_cost) if ln.batch_id in batches else 0.0
        a = per_inv[ln.inventory_id]
        a["lines"] += 1
        a["theo"] += _f(ln.theoretical_qty) * cost
        if ln.counted_qty is None:
            continue
        a["counted"] += 1
        a["count_v"] += _f(ln.counted_qty) * cost
        var = _f(ln.counted_qty) - _f(ln.theoretical_qty)
        if abs(var) > 1e-6:
            a["with_gap"] += 1
            a["plus" if var > 0 else "minus"] += var * cost
            inv = inv_of[ln.inventory_id]
            b = batches.get(ln.batch_id)
            gap_rows.append({"inventory": _local(inv.validated_at, tz), "warehouse": whs.get(inv.warehouse_id, "-"),
                             "item": names.get((ln.item_type, ln.item_id), "-"), "lot": b.lot_number if b else "-",
                             "theoretical": _f(ln.theoretical_qty), "counted": _f(ln.counted_qty),
                             "variance": round(var, 3), "value": round(var * cost, 2)})
    gap_rows.sort(key=lambda r: -abs(r["value"]))
    inv_rows = []
    for i in invs:
        a = per_inv[i.id]
        inv_rows.append({"validated": _local(i.validated_at, tz), "warehouse": whs.get(i.warehouse_id, "-"),
                         "validator": users.get(i.validated_by, "-"), "lines": a["lines"], "with_gap": a["with_gap"],
                         "theo": round(a["theo"], 2), "counted": round(a["count_v"], 2),
                         "net": round(a["plus"] + a["minus"], 2), "abs": round(a["plus"] - a["minus"], 2),
                         "rate": _pct(abs(a["plus"] + a["minus"]), a["theo"])})
    theo = sum(r["theo"] for r in inv_rows)
    net = sum(r["net"] for r in inv_rows)
    return ReportResult(
        title="Écarts d'inventaire",
        subtitle=f"Inventaires validés du {_d(first)} au {_d(last)}{_scope(db, wid)}",
        landscape=True,
        kpis=[
            Kpi("Inventaires validés", len(invs), "int"),
            Kpi("Valeur théorique", round(theo, 2)),
            Kpi("Valeur comptée", round(sum(r["counted"] for r in inv_rows), 2)),
            Kpi("Écart net", round(net, 2), tone="bad" if net < 0 else None),
            Kpi("Écart en valeur absolue", round(sum(r["abs"] for r in inv_rows), 2)),
            Kpi("Taux d'écart", _pct(abs(net), theo), "pct"),
            Kpi("Lignes en écart", len(gap_rows), "int"),
        ],
        sections=[
            Section("Inventaires", [Column("validated", "Validé le", "datetime"), Column("warehouse", "Entrepôt"),
                                    Column("validator", "Validé par"), Column("lines", "Lignes", "int"),
                                    Column("with_gap", "En écart", "int"), Column("theo", "Théorique", "money"),
                                    Column("counted", "Compté", "money"), Column("net", "Écart net", "money"),
                                    Column("abs", "Écart absolu", "money"), Column("rate", "Taux", "pct")], inv_rows),
            Section("Top 10 des écarts (en valeur)", _GAP_COLS, gap_rows[:10]),
            Section("Toutes les lignes en écart", _GAP_COLS, gap_rows, in_pdf=False, primary=True),
        ],
        notes=["Valorisation au coût d'achat du lot. Écart = compté - théorique.",
               "Seuls les inventaires validés sont pris en compte : un inventaire en cours n'a pas encore corrigé le stock."],
        signatures=["Responsable de l'inventaire", "Superviseur"],
    )


_GAP_COLS = [Column("inventory", "Inventaire", "datetime"), Column("warehouse", "Entrepôt"), Column("item", "Article"),
             Column("lot", "Lot"), Column("theoretical", "Théorique", "qty"), Column("counted", "Compté", "qty"),
             Column("variance", "Écart", "qty"), Column("value", "Valeur", "money")]


# ================================================================ 3.x Croissance et tendances

WEEKDAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]


def growth_trends(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    first, last = _period(p)
    series = _daily_series(db, t, None, first, last)
    try:
        prev_first, prev_last = first.replace(year=first.year - 1), last.replace(year=last.year - 1)
    except ValueError:  # 29 février
        prev_first, prev_last = first - timedelta(days=365), last - timedelta(days=365)
    prev = {date.fromisoformat(d["date"]): d for d in _daily_series(db, t, None, prev_first, prev_last)}

    months: dict = defaultdict(lambda: {"revenue": 0.0, "tickets": 0, "net": 0.0, "cost": 0.0, "prev": 0.0})
    wd: dict = defaultdict(list)
    wd_dates: dict = defaultdict(list)
    for d in series:
        day = date.fromisoformat(d["date"])
        m = months[(day.year, day.month)]
        m["revenue"] += d["revenue"]; m["tickets"] += d["tickets"]
        m["net"] += d["net_revenue"]; m["cost"] += d["cost"]
        try:
            py = day.replace(year=day.year - 1)
        except ValueError:
            py = day - timedelta(days=365)
        m["prev"] += prev.get(py, {}).get("revenue", 0.0)
        wd[day.weekday()].append(d["revenue"])
        wd_dates[day.weekday()].append(day)

    active_days = [date.fromisoformat(d["date"]) for d in series if d["revenue"] > 0]
    first_active = min(active_days) if active_days else first
    month_rows, prev_rev = [], None
    for (y, mo), v in sorted(months.items()):
        if (y, mo) < (first_active.year, first_active.month):
            continue
        month_rows.append({"month": f"{mo:02d}/{y}", "revenue": round(v["revenue"], 2), "tickets": v["tickets"],
                           "basket": round(v["revenue"] / v["tickets"], 2) if v["tickets"] else None,
                           "margin_pct": _pct(v["net"] - v["cost"], v["net"]),
                           "mom": _growth(v["revenue"], prev_rev) if prev_rev is not None else None,
                           "yoy": _growth(v["revenue"], v["prev"])})
        prev_rev = v["revenue"]
    wd = {i: [v for v, d in zip(vals, wd_dates[i], strict=True) if d >= first_active] for i, vals in wd.items()}
    overall = sum(r["revenue"] for r in month_rows) / max(1, sum(len(v) for v in wd.values()))
    wd_rows = [{"day": WEEKDAYS[i], "avg": round(sum(v) / len(v), 2) if v else None,
                "index": round(sum(v) / len(v) / overall * 100) if v and overall else None}
               for i, v in sorted(wd.items())]

    # Patients nouveaux / récurrents (délivrances et ventes rattachées à un patient)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    events = [(pid, at) for pid, at in db.execute(select(Dispensing.patient_id, Dispensing.dispensed_at)
                                                  .where(Dispensing.patient_id.is_not(None), Dispensing.dispensed_at < end))]
    events += [(pid, at) for pid, at in db.execute(select(PosSale.patient_id, PosSale.sold_at)
                                                   .where(*_sale_filters(t, None), PosSale.patient_id.is_not(None),
                                                          PosSale.sold_at < end))]
    first_seen: dict = {}
    for pid, at in events:
        if pid not in first_seen or at < first_seen[pid]:
            first_seen[pid] = at
    pm: dict = defaultdict(lambda: {"new": set(), "seen": set()})
    for pid, at in events:
        if at < start:
            continue
        loc = at.astimezone(tz)
        k = (loc.year, loc.month)
        pm[k]["seen"].add(pid)
        fs = first_seen[pid].astimezone(tz)
        if (fs.year, fs.month) == k:
            pm[k]["new"].add(pid)
    pat_rows = [{"month": f"{mo:02d}/{y}", "patients": len(v["seen"]), "new": len(v["new"]),
                 "recurring": len(v["seen"] - v["new"]), "recurring_pct": _pct(len(v["seen"] - v["new"]), len(v["seen"]))}
                for (y, mo), v in sorted(pm.items())]

    # Articles en croissance / en déclin : 1re moitié vs 2nde moitié de la période
    mid = first_active + timedelta(days=(last - first_active).days // 2)
    halves = [_item_revenue(db, t, *_bounds(first_active, mid)),
              _item_revenue(db, t, *_bounds(mid + timedelta(days=1), last))]
    keys = set(halves[0]) | set(halves[1])
    names = _names(db, t, keys)
    moves = [{"item": names.get(k, "Article inconnu"), "first": round(halves[0].get(k, 0.0), 2),
              "second": round(halves[1].get(k, 0.0), 2),
              "delta": round(halves[1].get(k, 0.0) - halves[0].get(k, 0.0), 2),
              "growth": _growth(halves[1].get(k, 0.0), halves[0].get(k, 0.0))} for k in keys]
    up = sorted((m for m in moves if m["delta"] > 0), key=lambda m: -m["delta"])[:10]
    down = sorted((m for m in moves if m["delta"] < 0), key=lambda m: m["delta"])[:10]

    total = sum(r["revenue"] for r in month_rows)
    prev_total = sum(v["prev"] for v in months.values())
    best = max(month_rows, key=lambda r: r["revenue"], default=None)
    peak = max((r for r in wd_rows if r["avg"] is not None), key=lambda r: r["avg"], default=None)
    move_cols = [Column("item", "Article"), Column("first", "1re moitié", "money"), Column("second", "2nde moitié", "money"),
                 Column("delta", "Variation", "money"), Column("growth", "Évolution", "pct")]
    return ReportResult(
        title="Croissance et tendances",
        subtitle=f"Du {_d(first)} au {_d(last)} - tout le réseau",
        kpis=[
            Kpi("CA de la période", round(total, 2)),
            Kpi("Croissance sur un an", _growth(total, prev_total), "pct",
                hint="vs même période l'an dernier" if prev_total else "pas d'historique l'an dernier"),
            Kpi("Meilleur mois", best["revenue"] if best else None, hint=best["month"] if best else None),
            Kpi("Jour le plus fort", peak["avg"] if peak else None, hint=peak["day"] if peak else None),
            Kpi("Patients servis", len({pid for v in pm.values() for pid in v["seen"]}), "int"),
            Kpi("Nouveaux patients", len({pid for v in pm.values() for pid in v["new"]}), "int"),
        ],
        sections=[
            Section("CA mensuel", [Column("month", "Mois"), Column("revenue", "CA", "money"),
                                   Column("tickets", "Transactions", "int"), Column("basket", "Panier", "money"),
                                   Column("margin_pct", "Marge", "pct"), Column("mom", "vs mois précédent", "pct"),
                                   Column("yoy", "vs an dernier", "pct")], month_rows, primary=True,
                    totals={"month": "Total", "revenue": round(total, 2)}),
            Section("Saisonnalité hebdomadaire", [Column("day", "Jour"), Column("avg", "CA moyen", "money"),
                                                  Column("index", "Indice (100 = moyenne)", "int")], wd_rows),
            Section("Patients nouveaux et récurrents", [Column("month", "Mois"), Column("patients", "Patients", "int"),
                                                        Column("new", "Nouveaux", "int"),
                                                        Column("recurring", "Récurrents", "int"),
                                                        Column("recurring_pct", "Part récurrents", "pct")], pat_rows),
            Section("Articles en croissance (top 10)", move_cols, up),
            Section("Articles en déclin (top 10)", move_cols, down),
        ],
        notes=["CA = ventes POS terminées + délivrances, toutes pharmacies.",
               "Patients : ventes et délivrances rattachées à une fiche patient ; un patient est « nouveau » le mois "
               "de son premier passage.",
               "Croissance des articles : CA de la seconde moitié de la période comparé à la première moitié "
               "(la période commence à la première vente enregistrée)."],
    )


def _item_revenue(db, t, start, end) -> dict:
    out: dict = defaultdict(float)
    for it, iid, rev in db.execute(
        select(PosSaleLine.item_type, PosSaleLine.item_id, func.sum(PosSaleLine.line_total))
        .join(PosSale, PosSale.id == PosSaleLine.sale_id)
        .where(*_sale_filters(t, None), PosSale.sold_at >= start, PosSale.sold_at < end)
        .group_by(PosSaleLine.item_type, PosSaleLine.item_id)
    ):
        out[(it, iid)] += _f(rev)
    for it, iid, rev in db.execute(
        select(DispensingLine.item_type, DispensingLine.item_id,
               func.sum(DispensingLine.quantity * DispensingLine.unit_price))
        .join(Dispensing, Dispensing.id == DispensingLine.dispensing_id)
        .where(*_disp_filters(t, None), Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
        .group_by(DispensingLine.item_type, DispensingLine.item_id)
    ):
        out[(it, iid)] += _f(rev)
    return out


# ================================================================ 3.x Pharmacovigilance

def pharmacovigilance(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    first, last = _period(p)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    today = local_today()
    evs = db.scalars(select(AdverseEvent).where(AdverseEvent.reported_at >= start, AdverseEvent.reported_at < end)
                     .order_by(AdverseEvent.reported_at)).all()
    users = _users(db)
    pats = _patients(db, {e.patient_id for e in evs})
    names = _names(db, t, {("medication", e.medication_id) for e in evs if e.medication_id})
    lots = dict(db.execute(select(Batch.id, Batch.lot_number).where(
        Batch.id.in_({e.batch_id for e in evs if e.batch_id}))).all()) if evs else {}
    sev: dict = defaultdict(lambda: defaultdict(int))
    meds: dict = defaultdict(lambda: {"n": 0, "serious": 0})
    rows, pending_serious = [], []
    for e in evs:
        sev[e.severity][e.status] += 1
        name = names.get(("medication", e.medication_id), "Non précisé") if e.medication_id else "Non précisé"
        meds[name]["n"] += 1
        meds[name]["serious"] += int(e.severity in ("severe", "fatal"))
        age = (today - e.reported_at.astimezone(tz).date()).days
        row = {"reported": _local(e.reported_at, tz), "patient": _initials(pats.get(e.patient_id)),
               "medication": name, "lot": lots.get(e.batch_id, "-") if e.batch_id else "-",
               "severity": AE_SEVERITY.get(e.severity, e.severity), "status": AE_STATUS.get(e.status, e.status),
               "ref": e.regulatory_ref or "-", "age": age, "by": users.get(e.reported_by, "-"),
               "description": (e.description or "")[:300]}
        rows.append(row)
        if e.severity in ("severe", "fatal") and e.status == "draft":
            pending_serious.append(row)
    sev_rows = [{"severity": AE_SEVERITY.get(s, s), "total": sum(v.values()), "draft": v["draft"],
                 "submitted": v["submitted"] + v["acknowledged"], "closed": v["closed"]}
                for s, v in sorted(sev.items(), key=lambda kv: list(AE_SEVERITY).index(kv[0])
                                   if kv[0] in AE_SEVERITY else 9)]
    transmitted = sum(1 for e in evs if e.status in ("submitted", "acknowledged", "closed"))
    serious = sum(1 for e in evs if e.severity in ("severe", "fatal"))
    return ReportResult(
        title="Pharmacovigilance",
        subtitle=f"Effets indésirables déclarés du {_d(first)} au {_d(last)}",
        landscape=True,
        kpis=[
            Kpi("Déclarations", len(evs), "int"),
            Kpi("Graves ou fatales", serious, "int", tone="bad" if serious else None),
            Kpi("Transmises à l'autorité", transmitted, "int", hint=f"{_pct(transmitted, len(evs)) or 0} %"),
            Kpi("Graves non transmises", len(pending_serious), "int", tone="bad" if pending_serious else "ok"),
            Kpi("Médicaments concernés", len([m for m in meds if m != "Non précisé"]), "int"),
        ],
        sections=[
            Section("Par gravité", [Column("severity", "Gravité"), Column("total", "Total", "int"),
                                    Column("draft", "Brouillon", "int"), Column("submitted", "Transmises", "int"),
                                    Column("closed", "Clôturées", "int")], sev_rows),
            Section("Par médicament", [Column("medication", "Médicament"), Column("n", "Déclarations", "int"),
                                       Column("serious", "Graves", "int")],
                    sorted(({"medication": k, **v} for k, v in meds.items()), key=lambda r: -r["n"])),
            Section("Cas graves à transmettre", [Column("reported", "Déclaré le", "datetime"),
                                                 Column("medication", "Médicament"), Column("lot", "Lot"),
                                                 Column("severity", "Gravité"), Column("age", "Depuis", "days")],
                    pending_serious),
            Section("Registre des déclarations",
                    [Column("reported", "Déclaré le", "datetime"), Column("patient", "Patient"),
                     Column("medication", "Médicament"), Column("lot", "Lot"), Column("severity", "Gravité"),
                     Column("status", "Statut"), Column("ref", "Référence autorité"), Column("by", "Déclarant"),
                     Column("description", "Description")], rows, primary=True),
        ],
        notes=["Autorité destinataire : DPM/MT (MSPP). Un cas grave ou fatal doit être transmis sans délai.",
               "Patients désignés par leurs initiales."],
        signatures=["Pharmacien responsable de la pharmacovigilance"],
    )


# ================================================================ 3.x Sécurité médicamenteuse

def safety_checks(db: Session, tenant, p: dict) -> ReportResult:
    first, last = _period(p)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    checks = db.scalars(select(SafetyCheck).where(SafetyCheck.created_at >= start, SafetyCheck.created_at < end)
                        .order_by(SafetyCheck.created_at)).all()
    users = _users(db)
    agg: dict = defaultdict(lambda: {"pass": 0, "warn": 0, "block": 0, "overridden": 0})
    topics: dict = defaultdict(lambda: {"n": 0, "block": 0, "overridden": 0})
    rows = []
    for c in checks:
        a = agg[c.check_type]
        a[c.result] = a.get(c.result, 0) + 1
        if c.result in ("warn", "block"):
            a["overridden"] += int(c.acknowledged_at is not None)
            label = _check_detail(c)
            tp = topics[(CHECK_TYPE.get(c.check_type, c.check_type), label)]
            tp["n"] += 1
            tp["block"] += int(c.result == "block")
            tp["overridden"] += int(c.acknowledged_at is not None)
            rows.append({"at": _local(c.created_at, tz), "type": CHECK_TYPE.get(c.check_type, c.check_type),
                         "result": CHECK_RESULT.get(c.result, c.result), "detail": label,
                         "channel": "Délivrance" if c.dispensing_id else "Vente POS" if c.sale_id else "-",
                         "overridden": "Oui" if c.acknowledged_at else "Non", "by": users.get(c.acknowledged_by, "-"),
                         "note": c.note or "-"})
    type_rows = [{"type": CHECK_TYPE.get(k, k), "total": v["pass"] + v["warn"] + v["block"], "pass": v["pass"],
                  "warn": v["warn"], "block": v["block"], "overridden": v["overridden"],
                  "override_rate": _pct(v["overridden"], v["warn"] + v["block"])} for k, v in agg.items()]
    alerts = sum(r["warn"] + r["block"] for r in type_rows)
    overridden = sum(r["overridden"] for r in type_rows)
    blocks_over = sum(1 for c in checks if c.result == "block" and c.acknowledged_at)
    allergies = db.scalar(select(func.count(Allergy.id))) or 0
    return ReportResult(
        title="Sécurité médicamenteuse",
        subtitle=f"Contrôles du {_d(first)} au {_d(last)}",
        landscape=True,
        kpis=[
            Kpi("Contrôles réalisés", len(checks), "int"),
            Kpi("Alertes", alerts, "int", hint="avertissements + bloquants"),
            Kpi("Bloquants", sum(r["block"] for r in type_rows), "int"),
            Kpi("Taux de passage outre", _pct(overridden, alerts), "pct", tone="warn" if overridden else None),
            Kpi("Bloquants passés outre", blocks_over, "int", tone="bad" if blocks_over else "ok"),
            Kpi("Allergies enregistrées", allergies, "int", hint="dans les fiches patients"),
        ],
        sections=[
            Section("Par type de contrôle", [Column("type", "Type"), Column("total", "Contrôles", "int"),
                                             Column("pass", "Conformes", "int"), Column("warn", "Avertissements", "int"),
                                             Column("block", "Bloquants", "int"),
                                             Column("overridden", "Passés outre", "int"),
                                             Column("override_rate", "Taux de passage outre", "pct")], type_rows),
            Section("Alertes les plus fréquentes", [Column("type", "Type"), Column("detail", "Alerte"),
                                                    Column("n", "Nombre", "int"), Column("block", "Bloquants", "int"),
                                                    Column("overridden", "Passés outre", "int")],
                    sorted(({"type": k[0], "detail": k[1], **v} for k, v in topics.items()),
                           key=lambda r: -r["n"])[:15]),
            Section("Journal des alertes", [Column("at", "Date", "datetime"), Column("type", "Type"),
                                            Column("result", "Niveau"), Column("detail", "Détail"),
                                            Column("channel", "Canal"), Column("overridden", "Passé outre"),
                                            Column("by", "Par"), Column("note", "Justification")], rows,
                    in_pdf=len(rows) <= 200, primary=True),
        ],
        notes=["Un passage outre est une décision du pharmacien, tracée avec son nom ; l'IA ne lève jamais une alerte.",
               "Les contrôles « Réglementé » rappellent la délivrance d'un médicament sous contrôle DPM/MT."],
        signatures=["Pharmacien responsable"],
    )


# ================================================================ 4.x Rappel de lot

def recall_impact(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    b = db.get(Batch, p["batch_id"])
    if not b or b.deleted_at is not None:
        raise ReportError("Lot introuvable")
    tz = _day_start(local_today()).tzinfo
    item = _names(db, t, {(b.item_type, b.item_id)}).get((b.item_type, b.item_id), "Article inconnu")
    supplier = db.get(Supplier, b.supplier_id).name if b.supplier_id and db.get(Supplier, b.supplier_id) else "-"
    whs = _whs(db)
    users = _users(db)
    cost = _f(b.unit_cost)

    stock = [{"warehouse": whs.get(wid, "-"), "quantity": _f(q), "reserved": _f(r), "value": round(_f(q) * cost, 2)}
             for wid, q, r in db.execute(select(StockItem.warehouse_id, func.sum(StockItem.quantity),
                                                func.sum(StockItem.reserved_quantity))
                                         .where(StockItem.batch_id == b.id).group_by(StockItem.warehouse_id))]

    disp = db.execute(select(Dispensing, DispensingLine).join(DispensingLine, DispensingLine.dispensing_id == Dispensing.id)
                      .where(DispensingLine.batch_id == b.id).order_by(Dispensing.dispensed_at)).all()
    sales = db.execute(select(PosSale, PosSaleLine).join(PosSaleLine, PosSaleLine.sale_id == PosSale.id)
                       .where(PosSaleLine.batch_id == b.id, PosSale.deleted_at.is_(None), PosSale.status == "completed")
                       .order_by(PosSale.sold_at)).all()
    rx_ids = {d.prescription_id for d, _ in disp if d.prescription_id}
    rxs = {r.id: r for r in db.scalars(select(Prescription).where(Prescription.id.in_(rx_ids)))} if rx_ids else {}
    pats = _patients(db, {d.patient_id for d, _ in disp} | {s.patient_id for s, _ in sales})

    contacts: dict = {}
    out_rows = []
    for d, ln in disp:
        pt = pats.get(d.patient_id)
        rx = rxs.get(d.prescription_id)
        out_rows.append({"at": _local(d.dispensed_at, tz), "channel": "Délivrance", "ref": str(d.id)[:8].upper(),
                         "warehouse": whs.get(d.warehouse_id, "-"), "quantity": _f(ln.quantity),
                         "patient": f"{pt.first_name} {pt.last_name}" if pt else "-",
                         "phone": (pt.phone if pt else None) or "-",
                         "prescriber": (rx.prescriber_name if rx else None) or "-"})
        if pt:
            c = contacts.setdefault(pt.id, {"patient": f"{pt.first_name} {pt.last_name}", "phone": pt.phone or "-",
                                            "email": pt.email or "-", "quantity": 0.0, "last": None,
                                            "prescribers": set()})
            c["quantity"] += _f(ln.quantity)
            c["last"] = _local(d.dispensed_at, tz)
            if rx and rx.prescriber_name:
                c["prescribers"].add(rx.prescriber_name)
    for s, ln in sales:
        pt = pats.get(s.patient_id)
        out_rows.append({"at": _local(s.sold_at, tz), "channel": "Vente POS", "ref": s.sale_number,
                         "warehouse": whs.get(s.warehouse_id, "-"), "quantity": _f(ln.quantity),
                         "patient": f"{pt.first_name} {pt.last_name}" if pt else "Client anonyme",
                         "phone": (pt.phone if pt else None) or "-", "prescriber": "-"})
        if pt:
            c = contacts.setdefault(pt.id, {"patient": f"{pt.first_name} {pt.last_name}", "phone": pt.phone or "-",
                                            "email": pt.email or "-", "quantity": 0.0, "last": None,
                                            "prescribers": set()})
            c["quantity"] += _f(ln.quantity)
            c["last"] = max(filter(None, [c["last"], _local(s.sold_at, tz)]))
    out_rows.sort(key=lambda r: r["at"] or "")
    contact_rows = [{**c, "prescribers": ", ".join(sorted(c["prescribers"])) or "-"}
                    for c in sorted(contacts.values(), key=lambda c: c["patient"])]
    prescribers: dict = defaultdict(lambda: {"n": 0, "quantity": 0.0})
    for d, ln in disp:
        rx = rxs.get(d.prescription_id)
        if rx and rx.prescriber_name:
            prescribers[rx.prescriber_name]["n"] += 1
            prescribers[rx.prescriber_name]["quantity"] += _f(ln.quantity)

    receipts = [{"date": r.received_at.isoformat(), "order": o.order_number, "warehouse": whs.get(r.warehouse_id, "-"),
                 "quantity": _f(rl.quantity_received), "cost": _f(rl.unit_cost)}
                for rl, r, o in db.execute(select(GoodsReceiptLine, GoodsReceipt, PurchaseOrder)
                                           .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.receipt_id)
                                           .join(PurchaseOrder, PurchaseOrder.id == GoodsReceipt.purchase_order_id)
                                           .where(GoodsReceiptLine.batch_id == b.id))]
    moves = [{"date": _local(x.shipped_at or x.created_at, tz),
              "route": f"{whs.get(x.from_warehouse_id, '-')} → {whs.get(x.to_warehouse_id, '-')}",
              "quantity": _f(tl.quantity), "status": TR_STATUS.get(x.status, x.status)}
             for tl, x in db.execute(select(TransferLine, Transfer).join(Transfer, Transfer.id == TransferLine.transfer_id)
                                     .where(TransferLine.batch_id == b.id, Transfer.deleted_at.is_(None)))]
    destroyed = [{"date": _local(x.disposed_at, tz), "warehouse": whs.get(x.warehouse_id, "-"),
                  "quantity": _f(x.quantity), "reason": x.reason, "by": users.get(x.disposed_by, "-")}
                 for x in db.scalars(select(Disposal).where(Disposal.batch_id == b.id))]
    returned = sum(_f(q) for q in db.scalars(
        select(ReturnLine.quantity).join(Return, Return.id == ReturnLine.return_id)
        .where(ReturnLine.batch_id == b.id, Return.deleted_at.is_(None))))
    ae = db.scalar(select(func.count(AdverseEvent.id)).where(AdverseEvent.batch_id == b.id)) or 0

    in_stock = sum(r["quantity"] for r in stock)
    sold = sum(r["quantity"] for r in out_rows)
    return ReportResult(
        title="Rappel de lot",
        subtitle=f"Lot {b.lot_number} - {item} (exp. {_d(b.expiry_date)}) - fournisseur : {supplier}",
        landscape=True,
        kpis=[
            Kpi("Statut du lot", "Rappelé" if b.status == "recalled" else "Actif", "text",
                tone="bad" if b.status == "recalled" else "warn"),
            Kpi("Stock restant à bloquer", in_stock, "qty", tone="bad" if in_stock > 0 else "ok",
                hint=f"{in_stock * cost:,.0f} HTG au coût".replace(",", " ")),
            Kpi("Quantité sortie (ventes + délivrances)", sold, "qty"),
            Kpi("Patients à contacter", len(contact_rows), "int", tone="warn" if contact_rows else None),
            Kpi("Ventes sans patient identifié", sum(1 for r in out_rows if r["patient"] == "Client anonyme"), "int"),
            Kpi("Effets indésirables liés au lot", ae, "int", tone="bad" if ae else None),
        ],
        sections=[
            Section("Stock restant par établissement", [Column("warehouse", "Établissement"),
                                                        Column("quantity", "Quantité", "qty"),
                                                        Column("reserved", "Réservé", "qty"),
                                                        Column("value", "Valeur", "money")], stock),
            Section("Patients à contacter", [Column("patient", "Patient"), Column("phone", "Téléphone"),
                                             Column("email", "E-mail"), Column("quantity", "Quantité reçue", "qty"),
                                             Column("last", "Dernière sortie", "datetime"),
                                             Column("prescribers", "Prescripteur(s)")], contact_rows),
            Section("Prescripteurs concernés", [Column("prescriber", "Prescripteur"), Column("n", "Délivrances", "int"),
                                                Column("quantity", "Quantité", "qty")],
                    [{"prescriber": k, **v} for k, v in sorted(prescribers.items())]),
            Section("Sorties du lot (ventes et délivrances)",
                    [Column("at", "Date", "datetime"), Column("channel", "Canal"), Column("ref", "Référence"),
                     Column("warehouse", "Établissement"), Column("quantity", "Quantité", "qty"),
                     Column("patient", "Patient"), Column("phone", "Téléphone"), Column("prescriber", "Prescripteur")],
                    out_rows, primary=True, totals={"at": "Total", "quantity": round(sold, 3)}),
            Section("Réceptions du lot", [Column("date", "Date", "date"), Column("order", "Commande"),
                                          Column("warehouse", "Établissement"), Column("quantity", "Quantité", "qty"),
                                          Column("cost", "Coût unitaire", "money")], receipts),
            Section("Transferts du lot", [Column("date", "Date", "datetime"), Column("route", "Trajet"),
                                          Column("quantity", "Quantité", "qty"), Column("status", "Statut")], moves),
            Section("Destructions du lot", [Column("date", "Date", "datetime"), Column("warehouse", "Établissement"),
                                            Column("quantity", "Quantité", "qty"), Column("reason", "Motif"),
                                            Column("by", "Par")], destroyed),
        ],
        notes=[f"Quantité retournée par des clients : {returned:g}." if returned else "Aucun retour client sur ce lot.",
               "Ce rapport contient des données personnelles (patients à contacter) : à diffuser uniquement à "
               "l'équipe chargée du rappel et à l'autorité de santé.",
               "Pour bloquer le lot à la vente, passez son statut à « Rappelé » dans l'écran Lots."],
        signatures=["Pharmacien responsable"],
    )


# ================================================================ 4.x Destructions de médicaments

def disposals(db: Session, tenant, p: dict) -> ReportResult:
    t, wid = tenant.id, p.get("warehouse_id")
    first, last = _period(p)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    f = [Disposal.disposed_at >= start, Disposal.disposed_at < end]
    if wid:
        f.append(Disposal.warehouse_id == wid)
    rows_db = db.scalars(select(Disposal).where(*f).order_by(Disposal.disposed_at)).all()
    batches = {b.id: b for b in db.scalars(select(Batch).where(Batch.id.in_({x.batch_id for x in rows_db})))} \
        if rows_db else {}
    names = _names(db, t, {(b.item_type, b.item_id) for b in batches.values()})
    ctrl = _controlled_meds(db)
    whs = _whs(db)
    users = _users(db)
    rows, by_reason, by_method = [], defaultdict(lambda: {"n": 0, "quantity": 0.0, "value": 0.0}), defaultdict(int)
    missing_witness = 0
    for x in rows_db:
        b = batches.get(x.batch_id)
        is_ctrl = bool(b and b.item_type == "medication" and b.item_id in ctrl)
        value = _f(x.quantity) * _f(b.unit_cost if b else 0)
        if is_ctrl and not x.witness_by:
            missing_witness += 1
        rows.append({"date": _local(x.disposed_at, tz), "warehouse": whs.get(x.warehouse_id, "-"),
                     "item": names.get((b.item_type, b.item_id), "-") if b else "-", "lot": b.lot_number if b else "-",
                     "expiry": b.expiry_date.isoformat() if b else None, "controlled": "Oui" if is_ctrl else "",
                     "quantity": _f(x.quantity), "value": round(value, 2), "reason": x.reason, "method": x.method,
                     "by": users.get(x.disposed_by, "-"), "witness": users.get(x.witness_by, "-") if x.witness_by else
                     ("MANQUANT" if is_ctrl else "-")})
        r = by_reason[x.reason]
        r["n"] += 1; r["quantity"] += _f(x.quantity); r["value"] += value
        by_method[x.method] += 1
    ret = db.execute(select(ReturnLine.disposition, func.count(ReturnLine.id), func.sum(ReturnLine.quantity))
                     .join(Return, Return.id == ReturnLine.return_id)
                     .where(Return.deleted_at.is_(None), Return.processed_at >= start, Return.processed_at < end)
                     .group_by(ReturnLine.disposition)).all()
    total_value = sum(r["value"] for r in rows)
    return ReportResult(
        title="Destructions de médicaments",
        subtitle=f"Du {_d(first)} au {_d(last)}{_scope(db, wid)}",
        landscape=True,
        kpis=[
            Kpi("Destructions", len(rows), "int"),
            Kpi("Quantité détruite", round(sum(r["quantity"] for r in rows), 3), "qty"),
            Kpi("Valeur détruite (coût)", round(total_value, 2), tone="warn" if total_value else None),
            Kpi("Réglementés détruits", sum(1 for r in rows if r["controlled"]), "int"),
            Kpi("Réglementés sans témoin", missing_witness, "int", tone="bad" if missing_witness else "ok"),
        ],
        sections=[
            Section("Par motif", [Column("reason", "Motif"), Column("n", "Destructions", "int"),
                                  Column("quantity", "Quantité", "qty"), Column("value", "Valeur", "money")],
                    [{"reason": k, **{**v, "value": round(v["value"], 2)}} for k, v in by_reason.items()]),
            Section("Par méthode", [Column("method", "Méthode"), Column("n", "Destructions", "int")],
                    [{"method": k, "n": v} for k, v in by_method.items()]),
            Section("Procès-verbal des destructions",
                    [Column("date", "Date", "datetime"), Column("warehouse", "Établissement"), Column("item", "Article"),
                     Column("lot", "Lot"), Column("expiry", "Péremption", "date"), Column("controlled", "Réglementé"),
                     Column("quantity", "Quantité", "qty"), Column("value", "Valeur", "money"),
                     Column("reason", "Motif"), Column("method", "Méthode"), Column("by", "Réalisée par"),
                     Column("witness", "Témoin")], rows, primary=True,
                    totals={"date": "Total", "value": round(total_value, 2)}),
            Section("Retours clients traités sur la période", [Column("disposition", "Devenir"),
                                                               Column("n", "Lignes", "int"),
                                                               Column("quantity", "Quantité", "qty")],
                    [{"disposition": DISPOSITION.get(k, k), "n": n, "quantity": _f(q)} for k, n, q in ret]),
        ],
        notes=["Valeur au coût d'achat du lot.",
               "La destruction d'un médicament réglementé exige un témoin (règle DPM/MT)."],
        signatures=["Pharmacien responsable", "Témoin"],
    )


# ================================================================ 4.x Export des données d'un patient

def patient_data_export(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    pt = db.get(Patient, p["patient_id"])
    if not pt:
        raise ReportError("Patient introuvable")
    tz = _day_start(local_today()).tzinfo
    users = _users(db)
    whs = _whs(db)

    identity = [{"field": k, "value": v} for k, v in [
        ("Nom", pt.last_name), ("Prénom", pt.first_name), ("Date de naissance", _d(pt.dob) if pt.dob else "-"),
        ("Sexe", pt.gender or "-"), ("Téléphone", pt.phone or "-"), ("E-mail", pt.email or "-"),
        ("Adresse", pt.address or "-"), ("Identifiant externe", pt.external_id or "-"),
        ("N° assurance", pt.insurance_id or "-"), ("Fiche créée le", _stamp(pt.created_at, tz)),
        ("Dernière modification", _stamp(pt.updated_at, tz)),
        ("Fiche supprimée", _stamp(pt.deleted_at, tz) if pt.deleted_at else "Non"),
    ]]
    consents = [{"consent": k, "value": "Oui" if v is True else "Non" if v is False else str(v)}
                for k, v in (pt.consent_flags or {}).items()]
    allergies = [{"allergen": a.allergen, "reaction": a.reaction or "-", "severity": AE_SEVERITY.get(a.severity, a.severity),
                  "since": _local(a.created_at, tz)}
                 for a in db.scalars(select(Allergy).where(Allergy.patient_id == pt.id))]

    rxs = db.scalars(select(Prescription).where(Prescription.patient_id == pt.id)
                     .order_by(Prescription.issued_date)).all()
    rx_lines = db.scalars(select(PrescriptionLine).where(
        PrescriptionLine.prescription_id.in_([r.id for r in rxs]))).all() if rxs else []
    disps = db.scalars(select(Dispensing).where(Dispensing.patient_id == pt.id).order_by(Dispensing.dispensed_at)).all()
    d_lines = db.scalars(select(DispensingLine).where(
        DispensingLine.dispensing_id.in_([d.id for d in disps]))).all() if disps else []
    sales = db.scalars(select(PosSale).where(PosSale.patient_id == pt.id, PosSale.deleted_at.is_(None))
                       .order_by(PosSale.sold_at)).all()
    s_lines = db.scalars(select(PosSaleLine).where(PosSaleLine.sale_id.in_([s.id for s in sales]))).all() if sales else []
    names = _names(db, t, {("medication", ln.medication_id) for ln in rx_lines}
                   | {(ln.item_type, ln.item_id) for ln in d_lines} | {(ln.item_type, ln.item_id) for ln in s_lines})

    rx_of = {r.id: r for r in rxs}
    rx_rows = [{"issued": rx_of[ln.prescription_id].issued_date.isoformat(),
                "prescriber": rx_of[ln.prescription_id].prescriber_name or "-",
                "status": RX_STATUS.get(rx_of[ln.prescription_id].status, rx_of[ln.prescription_id].status),
                "medication": names.get(("medication", ln.medication_id), "-"), "dosage": ln.dosage or "-",
                "duration": ln.duration or "-", "prescribed": _f(ln.quantity_prescribed),
                "dispensed": _f(ln.quantity_dispensed)}
               for ln in sorted(rx_lines, key=lambda ln: rx_of[ln.prescription_id].issued_date)]
    with_lines = {ln.prescription_id for ln in rx_lines}
    rx_rows += [{"issued": r.issued_date.isoformat(), "prescriber": r.prescriber_name or "-",
                 "status": RX_STATUS.get(r.status, r.status), "medication": "(lignes non saisies)", "dosage": "-",
                 "duration": "-", "prescribed": None, "dispensed": None} for r in rxs if r.id not in with_lines]
    rx_rows.sort(key=lambda r: r["issued"])
    d_of = {d.id: d for d in disps}
    lots = _lots(db, {ln.batch_id for ln in d_lines})
    d_rows = [{"at": _local(d_of[ln.dispensing_id].dispensed_at, tz), "warehouse": whs.get(d_of[ln.dispensing_id].warehouse_id, "-"),
               "item": names.get((ln.item_type, ln.item_id), "-"), "lot": ln.lot_number or lots.get(ln.batch_id, "-"),
               "quantity": _f(ln.quantity), "price": _f(ln.unit_price),
               "pharmacist": users.get(d_of[ln.dispensing_id].dispensed_by, "-")}
              for ln in sorted(d_lines, key=lambda ln: d_of[ln.dispensing_id].dispensed_at)]
    s_of = {s.id: s for s in sales}
    s_rows = [{"at": _local(s_of[ln.sale_id].sold_at, tz), "number": s_of[ln.sale_id].sale_number,
               "item": names.get((ln.item_type, ln.item_id), "-"), "quantity": _f(ln.quantity),
               "total": _f(ln.line_total), "status": s_of[ln.sale_id].status}
              for ln in sorted(s_lines, key=lambda ln: s_of[ln.sale_id].sold_at)]
    checks = db.scalars(select(SafetyCheck).where(or_(
        SafetyCheck.dispensing_id.in_([d.id for d in disps] or [uuid.uuid4()]),
        SafetyCheck.sale_id.in_([s.id for s in sales] or [uuid.uuid4()])))).all()
    c_rows = [{"at": _local(c.created_at, tz), "type": CHECK_TYPE.get(c.check_type, c.check_type),
               "result": CHECK_RESULT.get(c.result, c.result), "detail": _check_detail(c),
               "overridden": "Oui" if c.acknowledged_at else "Non"} for c in checks]
    ae_rows = [{"at": _local(e.reported_at, tz), "severity": AE_SEVERITY.get(e.severity, e.severity),
                "status": AE_STATUS.get(e.status, e.status), "description": e.description}
               for e in db.scalars(select(AdverseEvent).where(AdverseEvent.patient_id == pt.id))]
    reg = db.scalars(select(ControlledRegister).where(ControlledRegister.patient_id == pt.id)
                     .order_by(ControlledRegister.performed_at)).all()
    reg_names = _names(db, t, {("medication", r.medication_id) for r in reg})
    reg_rows = [{"at": _local(r.performed_at, tz), "medication": reg_names.get(("medication", r.medication_id), "-"),
                 "quantity": _f(r.quantity), "by": users.get(r.performed_by, "-")} for r in reg]

    return ReportResult(
        title="Export des données d'un patient",
        subtitle=f"{pt.first_name} {pt.last_name} - extrait le {_d(local_today())}",
        kpis=[
            Kpi("Ordonnances", len(rxs), "int"), Kpi("Délivrances", len(disps), "int"),
            Kpi("Achats en caisse", len(sales), "int"), Kpi("Allergies", len(allergies), "int"),
            Kpi("Effets indésirables", len(ae_rows), "int"),
        ],
        sections=[
            Section("Identité", [Column("field", "Donnée"), Column("value", "Valeur")], identity),
            Section("Consentements", [Column("consent", "Consentement"), Column("value", "Valeur")], consents),
            Section("Allergies", [Column("allergen", "Allergène"), Column("reaction", "Réaction"),
                                  Column("severity", "Gravité"), Column("since", "Enregistrée le", "datetime")],
                    allergies),
            Section("Ordonnances", [Column("issued", "Émise le", "date"), Column("prescriber", "Prescripteur"),
                                    Column("status", "Statut"), Column("medication", "Médicament"),
                                    Column("dosage", "Posologie"), Column("duration", "Durée"),
                                    Column("prescribed", "Prescrit", "qty"), Column("dispensed", "Délivré", "qty")],
                    rx_rows),
            Section("Délivrances", [Column("at", "Date", "datetime"), Column("warehouse", "Pharmacie"),
                                    Column("item", "Article"), Column("lot", "Lot"), Column("quantity", "Quantité", "qty"),
                                    Column("price", "Prix unitaire", "money"), Column("pharmacist", "Pharmacien")],
                    d_rows, primary=True),
            Section("Achats en caisse", [Column("at", "Date", "datetime"), Column("number", "Ticket"),
                                         Column("item", "Article"), Column("quantity", "Quantité", "qty"),
                                         Column("total", "Montant", "money"), Column("status", "Statut")], s_rows),
            Section("Contrôles de sécurité", [Column("at", "Date", "datetime"), Column("type", "Type"),
                                              Column("result", "Niveau"), Column("detail", "Détail"),
                                              Column("overridden", "Passé outre")], c_rows),
            Section("Effets indésirables déclarés", [Column("at", "Date", "datetime"), Column("severity", "Gravité"),
                                                     Column("status", "Statut"), Column("description", "Description")],
                    ae_rows),
            Section("Registre des réglementés", [Column("at", "Date", "datetime"), Column("medication", "Médicament"),
                                                 Column("quantity", "Quantité", "qty"), Column("by", "Pharmacien")],
                    reg_rows),
        ],
        notes=["Document confidentiel : données de santé. À remettre au patient ou à son représentant légal.",
               "Format portable : l'export JSON contient toutes les sections ; l'export Excel une feuille par section.",
               "Chaque export est archivé dans l'historique des rapports avec le nom de l'utilisateur qui l'a produit.",
               "Les conversations WhatsApp ne sont pas rattachées aux fiches patients et ne figurent pas ici."],
    )


# ================================================================ 4.x Intégrité des registres

IMMUTABLE = {"controlled_register": "Registre des réglementés",
             "controlled_substance_events": "Journal de la liste des réglementés"}


def data_integrity(db: Session, tenant, p: dict) -> ReportResult:
    t = tenant.id
    first, last = _period(p)
    start, end = _bounds(first, last)
    tz = start.tzinfo
    checks: list[dict] = []
    anomalies: list[dict] = []

    def check(name: str, problems: list[dict], ok_text: str, ko_text: str, severity: str = "Élevée"):
        checks.append({"check": name, "result": "Anomalie" if problems else "OK",
                       "detail": ko_text.format(n=len(problems)) if problems else ok_text,
                       "severity": severity if problems else "-"})
        for pr in problems[:200]:
            anomalies.append({"check": name, **pr})

    # 1. Triggers d'immuabilité
    trig = {r[0]: r[1] for r in db.execute(text(
        "SELECT c.relname, t.tgenabled FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "WHERE NOT t.tgisinternal AND c.relname = ANY(:names) AND t.tgname LIKE '%block_update_delete'"),
        {"names": list(IMMUTABLE)})}
    check("Immuabilité des registres",
          [{"object": label, "detail": "Protection absente" if tbl not in trig else "Protection désactivée"}
           for tbl, label in IMMUTABLE.items() if trig.get(tbl) in (None, "D")],
          "Modification et suppression bloquées par la base sur les deux registres.",
          "{n} registre(s) sans protection active", "Critique")

    # 2. Cloisonnement entre pharmacies (RLS)
    no_rls = [r[0] for r in db.execute(text(
        "SELECT c.relname FROM information_schema.columns col "
        "JOIN pg_class c ON c.relname = col.table_name AND c.relkind = 'r' "
        "JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = col.table_schema "
        "WHERE col.column_name = 'tenant_id' AND col.table_schema = current_schema() "
        "AND NOT c.relrowsecurity AND c.relname <> 'users' ORDER BY 1"))]
    check("Cloisonnement des données par pharmacie",
          [{"object": n, "detail": "Sécurité par ligne (RLS) inactive"} for n in no_rls],
          "Sécurité par ligne active sur toutes les tables de données.", "{n} table(s) sans RLS", "Critique")

    # 3. Soldes du registre vs stock physique (par lot réglementé)
    reg = _register_balances(db)
    ctrl = _controlled_meds(db)
    stock = dict(db.execute(select(StockItem.batch_id, func.sum(StockItem.quantity))
                            .join(Batch, Batch.id == StockItem.batch_id)
                            .where(Batch.item_type == "medication", Batch.item_id.in_(ctrl or [uuid.uuid4()]))
                            .group_by(StockItem.batch_id)).all())
    bids = set(reg) | set(stock)
    batches = {b.id: b for b in db.scalars(select(Batch).where(Batch.id.in_(bids)))} if bids else {}
    names = _names(db, t, {(b.item_type, b.item_id) for b in batches.values()})
    gaps = []
    for bid in bids:
        r, s = round(_f(reg.get(bid)), 3), round(_f(stock.get(bid)), 3)
        if abs(r - s) > 1e-6:
            b = batches.get(bid)
            gaps.append({"object": f"{names.get((b.item_type, b.item_id), '-') if b else '-'} - lot "
                                   f"{b.lot_number if b else '?'}",
                         "detail": f"Registre {r:g} / stock {s:g} (écart {s - r:+g})"})
    check("Soldes du registre des réglementés", gaps,
          f"Solde du registre égal au stock physique pour {len(bids)} lot(s) réglementé(s).",
          "{n} lot(s) dont le stock diffère du registre")

    # 4. Délivrances réglementées sans écriture au registre (période)
    missing = db.execute(select(Dispensing.id, Dispensing.dispensed_at, DispensingLine.item_id, DispensingLine.lot_number)
                         .join(DispensingLine, DispensingLine.dispensing_id == Dispensing.id)
                         .where(DispensingLine.controlled_flag.is_(True), Dispensing.dispensed_at >= start,
                                Dispensing.dispensed_at < end,
                                ~select(ControlledRegister.id).where(
                                    ControlledRegister.dispensing_id == Dispensing.id,
                                    ControlledRegister.batch_id == DispensingLine.batch_id).exists())).all()
    mnames = _names(db, t, {("medication", m[2]) for m in missing})
    check("Délivrances réglementées inscrites au registre",
          [{"object": f"Délivrance {str(i)[:8].upper()} du {_local(at, tz)[:10]}",
            "detail": f"{mnames.get(('medication', mid), '-')} lot {lot or '-'} absent du registre"}
           for i, at, mid, lot in missing],
          "Chaque ligne réglementée délivrée sur la période figure au registre.",
          "{n} ligne(s) réglementée(s) sans écriture au registre")

    # 5. Écritures du registre sans auteur (période)
    anon = db.scalars(select(ControlledRegister).where(ControlledRegister.performed_by.is_(None),
                                                       ControlledRegister.performed_at >= start,
                                                       ControlledRegister.performed_at < end)).all()
    check("Auteur des écritures du registre",
          [{"object": f"Écriture du {_local(r.performed_at, tz)[:16]}", "detail": "Auteur non renseigné"} for r in anon],
          "Toutes les écritures de la période ont un auteur identifié.", "{n} écriture(s) sans auteur", "Moyenne")

    # 6. Stock négatif ou réservé au-delà du disponible
    bad_stock = db.execute(select(StockItem, Batch.lot_number).join(Batch, Batch.id == StockItem.batch_id)
                           .where(or_(StockItem.quantity < 0, StockItem.reserved_quantity > StockItem.quantity))).all()
    whs = _whs(db)
    check("Cohérence des quantités en stock",
          [{"object": f"{whs.get(si.warehouse_id, '-')} - lot {lot}",
            "detail": f"Quantité {_f(si.quantity):g}, réservé {_f(si.reserved_quantity):g}"} for si, lot in bad_stock],
          "Aucune quantité négative ni réservation supérieure au stock.", "{n} ligne(s) de stock incohérente(s)")

    # 7. Délivrances : total = somme des lignes (période)
    bad_disp = db.execute(select(Dispensing.id, Dispensing.total_amount,
                                 func.coalesce(func.sum(DispensingLine.quantity * DispensingLine.unit_price), 0))
                          .outerjoin(DispensingLine, DispensingLine.dispensing_id == Dispensing.id)
                          .where(Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
                          .group_by(Dispensing.id, Dispensing.total_amount)
                          .having(func.abs(Dispensing.total_amount - func.coalesce(
                              func.sum(DispensingLine.quantity * DispensingLine.unit_price), 0)) > 0.05)).all()
    check("Totaux des délivrances",
          [{"object": f"Délivrance {str(i)[:8].upper()}", "detail": f"Total {_f(tot):.2f} / lignes {_f(s):.2f}"}
           for i, tot, s in bad_disp],
          "Le total de chaque délivrance correspond à ses lignes.", "{n} délivrance(s) dont le total diffère", "Moyenne")

    # 8. Ventes terminées : paiements = total (période)
    paid = select(PosPayment.sale_id, func.sum(PosPayment.amount).label("paid")).group_by(PosPayment.sale_id).subquery()
    bad_sales = db.execute(select(PosSale.sale_number, PosSale.total, func.coalesce(paid.c.paid, 0))
                           .outerjoin(paid, paid.c.sale_id == PosSale.id)
                           .where(*_sale_filters(t, None), PosSale.sold_at >= start, PosSale.sold_at < end,
                                  func.coalesce(paid.c.paid, 0) < PosSale.total - 0.05)).all()
    check("Encaissement des ventes",
          [{"object": f"Vente {n}", "detail": f"Total {_f(tot):.2f} / payé {_f(pd):.2f}"} for n, tot, pd in bad_sales],
          "Chaque vente terminée est entièrement payée.", "{n} vente(s) payée(s) en partie", "Moyenne")

    # 9. Ordonnances : jamais plus délivré que prescrit
    over = db.execute(select(PrescriptionLine.prescription_id, PrescriptionLine.medication_id,
                             PrescriptionLine.quantity_prescribed, PrescriptionLine.quantity_dispensed)
                      .where(PrescriptionLine.quantity_dispensed > PrescriptionLine.quantity_prescribed)).all()
    onames = _names(db, t, {("medication", o[1]) for o in over})
    check("Quantités délivrées sur ordonnance",
          [{"object": f"Ordonnance {str(rid)[:8].upper()}",
            "detail": f"{onames.get(('medication', mid), '-')} : {_f(qd):g} délivré pour {_f(qp):g} prescrit"}
           for rid, mid, qp, qd in over],
          "Aucune ligne d'ordonnance délivrée au-delà de la quantité prescrite.",
          "{n} ligne(s) délivrée(s) au-delà de la prescription")

    # 10. Destructions de réglementés sans témoin (période)
    no_w = db.execute(select(Disposal.disposed_at, Batch.lot_number).join(Batch, Batch.id == Disposal.batch_id)
                      .where(Disposal.witness_by.is_(None), Disposal.disposed_at >= start, Disposal.disposed_at < end,
                             Batch.item_type == "medication", Batch.item_id.in_(ctrl or [uuid.uuid4()]))).all()
    check("Témoin des destructions de réglementés",
          [{"object": f"Destruction du {_local(at, tz)[:10]}", "detail": f"Lot {lot} détruit sans témoin"}
           for at, lot in no_w],
          "Toutes les destructions de réglementés de la période ont un témoin.", "{n} destruction(s) sans témoin")


    actions = db.scalar(select(func.count(AuditLog.id)).where(AuditLog.created_at >= start,
                                                             AuditLog.created_at < end)) or 0
    ko = sum(1 for c in checks if c["result"] != "OK")
    return ReportResult(
        title="Intégrité des registres",
        subtitle=f"Contrôles au {_d(local_today())} - période examinée du {_d(first)} au {_d(last)}",
        landscape=True,
        kpis=[
            Kpi("Contrôles", len(checks), "int"),
            Kpi("Conformes", len(checks) - ko, "int", tone="ok" if not ko else None),
            Kpi("En anomalie", ko, "int", tone="bad" if ko else "ok"),
            Kpi("Anomalies relevées", len(anomalies), "int"),
            Kpi("Actions au journal d'audit", actions, "int", hint="sur la période"),
        ],
        sections=[
            Section("Résultat des contrôles", [Column("check", "Contrôle"), Column("result", "Résultat"),
                                               Column("severity", "Gravité"), Column("detail", "Constat")], checks),
            Section("Anomalies détaillées", [Column("check", "Contrôle"), Column("object", "Objet"),
                                             Column("detail", "Détail")], anomalies, primary=True),
        ],
        notes=["Contrôles permanents (toutes dates) : immuabilité, cloisonnement, soldes du registre, stock, "
               "ordonnances. Contrôles sur la période : délivrances, écritures du registre, ventes, destructions.",
               "200 anomalies au plus sont détaillées par contrôle."],
        signatures=["Auditeur", "Pharmacien responsable"],
    )


def _register_balances(db: Session) -> dict:
    out: dict = defaultdict(float)
    for bid, direction, q in db.execute(select(ControlledRegister.batch_id, ControlledRegister.direction,
                                               func.sum(ControlledRegister.quantity))
                                        .group_by(ControlledRegister.batch_id, ControlledRegister.direction)):
        out[bid] += _f(q) if direction == "in" else -_f(q)
    return out


__all__ = ["dispensing_daily", "whatsapp_daily", "procurement", "transfers", "inventory_discrepancies",
           "growth_trends", "pharmacovigilance", "safety_checks", "recall_impact", "disposals",
           "patient_data_export", "data_integrity", "WH_TYPE"]
