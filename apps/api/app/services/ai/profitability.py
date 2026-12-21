"""Rentabilité par pharmacie (site) sur une période.

Pour chaque site : CA, remises, coût des ventes (coût des lots vendus), marge brute, pertes (destructions et
ajustements négatifs valorisés au coût du lot), charges directes (dépenses rattachées au site), charges
communes réparties (dépenses sans site, au prorata du CA ou à parts égales), résultat net, puis coût de
détention du stock (immobilisation au taux annuel des réglages « Modèles IA ») pour le résultat économique.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.dispensing import Dispensing, DispensingLine
from app.models.finance import COUNTED_STATUSES, Expense
from app.models.pos import PosSale, PosSaleLine
from app.models.stock import StockMovement
from app.models.warehouse import Warehouse
from app.services.ai import forecast as F
from app.services.ai.optimization import SITE_TYPE, site_stock
from app.services.dashboard_service import _daily_series, _day_start, _item_names, _sale_filters

ALLOCATIONS = {"revenue": "au prorata du CA", "equal": "à parts égales"}


def _f(v) -> float:
    return float(v or 0)


def _item_margins(db: Session, wid, start, end) -> dict:
    out: dict = defaultdict(lambda: [0.0, 0.0, 0.0])   # qty, CA HT, coût
    for line, head, ts in ((PosSaleLine, PosSale, PosSale.sold_at), (DispensingLine, Dispensing, Dispensing.dispensed_at)):
        fk = PosSaleLine.sale_id if line is PosSaleLine else DispensingLine.dispensing_id
        q = (select(line.item_type, line.item_id, func.sum(line.quantity), func.sum(line.unit_price * line.quantity),
                    func.sum(line.quantity * func.coalesce(Batch.unit_cost, 0)))
             .join(head, head.id == fk).outerjoin(Batch, Batch.id == line.batch_id)
             .where(head.warehouse_id == wid, ts >= start, ts < end)
             .group_by(line.item_type, line.item_id))
        if head is PosSale:
            q = q.where(PosSale.status == "completed", PosSale.deleted_at.is_(None))
        for t, i, qty, rev, cost in db.execute(q):
            o = out[(t, i)]
            o[0] += _f(qty)
            o[1] += _f(rev)
            o[2] += _f(cost)
    return out


def compute(db: Session, first: date, last: date, allocation: str = "revenue") -> dict:
    if last < first:
        first, last = last, first
    if allocation not in ALLOCATIONS:
        allocation = "revenue"
    tid = db.info.get("tenant_id")
    cfg = F.load_config(db)
    start, end = _day_start(first), _day_start(last + timedelta(days=1))
    days = (last - first).days + 1
    sites = db.scalars(select(Warehouse).where(Warehouse.deleted_at.is_(None)).order_by(Warehouse.name)).all()
    _, value = site_stock(db, last)
    stock_value: dict = defaultdict(float)
    for (w, _t, _i), v in value.items():
        stock_value[w] += v

    losses: dict = defaultdict(float)
    for w, _mt, v in db.execute(
        select(StockMovement.warehouse_id, StockMovement.movement_type,
               func.sum(-StockMovement.quantity * func.coalesce(Batch.unit_cost, 0)))
        .join(Batch, Batch.id == StockMovement.batch_id)
        .where(StockMovement.performed_at >= start, StockMovement.performed_at < end,
               ((StockMovement.movement_type == "disposal")
                | ((StockMovement.movement_type == "adjust") & (StockMovement.quantity < 0))))
        .group_by(StockMovement.warehouse_id, StockMovement.movement_type)):
        losses[w] += _f(v)

    exp_f = [Expense.deleted_at.is_(None), Expense.status.in_(COUNTED_STATUSES),
             Expense.expense_date >= first, Expense.expense_date <= last]
    direct: dict = defaultdict(float)
    direct_cat: dict = defaultdict(lambda: defaultdict(float))
    shared_cat: dict = defaultdict(float)
    for w, c, a in db.execute(select(Expense.warehouse_id, Expense.category, func.sum(Expense.amount))
                              .where(*exp_f).group_by(Expense.warehouse_id, Expense.category)):
        if w is None:
            shared_cat[c] += _f(a)
        else:
            direct[w] += _f(a)
            direct_cat[w][c] += _f(a)
    shared = sum(shared_cat.values())

    rows = []
    for w in sites:
        series = _daily_series(db, tid, w.id, first, last)
        revenue = sum(d["revenue"] for d in series)
        net = sum(d["net_revenue"] for d in series)
        cogs = sum(d["cost"] for d in series)
        tickets = sum(d["tickets"] for d in series)
        discounts = _f(db.scalar(select(func.coalesce(func.sum(PosSale.discount), 0))
                                 .where(*_sale_filters(tid, w.id), PosSale.sold_at >= start, PosSale.sold_at < end)))
        if not (revenue or direct.get(w.id) or stock_value.get(w.id) or losses.get(w.id)) and not w.is_active:
            continue
        rows.append({"warehouse_id": str(w.id), "name": w.name, "type": SITE_TYPE.get(w.type, w.type),
                     "revenue": revenue, "net_revenue": net - discounts, "discounts": discounts, "cogs": cogs,
                     "tickets": tickets, "losses": losses.get(w.id, 0.0), "direct": direct.get(w.id, 0.0),
                     "direct_by_category": {k: round(v, 2) for k, v in direct_cat[w.id].items()},
                     "stock_value": stock_value.get(w.id, 0.0), "_id": w.id})
    total_rev = sum(r["revenue"] for r in rows)
    for r in rows:
        if allocation == "equal":
            share = 1 / len(rows) if rows else 0
        else:
            share = r["revenue"] / total_rev if total_rev else (1 / len(rows) if rows else 0)
        r["shared"] = shared * share
        r["gross_margin"] = r["net_revenue"] - r["cogs"]
        r["net_result"] = r["gross_margin"] - r["losses"] - r["direct"] - r["shared"]
        r["holding_cost"] = r["stock_value"] * cfg.holding_rate * days / 365
        r["economic_result"] = r["net_result"] - r["holding_cost"]
        r["gross_margin_pct"] = round(r["gross_margin"] / r["net_revenue"] * 100, 1) if r["net_revenue"] else None
        r["net_margin_pct"] = round(r["net_result"] / r["net_revenue"] * 100, 1) if r["net_revenue"] else None
        r["basket"] = round(r["revenue"] / r["tickets"], 2) if r["tickets"] else None
        r["roi_stock_pct"] = (round(r["gross_margin"] / r["stock_value"] * 100 * 365 / days, 0)
                              if r["stock_value"] else None)
        margins = _item_margins(db, r.pop("_id"), start, end)
        names = _item_names(db, tid, set(margins)) if margins else {}
        items = [{"item_type": t, "item_id": str(i), "name": names.get((t, i), {}).get("name", "?"),
                  "quantity": round(q, 1), "revenue": round(rv, 2), "margin": round(rv - c, 2),
                  "margin_pct": round((rv - c) / rv * 100, 1) if rv else None}
                 for (t, i), (q, rv, c) in margins.items()]
        r["top_items"] = sorted(items, key=lambda x: -x["margin"])[:5]
        r["weak_items"] = sorted([x for x in items if x["margin_pct"] is not None and x["margin_pct"] < 10],
                                 key=lambda x: x["margin"])[:5]
        for k in ("revenue", "net_revenue", "discounts", "cogs", "losses", "direct", "shared", "gross_margin",
                  "net_result", "holding_cost", "economic_result", "stock_value"):
            r[k] = round(r[k], 2)
    rows.sort(key=lambda r: -r["net_result"])
    tot = {k: round(sum(r[k] for r in rows), 2) for k in ("revenue", "net_revenue", "cogs", "gross_margin", "losses",
                                                          "direct", "shared", "net_result", "holding_cost",
                                                          "economic_result", "stock_value")}
    tot["net_margin_pct"] = round(tot["net_result"] / tot["net_revenue"] * 100, 1) if tot["net_revenue"] else None
    return {"from": first.isoformat(), "to": last.isoformat(), "days": days, "allocation": allocation,
            "allocation_label": ALLOCATIONS[allocation], "holding_rate": cfg.holding_rate,
            "shared_expenses": round(shared, 2),
            "shared_by_category": {k: round(v, 2) for k, v in sorted(shared_cat.items(), key=lambda kv: -kv[1])},
            "sites": rows, "totals": tot}


def monthly_trend(db: Session, months: int, today: date) -> list[dict]:
    """CA et marge brute par site et par mois (mois civils complets + mois en cours)."""
    tid = db.info.get("tenant_id")
    first_month = date(today.year, today.month, 1)
    for _ in range(months - 1):
        first_month = (first_month - timedelta(days=1)).replace(day=1)
    sites = db.scalars(select(Warehouse).where(Warehouse.deleted_at.is_(None), Warehouse.is_active.is_(True))
                       .order_by(Warehouse.name)).all()
    out = []
    for w in sites:
        series = _daily_series(db, tid, w.id, first_month, today)
        by_m: dict = defaultdict(lambda: [0.0, 0.0])
        for d in series:
            m = d["date"][:7]
            by_m[m][0] += d["revenue"]
            by_m[m][1] += d["net_revenue"] - d["cost"]
        out.append({"warehouse_id": str(w.id), "name": w.name,
                    "months": [{"month": m, "revenue": round(v[0], 2), "gross_margin": round(v[1], 2)}
                               for m, v in sorted(by_m.items())]})
    return out


