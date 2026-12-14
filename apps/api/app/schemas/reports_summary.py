from pydantic import BaseModel


class SummaryKPI(BaseModel):
    stock_value: float
    active_products: int
    stockouts_count: int
    expiring_soon_count: int
    expired_count: int
    expiring_value_at_cost: float
    stockout_shortfall_total: float


class ReportsSummary(BaseModel):
    generated_at: str
    horizon_days: int
    kpi: SummaryKPI
    stockouts: list[dict]     # mêmes lignes que StockoutReport.lines
    expiring: list[dict]      # mêmes lignes que ExpiringReport.lines
