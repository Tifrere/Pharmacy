"""Finance : dépenses et synthèse de période (compte de résultat simplifié).

Conventions (identiques au tableau de bord) :
- montants en HTG, USD calculé à l'affichage avec le taux du jour ;
- jours comptés à l'heure de la pharmacie (America/Port-au-Prince) ;
- chiffre d'affaires = ventes POS terminées + délivrances sur ordonnance ;
- marge brute = CA hors taxes des lignes − coût des lots vendus.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.finance import CashSession, Expense
from app.models.pos import PosSale
from app.models.procurement import GoodsReceipt, GoodsReceiptLine
from app.services import cash_service
from app.services.dashboard_service import (
    _daily_series,
    _day_start,
    _payment_mix,
    _sale_filters,
    current_rate,
)


def _f(v) -> float:
    return float(v or 0)


def create_expense(db: Session, *, data: dict, user_id) -> Expense:
    """Enregistre une dépense. Payée en espèces depuis une caisse ouverte → sortie de caisse liée."""
    session_id = data.get("cash_session_id")
    if data["payment_method"] == "cash" and session_id:
        s = cash_service.get_open_session(db, session_id)
    elif session_id:
        raise cash_service.CashError("Seule une dépense payée en espèces peut sortir d'une caisse")
    else:
        s = None
    e = Expense(**data, created_by=user_id)
    db.add(e)
    db.flush()
    if s:
        cash_service.add_movement(db, s, direction="out", amount=float(e.amount),
                                  reason=f"Dépense : {e.description}", user_id=user_id, expense_id=e.id)
    return e


def period_summary(db: Session, tenant_id, first: date, last: date) -> dict:
    if last < first:
        first, last = last, first
    start, end = _day_start(first), _day_start(last + timedelta(days=1))

    series = _daily_series(db, tenant_id, None, first, last)
    revenue = sum(d["revenue"] for d in series)
    net_revenue = sum(d["net_revenue"] for d in series)
    cogs = sum(d["cost"] for d in series)
    taxes = _f(db.scalar(
        select(func.coalesce(func.sum(PosSale.taxes), 0))
        .where(*_sale_filters(tenant_id, None), PosSale.sold_at >= start, PosSale.sold_at < end)
    ))
    discounts = _f(db.scalar(
        select(func.coalesce(func.sum(PosSale.discount), 0))
        .where(*_sale_filters(tenant_id, None), PosSale.sold_at >= start, PosSale.sold_at < end)
    ))

    exp_f = [Expense.deleted_at.is_(None), Expense.expense_date >= first, Expense.expense_date <= last]
    by_cat = [
        {"category": c, "amount": round(_f(a), 2), "count": int(n)}
        for c, a, n in db.execute(
            select(Expense.category, func.sum(Expense.amount), func.count(Expense.id))
            .where(*exp_f).group_by(Expense.category).order_by(func.sum(Expense.amount).desc())
        )
    ]
    expenses_total = sum(c["amount"] for c in by_cat)
    exp_by_day = {d: _f(a) for d, a in db.execute(
        select(Expense.expense_date, func.sum(Expense.amount)).where(*exp_f).group_by(Expense.expense_date)
    )}

    purchases = _f(db.scalar(
        select(func.coalesce(func.sum(GoodsReceiptLine.quantity_received * GoodsReceiptLine.unit_cost), 0))
        .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.receipt_id)
        .where(GoodsReceipt.received_at >= first, GoodsReceipt.received_at <= last)
    ))

    mix = _payment_mix(db, tenant_id, None, start, end)
    insurance_receivable = next((m["amount"] for m in mix if m["method"] == "insurance"), 0.0)

    sess_rows = db.execute(
        select(CashSession.status, func.count(CashSession.id), func.coalesce(func.sum(CashSession.difference), 0))
        .where(CashSession.opened_at >= start, CashSession.opened_at < end)
        .group_by(CashSession.status)
    ).all()
    sessions = {"open": 0, "closed": 0, "total_difference": 0.0}
    for st, n, diff in sess_rows:
        sessions[st] = int(n)
        sessions["total_difference"] += _f(diff)

    # Marge brute sur le CA hors taxes des lignes (avant remises), moins les remises accordées
    gross_margin = net_revenue - discounts - cogs
    net_result = gross_margin - expenses_total
    return {
        "from": first.isoformat(), "to": last.isoformat(),
        "currency": "HTG",
        "rate": current_rate(db, tenant_id),
        "kpis": {
            "revenue": round(revenue, 2),
            "taxes_collected": round(taxes, 2),
            "discounts": round(discounts, 2),
            "cost_of_goods": round(cogs, 2),
            "gross_margin": round(gross_margin, 2),
            "gross_margin_pct": round(gross_margin / (net_revenue - discounts) * 100, 1)
            if (net_revenue - discounts) else None,
            "expenses": round(expenses_total, 2),
            "net_result": round(net_result, 2),
            "purchases_received": round(purchases, 2),
            "insurance_receivable": round(insurance_receivable, 2),
        },
        "payments": mix,
        "expenses_by_category": by_cat,
        "cash_sessions": {**sessions, "total_difference": round(sessions["total_difference"], 2)},
        "daily": [
            {"date": d["date"], "revenue": d["revenue"],
             "gross_margin": round(d["net_revenue"] - d["cost"], 2),
             "expenses": round(exp_by_day.get(date.fromisoformat(d["date"]), 0.0), 2)}
            for d in series
        ],
    }
