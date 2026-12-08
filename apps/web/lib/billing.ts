import { hardRedirect } from '@/lib/navigation';

export type Product = {
  id: number; name: string; category: string; price: number; gst_rate?: number | null;
  barcode?: string | null;
  stock?: number | null; // null: never counted, so not limited
  image_url?: string | null;
  unit?: string | null;
  reorder_level?: number | null;
  stock_status?: 'ok' | 'low' | 'out' | 'not_recorded';
  godown_quantity?: number;  // units in the Godown (kept apart from stock_quantity, the Store shelf)
  product_ref?: string;  // GRZ-PROD-00012, the product code shown in Inventory (POS search finds it)
  godown_available?: boolean;  // POS: the Godown holds more (never sold from there: a transfer to the Store is requested)
};

/** One part of how a bill was paid (a split bill has several). Recorded as the cashier confirmed it at the till. */
export type BillPayment = { method: 'cash' | 'card' | 'upi'; amount: number; tendered: number | null; change: number | null; reference: string | null };

export type BillItem = {
  product_id: number | null;
  name: string;
  unit_price: number;
  quantity: number;
  discount: number;
  line_total: number;
  gst_rate: number | null;
  tax_amount: number | null;
};

export type TaxRow = { rate: number; taxable_value: number; cgst: number; sgst: number; tax: number };

export type BillReturn = { id: number; number: string; product: string; quantity: number; status: string; status_label: string; refund_amount: number };

export type Bill = {
  returns?: BillReturn[]; // return requests on this bill (bill screens only)
  id: number;
  bill_number: string;
  created_at: string;
  cashier: string;
  payment_method: 'cash' | 'card' | 'upi' | 'split' | 'credit';
  payment_status: string; // 'paid' | 'cancelled' (cancelled on the day it was made: not a sale, stock put back)
  payments?: BillPayment[];
  shift_id?: number | null;
  discount_approved_by?: string | null;
  cancellation?: { at: string; by: string | null; reason: string } | null;
  amount_paid?: number;  // collected for this bill: at the till plus receipts towards the part on account
  balance_due?: number;  // still owed on account
  credit_amount?: number; // put on the customer's account at the till
  due_date?: string | null;
  amount_tendered: number | null;
  change_due: number | null;
  payment_reference: string | null;
  subtotal: number;
  bill_discount: number;
  discount_total: number;
  total: number;
  item_count: number;
  customer: {
    id: number; name: string; phone: string | null; email?: string | null;
    address?: string | null; city?: string | null; state?: string | null; country?: string | null; postal_code?: string | null;
    address_line?: string | null; // "street, city, state PIN, country" (null when no address is recorded)
  } | null;
  items: BillItem[];
  tax: { inclusive: boolean; rows: TaxRow[]; total_tax: number; items_without_rate: number };
};

export type ShopProfile = {
  name: string;
  tagline: string;
  address: string;
  phone: string;
  gstin: string;
  footer: string;
  // from Settings (Owner); older API responses may not have them
  email?: string;
  terms?: string;
  registration?: string;
  logo_url?: string;
  show_tax_breakup?: boolean;
};

export type PaperSize = '80mm' | '58mm' | 'a4';
export const PAPER_LABEL: Record<PaperSize, string> = { '80mm': '80 mm thermal', '58mm': '58 mm thermal', a4: 'A4 invoice' };

export type CustomerSummary = {
  id: number;
  name: string;
  phone: string | null;
  // contact details (the same record as the Customers page; null when not recorded)
  email?: string | null;
  address?: string | null;
  city?: string | null;
  state?: string | null;
  country?: string | null;
  postal_code?: string | null;
  date_of_birth?: string | null;
  notes?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  credit_limit: number;
  credit_days?: number;
  outstanding?: number;       // owed on account (credit customers)
  overdue?: number;
  available_credit?: number;  // what may still go on account
  member_since: string | null;
  visits: number;
  total_spent: number;
  last_visit: string | null;
  first_visit: string | null;
};

export const PAYMENT_LABEL: Record<Bill['payment_method'], string> = { cash: 'Cash', card: 'Card', upi: 'UPI', split: 'Split', credit: 'On account' };

