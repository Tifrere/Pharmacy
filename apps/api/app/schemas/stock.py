import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class StockMovementCreate(BaseModel):
    warehouse_id: uuid.UUID
    location_id: uuid.UUID
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    batch_id: uuid.UUID
    movement_type: str = Field(pattern="^(in|out|adjust|return|disposal)$")
    quantity: float
    reference_type: str | None = None
    reference_id: uuid.UUID | None = None
    reason: str | None = None


class StockMovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    warehouse_id: uuid.UUID
    location_id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    movement_type: str
    quantity: float
    reference_type: str | None
    reference_id: uuid.UUID | None
    reason: str | None
    performed_by: uuid.UUID | None
    performed_at: datetime


class StockItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    warehouse_id: uuid.UUID
    location_id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float
    reserved_quantity: float
    reorder_level: float | None
