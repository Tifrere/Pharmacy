import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class PatientBase(BaseModel):
    first_name: str = Field(min_length=1, max_length=120)
    last_name: str = Field(min_length=1, max_length=120)
    dob: date | None = None
    gender: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    insurance_id: str | None = None
    external_id: str | None = None
    consent_flags: dict = Field(default_factory=dict)


class PatientCreate(PatientBase):
    pass


class PatientUpdate(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    dob: date | None = None
    gender: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    insurance_id: str | None = None
    external_id: str | None = None
    consent_flags: dict | None = None


class PatientOut(PatientBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
