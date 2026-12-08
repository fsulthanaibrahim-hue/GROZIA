/** Types and labels for stock tracking, batches and expiry (services/api/stock.py, batches.py). */

export type StockStatus = 'not_recorded' | 'out' | 'low' | 'ok';

export const STOCK_STATUS: Record<StockStatus, { label: string; className: string }> = {
  not_recorded: { label: 'Not counted', className: 'bg-mist text-ink/75' },
  out: { label: 'Out', className: 'bg-danger/12 text-danger-strong' },
  low: { label: 'Low', className: 'bg-accent/25 text-warn-strong' },
  ok: { label: 'In stock', className: 'bg-success/12 text-success-strong' },
};

export type Movement = {
  id: number; type: 'count' | 'received' | 'adjustment' | 'sale' | 'return' | 'cancellation' | 'transfer_out' | 'transfer_in'; label: string;
  change: number; quantity_after: number;  // quantity_after: at this entry's location
  reason: string | null; reference: string | null; bill_id: number | null; return_request_id: number | null; by: string | null; created_at: string;
  location?: string; location_id?: number; transfer_id?: number | null;
};

export const MOVEMENT_TONE = (change: number) => (change > 0 ? 'text-success-strong' : change < 0 ? 'text-danger-strong' : 'text-ink/60');

/* ------------------------------------------------------------------ batches and expiry (services/api/batches.py) */

export type ExpiryStatus = 'expired' | 'expiring_today' | 'expiring_soon' | 'valid' | 'no_expiry' | 'depleted';

export const EXPIRY: Record<ExpiryStatus, { label: string; className: string }> = {
  expired: { label: 'Expired', className: 'bg-danger-fill text-white' },
  expiring_today: { label: 'Expires today', className: 'bg-danger/12 text-danger-strong' },
  expiring_soon: { label: 'Expiring soon', className: 'bg-accent/25 text-warn-strong' },
  valid: { label: 'Valid', className: 'bg-success/12 text-success-strong' },
  no_expiry: { label: 'No expiry date', className: 'bg-mist text-ink/75' },
  depleted: { label: 'Used up', className: 'bg-mist text-ink/55' },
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

// goods received: the same rule and wording as the API (schemas/inventory.py) and the Godown "Add stock" panel
export const COST_REQUIRED = 'Enter the purchase cost per unit: what the shop paid for these goods.';
export const COST_FORMAT = 'Purchase cost: an amount like 42 or 42.50.';
