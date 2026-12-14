"""Couche unique d'écriture du stock.

Règles :
- Toute écriture passe par apply_movement() qui crée un StockMovement et met à jour StockItem.
- Verrouillage pessimiste (SELECT ... FOR UPDATE) sur StockItem.
- Les mouvements sortants vérifient quantity >= quantité disponible.
- Les mouvements sont signés : + pour in/transfer_in/return, - pour out/transfer_out/disposal.
"""
import uuid
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.batch import Batch
from app.models.stock import StockItem, StockMovement

OUTBOUND_TYPES = {"out", "transfer_out", "disposal"}
INBOUND_TYPES = {"in", "transfer_in", "return"}
ADJUST_TYPES = {"adjust"}


def _signed(movement_type: str, quantity: float) -> float:
    if movement_type in OUTBOUND_TYPES:
        return -abs(quantity)
    if movement_type in INBOUND_TYPES:
        return abs(quantity)
    if movement_type in ADJUST_TYPES:
        return quantity  # ajustement : signé tel quel (positif ou négatif)
    raise ValueError(f"Type de mouvement inconnu: {movement_type}")


def get_or_create_stock_item(
    db: Session, tenant_id, warehouse_id, location_id, item_type, item_id, batch_id,
    reorder_level: float | None = None,
) -> StockItem:
    stmt = (
        select(StockItem)
        .where(
            StockItem.tenant_id == tenant_id,
            StockItem.warehouse_id == warehouse_id,
            StockItem.location_id == location_id,
            StockItem.item_type == item_type,
            StockItem.item_id == item_id,
            StockItem.batch_id == batch_id,
        )
        .with_for_update()
    )
    item = db.scalar(stmt)
    if item:
        return item
    item = StockItem(
        tenant_id=tenant_id, warehouse_id=warehouse_id, location_id=location_id,
        item_type=item_type, item_id=item_id, batch_id=batch_id,
        quantity=0, reserved_quantity=0, reorder_level=reorder_level,
    )
    db.add(item)
    db.flush()
    return item


def apply_movement(
    db: Session, tenant_id, *,
    warehouse_id, location_id, item_type, item_id, batch_id,
    movement_type: str, quantity: float,
    reference_type: str | None = None,
    reference_id: uuid.UUID | None = None,
    reason: str | None = None,
    performed_by: uuid.UUID | None = None,
) -> StockItem:
    """Applique un mouvement atomique. Verrouille la ligne StockItem."""
    if quantity == 0:
        raise ValueError("Quantité nulle interdite")

    # Vérifie que le lot n'est pas expiré / rappelé pour une sortie
    batch = db.get(Batch, batch_id)
    if not batch:
        raise ValueError("Lot inconnu")
    if movement_type in OUTBOUND_TYPES:
        if batch.status == "recalled":
            raise ValueError("Lot rappelé : sortie interdite")
        if batch.status == "expired" or batch.expiry_date < date.today():
            raise ValueError("Lot expiré : sortie interdite")

    item = get_or_create_stock_item(
        db, tenant_id, warehouse_id, location_id, item_type, item_id, batch_id
    )
    signed = float(_signed(movement_type, quantity))  # Decimal (payload) → float
    new_qty = float(item.quantity) + signed
    if new_qty < 0:
        raise ValueError(
            f"Stock insuffisant : {float(item.quantity)} disponible(s), {abs(signed)} demandé(s)"
        )
    item.quantity = new_qty

    db.add(StockMovement(
        tenant_id=tenant_id,
        warehouse_id=warehouse_id, location_id=location_id,
        item_type=item_type, item_id=item_id, batch_id=batch_id,
        movement_type=movement_type, quantity=signed,
        reference_type=reference_type, reference_id=reference_id,
        reason=reason, performed_by=performed_by,
        performed_at=datetime.utcnow(),
    ))
    db.flush()
    return item


def reserve_stock(db: Session, stock_item_id, quantity: float) -> StockItem:
    """Réserve du stock (ex. ordonnance validée en attente de délivrance)."""
    item = db.scalar(select(StockItem).where(StockItem.id == stock_item_id).with_for_update())
    if not item:
        raise ValueError("StockItem inconnu")
    available = float(item.quantity) - float(item.reserved_quantity)
    if available < quantity:
        raise ValueError("Stock insuffisant pour réserver")
    item.reserved_quantity = float(item.reserved_quantity) + quantity
    db.flush()
    return item


def release_reservation(db: Session, stock_item_id, quantity: float) -> StockItem:
    item = db.scalar(select(StockItem).where(StockItem.id == stock_item_id).with_for_update())
    if not item:
        raise ValueError("StockItem inconnu")
    item.reserved_quantity = max(0.0, float(item.reserved_quantity) - quantity)
    db.flush()
    return item
