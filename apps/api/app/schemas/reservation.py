import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ReserveLineIn(BaseModel):
    item_type: str = Field(pattern="^(medication|product)$")
    item_id: uuid.UUID
    quantity: float = Field(gt=0)
    # Optionnel : forcer un lot précis. Sinon FEFO choisit.
    batch_id: uuid.UUID | None = None


class ReserveRequest(BaseModel):
    warehouse_id: uuid.UUID
    reference_type: str = Field(default="manual", pattern="^(prescription|pos|transfer|manual)$")
    reference_id: uuid.UUID | None = None
    ttl_hours: int = Field(default=72, ge=1, le=720)
    reason: str | None = None
    lines: list[ReserveLineIn] = Field(min_length=1)


class ReservationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    stock_item_id: uuid.UUID
    warehouse_id: uuid.UUID
    location_id: uuid.UUID
    item_type: str
    item_id: uuid.UUID
    batch_id: uuid.UUID
    quantity: float
    status: str
    reference_type: str | None
    reference_id: uuid.UUID | None
    reason: str | None
    reserved_by: uuid.UUID | None
    reserved_at: datetime
    expires_at: datetime | None
    resolved_at: datetime | None


class ReserveResponse(BaseModel):
    reservations: list[ReservationOut]
    total_quantity: float


class ReleaseRequest(BaseModel):
    reservation_id: uuid.UUID | None = None
    reference_type: str | None = None
    reference_id: uuid.UUID | None = None
    reason: str | None = None


class ConsumeRequest(BaseModel):
    reservation_id: uuid.UUID
    moved_by: uuid.UUID | None = None


class ReferenceReservationsOut(BaseModel):
    """Toutes les réservations d'une référence métier (ordonnance, PO, transfert…)."""
    reference_type: str
    reference_id: uuid.UUID
    total_active_quantity: float
    total_reservations: int
    reservations: list[ReservationOut]
    # agrégat par (item_type, item_id) pour affichage compact
    by_item: list[dict]


class ReservationAggregate(BaseModel):
    item_type: str
    item_id: uuid.UUID
    total_quantity_active: float
    total_quantity_consumed: float
    total_quantity_released: float
    total_quantity_expired: float
    reservations_count: int


class ConsumeByReferenceRequest(BaseModel):
    reference_type: str = Field(pattern="^(prescription|pos|transfer|manual)$")
    reference_id: uuid.UUID
    moved_by: uuid.UUID | None = None


class ConsumeByReferenceOut(BaseModel):
    consumed: int
    total_quantity: float
    reservation_ids: list[uuid.UUID]
