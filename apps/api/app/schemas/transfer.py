import uuid

from pydantic import BaseModel, ConfigDict, Field


class TransferLineIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float = Field(gt=0)


class TransferCreate(BaseModel):
    type: str = Field(pattern="^(internal|inter_facility)$")
    from_warehouse_id: uuid.UUID
    to_warehouse_id: uuid.UUID
    notes: str | None = None
    lines: list[TransferLineIn] = Field(min_length=1)


class TransferLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float
    quantity_received: float


class TransferOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    type: str
    from_warehouse_id: uuid.UUID
    to_warehouse_id: uuid.UUID
    status: str
    shipped_at: object | None
    received_at: object | None
    notes: str | None
    lines: list[TransferLineOut]
