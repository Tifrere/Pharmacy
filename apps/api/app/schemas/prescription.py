import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class PrescriptionLineIn(BaseModel):
    medication_id: uuid.UUID
    dosage: str | None = None
    duration: str | None = None
    quantity_prescribed: float = Field(gt=0)
    substitution_allowed: bool = True


class PrescriptionCreate(BaseModel):
    patient_id: uuid.UUID
    prescriber_name: str | None = None
    prescriber_id: str | None = None
    issued_date: date
    source: str = Field(default="paper", pattern="^(paper|scan|e_prescription|hospital)$")
    document_url: str | None = None
    notes: str | None = None
    lines: list[PrescriptionLineIn] = Field(min_length=1)


class PrescriptionLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    medication_id: uuid.UUID
    dosage: str | None
    duration: str | None
    quantity_prescribed: float
    quantity_dispensed: float
    substitution_allowed: bool


class PrescriptionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    patient_id: uuid.UUID
    prescriber_name: str | None
    prescriber_id: str | None
    issued_date: date
    source: str
    status: str
    document_url: str | None
    notes: str | None
    lines: list[PrescriptionLineOut]
