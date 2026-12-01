/** Vendors, purchase invoices, supplier payments and damage reports (API: /api/vendors, /api/damage). */

export type VendorSummary = { total_purchases: number; total_paid: number; opening_balance: number; outstanding: number;
  invoices: number; overdue_invoices: number; overdue_amount: number; last_purchase_date: string | null; last_payment_date: string | null;
  pending_deliveries: number };

export type Vendor = {
  id: number; ref: string; company_name: string; logo_url: string | null; gstin: string | null; phone: string | null; email: string | null;
  salesperson_name: string | null; salesperson_phone: string | null; categories: string[]; payment_terms_days: number | null;
  is_active: boolean; summary: VendorSummary;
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

export type Damage = {
  id: number; ref: string; product: { id: number; name: string; unit: string; image_url: string | null };
  batch: { id: number; batch_number: string; expires_on: string | null } | null; location: string; quantity: number;
  unit_cost: number | null; loss_value: number | null; reason: string; reason_label: string; description: string | null;
  status: 'pending' | 'approved' | 'rejected'; reported_by: string | null; reported_at: string; decided_by: string | null;
  decided_at: string | null; decision_note: string | null;
};

export const INVOICE_STATUS: Record<Invoice['status'], [string, string]> = {
  unpaid: ['Unpaid', 'bg-[#FFF6DD] text-[#6B4E00]'], partly_paid: ['Partly paid', 'bg-[#E4EEF9] text-[#1c4f8f]'],
  paid: ['Paid', 'bg-[#E3F2E8] text-[#1F5A34]'], overdue: ['Overdue', 'bg-[#FDECEA] text-[#9E2414]'],
  cancelled: ['Cancelled', 'bg-[#F1F1EF] text-[#17261F]/60 line-through'],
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
  ['accidental_breakage', 'Accidental breakage'], ['storage_damage', 'Storage damage'], ['handling_damage', 'Handling damage'],
  ['leakage', 'Leakage'], ['expired', 'Expired'], ['other', 'Other internal loss'],
];
