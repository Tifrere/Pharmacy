import uuid

from pydantic import BaseModel, ConfigDict, Field


class WarehouseBase(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    type: str = "main"
    address: str | None = None
    is_active: bool = True


class WarehouseCreate(WarehouseBase): pass
class WarehouseUpdate(BaseModel):
    code: str | None = None
    name: str | None = None
    type: str | None = None
    address: str | None = None
    is_active: bool | None = None

class WarehouseOut(WarehouseBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class ZoneBase(BaseModel):
    warehouse_id: uuid.UUID
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    kind: str = "ambiant"
    is_blocked: bool = False

class ZoneCreate(ZoneBase): pass
class ZoneOut(ZoneBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class LocationBase(BaseModel):
    zone_id: uuid.UUID
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    barcode: str | None = None
    is_blocked: bool = False

class LocationCreate(LocationBase): pass
class LocationOut(LocationBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