/** "Cash ₹300 + UPI ₹120" for a split bill, else the method's name. */
export function paymentSummary(bill: Pick<Bill, 'payment_method' | 'payments' | 'credit_amount'>): string {
  const credit = bill.credit_amount ?? 0;
  const onAccount = credit > 0 && bill.payment_method !== 'credit' ? ` + On account ${inr(credit)}` : '';
  if (bill.payment_method !== 'split' || !bill.payments?.length) {
    if (onAccount && bill.payments?.length) return `${PAYMENT_LABEL[bill.payments[0].method]} ${inr(bill.payments[0].amount)}${onAccount}`;
    return PAYMENT_LABEL[bill.payment_method] + onAccount;
  }
  return bill.payments.map(p => `${PAYMENT_LABEL[p.method]} ${inr(p.amount)}`).join(' + ') + onAccount;
}

const inrFmt = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', minimumFractionDigits: 2 });
export const inr = (n: number) => inrFmt.format(n);

// Shop time (IST) regardless of the device's time zone, so screen, print and PDF always agree.
export const dateTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Kolkata' }) : '—';

export const dateOnly = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString('en-IN', { dateStyle: 'medium', timeZone: 'Asia/Kolkata' }) : '—';

/** Random UUID v4. crypto.randomUUID only exists on HTTPS/localhost; tills on a LAN IP may be plain HTTP. */
export function uuid4(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, x => x.toString(16).padStart(2, '0')).join('');
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** Download the server-generated PDF of a saved bill (read-only on the server). */
async function billPdf(bill: Bill, paper: PaperSize, duplicate: boolean): Promise<Blob> {
  const params = new URLSearchParams({ paper, copy: duplicate ? 'duplicate' : 'original' });
  const res = await fetch(`/api/bills/${bill.id}/pdf?${params}`, { credentials: 'include', cache: 'no-store' });
  if (!res.ok) throw new Error(await errorMessage(res, 'Could not create the PDF.'));
  return res.blob();
}

/** Plain-text summary of a bill for a message (figures from the saved bill). */
export function billText(bill: Bill, shopName: string): string {
  const lines = bill.items.map(i => `${i.quantity} x ${i.name}: ${inr(i.line_total)}`);
  return [`${shopName} - Bill ${bill.bill_number}`, dateTime(bill.created_at), ...lines,
    ...(bill.discount_total > 0 ? [`Discount: -${inr(bill.discount_total)}`] : []),
    `Total: ${inr(bill.total)} (incl. GST ${inr(bill.tax.total_tax)})`, `Paid by ${paymentSummary(bill)}`, 'Thank you!'].join('\n');
}

/**
 * Share the invoice digitally. Where the device can share files (phones, tablets, Edge/Chrome on Windows), the PDF is
 * handed to the share sheet (WhatsApp, email, Nearby...). Otherwise a WhatsApp message with the bill summary opens,
 * addressed to the customer's mobile number. Returns how it was shared.
 */
export async function shareBill(bill: Bill, shopName: string, paper: PaperSize): Promise<'shared' | 'whatsapp' | 'cancelled'> {
  const text = billText(bill, shopName);
  try {
    const file = new File([await billPdf(bill, paper, false)], `${bill.bill_number}.pdf`, { type: 'application/pdf' });
    if (navigator.canShare?.({ files: [file] })) {
      await navigator.share({ files: [file], title: `Bill ${bill.bill_number}`, text });
      return 'shared';
    }
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') return 'cancelled'; // closed the share sheet
    if (!(e instanceof DOMException)) throw e;                                   // the PDF itself failed
  }
  const to = bill.customer?.phone ? `91${bill.customer.phone}` : '';
  window.open(`https://wa.me/${to}?text=${encodeURIComponent(text)}`, '_blank', 'noopener,noreferrer');
  return 'whatsapp';
}

