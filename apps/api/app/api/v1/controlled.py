import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import require_permission, tenant_db
from app.models.controlled import ControlledRegister
from app.models.user import User
from app.schemas.controlled import ControlledRegisterOut
from app.schemas.pagination import Page

router = APIRouter(prefix="/controlled", tags=["controlled"])


@router.get("/register", response_model=Page[ControlledRegisterOut])
def list_register(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("controlled.read")),
    medication_id: uuid.UUID | None = None,
    direction: str | None = Query(None, pattern="^(in|out)$"),
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    stmt = select(ControlledRegister)
    count_stmt = select(func.count()).select_from(ControlledRegister)
    if medication_id:
        stmt = stmt.where(ControlledRegister.medication_id == medication_id)
        count_stmt = count_stmt.where(ControlledRegister.medication_id == medication_id)
    if direction:
        stmt = stmt.where(ControlledRegister.direction == direction)
        count_stmt = count_stmt.where(ControlledRegister.direction == direction)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(ControlledRegister.performed_at.desc())
        .offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[ControlledRegisterOut](items=items, total=total, page=page, size=size, pages=pages)
