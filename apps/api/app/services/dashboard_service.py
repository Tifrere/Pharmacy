"""Agrégats du tableau de bord NEURYNEX Pharmacy.

Toutes les requêtes filtrent explicitement sur tenant_id (en plus de la RLS),
et sur un entrepôt (officine ou dépôt) quand warehouse_id est fourni.

Conventions :
- Montants en devise de base (HTG). La conversion USD se fait à l'affichage.
- Les « jours » sont des jours locaux de la pharmacie (America/Port-au-Prince).
- Chiffre d'affaires = ventes POS terminées (TTC, remises déduites)
  + délivrances sur ordonnance (montant total, part assurance comprise).
- Marge brute = (CA HT des lignes - coût des lots) / CA HT des lignes.
"""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.batch import Batch
from app.models.controlled import ControlledRegister
from app.models.dispensing import Dispensing, DispensingLine
from app.models.exchange_rate import ExchangeRate
from app.models.medication import Medication
from app.models.pos import PosPayment, PosSale, PosSaleLine
from app.models.prescription import Prescription
from app.models.procurement import PurchaseOrder
from app.models.product import Product
from app.models.stock import StockItem
from app.models.warehouse import Warehouse

EXPIRY_ALERT_DAYS = 30
EXPIRY_LIST_DAYS = 60
PRESCRIPTION_OPEN_STATUSES = ("received", "validated", "partially_dispensed")
PO_PENDING_STATUSES = ("draft", "sent", "partial")


# ---------------------------------------------------------------- utilitaires

def _tz() -> ZoneInfo:
    return ZoneInfo(settings.PHARMACY_TIMEZONE)


def local_now() -> datetime:
    return datetime.now(_tz())


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=_tz())


def _local_day(col):
    """Date locale (pharmacie) d'une colonne timestamptz."""
    return func.date(func.timezone(settings.PHARMACY_TIMEZONE, col))


def _f(v) -> float:
    return float(v or 0)


def _pct_delta(current: float, previous: float) -> float | None:
    if previous == 0:
        return None
    return round((current - previous) / previous * 100, 1)


def _sale_filters(tenant_id, warehouse_id):
    f = [PosSale.tenant_id == tenant_id, PosSale.deleted_at.is_(None), PosSale.status == "completed"]
    if warehouse_id:
        f.append(PosSale.warehouse_id == warehouse_id)
    return f


def _disp_filters(tenant_id, warehouse_id):
    f = [Dispensing.tenant_id == tenant_id]
    if warehouse_id:
        f.append(Dispensing.warehouse_id == warehouse_id)
    return f


def _stock_filters(tenant_id, warehouse_id):
    f = [StockItem.tenant_id == tenant_id]
    if warehouse_id:
        f.append(StockItem.warehouse_id == warehouse_id)
    return f


# ---------------------------------------------------------------- taux de change

def current_rate(db: Session, tenant_id, on: date | None = None) -> dict:
    """Dernier taux saisi à la date `on` (ou avant). Sinon, taux par défaut."""
    on = on or local_now().date()
    row = db.execute(
        select(ExchangeRate)
        .where(ExchangeRate.tenant_id == tenant_id, ExchangeRate.rate_date <= on)
        .order_by(ExchangeRate.rate_date.desc())
        .limit(1)
    ).scalar_one_or_none()
    if row is None:
        return {
            "base": settings.BASE_CURRENCY, "quote": "USD",
            "htg_per_usd": settings.DEFAULT_HTG_PER_USD,
            "rate_date": None, "source": "defaut", "is_today": False,
        }
    return {
        "base": settings.BASE_CURRENCY, "quote": "USD",
        "htg_per_usd": _f(row.htg_per_usd),
        "rate_date": row.rate_date.isoformat(), "source": row.source,
        "is_today": row.rate_date == on,
    }


def set_rate(db: Session, tenant_id, rate_date: date, htg_per_usd: float, source: str, user_id) -> ExchangeRate:
    row = db.execute(
        select(ExchangeRate).where(ExchangeRate.tenant_id == tenant_id, ExchangeRate.rate_date == rate_date)
    ).scalar_one_or_none()
    if row is None:
        row = ExchangeRate(tenant_id=tenant_id, rate_date=rate_date)
        db.add(row)
    row.htg_per_usd = htg_per_usd
    row.source = source
    row.created_by = user_id
    db.flush()
    return row


