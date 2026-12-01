/** Types and labels for stock tracking, batches and expiry (services/api/stock.py, batches.py). */

export type StockStatus = 'not_recorded' | 'out' | 'low' | 'ok';

export const STOCK_STATUS: Record<StockStatus, { label: string; className: string }> = {
  not_recorded: { label: 'Not counted', className: 'bg-slate-100 text-slate-700' },
  out: { label: 'Out', className: 'bg-[#C8321E]/12 text-[#9E2414]' },
  low: { label: 'Low', className: 'bg-[#F2B705]/25 text-[#6B4E00]' },
  ok: { label: 'In stock', className: 'bg-[#1baf7a]/12 text-[#0E6B48]' },
};

export type Movement = {
  id: number; type: 'count' | 'received' | 'adjustment' | 'sale' | 'return' | 'cancellation' | 'transfer_out' | 'transfer_in'; label: string;
  change: number; quantity_after: number;  // quantity_after: at this entry's location
  reason: string | null; reference: string | null; bill_id: number | null; return_request_id: number | null; by: string | null; created_at: string;
  location?: string; location_id?: number; transfer_id?: number | null;
};

export const MOVEMENT_TONE = (change: number) => (change > 0 ? 'text-[#0E6B48]' : change < 0 ? 'text-[#9E2414]' : 'text-[#17261F]/60');

/* ------------------------------------------------------------------ batches and expiry (services/api/batches.py) */

export type ExpiryStatus = 'expired' | 'expiring_today' | 'expiring_soon' | 'valid' | 'no_expiry' | 'depleted';

export const EXPIRY: Record<ExpiryStatus, { label: string; className: string }> = {
  expired: { label: 'Expired', className: 'bg-[#C8321E] text-white' },
  expiring_today: { label: 'Expires today', className: 'bg-[#C8321E]/12 text-[#9E2414]' },
  expiring_soon: { label: 'Expiring soon', className: 'bg-[#F2B705]/25 text-[#6B4E00]' },
  valid: { label: 'Valid', className: 'bg-[#1baf7a]/12 text-[#0E6B48]' },
  no_expiry: { label: 'No expiry date', className: 'bg-slate-100 text-slate-700' },
  depleted: { label: 'Used up', className: 'bg-slate-100 text-slate-500' },
};

export type Batch = {
  id: number; batch_number: string;
  product: { id: number; name: string; category: string; barcode: string | null; is_active: boolean; unit?: string };
  manufactured_on: string | null; expires_on: string | null; days_to_expiry: number | null;
  received_quantity: number; remaining_quantity: number; received_on: string; status: ExpiryStatus; status_label: string;
  location_id?: number; location?: 'Store' | 'Godown';
};

type Count = { batches: number; units: number };
export type ExpirySummary = {
  expired: Count; expiring_today: Count; expiring_soon: Count; valid: Count; no_expiry: Count;
  unbatched_units: number; as_of: string; soon_days: number;
};

export type ProductExpiry = {
  next_expiry: string | null; expiry_status: ExpiryStatus; batches_recorded: number; batches_in_stock: number; units_in_batches: number;
  units_expired: number; units_expiring_7_days: number; has_expired_stock: boolean;
};

/** Today's date in the shop's time zone (IST) as YYYY-MM-DD, for date inputs and checks. */
export function todayIST(): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
}

/** "12 Dec 2026" from an ISO date (no time zone shift). */
export function shortDate(iso: string | null): string {
  if (!iso) return '—';
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' });
}

export const DATE_ORDER_ERROR = 'Expiry date must be later than manufacturing date.';

/** A YYYY-MM-DD date moved by n days (no time zone shift). */
function shiftDay(iso: string, n: number): string {
  const [y, m, d] = iso.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

/** Earliest allowed expiry: the day after the manufacturing date, and not before `notBefore` (e.g. today for deliveries). */
export function expiryMin(manufactured: string, notBefore = ''): string | undefined {
  const after = manufactured ? shiftDay(manufactured, 1) : '';
  return (after > notBefore ? after : notBefore) || undefined;
}

/** Latest allowed manufacturing date: today, and the day before the expiry date. */
export function manufacturedMax(expires: string): string {
  const today = todayIST();
  if (!expires) return today;
  const before = shiftDay(expires, -1);
  return before < today ? before : today;
}

/** Expiry must be strictly later than manufacturing (only when both are given; either may be left empty). */
export function dateOrderError(manufactured: string, expires: string): string {
  return manufactured && expires && expires <= manufactured ? DATE_ORDER_ERROR : '';
}

/** Client-side date checks matching the API (the API checks again). */
export function batchDateError(manufactured: string, expires: string, allowPastExpiry: boolean): string {
  const today = todayIST();
  if (manufactured && manufactured > today) return 'The manufacturing date cannot be in the future.';
  if (dateOrderError(manufactured, expires)) return DATE_ORDER_ERROR;
  if (expires && !allowPastExpiry && expires < today) return 'This expiry date has already passed: expired goods should not be received into stock.';
  return '';
}
