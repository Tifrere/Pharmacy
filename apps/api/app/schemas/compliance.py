import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.compliance import CATEGORIES

CAT = "^(" + "|".join(CATEGORIES) + ")$"


class SubstanceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    aliases: list[str]
    category: str
    source: str
    reference: str | None
    to_verify: bool
    is_active: bool
    reason: str | None
    created_at: datetime
    medications: list[str] = []


class SubstanceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    category: str = Field(pattern=CAT)
    aliases: list[str] = []
    reason: str = Field(min_length=3, max_length=500)
    source: str = Field("local", pattern="^(local|dpm_mt)$")
    reference: str | None = Field(None, max_length=255)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    action: str
    reason: str | None
    details: dict
    at: datetime
    user_name: str | None = None
    substance_name: str | None = None


class AdjustmentIn(BaseModel):
    medication_id: uuid.UUID
    batch_id: uuid.UUID
    direction: str = Field(pattern="^(in|out)$")
    quantity: float = Field(gt=0)
    reason: str = Field(min_length=3, max_length=300)
    witness_id: uuid.UUID
