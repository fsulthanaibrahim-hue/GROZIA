/** Types for AI Financial Insights (services/api/finance_insights.py and ai_finance.py). */
import type { Pnl } from '@/lib/accounts';

export type Totals = Pnl & {
  subtotal: number; average_bill: number | null; gross_margin: number | null; discount_rate: number | null;
  refund_rate: number | null; expense_ratio: number | null; refund_count: number; cash_refunds: number;
};

export type Overview = {
  date_from: string; date_to: string; label: string; days: number; current: Totals;
  previous: Totals & { date_from: string; date_to: string; label: string };
  change_pct: Record<string, number | null>;
};

export type ProductFigure = {
  product_id: number | null; name: string; category: string | null; units_sold: number; net_sales: number;
  revenue_ex_gst: number; cost: number | null; gross_profit: number | null; margin_pct: number | null;
};

export type Revenue = {
  group: 'day' | 'week' | 'month';
  series: { key: string; label: string; gross_sales: number; net_revenue: number; gross_profit: number; net_profit: number; transactions: number }[];
  payment_mix: { method: 'cash' | 'card' | 'upi'; amount: number; bills: number; share_pct: number | null }[];
  average_bill: number | null; discount_rate: number | null; refund_rate: number | null;
  by_category: { category: string; net_sales: number; units_sold: number; share_pct: number | null; gross_profit: number | null }[];
  top_revenue_products: ProductFigure[]; top_profit_products: ProductFigure[]; loss_making_products: ProductFigure[];
  low_margin_products: ProductFigure[]; low_margin_threshold_pct: number; products_without_cost: string[];
};

export type ExpenseRow = { category: string; amount: number; previous: number; share_pct: number | null; change_pct: number | null };
export type Expenses = {
  total: number; entries: number; previous_total: number; change_pct: number | null; expense_ratio: number | null; net_revenue: number;
  by_category: ExpenseRow[]; largest: ExpenseRow | null; biggest_increase: ExpenseRow | null;
  increasing: (ExpenseRow & { increase: number })[];
  unusual: { category: string; amount: number; average_previous_3: number; share_pct: number; times_average: number | null; reason: string }[];
  baseline: string; baseline_periods: number;
};

export type ProfitChange = {
  product_id: number | null; name: string; category: string | null; gross_profit: number; previous_gross_profit: number;
  change_pct: number | null; units_sold: number; previous_units_sold: number; margin_pct: number | null; previous_margin_pct: number | null;
};

export type Glance = {
  period: 'today' | 'week' | 'month'; label: string; range: string; compared_with: string; date_from: string; date_to: string;
  gross_sales: number; net_revenue: number; net_profit: number; transactions: number; previous_gross_sales: number; change_pct: number | null;
};

export type Signal = {
  id: string; kind: string; title: string; severity: 'high' | 'medium' | 'low'; period: string; compared_with: string;
  evidence: Record<string, unknown>;
};

export type TrendMonth = {
  month: string; key: string; gross_sales: number; net_revenue: number; cogs: number; gross_profit: number;
  operating_expenses: number; net_profit: number; transactions: number; profit_margin: number | null;
};

export type CashCheck = {
  days_verified: number; matched: number; shortage: number; excess: number; net_difference: number; total_shortage: number;
  largest_shortage: { date: string; difference: number } | null; unverified_cash_days: string[]; unverified_count: number;
};

export type Figures = {
  range: { date_from: string; date_to: string; label: string; days: number; compared_with: string };
  at_a_glance: Glance[]; overview: Overview; revenue: Revenue; expenses: Expenses; profit_changes: ProfitChange[];
  trend: TrendMonth[]; cash: CashCheck; signals: Signal[]; data_notes: string[];
};

export type FinanceRecommendation = {
  title: string; explanation: string; priority: 'high' | 'medium' | 'low'; signal_ids: string[];
  supporting: Signal[]; period: string; compared_with: string;
};

export type FinanceAnalysis = {
  id: number; date_from: string; date_to: string; model: string; created_at: string; up_to_date: boolean;
  content: {
    headline: string; revenue_insights: string[]; profit_insights: string[]; expense_insights: string[]; risks: string[];
    recommendations: FinanceRecommendation[]; recommendations_dropped?: number; data_gaps: string[];
  };
};

export type FinanceInsights = { figures: Figures; analysis: FinanceAnalysis | null; ai: { configured: boolean; model: string } };
