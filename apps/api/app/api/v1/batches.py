import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.batch import Batch
from app.models.user import User
from app.schemas.batch import BatchCreate, BatchOut, BatchUpdate
from app.schemas.pagination import Page

router = APIRouter(prefix="/batches", tags=["batches"])


@router.get("", response_model=Page[BatchOut])
def list_batches(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("batches.read")),
    item_type: str | None = None, item_id: uuid.UUID | None = None,
    expiring_within_days: int | None = Query(None, ge=0, le=365),
    status: str | None = None,
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    from datetime import date, timedelta
    stmt = select(Batch).where(Batch.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(Batch).where(Batch.deleted_at.is_(None))

    if item_type:
        stmt = stmt.where(Batch.item_type == item_type)
        count_stmt = count_stmt.where(Batch.item_type == item_type)
    if item_id:
        stmt = stmt.where(Batch.item_id == item_id)
        count_stmt = count_stmt.where(Batch.item_id == item_id)
    if status:
        stmt = stmt.where(Batch.status == status)
        count_stmt = count_stmt.where(Batch.status == status)
    if expiring_within_days is not None:
        cutoff = date.today() + timedelta(days=expiring_within_days)
        stmt = stmt.where(Batch.expiry_date <= cutoff)
        count_stmt = count_stmt.where(Batch.expiry_date <= cutoff)

    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(Batch.expiry_date.asc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[BatchOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=BatchOut, status_code=201)
def create_batch(
    payload: BatchCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("batches.write")),
):
    obj = Batch(**payload.model_dump())
    db.add(obj); db.flush()
    log_action(db, user, "batches.create", "batch", str(obj.id), payload.model_dump())
    return obj


@router.patch("/{batch_id}", response_model=BatchOut)
def update_batch(
    batch_id: uuid.UUID, payload: BatchUpdate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("batches.write")),
):
    obj = db.get(Batch, batch_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Lot introuvable")
    changes = payload.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(obj, k, v)
    log_action(db, user, "batches.update", "batch", str(obj.id), changes)
    return obj
