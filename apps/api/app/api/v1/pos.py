import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.pos import PosSale
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.pos import PosSaleCreate, PosSaleOut
from app.services import pos_service

router = APIRouter(prefix="/pos", tags=["pos"])


@router.get("/sales", response_model=Page[PosSaleOut])
def list_sales(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(PosSale).where(PosSale.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(PosSale).where(PosSale.deleted_at.is_(None))
    if status_filter:
        stmt = stmt.where(PosSale.status == status_filter)
        count_stmt = count_stmt.where(PosSale.status == status_filter)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(PosSale.sold_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[PosSaleOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("/sales", response_model=PosSaleOut, status_code=201)
def create_sale(
    payload: PosSaleCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.write")),
):
    try:
        sale = pos_service.create_sale(
            db, user.tenant_id,
            warehouse_id=payload.warehouse_id, cashier_id=user.id,
            lines=[l.model_dump() for l in payload.lines],
            payments=[p.model_dump() for p in payload.payments] if payload.payments else None,
            patient_id=payload.patient_id, customer_id=payload.customer_id,
            facility_id=payload.facility_id, discount=payload.discount,
            override_safety=payload.override_safety,
            override_reason=payload.override_reason,
        )
    except ValueError as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e))

    log_action(db, user, "pos.sale.create", "pos_sale", str(sale.id),
               {"total": float(sale.total)})
    return sale


@router.get("/sales/{sale_id}", response_model=PosSaleOut)
def get_sale(
    sale_id: uuid.UUID, db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("pos.read")),
):
    s = db.get(PosSale, sale_id)
    if not s or s.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vente introuvable")
    return s


@router.post("/sales/{sale_id}/void")
def void_sale(
    sale_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("pos.refund")),
):
    s = db.get(PosSale, sale_id)
    if not s or s.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Vente introuvable")
    if s.status != "completed":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {s.status}")
    # (Note : remise en stock non implémentée ici — Phase 3+)
    s.status = "voided"
    log_action(db, user, "pos.sale.void", "pos_sale", str(s.id), {})
    return {"sale_id": str(s.id), "status": "voided"}
