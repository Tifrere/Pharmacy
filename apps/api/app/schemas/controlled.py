import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ControlledRegisterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    medication_id: uuid.UUID
    batch_id: uuid.UUID
    direction: str
    quantity: float
    prescription_id: uuid.UUID | None
    patient_id: uuid.UUID | None
    dispensing_id: uuid.UUID | None
    performed_by: uuid.UUID | None
    witness_by: uuid.UUID | None
    performed_at: datetime
    notes: str | None
