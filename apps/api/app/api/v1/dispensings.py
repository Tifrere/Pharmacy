import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.dispensing import Dispensing
from app.models.user import User
from app.schemas.dispensing import DispensingCreate, DispensingOut
from app.schemas.pagination import Page
from app.services import dispensing_service

router = APIRouter(prefix="/dispensings", tags=["dispensings"])


@router.get("", response_model=Page[DispensingOut])
def list_dispensings(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("dispensings.read")),
    prescription_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(Dispensing)
    count_stmt = select(func.count()).select_from(Dispensing)
    if prescription_id:
        stmt = stmt.where(Dispensing.prescription_id == prescription_id)
        count_stmt = count_stmt.where(Dispensing.prescription_id == prescription_id)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(Dispensing.dispensed_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[DispensingOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=DispensingOut, status_code=201)
def create_dispensing(
    payload: DispensingCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("dispensings.write")),
):
    try:
        disp = dispensing_service.deliver_prescription(
            db, user.tenant_id,
            prescription_id=payload.prescription_id,
            warehouse_id=payload.warehouse_id,
            location_id=None,  # FEFO choisit les emplacements
            dispensed_by=user.id,
            override_safety=payload.override_safety,
            override_reason=payload.override_reason,
            insurance_covered=payload.insurance_covered,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))

    log_action(db, user, "dispensings.create", "dispensing", str(disp.id),
               {"total_amount": float(disp.total_amount)})
    return disp


@router.get("/{dispensing_id}", response_model=DispensingOut)
def get_dispensing(
    dispensing_id: uuid.UUID, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("dispensings.read")),
):
    d = db.get(Dispensing, dispensing_id)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Délivrance introuvable")
    return d
