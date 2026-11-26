import { hardRedirect } from '@/lib/navigation';

export type Product = { id: number; name: string; category: string; price: number; gst_rate?: number | null };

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

export type Bill = {
  id: number;
  bill_number: string;
  created_at: string;
  cashier: string;
  payment_method: 'cash' | 'card' | 'upi';
  payment_status: string;
  amount_tendered: number | null;
  change_due: number | null;
  payment_reference: string | null;
  subtotal: number;
  bill_discount: number;
  discount_total: number;
  total: number;
  item_count: number;
  customer: { id: number; name: string; phone: string | null } | null;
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
};

export type PaperSize = '80mm' | '58mm' | 'a4';
export const PAPER_LABEL: Record<PaperSize, string> = { '80mm': '80 mm thermal', '58mm': '58 mm thermal', a4: 'A4 invoice' };

export type CustomerSummary = {
  id: number;
  name: string;
  phone: string | null;
  credit_limit: number;
  member_since: string | null;
  visits: number;
  total_spent: number;
  last_visit: string | null;
  first_visit: string | null;
};

export const PAYMENT_LABEL: Record<Bill['payment_method'], string> = { cash: 'Cash', card: 'Card', upi: 'UPI' };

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
export async function downloadBillPdf(bill: Bill, paper: PaperSize, duplicate = false): Promise<void> {
  const params = new URLSearchParams({ paper, copy: duplicate ? 'duplicate' : 'original' });
  const res = await fetch(`/api/bills/${bill.id}/pdf?${params}`, { credentials: 'include', cache: 'no-store' });
  if (!res.ok) throw new Error(await errorMessage(res, 'Could not create the PDF.'));
  const url = URL.createObjectURL(await res.blob());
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
    if (Array.isArray(body.detail) && body.detail[0]?.msg) return String(body.detail[0].msg).replace(/^Value error, /, '');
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
