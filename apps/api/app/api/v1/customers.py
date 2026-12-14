import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.customer import Customer
from app.models.user import User
from app.schemas.customer import CustomerCreate, CustomerOut, CustomerUpdate
from app.schemas.pagination import Page, SortDir
from app.services.search import or_search

router = APIRouter(prefix="/customers", tags=["customers"])

SORTABLE = {
    "name": Customer.name,
    "created_at": Customer.created_at,
}


@router.get("", response_model=Page[CustomerOut])
def list_customers(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("customers.read")),
    q: str | None = None,
    type: str | None = None,
    sort: str = Query("name", pattern="^(name|created_at)$"),
    dir: SortDir = SortDir.asc,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    include_deleted: bool = False,
):
    base = select(Customer)
    count_stmt = select(func.count()).select_from(Customer)

    if not include_deleted:
        base = base.where(Customer.deleted_at.is_(None))
        count_stmt = count_stmt.where(Customer.deleted_at.is_(None))

    if q:
        cond = or_search(q, Customer.name, Customer.email, Customer.phone)
        base = base.where(cond)
        count_stmt = count_stmt.where(cond)
    if type is not None:
        base = base.where(Customer.type == type)
        count_stmt = count_stmt.where(Customer.type == type)

    total = db.scalar(count_stmt) or 0
    col = SORTABLE[sort]
    order = col.asc() if dir == SortDir.asc else col.desc()

    items = db.scalars(base.order_by(order, Customer.id).offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[CustomerOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=CustomerOut, status_code=201)
def create_customer(
    payload: CustomerCreate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("customers.write")),
):
    obj = Customer(**payload.model_dump())
    db.add(obj)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "customers.create", "customer", str(obj.id), payload.model_dump())
    return obj


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(
    customer_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("customers.read")),
):
    obj = db.get(Customer, customer_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client introuvable")
    return obj


@router.patch("/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: uuid.UUID,
    payload: CustomerUpdate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("customers.write")),
):
    obj = db.get(Customer, customer_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client introuvable")
    changes = payload.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(obj, k, v)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "customers.update", "customer", str(obj.id), changes)
    return obj


@router.delete("/{customer_id}", status_code=204)
def delete_customer(
    customer_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("customers.write")),
):
    obj = db.get(Customer, customer_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Client introuvable")
    obj.deleted_at = func.now()
    log_action(db, user, "customers.delete", "customer", str(obj.id), {})
    return None
