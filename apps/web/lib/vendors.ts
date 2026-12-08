/** Vendors, purchase invoices, supplier payments and damage reports (API: /api/vendors, /api/damage). */

export type VendorSummary = { total_purchases: number; total_paid: number; opening_balance: number; outstanding: number; damage_credit_notes: number; opening_outstanding: number;
  invoices: number; overdue_invoices: number; overdue_amount: number; last_purchase_date: string | null; last_payment_date: string | null;
  pending_deliveries: number };

export type Vendor = {
  id: number; ref: string; company_name: string; logo_url: string | null; gstin: string | null; phone: string | null; email: string | null;
  salesperson_name: string | null; salesperson_phone: string | null; categories: string[]; payment_terms_days: number | null;
  is_active: boolean; summary: VendorSummary;
  damage_claims?: { items: Damage[]; recovered: number; pending_recovery: number; open_claims: number };
  // full profile
  registration_number?: string | null; address?: string | null; salesperson_email?: string | null; alternative_contact?: string | null;
  bank_account_name?: string | null; bank_account_number?: string | null; bank_ifsc?: string | null; bank_name?: string | null;
  upi_id?: string | null; notes?: string | null; credit_limit?: number | null; created_at?: string; can_edit?: boolean;
  tax_treatment?: 'intra_state' | 'inter_state' | 'unknown';
};

export type Invoice = {
  id: number; vendor_id: number; invoice_number: string; invoice_date: string; due_date: string | null; taxable_total: number;
  tax_total: number; cgst: number; sgst: number; igst: number; tax_treatment: 'intra_state' | 'inter_state' | 'unknown';
  purchase_type: 'cash' | 'credit';
  total: number; paid: number; outstanding: number; status: 'unpaid' | 'partly_paid' | 'paid' | 'overdue' | 'cancelled'; invoice_status: 'posted' | 'cancelled';
  notes: string | null; cancel_reason: string | null; cancelled_at: string | null; created_at: string;
  lines?: { product_id: number; product: string; unit: string; batch_id: number; batch_number: string; grn_ref: string | null; received_on: string; location: string;
    quantity: number; unit_cost: number; gst_rate: number | null; taxable: number; tax: number; total: number }[];
  payments?: { ref: string; payment_date: string; method: string; amount: number }[];
};

export type Payment = { id: number; ref: string; payment_date: string; amount: number; method: string; reference: string | null; notes: string | null;
  voided: boolean; voided_at: string | null; void_reason: string | null;
  allocations: { invoice_id: number | null; invoice_number: string; amount: number }[] };

export type ReceivedBatch = { batch_id: number; grn_ref: string | null; batch_number: string; product_id: number; product: string; unit: string;
  received_quantity: number; invoiced_quantity: number; invoiceable_quantity: number; vendor_id: number | null;
  received_on: string; unit_cost: number | null; gst_rate: number | null; supplier_reference: string | null; location: string };

export type RecoveryType = 'own_loss' | 'vendor_replacement' | 'vendor_compensation';
export type RecoveryStatus = 'own_loss' | 'awaiting_approval' | 'pending' | 'partly_recovered' | 'recovered' | 'not_applicable';

export type DamageRecovery = {
  id: number; kind: 'replacement' | 'compensation'; quantity: number | null; amount: number; method: string | null; method_label: string | null;
  reference: string | null; note: string | null; received_on: string; batch: { id: number; batch_number: string; location: string } | null;
  recorded_by: string | null; recorded_at: string;
};

/** One damage report, with every money figure computed by the API (app/services/damage.py): the page never recalculates
 * a saved report, it only previews a new one with the same formulas. */
export type Damage = {
  id: number; ref: string; product: { id: number; name: string; unit: string; image_url: string | null; barcode: string | null; category: string };
  batch: { id: number; batch_number: string; expires_on: string | null } | null; location: string; location_code: 'store' | 'godown'; quantity: number;
  unit_cost: number | null; cost_source: 'batch' | 'product'; unit_price: number | null;
  cost_value: number | null; cost_missing: boolean; written_off: boolean; potential_sales_value: number | null;
  recovered: number; replaced_quantity: number; replacement_value: number; compensation_received: number;
  net_loss: number | null; pending_recovery: number | null; recovery_status: RecoveryStatus; recovery_status_label: string;
  recovery_type: RecoveryType; recovery_type_label: string; vendor: { id: number; company_name: string } | null;
  expected_quantity: number | null; expected_amount: number | null;
  /** @deprecated same as cost_value */ loss_value: number | null;
  reason: string; reason_label: string; description: string | null;
  status: 'pending' | 'approved' | 'rejected'; reported_by: string | null; reported_at: string; decided_by: string | null;
  decided_at: string | null; decision_note: string | null; recoveries?: DamageRecovery[];
};

