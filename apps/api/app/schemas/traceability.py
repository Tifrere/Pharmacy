import uuid
from datetime import date

from pydantic import BaseModel


class SupplierLot(BaseModel):
    batch_id: uuid.UUID
    lot_number: str
    expiry_date: date
    status: str
    unit_cost: float | None
    quantity_on_hand: float
    purchase_order_number: str | None
    received_at: date | None


class ItemSupplierGroup(BaseModel):
    supplier_id: uuid.UUID | None
    supplier_name: str | None
    lots_count: int
    quantity_on_hand: float
    last_received_at: date | None
    lots: list[SupplierLot]
