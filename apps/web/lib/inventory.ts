/** Types and labels for stock tracking and the AI Inventory Assistant (services/api/stock.py, inventory_data.py). */

export type StockStatus = 'not_recorded' | 'out' | 'low' | 'ok';

export const STOCK_STATUS: Record<StockStatus, { label: string; className: string }> = {
  not_recorded: { label: 'Not counted', className: 'bg-slate-100 text-slate-700' },
  out: { label: 'Out', className: 'bg-[#C8321E]/12 text-[#9E2414]' },
  low: { label: 'Low', className: 'bg-[#F2B705]/25 text-[#6B4E00]' },
  ok: { label: 'In stock', className: 'bg-[#1baf7a]/12 text-[#0E6B48]' },
};

export type Movement = {
  id: number; type: 'count' | 'received' | 'adjustment' | 'sale' | 'return'; label: string; change: number; quantity_after: number;
  reason: string | null; reference: string | null; bill_id: number | null; return_request_id: number | null; by: string | null; created_at: string;
};

export const MOVEMENT_TONE = (change: number) => (change > 0 ? 'text-[#0E6B48]' : change < 0 ? 'text-[#9E2414]' : 'text-[#17261F]/60');

export type Risk = 'critical' | 'high' | 'medium' | 'low';
export const RISK: Record<Risk, { label: string; className: string }> = {
  critical: { label: 'Critical', className: 'bg-[#C8321E] text-white' },
  high: { label: 'High', className: 'bg-[#C8321E]/12 text-[#9E2414]' },
  medium: { label: 'Medium', className: 'bg-[#F2B705]/25 text-[#6B4E00]' },
  low: { label: 'Low', className: 'bg-[#1baf7a]/12 text-[#0E6B48]' },
};

export type Confidence = 'high' | 'medium' | 'low' | 'insufficient';
export const CONFIDENCE: Record<Confidence, string> = { high: 'High', medium: 'Medium', low: 'Low', insufficient: 'Not enough data' };

export type Trend = 'increasing' | 'decreasing' | 'stable' | 'insufficient';
export const TREND_LABEL: Record<Trend, string> = { increasing: 'Increasing', decreasing: 'Decreasing', stable: 'Stable', insufficient: 'Not enough data' };

export const WINDOWS = [30, 60, 90] as const;
export type Window = (typeof WINDOWS)[number];

type Base = { product_id: number; name: string; category: string; stock: number | null; reorder_level: number };

export type Health = {
  total_products: number; out_of_stock: number; low_stock: number; sufficient: number; excess: number; not_recorded: number;
  declining_demand: number; forecast_available: number; today: string; window_days: number; date_from: string; date_to: string;
  first_sale_in_shop: string | null; shop_history_days: number;
};

export type ForecastTotals = {
  products_forecast: number; products_unavailable: number; units_next_7_days: number; units_next_30_days: number;
  increasing: number; decreasing: number; stable: number;
};

export type Overview = {
  health: Health; forecast_totals: ForecastTotals; data_notes: string[]; method: Record<string, string>; categories: string[];
  category: string | null; ai: { configured: boolean; model: string };
};

export type StockoutRow = Base & {
  average_daily_sales: number | null; days_until_stockout: number | null; stockout_date: string | null; risk: Risk | null;
  lead_time_days: number; lead_time_assumed: boolean; confidence: Confidence; reason: string;
};

export type ReorderRow = Base & {
  average_daily_demand: number | null; suggested_quantity: number | null; reorder_point: number; safety_stock: number | null;
  lead_time_days: number; lead_time_assumed: boolean; coverage_after_days: number | null; confidence: Confidence;
  completeness: 'complete' | 'assumed_lead_time' | 'incomplete'; reason: string; assumptions: string[]; risk: Risk | null;
};

export type SlowRow = Base & {
  units_sold: number; average_daily_sales: number | null; analysis_days: number; window_days: number; last_sold: string | null;
  days_since_last_sale: number | null; flags: ('no_sales' | 'very_low_sales' | 'excess_stock' | 'dead_stock_risk')[]; reason: string;
};

export const SLOW_FLAG: Record<SlowRow['flags'][number], string> = {
  no_sales: 'No sales', very_low_sales: 'Very low sales', excess_stock: 'Excess stock', dead_stock_risk: 'Dead-stock risk',
};

export type ForecastRow = Base & {
  units_sold: number; observed_days: number; selling_days: number; average_daily_demand: number | null;
  forecast_7_days: number | null; forecast_30_days: number | null; recent_daily: number | null; earlier_daily: number | null;
  trend: Trend; confidence: Confidence; note: string | null;
};

export const units = (n: number | null | undefined, digits = 1) =>
  n === null || n === undefined ? '—' : n.toLocaleString('en-IN', { maximumFractionDigits: digits });
