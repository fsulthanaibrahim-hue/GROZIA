/** Cashier shifts (My Shift). Every figure comes from GET /api/shifts...; nothing is calculated here except the
 *  live preview of the difference while the cashier types the counted cash (the API recomputes it on clock-out). */

export type ShiftFigures = {
  bills: number; sales: number; cash_sales: number; upi_sales: number; card_sales: number; cancelled_bills: number;
  refunds: number; refund_count: number; cash_refunds: number; expected_cash: number;
};

export type ShiftSummary = {
  bills: number; cash_sales: number; upi_sales: number; card_sales: number; cash_refunds: number;
  expected_cash: number; cash_difference: number; result: 'matched' | 'short' | 'excess';
};

export type Shift = {
  id: number; status: 'open' | 'closed'; cashier: string; user_id: number;
  opened_at: string; opening_cash: number; opening_note: string | null;
  closed_at: string | null; closed_by: string | null; closing_cash: number | null; closing_note: string | null;
  duration_minutes: number;
  live?: ShiftFigures;       // open shift: figures so far
  summary?: ShiftSummary;    // closed shift: the snapshot taken at clock-out
};

export type ShiftBill = { id: number; bill_number: string; created_at: string; total: number; payment_method: string; payment_status: string; customer: string | null };

export type CurrentShift = { shift: Shift | null; recent_bills: ShiftBill[]; last_closed: Shift | null; held_bills: number; required: boolean };

export function duration(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h} h ${m} min` : `${m} min`;
}

export const RESULT_LABEL: Record<ShiftSummary['result'], string> = { matched: 'Cash matched', short: 'Short', excess: 'Excess' };
