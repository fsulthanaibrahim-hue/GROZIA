'use client';

import { errorMessage } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';

export type Period = 'today' | 'week' | 'month' | 'last_30_days';
export const PERIODS: [Period, string][] = [['today', 'Today'], ['week', 'This week'], ['month', 'This month'], ['last_30_days', 'Last 30 days']];

export type Totals = {
  label: string; date_from: string; date_to: string; days: number;
  gross_sales: number; transactions: number; average_bill: number | null; discounts: number; refunds: number; net_revenue: number;
  gst_collected: number; cash_sales: number; card_sales: number; upi_sales: number;
  cogs?: number; gross_profit?: number; operating_expenses?: number; net_profit?: number; profit_margin?: number | null;
  cogs_complete?: boolean; uncosted_lines?: number;
};

export type ProductRow = {
  product_id: number | null; name: string; category: string | null; units_sold: number; units_returned: number; bills: number;
  net_sales: number; revenue_ex_gst?: number; cost?: number | null; gross_profit?: number | null; margin_pct?: number | null;
};
export type TrendRow = { name: string; units_now: number; units_before: number; change_pct: number | null; net_sales_now: number };

export type Figures = {
  period: { key: Period; label: string; date_from: string; date_to: string; range_label: string };
  scope: { profit: boolean };
  comparison: { label: string; current: Totals; previous: Totals; change_pct: Record<string, number | null> };
  trend_30_days: { date: string; gross_sales: number; transactions: number }[];
  patterns: {
    date_from: string; date_to: string;
    peak_weekday: { weekday: string; bills: number; gross_sales: number } | null;
    peak_hour: { hour: string; bills: number; gross_sales: number } | null;
    best_day: { date: string; gross_sales: number; transactions: number } | null;
  };
  products: {
    best_sellers: ProductRow[]; top_revenue: ProductRow[]; top_profit: ProductRow[];
    trends: { window_days: number; current: string; previous: string; rule: string; declining: TrendRow[]; rising: TrendRow[];
              slow_movers: { name: string; category: string | null; units_now: number }[]; slow_movers_total: number };
  };
  data_notes: string[];
};

export type Analysis = {
  id: number; period: Period; date_from: string; date_to: string; model: string; created_at: string; up_to_date: boolean;
  content: {
    headline: string; sales_insights: string[]; profit_insights: string[]; product_insights: string[];
    recommendations: { title: string; detail: string; priority: 'high' | 'medium' | 'low' }[]; data_gaps: string[];
  };
};

export type InsightsResponse = { figures: Figures; analysis: Analysis | null; ai: { configured: boolean; model: string } };

export type ChatMessage = { id?: number; role: 'user' | 'assistant'; content: string; status?: string; data_used?: string[]; builtin?: boolean };

/**
 * Ask a question; the answer streams back as Server-Sent Events from POST /api/ai/ask
 * (EventSource cannot send a POST body, so the response stream is read directly).
 */
export async function askAI(
  question: string,
  conversationId: number | null,
  on: {
    conversation?: (d: { id: number }) => void;
    status?: (d: { text: string }) => void;
    text?: (d: { delta: string }) => void;
    reset?: () => void;
    done?: (d: { message_id: number; status: string; data_used: string[]; builtin?: boolean }) => void;
    error?: (d: { message: string }) => void;
  },
  signal?: AbortSignal,
  base = '/api/ai', // '/api/ai/inventory', '/api/ai/finance' or '/api/ai/assistant' for the other assistants
  extra: Record<string, unknown> = {}, // e.g. { page: 'billing' } for the GROZIA AI Assistant
): Promise<void> {
  const res = await fetch(`${base}/ask`, {
    method: 'POST', credentials: 'include', signal,
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify({ ...extra, question, conversation_id: conversationId }),
  });
  if (res.status === 401) {
    hardRedirect('/login');
    return;
  }
  if (!res.ok || !res.body) throw new Error(await errorMessage(res, 'The AI could not answer right now.'));
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut: number;
    while ((cut = buffer.indexOf('\n\n')) >= 0) {
      const chunk = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      const event = /^event: (.*)$/m.exec(chunk)?.[1];
      const data = /^data: (.*)$/m.exec(chunk)?.[1];
      if (!event) continue;
      const payload = data ? JSON.parse(data) : {};
      const handler = (on as Record<string, ((d: unknown) => void) | undefined>)[event];
      handler?.(payload);
    }
  }
}
