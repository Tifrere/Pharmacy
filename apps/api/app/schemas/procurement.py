import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class PurchaseOrderLineIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    quantity_ordered: float = Field(gt=0)
    unit_cost: float = Field(gt=0)
    tax_rate: float = 0


class PurchaseOrderCreate(BaseModel):
    supplier_id: uuid.UUID
    expected_date: date | None = None
    notes: str | None = None
    lines: list[PurchaseOrderLineIn] = Field(min_length=1)


class PurchaseOrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    supplier_id: uuid.UUID
    order_number: str
    status: str
    order_date: date
    expected_date: date | None
    total_amount: float


class GoodsReceiptLineIn(BaseModel):
    purchase_order_line_id: uuid.UUID
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    lot_number: str = Field(min_length=1, max_length=64)
    expiry_date: date
    quantity_received: float = Field(gt=0)
    unit_cost: float = Field(gt=0)


class GoodsReceiptCreate(BaseModel):
    warehouse_id: uuid.UUID
    location_id: uuid.UUID
    received_at: date
    notes: str | None = None
    lines: list[GoodsReceiptLineIn] = Field(min_length=1)
