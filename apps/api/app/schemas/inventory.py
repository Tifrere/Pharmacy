import uuid

from pydantic import BaseModel, ConfigDict


class InventoryCreate(BaseModel):
    warehouse_id: uuid.UUID
    notes: str | None = None


class InventoryLineUpdate(BaseModel):
    counted_qty: float


class InventoryLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    location_id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    theoretical_qty: float
    counted_qty: float | None
    variance: float | None


class InventoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    warehouse_id: uuid.UUID
    status: str
    notes: str | None
    lines: list[InventoryLineOut]
