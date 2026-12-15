"""Caisse : caisses, sessions (ouverture / clôture avec comptage), mouvements d'espèces."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.finance import CashMovement, CashSession
from app.models.pos import CashRegister
from app.models.user import User
from app.schemas.finance import (
    MovementIn,
    MovementOut,
    RegisterCreate,
    RegisterOut,
    SessionClose,
    SessionOpen,
    SessionOut,
)
from app.schemas.pagination import Page
from app.services import cash_service

router = APIRouter(prefix="/cash", tags=["cash"])


def _err(e: cash_service.CashError):
    return HTTPException(status.HTTP_409_CONFLICT, str(e))


def _out(db: Session, s: CashSession, with_summary: bool = True) -> SessionOut:
    reg = db.get(CashRegister, s.register_id)
    opener = db.get(User, s.opened_by) if s.opened_by else None
    return SessionOut.model_validate(s).model_copy(update={
        "register_name": reg.name if reg else None,
        "opened_by_name": opener.full_name if opener else None,
        "summary": cash_service.summary(db, s) if with_summary else None,
    })


@router.get("/registers", response_model=list[RegisterOut])
def list_registers(db: Session = Depends(tenant_db), _: User = Depends(require_permission("cash.read"))):
    regs = db.scalars(select(CashRegister).order_by(CashRegister.name)).all()
    if not regs:
        # Première utilisation : une caisse par défaut
        reg = CashRegister(name="Caisse principale")
        db.add(reg); db.flush()
        regs = [reg]
    return regs


@router.post("/registers", response_model=RegisterOut, status_code=201)
def create_register(payload: RegisterCreate, db: Session = Depends(tenant_db),
                    user: User = Depends(require_permission("finance.write"))):
    reg = CashRegister(name=payload.name)
    db.add(reg); db.flush()
    log_action(db, user, "cash.register.create", "cash_register", str(reg.id), payload.model_dump())
    return reg


@router.get("/sessions/current", response_model=list[SessionOut])
def current_sessions(db: Session = Depends(tenant_db), _: User = Depends(require_permission("cash.read"))):
    rows = db.scalars(select(CashSession).where(CashSession.status == "open")
                      .order_by(CashSession.opened_at)).all()
    return [_out(db, s) for s in rows]


@router.get("/sessions", response_model=Page[SessionOut])
def list_sessions(
    db: Session = Depends(tenant_db), _: User = Depends(require_permission("cash.read")),
    status_filter: str | None = Query(None, alias="status", pattern="^(open|closed)$"),
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100),
):
    base = select(CashSession)
    if status_filter:
        base = base.where(CashSession.status == status_filter)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(base.order_by(CashSession.opened_at.desc())
                      .offset((page - 1) * size).limit(size)).all()
    items = [_out(db, s) for s in rows]
    return Page[SessionOut](items=items, total=total, page=page, size=size,
                            pages=(total + size - 1) // size)


@router.post("/sessions", response_model=SessionOut, status_code=201)
def open_session(payload: SessionOpen, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("cash.write"))):
    try:
        s = cash_service.open_session(db, register_id=payload.register_id, warehouse_id=payload.warehouse_id,
                                      opening_float=payload.opening_float, user_id=user.id)
    except cash_service.CashError as e:
        raise _err(e)
    log_action(db, user, "cash.session.open", "cash_session", str(s.id), payload.model_dump())
    return _out(db, s)


@router.get("/sessions/{session_id}", response_model=SessionOut)
def get_session(session_id: uuid.UUID, db: Session = Depends(tenant_db),
                _: User = Depends(require_permission("cash.read"))):
    s = db.get(CashSession, session_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session introuvable")
    return _out(db, s)


@router.get("/sessions/{session_id}/movements", response_model=list[MovementOut])
def list_movements(session_id: uuid.UUID, db: Session = Depends(tenant_db),
                   _: User = Depends(require_permission("cash.read"))):
    return db.scalars(select(CashMovement).where(CashMovement.session_id == session_id)
                      .order_by(CashMovement.created_at)).all()


@router.post("/sessions/{session_id}/movements", response_model=MovementOut, status_code=201)
def add_movement(session_id: uuid.UUID, payload: MovementIn, db: Session = Depends(tenant_db),
                 user: User = Depends(require_permission("cash.write"))):
    try:
        s = cash_service.get_open_session(db, session_id)
        m = cash_service.add_movement(db, s, direction=payload.direction, amount=payload.amount,
                                      reason=payload.reason, user_id=user.id)
    except cash_service.CashError as e:
        raise _err(e)
    log_action(db, user, f"cash.movement.{payload.direction}", "cash_session", str(s.id), payload.model_dump())
    return m


@router.post("/sessions/{session_id}/close", response_model=SessionOut)
def close_session(session_id: uuid.UUID, payload: SessionClose, db: Session = Depends(tenant_db),
                  user: User = Depends(require_permission("cash.write"))):
    s = db.get(CashSession, session_id)
    if not s:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Session introuvable")
    try:
        cash_service.close_session(db, s, counted_cash=payload.counted_cash, notes=payload.notes, user_id=user.id)
    except cash_service.CashError as e:
        raise _err(e)
    log_action(db, user, "cash.session.close", "cash_session", str(s.id),
               {"expected": float(s.expected_cash), "counted": float(s.counted_cash),
                "difference": float(s.difference)})
    return _out(db, s)