export async function downloadBillPdf(bill: Bill, paper: PaperSize, duplicate = false): Promise<void> {
  const url = URL.createObjectURL(await billPdf(bill, paper, duplicate));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${bill.bill_number}${duplicate ? '-duplicate' : ''}-${paper}.pdf`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Same rule as the server's mobile fields: exactly 10 digits, starting with 6, 7, 8 or 9. */
export const isValidMobile = (digits: string) => /^[6-9]\d{9}$/.test(digits);

/**
 * Keep only digits, never more than 10. A pasted "+91 98765 43210" or "098765 43210" keeps the
 * subscriber number instead of being cut to the wrong first 10 digits.
 */
export function sanitizeMobile(raw: string): string {
  let d = raw.replace(/\D/g, '');
  if (d.length > 10) {
    if (d.length === 12 && d.startsWith('91')) d = d.slice(2);
    else if (d.length === 11 && d.startsWith('0')) d = d.slice(1);
    else d = d.slice(0, 10);
  }
  return d;
}

/** Lenient parse used by search boxes (a typed "+91 98765 43210" still finds the customer). */
export function normalizePhone(raw: string): string | null {
  let d = raw.replace(/\D/g, '');
  if (d.length === 12 && d.startsWith('91')) d = d.slice(2);
  else if (d.length === 11 && d.startsWith('0')) d = d.slice(1);
  return /^[6-9]\d{9}$/.test(d) ? d : null;
}

export const formatPhone = (p: string | null) => (p && p.length === 10 ? `${p.slice(0, 5)} ${p.slice(5)}` : p ?? '—');

/** Discount boxes accept rupee amounts only: digits with at most 2 decimals (same rule as the API). */
const DISCOUNT_FORMAT = /^\d{0,7}(\.\d{0,2})?$/;
export const DISCOUNT_NEGATIVE = 'Discount cannot be negative';

/** Why a typed or pasted discount cannot be accepted, or null if it can. The value is never altered to fit. */
export function discountInputError(raw: string): string | null {
  if (raw.includes('-') || raw.includes('−')) return DISCOUNT_NEGATIVE;
  if (!DISCOUNT_FORMAT.test(raw)) return 'Enter an amount like 10 or 12.50 (numbers only, up to 2 decimals)';
  return null;
}

/** Turn a FastAPI error body (string detail or pydantic list) into one readable line. */
export async function errorMessage(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === 'string') return body.detail;
    if (Array.isArray(body.detail) && body.detail[0]?.msg) {
      const msg = String(body.detail[0].msg);
      if (msg.startsWith('Value error, ')) return msg.replace(/^Value error, /, '');   // our own messages name their field
      // a built-in check ("Input should be a valid number"): say which field it is about
      const field = [...(body.detail[0].loc ?? [])].reverse().find((x: unknown) => typeof x === 'string' && x !== 'body');
      return field ? `${String(field).replace(/_/g, ' ').replace(/^./, c => c.toUpperCase())}: ${msg}` : msg;
    }
  } catch {}
  return fallback;
}

/** The outcome of a GET, shareable between callers. */
export type Fetched = { status: number; ok: boolean; data: unknown; error: string };

// Identical GETs that are still on their way share one network request. React (in development) starts every page
// twice; without this the first request was cancelled and repeated, and quick re-renders asked for the same data twice.
const inFlight = new Map<string, Promise<Fetched>>();

const RETRY_STATUSES = [500, 502, 504];

/**
 * A GET, tried a second time after a short pause if the connection dropped or the dev proxy answered 500/502/504.
 * The /api proxy reuses connections the API may have just closed (uvicorn closes idle ones after 5 s unless started
 * with --timeout-keep-alive 75); the request then fails although the API is fine. GETs only read, so one retry is safe.
 */
async function getOnceMore(path: string): Promise<Response> {
  const once = () => fetch(path, { credentials: 'include', cache: 'no-store' });
  const pause = () => new Promise(r => setTimeout(r, 300));
  let res: Response;
  try {
    res = await once();
  } catch {
    await pause();
    return once();
  }
  if (RETRY_STATUSES.includes(res.status)) {
    await pause();
    res = await once();
  }
  return res;
}

/**
 * GET with the session cookie, shared with any identical request already in flight. A caller's `signal` only
 * stops that caller waiting (it rejects with AbortError); the shared request itself is never cancelled.
 */
export function fetchShared(path: string, signal?: AbortSignal): Promise<Fetched> {
  if (signal?.aborted) return Promise.reject(new DOMException('Aborted', 'AbortError'));
  let request = inFlight.get(path);
  if (!request) {
    request = (async () => {
      const res = await getOnceMore(path);
      if (!res.ok) return { status: res.status, ok: false, data: null, error: await errorMessage(res, `Request failed (${res.status})`) };
      return { status: res.status, ok: true, data: await res.json(), error: '' };
    })().finally(() => inFlight.delete(path));
    inFlight.set(path, request);
  }
  if (!signal) return request;
  return Promise.race([
    request,
    new Promise<never>((_, reject) => signal.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')), { once: true })),
  ]);
}

/** GET JSON with the session cookie; redirects on 401/403 like the other pages do. */
export async function getJSON<T>(path: string, signal?: AbortSignal): Promise<T | null> {
  const r = await fetchShared(path, signal);
  if (r.status === 401) {
    hardRedirect('/login');
    return null;
  }
  if (r.status === 403) {
    hardRedirect('/403');
    return null;
  }
  if (!r.ok) throw new Error(r.error);
  return r.data as T;
}
