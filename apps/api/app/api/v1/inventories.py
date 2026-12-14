import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import log_action
from app.core.deps import require_permission, tenant_db
from app.models.inventory import PhysicalInventory, PhysicalInventoryLine
from app.models.stock import StockItem
from app.models.user import User
from app.schemas.inventory import InventoryCreate, InventoryLineUpdate, InventoryOut
from app.schemas.pagination import Page
from app.services import stock_service

router = APIRouter(prefix="/inventories", tags=["inventories"])

VARIANCE_THRESHOLD = 0.01  # 1%


@router.get("", response_model=Page[InventoryOut])
def list_inventories(
    db: Session = Depends(tenant_db),
    _: User = Depends(require_permission("inventories.read")),
    page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=200),
):
    stmt = select(PhysicalInventory).where(PhysicalInventory.deleted_at.is_(None))
    count_stmt = select(func.count()).select_from(PhysicalInventory).where(PhysicalInventory.deleted_at.is_(None))
    total = db.scalar(count_stmt) or 0
    items = db.scalars(stmt.offset((page - 1) * size).limit(size)).all()
    pages = (total + size - 1) // size if size else 0
    return Page[InventoryOut](items=items, total=total, page=page, size=size, pages=pages)


@router.post("", response_model=InventoryOut, status_code=201)
def create_inventory(
    payload: InventoryCreate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("inventories.write")),
):
    inv = PhysicalInventory(warehouse_id=payload.warehouse_id, status="open",
                            started_at=datetime.utcnow(), notes=payload.notes)
    db.add(inv); db.flush()

    # Snapshot théorique des StockItem de l'entrepôt
    stocks = db.scalars(select(StockItem).where(StockItem.warehouse_id == payload.warehouse_id)).all()
    for s in stocks:
        db.add(PhysicalInventoryLine(
            inventory_id=inv.id, location_id=s.location_id,
            item_type=s.item_type, item_id=s.item_id, batch_id=s.batch_id,
            theoretical_qty=s.quantity, counted_qty=None, variance=None,
        ))
    db.flush()
    log_action(db, user, "inventories.create", "physical_inventory", str(inv.id),
               {"warehouse_id": str(payload.warehouse_id), "lines": len(stocks)})
    return inv


@router.patch("/lines/{line_id}", status_code=200)
def count_line(
    line_id: uuid.UUID, payload: InventoryLineUpdate, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("inventories.write")),
):
    line = db.get(PhysicalInventoryLine, line_id)
    if not line:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Ligne introuvable")
    inv = db.get(PhysicalInventory, line.inventory_id)
    if not inv or inv.status not in ("open", "counting"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Inventaire non modifiable")
    line.counted_qty = payload.counted_qty
    line.variance = float(payload.counted_qty) - float(line.theoretical_qty)
    inv.status = "counting"
    return {"line_id": str(line.id), "variance": line.variance}


@router.post("/{inv_id}/validate", response_model=InventoryOut)
def validate_inventory(
    inv_id: uuid.UUID, db: Session = Depends(tenant_db),
    user: User = Depends(require_permission("inventories.validate")),
):
    inv = db.get(PhysicalInventory, inv_id)
    if not inv or inv.deleted_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Inventaire introuvable")
    if inv.status not in ("open", "counting"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Statut {inv.status} incompatible")

    lines = db.scalars(
        select(PhysicalInventoryLine).where(PhysicalInventoryLine.inventory_id == inv.id)
    ).all()

    # Vérifie les écarts > seuil
    big_variances = []
    for line in lines:
        if line.counted_qty is None:
            continue
        variance = float(line.variance or 0)
        if abs(variance) > max(VARIANCE_THRESHOLD * float(line.theoretical_qty), 0.001):
            big_variances.append(line)

    if big_variances and "admin" not in (user.roles or []):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"{len(big_variances)} écart(s) > {VARIANCE_THRESHOLD*100}% : validation superviseur requise",
        )

    # Applique les mouvements "adjust" pour les écarts
    for line in lines:
        if line.counted_qty is None:
            continue
        variance = float(line.counted_qty) - float(line.theoretical_qty)
        if abs(variance) < 1e-6:
            continue
        stock_service.apply_movement(
            db, user.tenant_id,
            warehouse_id=inv.warehouse_id, location_id=line.location_id,
            item_type=line.item_type, item_id=line.item_id, batch_id=line.batch_id,
            movement_type="adjust", quantity=variance,
            reference_type="physical_inventory", reference_id=inv.id,
            reason="Ajustement inventaire", performed_by=user.id,
        )

    inv.status = "validated"
    inv.validated_at = datetime.utcnow()
    inv.validated_by = user.id
    log_action(db, user, "inventories.validate", "physical_inventory", str(inv.id),
               {"lines": len(lines), "big_variances": len(big_variances)})
    return inv
