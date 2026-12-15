import uuid
from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class PriceListCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    valid_from: date | None = None
    valid_to: date | None = None
    is_active: bool = True


class PriceListItemIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    price: float = Field(ge=0)
    margin_pct: float = 0
    tax_rate: float = 0


class PriceListOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    is_active: bool


class PromotionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    discount_type: str = Field(pattern="^(percent|amount)$")
    discount_value: float = Field(gt=0)
    valid_from: date | None = None
    valid_to: date | None = None
    is_active: bool = True


class PromotionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    item_type: str
    item_id: uuid.UUID
    discount_type: str
    discount_value: float
    is_active: bool


class PriceListUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    valid_from: date | None = None
    valid_to: date | None = None
    is_active: bool | None = None


class PriceListDetail(BaseModel):
    id: uuid.UUID
    name: str
    valid_from: date | None
    valid_to: date | None
    is_active: bool
    item_count: int
    is_valid_today: bool


class CoefficientIn(BaseModel):
    coefficient: float = Field(gt=1, le=10)
    item_type: str | None = Field(None, pattern="^(medication|product)$")
    only_missing: bool = True
    rounding: float = Field(5, ge=0, le=1000)


class PromotionUpdate(BaseModel):
    is_active: bool
