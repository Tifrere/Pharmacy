import uuid
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.batch import Batch
from app.models.medication import Medication
from app.models.procurement import GoodsReceipt, GoodsReceiptLine, PurchaseOrder
from app.models.product import Product
from app.models.supplier import Supplier
from app.models.user import User
from app.schemas.batch import BatchCreate, BatchListOut, BatchOut, BatchUpdate
from app.schemas.pagination import Page

router = APIRouter(prefix="/batches", tags=["batches"])


def _check_supplier(db: Session, supplier_id: uuid.UUID | None) -> None:
    """Le fournisseur doit exister dans la pharmacie courante (la RLS masque les autres)."""
    if supplier_id is None:
        return
    sup = db.get(Supplier, supplier_id)
    if not sup or sup.deleted_at is not None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Fournisseur inconnu")


SORTABLE = {
    "lot_number": Batch.lot_number,
    "expiry_date": Batch.expiry_date,
    "status": Batch.status,
    "supplier_name": Supplier.name,
    "item_name": func.coalesce(Medication.name, Product.name),
}


@router.get("", response_model=Page[BatchListOut])
def list_batches(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("batches.read")),
    item_type: str | None = None, item_id: uuid.UUID | None = None,
    expiring_within_days: int | None = Query(None, ge=0, le=365),
    status: str | None = None,
    supplier_id: uuid.UUID | None = None,
    no_supplier: bool = False,
    lot_number: str | None = Query(None, description="Numéro de lot exact (insensible à la casse)"),
    q: str | None = Query(None, description="Recherche : n° de lot, article ou fournisseur"),
    sort: str = "expiry_date", dir: str = Query("asc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    """Liste des lots avec leur distributeur.

    Le fournisseur d'un lot est enregistré à la réception d'une commande d'achat ;
    il peut aussi être saisi à la création ou corrigé ensuite (PATCH, tracé dans l'audit).
    """
    # Commande d'origine : première réception qui a créé le lot
    origin = (
        select(
            GoodsReceiptLine.batch_id.label("batch_id"),
            func.min(PurchaseOrder.order_number).label("po_number"),
            func.min(GoodsReceipt.received_at).label("received_at"),
        )
        .join(GoodsReceipt, GoodsReceipt.id == GoodsReceiptLine.receipt_id)
        .join(PurchaseOrder, PurchaseOrder.id == GoodsReceipt.purchase_order_id)
        .group_by(GoodsReceiptLine.batch_id)
        .subquery()
    )
    item_name = func.coalesce(Medication.name, Product.name)
    base = (
        select(Batch)
        .outerjoin(Supplier, Supplier.id == Batch.supplier_id)
        .outerjoin(Medication, (Batch.item_type == "medication") & (Medication.id == Batch.item_id))
        .outerjoin(Product, (Batch.item_type == "product") & (Product.id == Batch.item_id))
        .outerjoin(origin, origin.c.batch_id == Batch.id)
        .where(Batch.deleted_at.is_(None))
    )

    if item_type:
        base = base.where(Batch.item_type == item_type)
    if item_id:
        base = base.where(Batch.item_id == item_id)
    if status:
        base = base.where(Batch.status == status)
    if supplier_id:
        base = base.where(Batch.supplier_id == supplier_id)
    if no_supplier:
        base = base.where(Batch.supplier_id.is_(None))
    if lot_number:
        base = base.where(func.lower(Batch.lot_number) == lot_number.strip().lower())
    if q and q.strip():
        term = f"%{q.strip().lower()}%"
        base = base.where(or_(
            func.lower(Batch.lot_number).like(term),
            func.lower(item_name).like(term),
            func.lower(Supplier.name).like(term),
        ))
    if expiring_within_days is not None:
        cutoff = date.today() + timedelta(days=expiring_within_days)
        base = base.where(Batch.expiry_date <= cutoff)

    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    col = SORTABLE.get(sort, Batch.expiry_date)
    order = col.desc().nullslast() if dir == "desc" else col.asc().nullslast()
    rows = db.execute(
        base.add_columns(item_name, Supplier.name, origin.c.po_number, origin.c.received_at)
        .order_by(order, Batch.id)
        .offset((page - 1) * size).limit(size)
    ).all()
    items = [
        BatchListOut.model_validate(b).model_copy(update={
            "item_name": iname, "supplier_name": sname,
            "purchase_order_number": po, "received_at": rec,
        })
        for b, iname, sname, po, rec in rows
    ]
    pages = (total + size - 1) // size if size else 0
    return Page[BatchListOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=BatchOut, status_code=201)
def create_batch(
    payload: BatchCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("batches.write")),
):
    _check_supplier(db, payload.supplier_id)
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
    if "supplier_id" in changes and changes["supplier_id"] != obj.supplier_id:
        received = db.scalar(select(func.count()).select_from(GoodsReceiptLine)
                             .where(GoodsReceiptLine.batch_id == obj.id))
        if received:
            # Traçabilité : le distributeur d'un lot reçu sur commande ne se modifie pas
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "Lot reçu sur commande : le fournisseur ne peut pas être modifié")
        _check_supplier(db, changes["supplier_id"])
    for k, v in changes.items():
        setattr(obj, k, v)
    log_action(db, user, "batches.update", "batch", str(obj.id), changes)
    return obj
