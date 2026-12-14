from pydantic import BaseModel


class StockoutLine(BaseModel):
    item_type: str
    item_id: str
    code: str | None
    name: str | None
    warehouse_id: str
    warehouse_name: str | None
    quantity: float
    reorder_level: float
    shortfall: float           # reorder_level - quantity
    suggested_order_qty: float # arrondi, configurable plus tard


class StockoutReport(BaseModel):
    generated_at: str
    warehouse_id: str | None
    total_lines: int
    lines: list[StockoutLine]


class ExpiringLine(BaseModel):
    batch_id: str
    lot_number: str
    item_type: str
    item_id: str
    code: str | None
    name: str | None
    expiry_date: str
    days_to_expiry: int
    quantity_remaining: float
    bucket: str  # expired|j0_j7|j8_j30|j31_j90
    value_at_cost: float | None


class ExpiringReport(BaseModel):
    generated_at: str
    horizon_days: int
    total_lines: int
    total_quantity: float
    total_value: float
    lines: list[ExpiringLine]
