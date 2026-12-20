import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PosLineIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    quantity: float = Field(gt=0)
    batch_id: uuid.UUID | None = None


class PosPaymentIn(BaseModel):
    method: str = Field(pattern="^(cash|card|mobile|insurance)$")
    amount: float = Field(gt=0)
    reference: str | None = Field(None, max_length=128)
    provider: str | None = Field(None, pattern="^(moncash|natcash)$")
    mobile_payment_id: uuid.UUID | None = None   # paiement confirmé par l'opérateur (MonCash / NatCash)


class PosSaleCreate(BaseModel):
    warehouse_id: uuid.UUID
    facility_id: uuid.UUID | None = None
    patient_id: uuid.UUID | None = None
    customer_id: uuid.UUID | None = None
    lines: list[PosLineIn] = Field(min_length=1)
    payments: list[PosPaymentIn] | None = None
    discount: float = 0
    override_safety: bool = False
    override_reason: str | None = None
    offline_created: bool = False
    sync_id: uuid.UUID | None = None
    cash_session_id: uuid.UUID | None = None


class PosSaleLineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float
    unit_price: float
    tax_rate: float
    line_total: float


class PosPaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    method: str
    amount: float
    reference: str | None
    provider: str | None = None
    paid_at: datetime


class PosSaleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    sale_number: str
    warehouse_id: uuid.UUID
    cashier_id: uuid.UUID | None
    patient_id: uuid.UUID | None
    customer_id: uuid.UUID | None
    sold_at: datetime
    subtotal: float
    taxes: float
    discount: float
    total: float
    status: str
    offline_created: bool
    sync_id: uuid.UUID | None
    cash_session_id: uuid.UUID | None = None
    synced_at: datetime | None = None
    sync_warnings: list[str] = []
    lines: list[PosSaleLineOut]
    payments: list[PosPaymentOut]


# ---------------------------------------------------------------- caisse hors ligne

class OfflineLineIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    quantity: float = Field(gt=0)
    unit_price: float = Field(ge=0)       # prix affiché hors ligne, payé par le client
    tax_rate: float = Field(0, ge=0, le=100)
    discount: float = Field(0, ge=0)      # promotion appliquée hors ligne (montant de la ligne)


class OfflineSaleIn(BaseModel):
    sync_id: uuid.UUID
    sale_number: str = Field(pattern=r"^[A-Z0-9-]{6,32}$")
    sold_at: datetime
    warehouse_id: uuid.UUID
    cash_session_id: uuid.UUID | None = None
    lines: list[OfflineLineIn] = Field(min_length=1, max_length=200)
    payments: list[PosPaymentIn] = Field(min_length=1, max_length=5)
    discount: float = Field(0, ge=0)


class SyncIn(BaseModel):
    sales: list[OfflineSaleIn] = Field(max_length=500)
