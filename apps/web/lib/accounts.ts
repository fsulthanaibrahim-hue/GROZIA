import { errorMessage } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';

/** Profit & loss figures for a period, as computed by the backend (services/api/finance.py). */
export type Pnl = {
  transactions: number;
  gross_sales: number;
  subtotal: number;
  discounts: number;
  refunds: number;
  gst_collected: number;
  net_revenue: number;
  cogs: number;
  gross_profit: number;
  operating_expenses: number;
  net_profit: number;
  profit_margin: number | null;
  result: 'profit' | 'loss' | 'break_even';
  cash_sales: number;
  card_sales: number;
  upi_sales: number;
  cash_count: number;
  card_count: number;
  upi_count: number;
  cogs_complete: boolean;
  uncosted_lines: number;
  uncosted_sales_value: number;
  lines_without_gst_rate: number;
  expenses_by_category: Record<string, number>;
};
export type SeriesPoint = Pnl & { key: string; label: string };

export type Expense = {
  id: number;
  expense_date: string;
  category: string;
  description: string;
  amount: number;
  payment_mode: 'cash' | 'bank' | 'upi' | 'card';
  created_by: string | null;
  created_at: string;
  updated_at: string | null;
  voided: boolean;
  void_reason: string | null;
  voided_by: string | null;
};

export type CashMovement = {
  id: number;
  movement_date: string;
  direction: 'in' | 'out';
  amount: number;
  reason: string;
  created_by: string | null;
  created_at: string;
  voided: boolean;
  void_reason: string | null;
};

export type Verification = {
  id: number;
  business_date: string;
  opening_cash: number;
  cash_sales: number;
  cash_refunds: number;
  cash_inflows: number;
  cash_outflows: number;
  cash_expenses: number;
  expected_cash: number;
  actual_cash: number;
  difference: number;
  status: 'matched' | 'shortage' | 'excess';
  denominations: Record<string, number> | null;
  notes: string | null;
  verified_by: string | null;
  verified_at: string;
  is_current: boolean;
  supersedes_id: number | null;
  correction_reason: string | null;
};

export const EXPENSE_CATEGORIES: Record<string, string> = {
  rent: 'Rent',
  salaries: 'Salaries & wages',
  utilities: 'Utilities',
  transport: 'Transport',
  maintenance: 'Maintenance',
  marketing: 'Marketing',
  supplies: 'Shop supplies',
  bank_charges: 'Bank charges',
  taxes_fees: 'Taxes & fees',
  other: 'Other',
};
export const PAYMENT_MODES: Record<Expense['payment_mode'], string> = { cash: 'Cash (from till)', bank: 'Bank transfer', upi: 'UPI', card: 'Card' };
export const DENOMINATIONS = ['500', '200', '100', '50', '20', '10', '5', '2', '1'] as const;

/** Today's date in the shop's time zone (IST), as YYYY-MM-DD. */
export function todayIST(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
}

export function addDays(iso: string, days: number): string {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

/**
 * A business date taken from the address bar (?date=YYYY-MM-DD): a real calendar date, not in the future.
 * Returns null for anything else so the page can fall back to today and say so.
 */
export function dateParam(raw: string | null): string | null {
  if (!raw || !/^\d{4}-\d{2}-\d{2}$/.test(raw)) return null;
  const d = new Date(`${raw}T00:00:00Z`);
  if (Number.isNaN(d.getTime()) || d.toISOString().slice(0, 10) !== raw) return null; // e.g. 2026-02-31
  return raw <= todayIST() ? raw : null;
}

export const longDate = (iso: string) =>
  new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });

export const pct = (n: number | null) => (n === null ? '—' : `${n.toFixed(2)}%`);

/** POST/PUT helper: returns the parsed body or a readable error (server's message when there is one). */
export async function send<T>(path: string, method: 'POST' | 'PUT' | 'PATCH', body: unknown): Promise<{ ok: true; data: T } | { ok: false; error: string }> {
  try {
    const res = await fetch(path, {
      method,
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (res.status === 401) {
      hardRedirect('/login');
      return { ok: false, error: 'Session expired' };
    }
    if (!res.ok) return { ok: false, error: await errorMessage(res, res.status === 403 ? 'You do not have permission to do this.' : 'Could not save. Try again.') };
    return { ok: true, data: await res.json() };
  } catch {
    return { ok: false, error: 'Could not reach the server.' };
  }
}

/** Download a file produced by the backend (report exports). */
export async function download(path: string, fallbackName: string): Promise<void> {
  const res = await fetch(path, { credentials: 'include', cache: 'no-store' });
  if (!res.ok) throw new Error(await errorMessage(res, 'Could not create the file.'));
  const name = res.headers.get('content-disposition')?.match(/filename="([^"]+)"/)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
