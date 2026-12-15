import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.medication import SupplierRef


class ProductBase(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    category: str | None = None
    brand: str | None = None
    barcode: str | None = None
    default_tax_rate: float = 0
    is_active: bool = True
    default_supplier_id: uuid.UUID | None = None


class ProductCreate(ProductBase):
    pass


class ProductUpdate(BaseModel):
    sku: str | None = None
    name: str | None = None
    category: str | None = None
    brand: str | None = None
    barcode: str | None = None
    default_tax_rate: float | None = None
    is_active: bool | None = None
    default_supplier_id: uuid.UUID | None = None


class ProductOut(ProductBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class ProductListOut(ProductOut):
    """Produit + distributeurs déduits de ses lots."""
    suppliers: list[SupplierRef] = []
    default_supplier: SupplierRef | None = None
    price: float | None = None          # prix public appliqué aujourd'hui (HTG, hors taxes)
    promo_price: float | None = None    # prix après promotion en cours