# ---------------------------------------------------------------- ventes

def _revenue_between(db, tenant_id, warehouse_id, start: datetime, end: datetime) -> tuple[float, int]:
    pos_total, pos_count = db.execute(
        select(func.coalesce(func.sum(PosSale.total), 0), func.count(PosSale.id))
        .where(*_sale_filters(tenant_id, warehouse_id), PosSale.sold_at >= start, PosSale.sold_at < end)
    ).one()
    disp_total, disp_count = db.execute(
        select(func.coalesce(func.sum(Dispensing.total_amount), 0), func.count(Dispensing.id))
        .where(*_disp_filters(tenant_id, warehouse_id),
               Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
    ).one()
    return _f(pos_total) + _f(disp_total), int(pos_count) + int(disp_count)


def _daily_series(db, tenant_id, warehouse_id, first: date, last: date) -> list[dict]:
    """Une entrée par jour local, de `first` à `last` inclus (jours vides compris)."""
    start, end = _day_start(first), _day_start(last + timedelta(days=1))
    days: dict[date, dict] = {
        first + timedelta(days=i): {"revenue": 0.0, "tickets": 0, "net": 0.0, "cost": 0.0}
        for i in range((last - first).days + 1)
    }

    pos_day = _local_day(PosSale.sold_at)
    for d, total, n in db.execute(
        select(pos_day, func.sum(PosSale.total), func.count(PosSale.id))
        .where(*_sale_filters(tenant_id, warehouse_id), PosSale.sold_at >= start, PosSale.sold_at < end)
        .group_by(pos_day)
    ):
        if d in days:
            days[d]["revenue"] += _f(total); days[d]["tickets"] += int(n)

    disp_day = _local_day(Dispensing.dispensed_at)
    for d, total, n in db.execute(
        select(disp_day, func.sum(Dispensing.total_amount), func.count(Dispensing.id))
        .where(*_disp_filters(tenant_id, warehouse_id),
               Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
        .group_by(disp_day)
    ):
        if d in days:
            days[d]["revenue"] += _f(total); days[d]["tickets"] += int(n)

    # Marge : CA HT des lignes et coût des lots
    for d, net, cost in db.execute(
        select(
            pos_day,
            func.sum(PosSaleLine.unit_price * PosSaleLine.quantity),
            func.sum(PosSaleLine.quantity * func.coalesce(Batch.unit_cost, 0)),
        )
        .join(PosSale, PosSale.id == PosSaleLine.sale_id)
        .outerjoin(Batch, Batch.id == PosSaleLine.batch_id)
        .where(*_sale_filters(tenant_id, warehouse_id), PosSale.sold_at >= start, PosSale.sold_at < end)
        .group_by(pos_day)
    ):
        if d in days:
            days[d]["net"] += _f(net); days[d]["cost"] += _f(cost)

    for d, net, cost in db.execute(
        select(
            disp_day,
            func.sum(DispensingLine.unit_price * DispensingLine.quantity),
            func.sum(DispensingLine.quantity * func.coalesce(Batch.unit_cost, 0)),
        )
        .join(Dispensing, Dispensing.id == DispensingLine.dispensing_id)
        .outerjoin(Batch, Batch.id == DispensingLine.batch_id)
        .where(*_disp_filters(tenant_id, warehouse_id),
               Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
        .group_by(disp_day)
    ):
        if d in days:
            days[d]["net"] += _f(net); days[d]["cost"] += _f(cost)

    out = []
    for d in sorted(days):
        v = days[d]
        margin = round((v["net"] - v["cost"]) / v["net"] * 100, 1) if v["net"] else None
        out.append({
            "date": d.isoformat(),
            "revenue": round(v["revenue"], 2),
            "tickets": v["tickets"],
            "net_revenue": round(v["net"], 2),
            "cost": round(v["cost"], 2),
            "margin_pct": margin,
        })
    return out


def _hourly_today(db, tenant_id, warehouse_id, today: date) -> list[dict]:
    start, end = _day_start(today), _day_start(today + timedelta(days=1))
    hours = {h: {"hour": h, "revenue": 0.0, "tickets": 0} for h in range(24)}
    hour_col = func.extract("hour", func.timezone(settings.PHARMACY_TIMEZONE, PosSale.sold_at))
    for h, total, n in db.execute(
        select(hour_col, func.sum(PosSale.total), func.count(PosSale.id))
        .where(*_sale_filters(tenant_id, warehouse_id), PosSale.sold_at >= start, PosSale.sold_at < end)
        .group_by(hour_col)
    ):
        hours[int(h)]["revenue"] += _f(total); hours[int(h)]["tickets"] += int(n)
    hour_col = func.extract("hour", func.timezone(settings.PHARMACY_TIMEZONE, Dispensing.dispensed_at))
    for h, total, n in db.execute(
        select(hour_col, func.sum(Dispensing.total_amount), func.count(Dispensing.id))
        .where(*_disp_filters(tenant_id, warehouse_id),
               Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
        .group_by(hour_col)
    ):
        hours[int(h)]["revenue"] += _f(total); hours[int(h)]["tickets"] += int(n)
    return [{**v, "revenue": round(v["revenue"], 2)} for v in hours.values()]


def _item_names(db, tenant_id, keys: set[tuple[str, uuid.UUID]]) -> dict:
    names: dict[tuple[str, uuid.UUID], dict] = {}
    med_ids = [i for t, i in keys if t == "medication"]
    prod_ids = [i for t, i in keys if t == "product"]
    if med_ids:
        for mid, name, strength, controlled in db.execute(
            select(Medication.id, Medication.name, Medication.strength, Medication.is_controlled)
            .where(Medication.tenant_id == tenant_id, Medication.id.in_(med_ids))
        ):
            names[("medication", mid)] = {
                "name": f"{name} {strength}".strip() if strength else name,
                "is_controlled": bool(controlled),
            }
    if prod_ids:
        for pid, name in db.execute(
            select(Product.id, Product.name).where(Product.tenant_id == tenant_id, Product.id.in_(prod_ids))
        ):
            names[("product", pid)] = {"name": name, "is_controlled": False}
    return names


def _top_products(db, tenant_id, warehouse_id, start: datetime, end: datetime, limit: int = 8) -> list[dict]:
    agg: dict[tuple[str, uuid.UUID], dict] = defaultdict(lambda: {"quantity": 0.0, "revenue": 0.0})
    for t, i, q, rev in db.execute(
        select(PosSaleLine.item_type, PosSaleLine.item_id, func.sum(PosSaleLine.quantity),
               func.sum(PosSaleLine.line_total))
        .join(PosSale, PosSale.id == PosSaleLine.sale_id)
        .where(*_sale_filters(tenant_id, warehouse_id), PosSale.sold_at >= start, PosSale.sold_at < end)
        .group_by(PosSaleLine.item_type, PosSaleLine.item_id)
    ):
        agg[(t, i)]["quantity"] += _f(q); agg[(t, i)]["revenue"] += _f(rev)
    for t, i, q, rev in db.execute(
        select(DispensingLine.item_type, DispensingLine.item_id, func.sum(DispensingLine.quantity),
               func.sum(DispensingLine.quantity * DispensingLine.unit_price))
        .join(Dispensing, Dispensing.id == DispensingLine.dispensing_id)
        .where(*_disp_filters(tenant_id, warehouse_id),
               Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
        .group_by(DispensingLine.item_type, DispensingLine.item_id)
    ):
        agg[(t, i)]["quantity"] += _f(q); agg[(t, i)]["revenue"] += _f(rev)

    top = sorted(agg.items(), key=lambda kv: kv[1]["revenue"], reverse=True)[:limit]
    names = _item_names(db, tenant_id, {k for k, _ in top})
    return [
        {
            "item_type": t, "item_id": str(i),
            "name": names.get((t, i), {}).get("name", "Article inconnu"),
            "is_controlled": names.get((t, i), {}).get("is_controlled", False),
            "quantity": round(v["quantity"], 3), "revenue": round(v["revenue"], 2),
        }
        for (t, i), v in top
    ]


def _payment_mix(db, tenant_id, warehouse_id, start: datetime, end: datetime) -> list[dict]:
    rows = db.execute(
        select(PosPayment.method, func.sum(PosPayment.amount))
        .join(PosSale, PosSale.id == PosPayment.sale_id)
        .where(*_sale_filters(tenant_id, warehouse_id), PosSale.sold_at >= start, PosSale.sold_at < end)
        .group_by(PosPayment.method)
    ).all()
    mix = {m: _f(a) for m, a in rows}
    ins, patient = db.execute(
        select(func.coalesce(func.sum(Dispensing.insurance_covered), 0),
               func.coalesce(func.sum(Dispensing.patient_paid), 0))
        .where(*_disp_filters(tenant_id, warehouse_id),
               Dispensing.dispensed_at >= start, Dispensing.dispensed_at < end)
    ).one()
    if _f(ins):
        mix["insurance"] = mix.get("insurance", 0.0) + _f(ins)
    if _f(patient):
        mix["dispensing_patient"] = mix.get("dispensing_patient", 0.0) + _f(patient)
    return sorted(({"method": m, "amount": round(a, 2)} for m, a in mix.items()),
                  key=lambda r: r["amount"], reverse=True)


# ---------------------------------------------------------------- stock

def _stock_value(db, tenant_id, warehouse_id) -> float:
    return _f(db.scalar(
        select(func.coalesce(func.sum(StockItem.quantity * func.coalesce(Batch.unit_cost, 0)), 0))
        .join(Batch, Batch.id == StockItem.batch_id)
        .where(*_stock_filters(tenant_id, warehouse_id), Batch.deleted_at.is_(None))
    ))


def _stockouts(db, tenant_id, warehouse_id) -> int:
    """Articles (par entrepôt) dont la quantité totale est sous le seuil de réapprovisionnement."""
    sub = (
        select(
            StockItem.warehouse_id, StockItem.item_type, StockItem.item_id,
            func.sum(StockItem.quantity).label("qty"),
            func.max(StockItem.reorder_level).label("reorder"),
        )
        .where(*_stock_filters(tenant_id, warehouse_id))
        .group_by(StockItem.warehouse_id, StockItem.item_type, StockItem.item_id)
        .subquery()
    )
    return int(db.scalar(
        select(func.count()).select_from(sub).where(sub.c.reorder.isnot(None), sub.c.qty <= sub.c.reorder)
    ) or 0)


def _expiry_counts(db, tenant_id, warehouse_id, today: date) -> tuple[int, int]:
    base = (
        select(func.count(func.distinct(Batch.id)))
        .join(StockItem, StockItem.batch_id == Batch.id)
        .where(*_stock_filters(tenant_id, warehouse_id), Batch.deleted_at.is_(None), StockItem.quantity > 0)
    )
    soon = db.scalar(base.where(
        Batch.status == "active",
        Batch.expiry_date >= today, Batch.expiry_date <= today + timedelta(days=EXPIRY_ALERT_DAYS),
    )) or 0
    expired = db.scalar(base.where(Batch.expiry_date < today)) or 0
    return int(soon), int(expired)


def _expiring_batches(db, tenant_id, warehouse_id, today: date, limit: int = 8) -> list[dict]:
    rows = db.execute(
        select(
            Batch.id, Batch.lot_number, Batch.item_type, Batch.item_id, Batch.expiry_date,
            func.sum(StockItem.quantity),
            func.sum(StockItem.quantity * func.coalesce(Batch.unit_cost, 0)),
        )
        .join(StockItem, StockItem.batch_id == Batch.id)
        .where(
            *_stock_filters(tenant_id, warehouse_id), Batch.deleted_at.is_(None),
            Batch.status == "active", StockItem.quantity > 0,
            Batch.expiry_date >= today, Batch.expiry_date <= today + timedelta(days=EXPIRY_LIST_DAYS),
        )
        .group_by(Batch.id, Batch.lot_number, Batch.item_type, Batch.item_id, Batch.expiry_date)
        .order_by(Batch.expiry_date.asc())
        .limit(limit)
    ).all()
    names = _item_names(db, tenant_id, {(r[2], r[3]) for r in rows})
    return [
        {
            "batch_id": str(bid), "lot_number": lot, "item_type": t, "item_id": str(i),
            "name": names.get((t, i), {}).get("name", "Article inconnu"),
            "expiry_date": exp.isoformat(), "days_left": (exp - today).days,
            "quantity": round(_f(q), 3), "value": round(_f(v), 2),
        }
        for bid, lot, t, i, exp, q, v in rows
    ]


def _warehouses(db, tenant_id, start: datetime, end: datetime) -> list[dict]:
    whs = db.execute(
        select(Warehouse.id, Warehouse.code, Warehouse.name, Warehouse.type)
        .where(Warehouse.tenant_id == tenant_id, Warehouse.deleted_at.is_(None), Warehouse.is_active.is_(True))
        .order_by(Warehouse.name)
    ).all()
    out = []
    for wid, code, name, wtype in whs:
        revenue, _ = _revenue_between(db, tenant_id, wid, start, end)
        out.append({
            "id": str(wid), "code": code, "name": name, "type": wtype,
            "stock_value": round(_stock_value(db, tenant_id, wid), 2),
            "stockouts": _stockouts(db, tenant_id, wid),
            "revenue_period": round(revenue, 2),
        })
    return out


# ---------------------------------------------------------------- ordonnances / conformité

def _prescriptions(db, tenant_id, today: date) -> dict:
    start, end = _day_start(today), _day_start(today + timedelta(days=1))
    by_status = dict(db.execute(
        select(Prescription.status, func.count(Prescription.id))
        .where(Prescription.tenant_id == tenant_id, Prescription.deleted_at.is_(None),
               Prescription.status.in_(PRESCRIPTION_OPEN_STATUSES))
        .group_by(Prescription.status)
    ).all())
    received_today = db.scalar(
        select(func.count(Prescription.id)).where(
            Prescription.tenant_id == tenant_id, Prescription.deleted_at.is_(None),
            Prescription.created_at >= start, Prescription.created_at < end,
        )
    ) or 0
    return {
        "received_today": int(received_today),
        "to_process": int(sum(by_status.values())),
        "by_status": {s: int(by_status.get(s, 0)) for s in PRESCRIPTION_OPEN_STATUSES},
    }


def _controlled(db, tenant_id, today: date) -> dict:
    start, end = _day_start(today), _day_start(today + timedelta(days=1))
    out_today, without_witness = db.execute(
        select(
            func.count(ControlledRegister.id),
            func.count(case((ControlledRegister.witness_by.is_(None), 1))),
        ).where(
            ControlledRegister.tenant_id == tenant_id, ControlledRegister.direction == "out",
            ControlledRegister.performed_at >= start, ControlledRegister.performed_at < end,
        )
    ).one()
    return {"movements_out_today": int(out_today), "without_witness_today": int(without_witness)}


def _pending_orders(db, tenant_id) -> dict:
    rows = dict(db.execute(
        select(PurchaseOrder.status, func.count(PurchaseOrder.id))
        .where(PurchaseOrder.tenant_id == tenant_id, PurchaseOrder.deleted_at.is_(None),
               PurchaseOrder.status.in_(PO_PENDING_STATUSES))
        .group_by(PurchaseOrder.status)
    ).all())
    return {"total": int(sum(rows.values())), "by_status": {s: int(rows.get(s, 0)) for s in PO_PENDING_STATUSES}}


def _active_products(db, tenant_id) -> int:
    meds = db.scalar(select(func.count()).select_from(Medication).where(
        Medication.tenant_id == tenant_id, Medication.deleted_at.is_(None), Medication.is_active.is_(True))) or 0
    prods = db.scalar(select(func.count()).select_from(Product).where(
        Product.tenant_id == tenant_id, Product.deleted_at.is_(None), Product.is_active.is_(True))) or 0
    return int(meds) + int(prods)


# ---------------------------------------------------------------- point d'entrée

def build_overview(db: Session, tenant_id, *, days: int = 30, warehouse_id=None,
                   now: datetime | None = None) -> dict:
    now = (now or local_now()).astimezone(_tz())
    today = now.date()
    first = today - timedelta(days=days - 1)
    period_start, period_end = _day_start(first), _day_start(today + timedelta(days=1))
    prev_start = _day_start(first - timedelta(days=days))

    # Aujourd'hui vs hier à la même heure
    sales_today, tickets_today = _revenue_between(db, tenant_id, warehouse_id, _day_start(today), now)
    y_start = _day_start(today - timedelta(days=1))
    sales_yesterday, _ = _revenue_between(db, tenant_id, warehouse_id, y_start, y_start + (now - _day_start(today)))

    series = _daily_series(db, tenant_id, warehouse_id, first, today)
    period_revenue = sum(d["revenue"] for d in series)
    period_net = sum(d["net_revenue"] for d in series)
    period_cost = sum(d["cost"] for d in series)
    prev_revenue, _ = _revenue_between(db, tenant_id, warehouse_id, prev_start, period_start)

    stockouts = _stockouts(db, tenant_id, warehouse_id)
    expiring_soon, expired = _expiry_counts(db, tenant_id, warehouse_id, today)
    rx = _prescriptions(db, tenant_id, today)
    po = _pending_orders(db, tenant_id)
    controlled = _controlled(db, tenant_id, today)

    alerts = [
        {"key": "expired", "level": "critical", "count": expired, "href": "/reports/expiring"},
        {"key": "controlled_without_witness", "level": "critical",
         "count": controlled["without_witness_today"], "href": "/controlled"},
        {"key": "out_of_stock", "level": "high", "count": stockouts, "href": "/reports/stockouts"},
        {"key": "expiring_soon", "level": "high", "count": expiring_soon, "href": "/reports/expiring"},
        {"key": "prescriptions_to_process", "level": "medium", "count": rx["to_process"], "href": "/prescriptions"},
        {"key": "pending_orders", "level": "info", "count": po["total"], "href": "/purchase-orders"},
    ]

    return {
        "generated_at": now.isoformat(),
        "timezone": settings.PHARMACY_TIMEZONE,
        "currency": current_rate(db, tenant_id, today),
        "period": {"days": days, "from": first.isoformat(), "to": today.isoformat()},
        "warehouse_id": str(warehouse_id) if warehouse_id else None,
        "kpis": {
            "sales_today": round(sales_today, 2),
            "sales_today_delta_pct": _pct_delta(sales_today, sales_yesterday),
            "tickets_today": tickets_today,
            "avg_basket_today": round(sales_today / tickets_today, 2) if tickets_today else 0.0,
            "sales_period": round(period_revenue, 2),
            "sales_period_delta_pct": _pct_delta(period_revenue, prev_revenue),
            "gross_margin_pct": round((period_net - period_cost) / period_net * 100, 1) if period_net else None,
            "stock_value": round(_stock_value(db, tenant_id, warehouse_id), 2),
            "active_products": _active_products(db, tenant_id),
            "prescriptions_today": rx["received_today"],
            "stockouts": stockouts,
            "controlled_out_today": controlled["movements_out_today"],
        },
        "alerts": [a for a in alerts if a["count"] > 0],
        "sales_series": series,
        "hourly_today": _hourly_today(db, tenant_id, warehouse_id, today),
        "top_products": _top_products(db, tenant_id, warehouse_id, period_start, period_end),
        "payment_mix": _payment_mix(db, tenant_id, warehouse_id, period_start, period_end),
        "expiring_batches": _expiring_batches(db, tenant_id, warehouse_id, today),
        "warehouses": _warehouses(db, tenant_id, period_start, period_end),
        "prescriptions": rx,
        "purchase_orders": po,
    }


def build_kpis(db: Session, tenant_id) -> dict:
    """Format historique de /dashboard/kpis (Phase 0-2), désormais entièrement réel."""
    o = build_overview(db, tenant_id, days=30)
    k = o["kpis"]
    alerts = {a["key"]: a["count"] for a in o["alerts"]}
    return {
        "sales_today": k["sales_today"],
        "stock_value": k["stock_value"],
        "active_products": k["active_products"],
        "prescriptions": k["prescriptions_today"],
        "gross_margin": k["gross_margin_pct"] or 0.0,
        "stockouts": k["stockouts"],
        "alerts": {
            "expiring_soon": alerts.get("expiring_soon", 0),
            "expired": alerts.get("expired", 0),
            "out_of_stock": alerts.get("out_of_stock", 0),
            "pending_orders": alerts.get("pending_orders", 0),
            "prescriptions_to_process": alerts.get("prescriptions_to_process", 0),
        },
        "meta": {"phase": "3", "real_kpis": "all", "fictional_kpis": []},
    }
