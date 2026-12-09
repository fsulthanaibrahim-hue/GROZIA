/** Cashier shifts (My Shift). Every figure comes from GET /api/shifts...; nothing is calculated here except the
 *  live preview of the difference while the cashier types the counted cash (the API recomputes it on clock-out). */

export type ShiftFigures = {
  bills: number; sales: number; cash_sales: number; upi_sales: number; card_sales: number; cancelled_bills: number;
  refunds: number; refund_count: number; cash_refunds: number; cash_receipts: number; other_receipts: number; expected_cash: number;
};

export type ShiftSummary = {
  bills: number; cash_sales: number; upi_sales: number; card_sales: number; cash_refunds: number; cash_receipts: number | null;
  expected_cash: number; cash_difference: number; result: 'matched' | 'short' | 'excess';
};

export type Shift = {
  id: number; status: 'open' | 'closed'; cashier: string; user_id: number;
  opened_at: string; opening_cash: number; opening_note: string | null;
  closed_at: string | null; closed_by: string | null; closing_cash: number | null; closing_note: string | null;
  duration_minutes: number;
  server_time: string;       // the API's clock when this was read: an open shift's duration runs from here
  live?: ShiftFigures;       // open shift: figures so far
  summary?: ShiftSummary;    // closed shift: the snapshot taken at clock-out
};

export type ShiftBill = { id: number; bill_number: string; created_at: string; total: number; payment_method: string; payment_status: string; customer: string | null };

export type HeldInShift = { id: number; reference: string; created_at: string; customer_name: string | null; customer_phone: string | null; items: number };

export type CurrentShift = {
  shift: Shift | null; recent_bills: ShiftBill[]; held: HeldInShift[]; last_closed: Shift | null; held_bills: number; required: boolean;
  can_sell?: boolean;   // false for an Accountant: never sells, cannot open a shift (D1)
};

export type ShiftDetail = Shift & { bills: ShiftBill[]; held: HeldInShift[] };

/** 7 days 1 h 5 min / 3 h 20 min / 12 min. A shift left open over several days shows its days, not 169 h. */
export function duration(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes));
  const d = Math.floor(m / 1440), h = Math.floor((m % 1440) / 60), r = m % 60;
  if (d) return `${d} ${d === 1 ? 'day' : 'days'} ${h} h ${r} min`;
  return h ? `${h} h ${r} min` : `${r} min`;
}

/** Minutes an open shift has run, from its clock-in to now on the API's clock (device clock offset removed). */
export function liveMinutes(s: Pick<Shift, 'opened_at' | 'server_time' | 'closed_at' | 'duration_minutes'>, readAt: number, nowMs: number): number {
  if (s.closed_at) return s.duration_minutes;
  const serverNow = Date.parse(s.server_time) + (nowMs - readAt);
  return Math.max(0, Math.floor((serverNow - Date.parse(s.opened_at)) / 60000));
}

/** Calendar day (IST) of a time, to tell when a shift spans midnight. */
export const istDay = (iso: string) => new Date(iso).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });

export const RESULT_LABEL: Record<ShiftSummary['result'], string> = { matched: 'Cash balanced', short: 'Cash shortage', excess: 'Cash excess' };
