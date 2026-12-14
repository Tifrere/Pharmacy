import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.pagination import Page, SortDir
from app.schemas.supplier import SupplierCreate, SupplierOut, SupplierUpdate
from app.services.search import or_search

router = APIRouter(prefix="/suppliers", tags=["suppliers"])

SORTABLE = {
    "name": Supplier.name,
    "lead_time_days": Supplier.lead_time_days,
    "created_at": Supplier.created_at,
}


@router.get("", response_model=Page[SupplierOut])
def list_suppliers(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("suppliers.read")),
    q: str | None = None,
    is_active: bool | None = None,
    sort: str = Query("name", pattern="^(name|lead_time_days|created_at)$"),
    dir: SortDir = SortDir.asc,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    include_deleted: bool = False,
):
    base = select(Supplier)
    count_stmt = select(func.count()).select_from(Supplier)

    if not include_deleted:
        base = base.where(Supplier.deleted_at.is_(None))
        count_stmt = count_stmt.where(Supplier.deleted_at.is_(None))

    if q:
        cond = or_search(q, Supplier.name, Supplier.email, Supplier.phone)
        base = base.where(cond)
        count_stmt = count_stmt.where(cond)
    if is_active is not None:
        base = base.where(Supplier.is_active == is_active)
        count_stmt = count_stmt.where(Supplier.is_active == is_active)

    total = db.scalar(count_stmt) or 0
    col = SORTABLE[sort]
    order = col.asc() if dir == SortDir.asc else col.desc()

    items = db.scalars(base.order_by(order, Supplier.id).offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[SupplierOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=SupplierOut, status_code=201)
def create_supplier(
    payload: SupplierCreate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("suppliers.write")),
):
    obj = Supplier(**payload.model_dump())
    db.add(obj)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "suppliers.create", "supplier", str(obj.id), payload.model_dump())
    return obj


@router.get("/{supplier_id}", response_model=SupplierOut)
def get_supplier(
    supplier_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("suppliers.read")),
):
    obj = db.get(Supplier, supplier_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fournisseur introuvable")
    return obj


@router.patch("/{supplier_id}", response_model=SupplierOut)
def update_supplier(
    supplier_id: uuid.UUID,
    payload: SupplierUpdate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("suppliers.write")),
):
    obj = db.get(Supplier, supplier_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fournisseur introuvable")
    changes = payload.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(obj, k, v)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "suppliers.update", "supplier", str(obj.id), changes)
    return obj


@router.delete("/{supplier_id}", status_code=204)
def delete_supplier(
    supplier_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("suppliers.write")),
):
    obj = db.get(Supplier, supplier_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fournisseur introuvable")
    obj.deleted_at = func.now()
    log_action(db, user, "suppliers.delete", "supplier", str(obj.id), {})
    return None
