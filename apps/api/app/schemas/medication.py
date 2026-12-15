import uuid

from pydantic import BaseModel, ConfigDict, Field


class MedicationBase(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    dci: str | None = None
    form: str | None = None
    strength: str | None = None
    atc_code: str | None = None
    barcode: str | None = None
    is_controlled: bool = False
    requires_prescription: bool = False
    default_tax_rate: float = 0
    is_active: bool = True
    default_supplier_id: uuid.UUID | None = None


class MedicationCreate(MedicationBase):
    pass


class MedicationUpdate(BaseModel):
    code: str | None = None
    name: str | None = None
    dci: str | None = None
    form: str | None = None
    strength: str | None = None
    atc_code: str | None = None
    barcode: str | None = None
    is_controlled: bool | None = None
    requires_prescription: bool | None = None
    default_tax_rate: float | None = None
    is_active: bool | None = None
    default_supplier_id: uuid.UUID | None = None


class MedicationOut(MedicationBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class SupplierRef(BaseModel):
    id: uuid.UUID
    name: str


class MedicationListOut(MedicationOut):
    """Médicament + distributeurs déduits de ses lots + fournisseur habituel."""
    suppliers: list[SupplierRef] = []
    default_supplier: SupplierRef | None = None
    price: float | None = None          # prix public appliqué aujourd'hui (HTG, hors taxes)
    promo_price: float | None = None    # prix après promotion en cours
