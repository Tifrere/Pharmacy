from datetime import date

from pydantic import BaseModel, Field


class ExchangeRateIn(BaseModel):
    htg_per_usd: float = Field(gt=0, lt=10000, description="Nombre de gourdes pour 1 USD")
    rate_date: date | None = Field(default=None, description="Par défaut : aujourd'hui (heure d'Haïti)")
    source: str = Field(default="manuel", max_length=64, description="Ex. BRH, banque, manuel")


class ExchangeRateOut(BaseModel):
    base: str
    quote: str
    htg_per_usd: float
    rate_date: str | None
    source: str
    is_today: bool


class Kpis(BaseModel):
    sales_today: float
    sales_today_delta_pct: float | None
    tickets_today: int
    avg_basket_today: float
    sales_period: float
    sales_period_delta_pct: float | None
    gross_margin_pct: float | None
    stock_value: float
    active_products: int
    prescriptions_today: int
    stockouts: int
    controlled_out_today: int


class Alert(BaseModel):
    key: str
    level: str
    count: int
    href: str


class SeriesPoint(BaseModel):
    date: str
    revenue: float
    tickets: int
    net_revenue: float
    cost: float
    margin_pct: float | None


class HourPoint(BaseModel):
    hour: int
    revenue: float
    tickets: int


class TopProduct(BaseModel):
    item_type: str
    item_id: str
    name: str
    is_controlled: bool
    quantity: float
    revenue: float


class PaymentShare(BaseModel):
    method: str
    amount: float


class ExpiringBatch(BaseModel):
    batch_id: str
    lot_number: str
    item_type: str
    item_id: str
    name: str
    expiry_date: str
    days_left: int
    quantity: float
    value: float


class WarehouseSummary(BaseModel):
    id: str
    code: str
    name: str
    type: str
    stock_value: float
    stockouts: int
    revenue_period: float


class PrescriptionSummary(BaseModel):
    received_today: int
    to_process: int
    by_status: dict[str, int]


class PurchaseOrderSummary(BaseModel):
    total: int
    by_status: dict[str, int]


class Period(BaseModel):
    days: int
    from_: str = Field(alias="from")
    to: str

    model_config = {"populate_by_name": True}


class DashboardOverview(BaseModel):
    generated_at: str
    timezone: str
    currency: ExchangeRateOut
    period: Period
    warehouse_id: str | None
    kpis: Kpis
    alerts: list[Alert]
    sales_series: list[SeriesPoint]
    hourly_today: list[HourPoint]
    top_products: list[TopProduct]
    payment_mix: list[PaymentShare]
    expiring_batches: list[ExpiringBatch]
    warehouses: list[WarehouseSummary]
    prescriptions: PrescriptionSummary
    purchase_orders: PurchaseOrderSummary