export type DamageTotals = {
  damage_cost_total: number; confirmed_recovery_total: number; net_loss_total: number; pending_recovery_total: number;
  pending_recovery_unknown: number; potential_sales_value_total: number; damage_cost_this_month: number; recovery_this_month: number;
  net_loss_this_month: number; approved_missing_cost: number; pending_missing_cost: number; ledger_net_loss: number; ledger_matches: boolean;
  pending: number; approved: number; rejected: number;
};

export type DamageBatchRow = { id: number; batch_number: string; remaining_quantity: number; pending: number; available: number;
  expires_on: string | null; expired: boolean; received_on: string; vendor_id: number | null; unit_cost: number | null };
export type DamageLocation = { counted: boolean; quantity: number | null; pending_damage: number;
  unbatched: { quantity: number; pending: number; available: number; unit_cost: number | null; cost_source: string }; batches: DamageBatchRow[] };
export type DamageProduct = { id: number; name: string; barcode: string | null; category: string; unit: string; image_url: string | null;
  selling_price: number; purchase_cost: number | null; gst_rate: number | null; is_active: boolean;
  locations: { store: DamageLocation; godown: DamageLocation } };

export const RECOVERY_TYPES: [RecoveryType, string, string][] = [
  ['own_loss', 'Own business loss', 'The shop bears the cost.'],
  ['vendor_replacement', 'Vendor replacement', 'The vendor will replace the units; pending until the goods arrive.'],
  ['vendor_compensation', 'Vendor compensation', 'The vendor will pay or give a credit note; counted only when received.'],
];
export const RECOVERY_STYLE: Record<RecoveryStatus, string> = {
  own_loss: 'bg-mist text-ink/75', awaiting_approval: 'bg-mist text-ink/70', pending: 'bg-warn-soft text-warn-strong',
  partly_recovered: 'bg-info-soft text-info-strong', recovered: 'bg-success-soft text-success-strong', not_applicable: 'bg-mist text-ink/50',
};

/** Money in paise, so a preview adds up exactly like the API (2 decimal places, half up). */
export const paise = (rupees: number) => Math.round(rupees * 100);
export const rupees = (p: number) => p / 100;

export const INVOICE_STATUS: Record<Invoice['status'], [string, string]> = {
  unpaid: ['Unpaid', 'bg-warn-soft text-warn-strong'], partly_paid: ['Partly paid', 'bg-info-soft text-info-strong'],
  paid: ['Paid', 'bg-success-soft text-success-strong'], overdue: ['Overdue', 'bg-danger-soft text-danger-strong'],
  cancelled: ['Cancelled', 'bg-mist text-ink/60 line-through'],
};

export type VendorProduct = { product_id: number; name: string; image_url: string | null; barcode: string | null; category: string; unit: string;
  selling_price: number; purchase_cost: number | null; store_stock: number | null; godown_stock: number; received_quantity: number; deliveries: number;
  last_batch: string; last_manufactured_on: string | null; last_expires_on: string | null; last_received_on: string };

export type LedgerRow = { date: string; type: string; reference: string; description: string; debit: number; credit: number; balance: number };
export type VendorStatement = { rows: LedgerRow[]; opening_balance: number; closing_balance: number; current_balance: number; general_ledger: number; reconciled: boolean };

/** GST of a line in paise-exact steps: taxable = qty x cost, tax = taxable x rate / 100 (rounded half up, like the API) */
export function lineMoney(qty: number, cost: string, rate: string) {
  const taxablePaise = Math.round(qty * Math.round(Number(cost) * 100));
  const taxPaise = Math.round((taxablePaise * (Number(rate) || 0)) / 100);
  return { taxable: taxablePaise / 100, tax: taxPaise / 100 };
}

export const DAMAGE_REASONS: [string, string][] = [
  ['accidental_breakage', 'Broken (accidental breakage)'], ['spoiled', 'Spoiled'], ['leakage', 'Leakage'], ['expired', 'Expired'],
  ['handling_damage', 'Handling damage'], ['storage_damage', 'Storage damage'], ['other', 'Other internal loss'],
];
