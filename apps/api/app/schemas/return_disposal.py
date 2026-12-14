import uuid

from pydantic import BaseModel, ConfigDict, Field


class ReturnLineIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float = Field(gt=0)
    disposition: str = Field(default="quarantine", pattern="^(restock|quarantine|dispose)$")


class ReturnCreate(BaseModel):
    source_type: str = Field(default="manual", pattern="^(sale|dispensing|manual)$")
    source_id: uuid.UUID | None = None
    reason: str = Field(min_length=1, max_length=64)
    notes: str | None = None
    lines: list[ReturnLineIn] = Field(min_length=1)


class ReturnOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    source_type: str
    reason: str
    status: str
    notes: str | None


class DisposalCreate(BaseModel):
    batch_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity: float = Field(gt=0)
    reason: str
    method: str
    witness_by: uuid.UUID


class DisposalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    batch_id: uuid.UUID
    warehouse_id: uuid.UUID
    quantity: float
    reason: str
    method: str
    disposed_at: object
    witness_by: uuid.UUID | None
