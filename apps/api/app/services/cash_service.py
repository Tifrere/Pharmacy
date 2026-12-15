"""Caisse : ouverture, mouvements d'espèces, clôture avec comptage et écart.

Espèces attendues = fonds de caisse
                  + paiements en espèces des ventes terminées de la session
                  + entrées − sorties d'espèces.
"""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.finance import CashMovement, CashSession
from app.models.pos import CashRegister, PosPayment, PosSale

# Écart toléré sans justification à la clôture (arrondis, petite monnaie)
DIFFERENCE_TOLERANCE = 5.0


class CashError(ValueError):
    pass


def _f(v) -> float:
    return float(v or 0)


def open_session(db: Session, *, register_id, warehouse_id, opening_float: float, user_id) -> CashSession:
    reg = db.get(CashRegister, register_id)
    if not reg:
        raise CashError("Caisse introuvable")
    existing = db.scalar(select(CashSession).where(
        CashSession.register_id == register_id, CashSession.status == "open"))
    if existing:
        raise CashError("Cette caisse est déjà ouverte : clôturez la session en cours d'abord")
    s = CashSession(register_id=register_id, warehouse_id=warehouse_id, opening_float=opening_float,
                    opened_by=user_id, status="open")
    db.add(s)
    reg.is_open = True
    reg.opened_by = user_id
    reg.opened_at = datetime.now(UTC)
    reg.opening_amount = opening_float
    reg.closed_at = None
    reg.closing_amount = None
    db.flush()
    return s


def get_open_session(db: Session, session_id) -> CashSession:
    s = db.get(CashSession, session_id)
    if not s:
        raise CashError("Session de caisse introuvable")
    if s.status != "open":
        raise CashError("Session de caisse clôturée")
    return s


def summary(db: Session, s: CashSession) -> dict:
    sale_f = [PosSale.cash_session_id == s.id, PosSale.deleted_at.is_(None)]
    completed, n_completed = db.execute(
        select(func.coalesce(func.sum(PosSale.total), 0), func.count(PosSale.id))
        .where(*sale_f, PosSale.status == "completed")
    ).one()
    n_voided = db.scalar(select(func.count(PosSale.id)).where(*sale_f, PosSale.status != "completed")) or 0
    by_method = {m: _f(a) for m, a in db.execute(
        select(PosPayment.method, func.sum(PosPayment.amount))
        .join(PosSale, PosSale.id == PosPayment.sale_id)
        .where(*sale_f, PosSale.status == "completed")
        .group_by(PosPayment.method)
    )}
    mv = {d: _f(a) for d, a in db.execute(
        select(CashMovement.direction, func.sum(CashMovement.amount))
        .where(CashMovement.session_id == s.id).group_by(CashMovement.direction)
    )}
    expected = _f(s.opening_float) + by_method.get("cash", 0.0) + mv.get("in", 0.0) - mv.get("out", 0.0)
    return {
        "sales_total": round(_f(completed), 2),
        "sales_count": int(n_completed),
        "voided_count": int(n_voided),
        "payments": [{"method": m, "amount": round(a, 2)} for m, a in sorted(by_method.items())],
        "cash_in": round(mv.get("in", 0.0), 2),
        "cash_out": round(mv.get("out", 0.0), 2),
        "expected_cash": round(expected, 2),
    }


def add_movement(db: Session, s: CashSession, *, direction: str, amount: float, reason: str,
                 user_id, expense_id=None) -> CashMovement:
    if s.status != "open":
        raise CashError("Session de caisse clôturée")
    if direction == "out":
        available = summary(db, s)["expected_cash"]
        if amount > available + 1e-6:
            raise CashError(f"Sortie supérieure aux espèces en caisse ({available:.2f} HTG)")
    m = CashMovement(session_id=s.id, direction=direction, amount=amount, reason=reason,
                     created_by=user_id, expense_id=expense_id)
    db.add(m)
    db.flush()
    return m


def close_session(db: Session, s: CashSession, *, counted_cash: float, notes: str | None, user_id) -> CashSession:
    if s.status != "open":
        raise CashError("Session déjà clôturée")
    expected = summary(db, s)["expected_cash"]
    diff = round(counted_cash - expected, 2)
    if abs(diff) > DIFFERENCE_TOLERANCE and not (notes and notes.strip()):
        raise CashError(f"Écart de {diff:+.2f} HTG : une justification est obligatoire pour clôturer")
    s.expected_cash = expected
    s.counted_cash = counted_cash
    s.difference = diff
    s.notes = notes
    s.status = "closed"
    s.closed_by = user_id
    s.closed_at = datetime.now(UTC)
    reg = db.get(CashRegister, s.register_id)
    if reg:
        reg.is_open = False
        reg.closed_at = s.closed_at
        reg.closing_amount = counted_cash
    db.flush()
    return s
