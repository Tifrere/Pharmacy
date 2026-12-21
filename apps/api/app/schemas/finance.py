import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.finance import EXPENSE_CATEGORIES
from app.services.expense_service import OLD_CATEGORY

# Codes du module Dépenses, et anciens codes de Finance (convertis à l'enregistrement)
CATEGORY_PATTERN = "^(" + "|".join(sorted(set(EXPENSE_CATEGORIES) | set(OLD_CATEGORY))) + ")$"


class RegisterCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class RegisterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    is_open: bool


class SessionOpen(BaseModel):
    register_id: uuid.UUID
    warehouse_id: uuid.UUID | None = None
    opening_float: float = Field(ge=0)


class SessionClose(BaseModel):
    counted_cash: float = Field(ge=0)
    notes: str | None = Field(None, max_length=500)


class MovementIn(BaseModel):
    direction: str = Field(pattern="^(in|out)$")
    amount: float = Field(gt=0)
    reason: str = Field(min_length=2, max_length=255)


class MovementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    direction: str
    amount: float
    reason: str
    expense_id: uuid.UUID | None
    created_at: datetime


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    register_id: uuid.UUID
    register_name: str | None = None
    warehouse_id: uuid.UUID | None
    status: str
    opened_by: uuid.UUID | None
    opened_by_name: str | None = None
    opened_at: datetime
    opening_float: float
    closed_at: datetime | None
    expected_cash: float | None
    counted_cash: float | None
    difference: float | None
    notes: str | None
    summary: dict | None = None


class ExpenseCreate(BaseModel):
    expense_date: date
    category: str = Field(pattern=CATEGORY_PATTERN)
    description: str = Field(min_length=2, max_length=255)
    amount: float = Field(gt=0)
    payment_method: str = Field(pattern="^(cash|bank|mobile|moncash|natcash|card|check)$")
    supplier_id: uuid.UUID | None = None
    cash_session_id: uuid.UUID | None = None
    warehouse_id: uuid.UUID | None = None
    reference: str | None = Field(None, max_length=128)


class ExpenseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    expense_date: date
    category: str
    description: str
    amount: float
    payment_method: str
    supplier_id: uuid.UUID | None
    cash_session_id: uuid.UUID | None
    warehouse_id: uuid.UUID | None = None
    reference: str | None
    created_at: datetime
    number: str | None = None
    status: str = "validated"
    paid_amount: float = 0
