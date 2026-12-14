import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class DispensingLineIn(BaseModel):
    medication_id: uuid.UUID
    quantity: float = Field(gt=0)


class DispensingCreate(BaseModel):
    prescription_id: uuid.UUID
    warehouse_id: uuid.UUID
    insurance_covered: float = 0
    override_safety: bool = False
    override_reason: str | None = None


class DispensingLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float
    unit_price: float
    lot_number: str | None
    expiry_date: date | None
    controlled_flag: bool


class DispensingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    prescription_id: uuid.UUID | None
    patient_id: uuid.UUID | None
    dispensed_by: uuid.UUID | None
    dispensed_at: datetime
    total_amount: float
    insurance_covered: float
    patient_paid: float
    notes: str | None
    lines: list[DispensingLineOut]
