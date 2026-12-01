/** Double-entry ledger (API: /api/ledger, logic in services/api/app/services/ledger.py and postings.py). */

export type LedgerAccount = {
  id: number; code: string; name: string; type: 'asset' | 'liability' | 'equity' | 'revenue' | 'expense'; type_label: string;
  parent_id: number | null; is_group: boolean; is_active: boolean; system: boolean; description: string | null;
  has_entries: boolean; balance: number | null;
};

export type JournalLine = { account_id: number; code: string; account: string; debit: number; credit: number; description: string | null };

export type JournalEntry = {
  id: number; ref: string; date: string; period: string; description: string; source_type: string; source_id: number | null;
  status: 'draft' | 'posted'; is_historical: boolean; reverses: string | null; reversed_by: string | null; posted_at: string | null;
  total: number; lines: JournalLine[];
};

export type Completeness = { unposted: Record<string, number>; complete: boolean; bill_lines_without_cost: number };

export const SOURCE_LABEL: Record<string, string> = {
  bill: 'Sale', refund: 'Refund', expense: 'Expense', cash_movement: 'Cash entry', stock_receipt: 'Goods received', manual: 'Manual entry',
};

/** where the business record behind an automatic entry is shown */
export function sourceLink(e: { source_type: string; source_id: number | null }): string | null {
  if (!e.source_id) return null;
  return { bill: '/billing/history', refund: null, expense: '/accounts/expenses', cash_movement: '/accounts/cash', stock_receipt: null }[e.source_type] ?? null;
}
