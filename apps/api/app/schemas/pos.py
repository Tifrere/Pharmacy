import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PosLineIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    quantity: float = Field(gt=0)
    batch_id: uuid.UUID | None = None


class PosPaymentIn(BaseModel):
    method: str = Field(pattern="^(cash|card|mobile|insurance)$")
    amount: float = Field(gt=0)
    reference: str | None = None


class PosSaleCreate(BaseModel):
    warehouse_id: uuid.UUID
    facility_id: uuid.UUID | None = None
    patient_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    lines: list[PosLineIn] = Field(min_length=1)
    payments: list[PosPaymentIn] | None = None
    discount: float = 0
    override_safety: bool = False
    override_reason: str | None = None
    offline_created: bool = False
    sync_id: uuid.UUID | None = None
    cash_session_id: uuid.UUID | None = None


class PosSaleLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float
    unit_price: float
    tax_rate: float
    line_total: float


class PosPaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    method: str
    amount: float
    reference: str | None
    paid_at: datetime


class PosSaleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    sale_number: str
    warehouse_id: uuid.UUID
    cashier_id: uuid.UUID | None
    patient_id: uuid.UUID | None
    customer_id: uuid.UUID | None
    sold_at: datetime
    subtotal: float
    taxes: float
    discount: float
    total: float
    status: str
    offline_created: bool
    sync_id: uuid.UUID | None
    cash_session_id: uuid.UUID | None = None
    lines: list[PosSaleLineOut]
    payments: list[PosPaymentOut]
