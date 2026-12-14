import uuid

from pydantic import BaseModel, ConfigDict, Field


class AllergyCreate(BaseModel):
    patient_id: uuid.UUID
    allergen: str = Field(min_length=1, max_length=200)
    reaction: str | None = None
    severity: str = Field(default="moderate", pattern="^(mild|moderate|severe|fatal)$")


class AllergyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    patient_id: uuid.UUID
    allergen: str
    reaction: str | None
    severity: str


class InteractionCreate(BaseModel):
    medication_a_id: uuid.UUID
    medication_b_id: uuid.UUID
    severity: str = Field(pattern="^(mild|moderate|severe|contraindicated)$")
    description: str | None = None
    source: str | None = None


class InteractionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    medication_a_id: uuid.UUID
    medication_b_id: uuid.UUID
    severity: str
    description: str | None
    source: str | None


class SafetyCheckOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    check_type: str
    result: str
    details: dict
    acknowledged_by: uuid.UUID | None
    acknowledged_at: object | None
    note: str | None
