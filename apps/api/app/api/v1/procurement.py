import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.batch import Batch
from app.models.procurement import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.models.user import User
from app.schemas.pagination import Page
from app.schemas.procurement import (
    GoodsReceiptCreate,
    PurchaseOrderCreate,
    PurchaseOrderOut,
)
from app.services import compliance_service, stock_service

router = APIRouter(prefix="/purchase-orders", tags=["procurement"])


@router.get("", response_model=Page[PurchaseOrderOut])
def list_pos(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("procurement.read")),
    status_filter: str | None = Query(None, alias="status"),
    page: int = Query(1, ge=1), size: int = Query(50, ge=1, le=200),
):
    stmt = select(PurchaseOrder).where(PurchaseOrder.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.deleted_at.is_(None))
    if status_filter:
        stmt = stmt.where(PurchaseOrder.status == status_filter)
        count_stmt = count_stmt.where(PurchaseOrder.status == status_filter)
    total = db.scalar(count_stmt) or 0
    items = db.scalars(
        stmt.order_by(PurchaseOrder.order_date.desc()).offset((page - 1) * size).limit(size)
    ).all()
    pages = (total + size - 1) // size if size else 0
    return Page[PurchaseOrderOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=PurchaseOrderOut, status_code=201)
def create_po(
    payload: PurchaseOrderCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("procurement.write")),
):
    if not payload.lines:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Au moins une ligne requise")

    po = PurchaseOrder(
        supplier_id=payload.supplier_id,
        order_number=f"PO-{date.today().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}",
        status="draft",
        order_date=date.today(),
        expected_date=payload.expected_date,
        created_by=user.id,
        notes=payload.notes,
    )
    db.add(po); db.flush()

    total = 0.0
    for line in payload.lines:
        lt = line.quantity_ordered * line.unit_cost * (1 + line.tax_rate / 100)
        total += lt
        db.add(PurchaseOrderLine(
            purchase_order_id=po.id,
            item_type=line.item_type, item_id=line.item_id,
            quantity_ordered=line.quantity_ordered,
            unit_cost=line.unit_cost, tax_rate=line.tax_rate,
        ))
    po.total_amount = total
    db.flush()
    log_action(db, user, "procurement.po.create", "purchase_order", str(po.id), {"lines": len(payload.lines)})
    return po


@router.post("/{po_id}/send", response_model=PurchaseOrderOut)
def send_po(
    po_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("procurement.write")),
):
    po = db.get(PurchaseOrder, po_id)
    if not po or po.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Commande introuvable")
    if po.status != "draft":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {po.status} incompatible")
    po.status = "sent"
    log_action(db, user, "procurement.po.send", "purchase_order", str(po.id), {})
    return po


@router.post("/{po_id}/receipts", status_code=201)
def receive_po(
    po_id: uuid.UUID, payload: GoodsReceiptCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("procurement.write")),
):
    po = db.get(PurchaseOrder, po_id)
    if not po or po.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Commande introuvable")
    if po.status not in ("sent", "partial"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {po.status} incompatible")

    receipt = GoodsReceipt(
        purchase_order_id=po.id, warehouse_id=payload.warehouse_id,
        received_at=payload.received_at, received_by=user.id, notes=payload.notes,
    )
    db.add(receipt); db.flush()

    for line in payload.lines:
        # 1. Créer le lot
        batch = Batch(
            item_type=line.item_type, item_id=line.item_id,
            lot_number=line.lot_number, expiry_date=line.expiry_date,
            supplier_id=po.supplier_id, unit_cost=line.unit_cost, status="active",
        )
        db.add(batch); db.flush()

        # 2. Créer la ligne de réception
        db.add(GoodsReceiptLine(
            receipt_id=receipt.id, purchase_order_line_id=line.purchase_order_line_id,
            item_type=line.item_type, item_id=line.item_id, batch_id=batch.id,
            quantity_received=line.quantity_received, unit_cost=line.unit_cost,
        ))

        # 3. Mouvement "in"
        stock_service.apply_movement(
            db, user.tenant_id,
            warehouse_id=payload.warehouse_id, location_id=payload.location_id,
            item_type=line.item_type, item_id=line.item_id, batch_id=batch.id,
            movement_type="in", quantity=line.quantity_received,
            reference_type="goods_receipt", reference_id=receipt.id,
            performed_by=user.id,
        )
        if line.item_type == "medication":
            compliance_service.record(
                db, medication_id=line.item_id, batch_id=batch.id, direction="in",
                quantity=line.quantity_received, performed_by=user.id,
                notes=f"Réception commande {po.order_number}",
            )

        # 4. Mettre à jour la ligne PO
        pol = db.get(PurchaseOrderLine, line.purchase_order_line_id)
        if pol:
            pol.quantity_received = float(pol.quantity_received) + line.quantity_received

    # 5. Statut PO
    db.flush()
    all_lines = db.scalars(
        select(PurchaseOrderLine).where(PurchaseOrderLine.purchase_order_id == po.id)
    ).all()
    if all(float(l.quantity_received) >= float(l.quantity_ordered) for l in all_lines):
        po.status = "received"
    else:
        po.status = "partial"

    log_action(db, user, "procurement.po.receive", "purchase_order", str(po.id),
               {"receipt_id": str(receipt.id), "lines": len(payload.lines)})
    return {"receipt_id": str(receipt.id), "po_status": po.status}
