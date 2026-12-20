"""Optimisation des stocks par site : seuils min/max calculés, classes ABC/XYZ, surstock et stock dormant.

Pour chaque article de chaque site (officine ou dépôt) :

- demande prévue avec le modèle de la pharmacie (forecast.py), à partir des ventes et délivrances du site ;
  un dépôt n'a pas de ventes : sa demande est celle de l'ensemble du réseau ;
- min (point de commande) = demande prévue pendant le délai fournisseur + stock de sécurité au taux de service
  choisi ; max (niveau cible) = min + demande pendant la période de revue ;
- stock disponible = lots non périmés, non rappelés, moins les réservations ; entrées attendues = transferts en
  cours ou en brouillon vers le site, et bons de commande ouverts (affectés au dépôt s'il existe, sinon au
  site principal, car un bon de commande ne précise pas encore son site de livraison) ;
- statut : rupture, sous le min, surstock (au-dessus du max avec plus de 90 jours de couverture), dormant (aucune
  vente depuis 90 jours), correct.

Les seuils appliqués (table stock_policies) priment sur les seuils calculés ; un seuil saisi à la main n'est
jamais écrasé par « Appliquer les seuils calculés ».
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.planning import StockPolicy
from app.models.procurement import PurchaseOrder, PurchaseOrderLine
from app.models.stock import StockItem
from app.models.supplier import Supplier
from app.models.transfer import Transfer, TransferLine
from app.models.warehouse import Warehouse
from app.services import pricing_service as ps
from app.services.ai import forecast as F
from app.services.ai.insights import MODELS, _last_supplier

DORMANT_DAYS = 90
SURSTOCK_COVER_DAYS = 90
DEFAULT_LEAD = 7
SITE_TYPE = {"main": "Officine", "reserve": "Dépôt", "ambulatory": "Ambulatoire"}


def _sites(db: Session) -> list[Warehouse]:
    return db.scalars(select(Warehouse).where(Warehouse.deleted_at.is_(None), Warehouse.is_active.is_(True))
                      .order_by(Warehouse.type.desc(), Warehouse.name)).all()


def site_stock(db: Session, today: date) -> tuple[dict, dict]:
    """({(wh, t, i): disponible}, {(wh, t, i): valeur au coût des lots})."""
    qty: dict = defaultdict(float)
    val: dict = defaultdict(float)
    for w, t, i, q, v in db.execute(
        select(StockItem.warehouse_id, StockItem.item_type, StockItem.item_id,
               func.sum(StockItem.quantity - StockItem.reserved_quantity),
               func.sum(StockItem.quantity * func.coalesce(Batch.unit_cost, 0)))
        .join(Batch, Batch.id == StockItem.batch_id)
        .where(Batch.expiry_date >= today, Batch.status != "recalled", Batch.deleted_at.is_(None))
        .group_by(StockItem.warehouse_id, StockItem.item_type, StockItem.item_id)):
        qty[(w, t, i)] = max(0.0, float(q or 0))
        val[(w, t, i)] = float(v or 0)
    return qty, val


def pending_transfers(db: Session) -> tuple[dict, dict]:
    """Quantités en brouillon ou en route : ({destination: entrant}, {source brouillon: sortant})."""
    incoming: dict = defaultdict(float)
    outgoing: dict = defaultdict(float)
    for frm, to, st, t, i, q, rec in db.execute(
        select(Transfer.from_warehouse_id, Transfer.to_warehouse_id, Transfer.status, TransferLine.item_type,
               TransferLine.item_id, TransferLine.quantity, TransferLine.quantity_received)
        .join(Transfer, Transfer.id == TransferLine.transfer_id)
        .where(Transfer.deleted_at.is_(None), Transfer.status.in_(("draft", "in_transit")))):
        rest = float(q or 0) - float(rec or 0)
        incoming[(to, t, i)] += rest
        if st == "draft":           # pas encore sorti du stock de la source
            outgoing[(frm, t, i)] += rest
    return incoming, outgoing


def _on_order(db: Session) -> dict:
    return {(t, i): float(q or 0) for t, i, q in db.execute(
        select(PurchaseOrderLine.item_type, PurchaseOrderLine.item_id,
               func.sum(PurchaseOrderLine.quantity_ordered - PurchaseOrderLine.quantity_received))
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseOrderLine.purchase_order_id)
        .where(PurchaseOrder.status.in_(("draft", "sent", "partial")), PurchaseOrder.deleted_at.is_(None))
        .group_by(PurchaseOrderLine.item_type, PurchaseOrderLine.item_id))}


def _weeks(by_day: dict, end: date, n: int = 26) -> list[float]:
    return [sum(by_day.get(end - timedelta(days=7 * w + k), 0.0) for k in range(7)) for w in range(n)]


def _abc_xyz(hist: dict, costs: dict, today: date) -> tuple[dict, dict]:
    """ABC sur la valeur consommée sur 12 mois (80 % / 15 % / 5 %), XYZ sur la régularité hebdomadaire."""
    end = today - timedelta(days=1)
    value = {}
    xyz = {}
    for k, by_day in hist.items():
        q = sum(v for d, v in by_day.items() if d > end - timedelta(days=365))
        value[k] = q * (costs.get(k) or 0)
        first = min((d for d, v in by_day.items() if v > 0), default=None)
        n = max(4, min(26, ((end - first).days + 1) // 7)) if first else 26
        w = _weeks(by_day, end, n)
        mean = sum(w) / len(w)
        if mean <= 0:
            xyz[k] = "Z"
            continue
        cv = math.sqrt(sum((x - mean) ** 2 for x in w) / len(w)) / mean
        xyz[k] = "X" if cv < 0.5 else "Y" if cv < 1.0 else "Z"
    total = sum(value.values())
    abc = {}
    run = 0.0
    for k, v in sorted(value.items(), key=lambda kv: -kv[1]):
        run += v
        abc[k] = "A" if total and run / total <= 0.8 + 1e-9 else "B" if total and run / total <= 0.95 + 1e-9 else "C"
        if v <= 0:
            abc[k] = "C"
    return abc, xyz


def compute(db: Session, today: date | None = None) -> dict:
    today = today or ps.local_today()
    cfg = F.load_config(db)
    sites = _sites(db)
    site_ids = {w.id for w in sites}
    depot = next((w for w in sites if w.type == "reserve"), None)
    order_site = depot or next((w for w in sites if w.type == "main"), sites[0] if sites else None)

    hist_site = F.daily_history_by_site(db, today)
    hist_item: dict = defaultdict(lambda: defaultdict(float))
    for (_, t, i), by_day in hist_site.items():
        for d, q in by_day.items():
            hist_item[(t, i)][d] += q
    overrides = F.load_overrides(db)
    fc_site = F.forecast_all(db, cfg=cfg, hist=hist_site, overrides=overrides, end=today)
    fc_item = F.forecast_all(db, cfg=cfg, hist=hist_item, overrides=overrides, end=today)

    stock, value = site_stock(db, today)
    incoming, outgoing = pending_transfers(db)
    on_order = _on_order(db)
    policies = {(p.warehouse_id, p.item_type, p.item_id): p for p in db.scalars(select(StockPolicy))}
    last_sup = _last_supplier(db)
    suppliers = {s.id: s for s in db.scalars(select(Supplier).where(Supplier.deleted_at.is_(None)))}

    items = {}
    costs = {}
    for t, model in MODELS.items():
        rows = db.scalars(select(model).where(model.deleted_at.is_(None), model.is_active.is_(True))).all()
        lc = ps.last_costs(db, t, [r.id for r in rows])
        for it in rows:
            items[(t, it.id)] = it
            costs[(t, it.id)] = lc.get(it.id)
    abc, xyz = _abc_xyz(hist_item, costs, today)

    out = []
    for w in sites:
        keys = {k[1:] for k in list(stock) + list(hist_site) + list(policies) if k[0] == w.id}
        for key in keys:
            it = items.get(key)
            if it is None:
                continue
            sk = (w.id, *key)
            is_depot = w.type == "reserve"
            fc = fc_item.get(key) if is_depot else fc_site.get(sk)
            by_day = hist_item.get(key, {}) if is_depot else hist_site.get(sk, {})
            st = stock.get(sk, 0.0) - outgoing.get(sk, 0.0)
            inc = incoming.get(sk, 0.0) + (on_order.get(key, 0.0) if order_site and w.id == order_site.id else 0.0)
            daily = fc["avg_daily"] if fc else 0.0
            sup = suppliers.get(it.default_supplier_id or last_sup.get(key))
            lead = sup.lead_time_days if sup and sup.lead_time_days else DEFAULT_LEAD
            if fc and daily > 0:
                need_lead, safety = F.lead_time_need(fc, lead)
                need_review, _ = F.lead_time_need(fc, lead + cfg.review_days)
                calc_min = math.ceil(need_lead + safety)
                calc_max = max(calc_min, math.ceil(need_review + safety))
            else:
                calc_min = calc_max = 0
            pol = policies.get(sk)
            mn = pol.min_qty if pol else calc_min
            mx = pol.max_qty if pol else calc_max
            last_sale = max((d for d, q in by_day.items() if q > 0), default=None)
            cover = st / daily if daily > 0 else None
            cost = costs.get(key) or (value.get(sk, 0) / stock[sk] if stock.get(sk) else 0) or 0
            excess = 0.0
            if st <= 0 and daily > 0:
                status = "rupture"
            elif st + inc < mn and daily > 0:
                status = "sous_min"
            elif st > 0 and (last_sale is None or last_sale < today - timedelta(days=DORMANT_DAYS)):
                status = "dormant"
                excess = st
            elif st > mx and (cover is None or cover > SURSTOCK_COVER_DAYS):
                status = "surstock"
                excess = st - mx
            else:
                status = "ok"
            out.append({
                "warehouse_id": str(w.id), "warehouse": w.name, "site_type": SITE_TYPE.get(w.type, w.type),
                "item_type": key[0], "item_id": str(key[1]), "name": it.name,
                "regulated": bool(getattr(it, "is_controlled", False)),
                "abc": abc.get(key, "C"), "xyz": xyz.get(key, "Z"),
                "daily_demand": round(daily, 2), "stock": round(st, 2), "incoming": round(inc, 2),
                "cover_days": round(cover, 1) if cover is not None else None,
                "lead_time_days": lead, "calc_min": calc_min, "calc_max": calc_max,
                "min": round(mn, 1), "max": round(mx, 1), "policy": pol.source if pol else None,
                "status": status, "excess_qty": round(excess, 1), "unit_cost": cost or None,
                "stock_value": round(value.get(sk, 0.0), 2), "excess_value": round(excess * cost, 2),
                "last_sale": last_sale.isoformat() if last_sale else None,
                "order_qty": max(0, math.ceil(mx - st - inc)) if status in ("rupture", "sous_min") else 0,
            })
    order = {"rupture": 0, "sous_min": 1, "surstock": 2, "dormant": 3, "ok": 4}
    out.sort(key=lambda r: (order[r["status"]], {"A": 0, "B": 1, "C": 2}[r["abc"]], -r["excess_value"], r["name"]))
    total_value = sum(r["stock_value"] for r in out)
    excess_value = sum(r["excess_value"] for r in out if r["status"] == "surstock")
    dormant_value = sum(r["excess_value"] for r in out if r["status"] == "dormant")
    return {
        "generated_for": today.isoformat(),
        "settings": {"service_level": cfg.service_level, "review_days": cfg.review_days,
                     "holding_rate": cfg.holding_rate, "profile": cfg.profile},
        "order_site": order_site.name if order_site else None,
        "sites": [{"id": str(w.id), "name": w.name, "type": SITE_TYPE.get(w.type, w.type)} for w in sites],
        "rows": [r for r in out if r["warehouse_id"] in {str(s) for s in site_ids}],
        "totals": {
            "stock_value": round(total_value, 2), "excess_value": round(excess_value, 2),
            "dormant_value": round(dormant_value, 2),
            "cash_release": round(excess_value + dormant_value, 2),
            "holding_cost_year": round((excess_value + dormant_value) * cfg.holding_rate, 2),
            "rupture": sum(r["status"] == "rupture" for r in out),
            "sous_min": sum(r["status"] == "sous_min" for r in out),
            "surstock": sum(r["status"] == "surstock" for r in out),
            "dormant": sum(r["status"] == "dormant" for r in out),
            "abc": {c: sum(1 for k in abc if abc[k] == c and k in items) for c in "ABC"},
        },
    }


def apply_policies(db: Session, user_id, rows: list[dict], keys: set | None = None) -> int:
    """Enregistre les seuils calculés comme seuils appliqués (sans toucher aux seuils saisis à la main)."""
    import uuid as _uuid
    existing = {(p.warehouse_id, p.item_type, p.item_id): p for p in db.scalars(select(StockPolicy))}
    n = 0
    for r in rows:
        k = (_uuid.UUID(r["warehouse_id"]), r["item_type"], _uuid.UUID(r["item_id"]))
        if keys is not None and k not in keys:
            continue
        if r["calc_max"] <= 0:
            continue
        p = existing.get(k)
        if p and p.source == "manual":
            continue
        if p is None:
            p = StockPolicy(warehouse_id=k[0], item_type=k[1], item_id=k[2], min_qty=r["calc_min"],
                            max_qty=r["calc_max"], source="auto", updated_by=user_id)
            db.add(p)
        else:
            p.min_qty, p.max_qty, p.updated_by = r["calc_min"], r["calc_max"], user_id
        n += 1
    db.flush()
    return n
