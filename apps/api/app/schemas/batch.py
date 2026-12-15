import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class BatchCreate(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    lot_number: str = Field(min_length=1, max_length=64)
    expiry_date: date
    manufacture_date: date | None = None
    supplier_id: uuid.UUID | None = None
    unit_cost: float | None = None


class BatchUpdate(BaseModel):
    expiry_date: date | None = None
    supplier_id: uuid.UUID | None = None
    manufacture_date: date | None = None
    unit_cost: float | None = None
    status: str | None = None


class BatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    lot_number: str
    expiry_date: date
    manufacture_date: date | None
    supplier_id: uuid.UUID | None
    unit_cost: float | None
    status: str


class BatchListOut(BatchOut):
    """Lot enrichi pour la traçabilité : article, distributeur et commande d'origine."""
    item_name: str | None = None
    supplier_name: str | None = None
    purchase_order_number: str | None = None
    received_at: date | None = None
