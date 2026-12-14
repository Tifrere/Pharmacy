export type Currency = "HTG" | "USD";
export type Lang = "fr" | "ht";
export type Metric = "revenue" | "tickets" | "margin_pct";

export type ExchangeRate = {
  base: string;
  quote: string;
  htg_per_usd: number;
  rate_date: string | null;
  source: string;
  is_today: boolean;
};

export type AlertKey =
  | "expired"
  | "controlled_without_witness"
  | "out_of_stock"
  | "expiring_soon"
  | "prescriptions_to_process"
  | "pending_orders";

export type Overview = {
  generated_at: string;
  timezone: string;
  currency: ExchangeRate;
  period: { days: number; from: string; to: string };
  warehouse_id: string | null;
  kpis: {
    sales_today: number;
    sales_today_delta_pct: number | null;
    tickets_today: number;
    avg_basket_today: number;
    sales_period: number;
    sales_period_delta_pct: number | null;
    gross_margin_pct: number | null;
    stock_value: number;
    active_products: number;
    prescriptions_today: number;
    stockouts: number;
    controlled_out_today: number;
  };
  alerts: { key: AlertKey; level: "critical" | "high" | "medium" | "info"; count: number; href: string }[];
  sales_series: {
    date: string;
    revenue: number;
    tickets: number;
    net_revenue: number;
    cost: number;
    margin_pct: number | null;
  }[];
  hourly_today: { hour: number; revenue: number; tickets: number }[];
  top_products: {
    item_type: string;
    item_id: string;
    name: string;
    is_controlled: boolean;
    quantity: number;
    revenue: number;
  }[];
  payment_mix: { method: string; amount: number }[];
  expiring_batches: {
    batch_id: string;
    lot_number: string;
    name: string;
    expiry_date: string;
    days_left: number;
    quantity: number;
    value: number;
  }[];
  warehouses: {
    id: string;
    code: string;
    name: string;
    type: string;
    stock_value: number;
    stockouts: number;
    revenue_period: number;
  }[];
  prescriptions: { received_today: number; to_process: number; by_status: Record<string, number> };
  purchase_orders: { total: number; by_status: Record<string, number> };
};
