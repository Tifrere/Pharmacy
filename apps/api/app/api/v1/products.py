import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.product import Product
from app.models.user import User
from app.schemas.pagination import Page, SortDir
from app.schemas.product import ProductCreate, ProductListOut, ProductOut, ProductUpdate
from app.schemas.traceability import ItemSupplierGroup
from app.services import pricing_service, traceability_service
from app.services.search import or_search

router = APIRouter(prefix="/products", tags=["products"])

SORTABLE = {
    "sku": Product.sku,
    "name": Product.name,
    "category": Product.category,
    "created_at": Product.created_at,
}


@router.get("", response_model=Page[ProductListOut])
def list_products(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("products.read")),
    q: str | None = None,
    category: str | None = None,
    is_active: bool | None = None,
    sort: str = Query("name", pattern="^(sku|name|category|created_at)$"),
    dir: SortDir = SortDir.asc,
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=200),
    include_deleted: bool = False,
    supplier_id: uuid.UUID | None = Query(None, description="Articles ayant au moins un lot de ce fournisseur"),
):
    base = select(Product)
    count_stmt = select(func.count()).select_from(Product)

    if not include_deleted:
        base = base.where(Product.deleted_at.is_(None))
        count_stmt = count_stmt.where(Product.deleted_at.is_(None))

    if q:
        cond = or_search(q, Product.name, Product.sku, Product.barcode)
        base = base.where(cond)
        count_stmt = count_stmt.where(cond)
    if category is not None:
        base = base.where(Product.category == category)
        count_stmt = count_stmt.where(Product.category == category)
    if is_active is not None:
        base = base.where(Product.is_active == is_active)
        count_stmt = count_stmt.where(Product.is_active == is_active)

    if supplier_id:
        cond = traceability_service.supplied_by("product", Product, supplier_id)
        base = base.where(cond)
        count_stmt = count_stmt.where(cond)

    total = db.scalar(count_stmt) or 0
    col = SORTABLE[sort]
    order = col.asc() if dir == SortDir.asc else col.desc()

    items = db.scalars(base.order_by(order, Product.id).offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    sup = traceability_service.suppliers_for_items(db, "product", [i.id for i in items])
    prices = pricing_service.current_prices(db, "product", [i.id for i in items])
    promos = pricing_service.current_promotions(db, "product", [i.id for i in items])
    names = traceability_service.supplier_names(db, {i.default_supplier_id for i in items})
    out = [
        ProductListOut.model_validate(i).model_copy(update={
            "suppliers": sup.get(i.id, []),
            "price": prices[i.id]["price"] if i.id in prices else None,
            "promo_price": (pricing_service.promo_price(prices[i.id]["price"], promos.get(i.id))
                            if i.id in prices else None),
            "default_supplier": (
                {"id": i.default_supplier_id, "name": names[i.default_supplier_id]}
                if i.default_supplier_id in names else None
            ),
        })
        for i in items
    ]
    return Page[ProductListOut](items=out, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=ProductOut, status_code=201)
def create_product(
    payload: ProductCreate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("products.write")),
):
    traceability_service.check_supplier(db, payload.default_supplier_id)
    obj = Product(**payload.model_dump())
    db.add(obj)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "products.create", "product", str(obj.id), payload.model_dump())
    return obj


@router.get("/{product_id}", response_model=ProductOut)
def get_product(
    product_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("products.read")),
):
    obj = db.get(Product, product_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Produit introuvable")
    return obj


@router.patch("/{product_id}", response_model=ProductOut)
def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("products.write")),
):
    obj = db.get(Product, product_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Produit introuvable")
    changes = payload.model_dump(exclude_unset=True)
    if "default_supplier_id" in changes:
        traceability_service.check_supplier(db, changes["default_supplier_id"])
    for k, v in changes.items():
        setattr(obj, k, v)
    try:
        db.flush()
    except IntegrityError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Conflit d'unicité: {e.orig}")
    log_action(db, user, "products.update", "product", str(obj.id), changes)
    return obj


@router.delete("/{product_id}", status_code=204)
def delete_product(
    product_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("products.write")),
):
    obj = db.get(Product, product_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Produit introuvable")
    obj.deleted_at = func.now()
    log_action(db, user, "products.delete", "product", str(obj.id), {})
    return None


@router.get("/{product_id}/suppliers", response_model=list[ItemSupplierGroup])
def product_suppliers(
    product_id: uuid.UUID,
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("batches.read")),
):
    """Distributeurs de l'article et détail de ses lots par fournisseur (traçabilité)."""
    obj = db.get(Product, product_id)
    if not obj or obj.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Article introuvable")
    return traceability_service.supplier_breakdown(db, "product", product_id)
