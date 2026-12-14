import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AdverseEventCreate(BaseModel):
    patient_id: uuid.UUID | None = None
    medication_id: uuid.UUID | None = None
    batch_id: uuid.UUID | None = None
    description: str = Field(min_length=10, max_length=2000)
    severity: str = Field(pattern="^(mild|moderate|severe|fatal)$")
    status: str = Field(default="draft", pattern="^(draft|submitted|acknowledged|closed)$")


class AdverseEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    patient_id: uuid.UUID | None
    medication_id: uuid.UUID | None
    batch_id: uuid.UUID | None
    description: str
    severity: str
    reported_at: datetime
    reported_by: uuid.UUID | None
    status: str
    regulatory_ref: str | None
