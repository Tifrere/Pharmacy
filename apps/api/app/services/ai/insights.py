"""Pharmacy AI : analyses calculées sur les données de la pharmacie (sans modèle de langage).

- réapprovisionnement : demande prévue (forecast.py), stock de sécurité, délai fournisseur → quantité suggérée ;
- péremption : lots qui ne seront probablement pas vendus avant leur date (écoulement FEFO) ;
- anomalies : pics de sorties de réglementés, écarts de caisse, annulations, prix sous le coût.

Tout est suggestion : rien n'est commandé, modifié ou délivré sans une action de l'équipe.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.controlled import ControlledRegister
from app.models.dispensing import Dispensing, DispensingLine
from app.models.finance import CashSession
from app.models.medication import Medication
from app.models.pos import PosSale, PosSaleLine
from app.models.procurement import PurchaseOrder, PurchaseOrderLine
from app.models.product import Product
from app.models.stock import StockItem
from app.models.supplier import Supplier
from app.models.user import User
from app.services import pricing_service as ps

DEMAND_DAYS = 56          # 8 semaines d'historique
REVIEW_DAYS = 14          # commande toutes les 2 semaines environ
EXPIRY_HORIZON = 180
MODELS = {"medication": Medication, "product": Product}


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


def demand(db: Session, days: int = DEMAND_DAYS) -> dict[tuple[str, object], float]:
    """Quantités sorties sur la période : ventes au comptoir terminées + délivrances sur ordonnance."""
    out: dict = defaultdict(float)
    since = _since(days)
    for t, i, q in db.execute(
        select(PosSaleLine.item_type, PosSaleLine.item_id, func.sum(PosSaleLine.quantity))
        .join(PosSale, PosSale.id == PosSaleLine.sale_id)
        .where(PosSale.status == "completed", PosSale.deleted_at.is_(None), PosSale.sold_at >= since)
        .group_by(PosSaleLine.item_type, PosSaleLine.item_id)):
        out[(t, i)] += float(q or 0)
    for t, i, q in db.execute(
        select(DispensingLine.item_type, DispensingLine.item_id, func.sum(DispensingLine.quantity))
        .join(Dispensing, Dispensing.id == DispensingLine.dispensing_id)
        .where(Dispensing.dispensed_at >= since)
        .group_by(DispensingLine.item_type, DispensingLine.item_id)):
        out[(t, i)] += float(q or 0)
    return out


def _stock(db: Session) -> dict:
    today = ps.local_today()
    return {(t, i): float(q or 0) for t, i, q in db.execute(
        select(StockItem.item_type, StockItem.item_id, func.sum(StockItem.quantity - StockItem.reserved_quantity))
        .join(Batch, Batch.id == StockItem.batch_id)
        .where(Batch.expiry_date >= today, Batch.status != "recalled")
        .group_by(StockItem.item_type, StockItem.item_id))}


def _on_order(db: Session) -> dict:
    return {(t, i): float(q or 0) for t, i, q in db.execute(
        select(PurchaseOrderLine.item_type, PurchaseOrderLine.item_id,
               func.sum(PurchaseOrderLine.quantity_ordered - PurchaseOrderLine.quantity_received))
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
        .where(PurchaseOrder.status.in_(("draft", "sent", "partial")))
        .group_by(PurchaseOrderLine.item_type, PurchaseOrderLine.item_id))}


def _last_supplier(db: Session) -> dict:
    out: dict = {}
    for t, i, s in db.execute(select(Batch.item_type, Batch.item_id, Batch.supplier_id)
                              .where(Batch.supplier_id.is_not(None)).order_by(Batch.created_at.desc())):
        out.setdefault((t, i), s)
    return out


def reorder_suggestions(db: Session) -> list[dict]:
    """Quantité à commander = demande prévue sur (délai fournisseur + période de revue) + stock de sécurité
    − stock disponible − quantités déjà en commande. La prévision vient de forecast.py."""
    from app.services.ai import forecast as fc_mod
    cfg = fc_mod.load_config(db)
    review = cfg.review_days
    fcs = fc_mod.forecast_all(db, horizon=fc_mod.HORIZON, cfg=cfg)
    stock = _stock(db)
    on_order = _on_order(db)
    last_sup = _last_supplier(db)
    suppliers = {s.id: s for s in db.scalars(select(Supplier).where(Supplier.deleted_at.is_(None)))}
    dem = demand(db)
    rows = []
    for t, model in MODELS.items():
        items = db.scalars(select(model).where(model.deleted_at.is_(None), model.is_active.is_(True))).all()
        costs = ps.last_costs(db, t, [i.id for i in items])
        for it in items:
            key = (t, it.id)
            fc = fcs.get(key)
            if not fc or fc["avg_daily"] <= 0:
                continue
            st = stock.get(key, 0.0)
            oo = on_order.get(key, 0.0)
            sup_id = it.default_supplier_id or last_sup.get(key)
            sup = suppliers.get(sup_id)
            lead = sup.lead_time_days if sup else 7
            need, safety = fc_mod.lead_time_need(fc, lead + review)
            need_lead, safety_lead = fc_mod.lead_time_need(fc, lead)
            daily = fc["avg_daily"]
            qty = math.ceil(need + safety - st - oo)
            cover = st / daily
            if qty <= 0:
                continue
            urgency = ("rupture" if st <= 0 else "critique" if st < need_lead + safety_lead else "a_prevoir")
            cost = costs.get(it.id)
            sold = dem.get(key, 0.0)
            trend = fc.get("trend_pct")
            rows.append({
                "item_type": t, "item_id": str(it.id), "name": it.name,
                "regulated": bool(getattr(it, "is_controlled", False)),
                "daily_demand": round(daily, 2), "stock": round(st, 2), "on_order": round(oo, 2),
                "cover_days": round(cover, 1), "lead_time_days": lead,
                "forecast_need": round(need, 1), "safety_stock": round(safety, 1),
                "forecast_method": fc["method"], "trend_pct": trend,
                "suggested_qty": qty, "unit_cost": cost, "est_cost": round(qty * cost, 2) if cost else None,
                "supplier_id": str(sup.id) if sup else None, "supplier_name": sup.name if sup else None,
                "urgency": urgency, "low_data": sold < 5 or fc["history_days"] < 28,
                "reason": (f"Prévision {daily:.1f}/jour"
                           + (f" (tendance {trend:+.0f} %)" if trend is not None and abs(trend) >= 10 else "")
                           + f" : {need:.0f} sur {lead + review} j + sécurité {safety:.0f}, stock {st:g}"
                           + (f" + {oo:g} en commande" if oo else "")
                           + f", délai fournisseur {lead} j : couverture {cover:.0f} j."),
            })
    order = {"rupture": 0, "critique": 1, "a_prevoir": 2}
    return sorted(rows, key=lambda r: (order[r["urgency"]], r["cover_days"]))


def expiry_risks(db: Session) -> list[dict]:
    """Lots à risque : écoulement FEFO au rythme de la demande prévue (forecast.py)."""
    from app.services.ai import forecast as fc_mod
    today = ps.local_today()
    fcs = fc_mod.forecast_all(db, horizon=EXPIRY_HORIZON)
    rows = db.execute(
        select(Batch, func.sum(StockItem.quantity))
        .join(StockItem, StockItem.batch_id == Batch.id)
        .where(Batch.status != "recalled", Batch.expiry_date <= today + timedelta(days=EXPIRY_HORIZON))
        .group_by(Batch.id).having(func.sum(StockItem.quantity) > 0)
        .order_by(Batch.item_type, Batch.item_id, Batch.expiry_date)).all()
    # Lots plus anciens encore en stock (vendus d'abord) pour chaque article
    names = {}
    for t, model in MODELS.items():
        ids = {b.item_id for b, _ in rows if b.item_type == t}
        if ids:
            names.update({(t, i): n for i, n in db.execute(select(model.id, model.name).where(model.id.in_(ids)))})
    consumed: dict = defaultdict(float)
    out = []
    for b, q in rows:
        key = (b.item_type, b.item_id)
        qty = float(q or 0)
        days_left = (b.expiry_date - today).days
        fc = fcs.get(key)
        daily = fc["avg_daily"] if fc else 0.0
        sellable = max(0.0, (sum(fc["daily"][:max(days_left, 0)]) if fc else 0.0) - consumed[key])
        sold_from_lot = min(qty, sellable)
        consumed[key] += sold_from_lot
        at_risk = math.floor(qty - sold_from_lot)
        if at_risk < 1:
            continue
        cost = float(b.unit_cost) if b.unit_cost is not None else None
        expired = days_left < 0
        out.append({
            "batch_id": str(b.id), "lot_number": b.lot_number, "item_type": b.item_type, "item_id": str(b.item_id),
            "name": names.get(key, "?"), "expiry_date": b.expiry_date.isoformat(), "days_left": days_left,
            "quantity": round(qty, 2), "at_risk_qty": round(at_risk, 2),
            "at_risk_value": round(at_risk * cost, 2) if cost is not None else None,
            "daily_demand": round(daily, 2), "expired": expired,
            "suggestion": ("Retirer de la vente : quarantaine puis destruction avec procès-verbal." if expired else
                           "Écouler en priorité : mise en avant, promotion, transfert vers un autre dépôt "
                           "ou retour fournisseur si le contrat le permet."),
        })
    return sorted(out, key=lambda r: (not r["expired"], -(r["at_risk_value"] or 0)))


def anomalies(db: Session) -> list[dict]:
    res = []
    now = datetime.now(UTC)
    # 1. Sorties de réglementés : semaine en cours vs moyenne des 8 semaines précédentes
    week = now - timedelta(days=7)
    base = now - timedelta(days=63)
    rows = db.execute(
        select(ControlledRegister.medication_id,
               func.sum(ControlledRegister.quantity).filter(ControlledRegister.performed_at >= week),
               func.sum(ControlledRegister.quantity).filter(ControlledRegister.performed_at < week))
        .where(ControlledRegister.direction == "out", ControlledRegister.performed_at >= base,
               ControlledRegister.witness_by.is_(None))
        .group_by(ControlledRegister.medication_id)).all()
    meds = dict(db.execute(select(Medication.id, Medication.name)).all())
    spikes = []
    for mid, recent, before in rows:
        recent, avg = float(recent or 0), float(before or 0) / 8
        if recent >= 5 and recent > 2 * max(avg, 1):
            spikes.append({"label": f"{meds.get(mid, '?')} : {recent:g} cette semaine (moyenne {avg:.1f}/semaine)"})
    res.append({"code": "controlled_spike", "severity": "critical", "title": "Pic de sorties de médicaments réglementés",
                "detail": "Plus du double de la moyenne hebdomadaire. Vérifier les ordonnances et le registre.",
                "items": spikes})
    # 2. Écarts de caisse répétés (30 jours)
    users = dict(db.execute(select(User.id, User.full_name)).all())
    gaps = defaultdict(lambda: [0, 0.0])
    for opened_by, diff in db.execute(select(CashSession.opened_by, CashSession.difference).where(
            CashSession.status == "closed", CashSession.closed_at >= now - timedelta(days=30),
            func.abs(CashSession.difference) > 5)):
        gaps[opened_by][0] += 1
        gaps[opened_by][1] += float(diff or 0)
    res.append({"code": "cash_gaps", "severity": "serious", "title": "Écarts de caisse répétés",
                "detail": "Clôtures avec un écart de plus de 5 HTG sur 30 jours.",
                "items": [{"label": f"{users.get(u, 'Inconnu')} : {n} clôture(s) avec écart, cumul "
                                    + f"{s:+,.0f} HTG".replace(",", " ")}
                          for u, (n, s) in gaps.items() if n >= 2]})
    # 3. Annulations de ventes (30 jours)
    voids = []
    for cashier, total, voided in db.execute(
            select(PosSale.cashier_id, func.count(), func.count().filter(PosSale.status == "voided"))
            .where(PosSale.sold_at >= now - timedelta(days=30), PosSale.deleted_at.is_(None))
            .group_by(PosSale.cashier_id)):
        if voided >= 3 and voided / max(total, 1) > 0.05:
            voids.append({"label": f"{users.get(cashier, 'Inconnu')} : {voided} annulation(s) sur {total} vente(s)"})
    res.append({"code": "voids", "severity": "serious", "title": "Annulations de ventes inhabituelles",
                "detail": "Plus de 5 % des ventes d'un caissier annulées sur 30 jours.", "items": voids})
    # 4. Prix de vente sous le dernier coût d'achat
    below = []
    for t, model in MODELS.items():
        items = db.scalars(select(model).where(model.deleted_at.is_(None))).all()
        ids = [i.id for i in items]
        prices, costs = ps.current_prices(db, t, ids), ps.last_costs(db, t, ids)
        for i in items:
            if i.id in prices and i.id in costs and prices[i.id]["price"] < costs[i.id]:
                below.append({"label": f"{i.name} : prix {prices[i.id]['price']:g} HTG < coût {costs[i.id]:g} HTG"})
    res.append({"code": "price_below_cost", "severity": "warning", "title": "Prix de vente sous le coût d'achat",
                "detail": "Vérifier la liste de prix (écran Prix & promotions).", "items": below})
    return res


def summary(db: Session) -> dict:
    reo = reorder_suggestions(db)
    exp = expiry_risks(db)
    ano = anomalies(db)
    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "reorder": reo, "expiry": exp, "anomalies": ano,
        "totals": {
            "stockouts": sum(1 for r in reo if r["urgency"] == "rupture"),
            "critical": sum(1 for r in reo if r["urgency"] == "critique"),
            "reorder_cost": round(sum(r["est_cost"] or 0 for r in reo), 2),
            "expiry_value": round(sum(r["at_risk_value"] or 0 for r in exp), 2),
            "anomalies": sum(1 for a in ano if a["items"]),
        },
    }


def create_draft_orders(db: Session, lines: list[dict], user_id) -> tuple[list[PurchaseOrder], list[str]]:
    """Bons de commande BROUILLON, un par fournisseur, à relire et envoyer depuis l'écran Achats."""
    import uuid as _uuid

    suggestions = {(r["item_type"], r["item_id"]): r for r in reorder_suggestions(db)}
    by_sup: dict = defaultdict(list)
    skipped = []
    for ln in lines:
        key = (ln["item_type"], str(ln["item_id"]))
        model = MODELS.get(ln["item_type"])
        it = db.get(model, _uuid.UUID(str(ln["item_id"]))) if model else None
        if not it:
            continue
        sug = suggestions.get(key)
        sup = ln.get("supplier_id") or (sug and sug["supplier_id"]) or (str(it.default_supplier_id) if it.default_supplier_id else None)
        if not sup:
            skipped.append(it.name)
            continue
        cost = (sug and sug["unit_cost"]) or ps.last_costs(db, ln["item_type"], [it.id]).get(it.id) or 0
        by_sup[sup].append((ln["item_type"], it.id, float(ln["quantity"]), float(cost)))
    orders = []
    today = date.today()
    for sup, items in by_sup.items():
        po = PurchaseOrder(supplier_id=_uuid.UUID(sup), status="draft", order_date=today, created_by=user_id,
                           order_number=f"PO-{today:%Y%m%d}-{_uuid.uuid4().hex[:6].upper()}",
                           notes="Brouillon préparé à partir des suggestions Pharmacy AI : à vérifier avant envoi.")
        db.add(po)
        db.flush()
        total = 0.0
        for t, iid, q, c in items:
            db.add(PurchaseOrderLine(purchase_order_id=po.id, item_type=t, item_id=iid, quantity_ordered=q,
                                     unit_cost=c, tax_rate=0))
            total += q * c
        po.total_amount = total
        orders.append(po)
    db.flush()
    return orders, skipped
