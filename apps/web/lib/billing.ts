export type Product = { id: number; name: string; category: string; price: number };

export type BillItem = {
  product_id: number | null;
  name: string;
  unit_price: number;
  quantity: number;
  discount: number;
  line_total: number;
};

export type Bill = {
  id: number;
  bill_number: string;
  created_at: string;
  cashier: string;
  payment_method: 'cash' | 'card' | 'upi';
  subtotal: number;
  bill_discount: number;
  discount_total: number;
  total: number;
  item_count: number;
  customer: { id: number; name: string; phone: string | null } | null;
  items: BillItem[];
};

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

export const dateTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : '—';

export const dateOnly = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString('en-IN', { dateStyle: 'medium' }) : '—';

/** Mirror of the server's normalize_phone: returns 10 digits, or null if not a valid mobile number. */
export function normalizePhone(raw: string): string | null {
  let d = raw.replace(/\D/g, '');
  if (d.length === 12 && d.startsWith('91')) d = d.slice(2);
  else if (d.length === 11 && d.startsWith('0')) d = d.slice(1);
  return /^[6-9]\d{9}$/.test(d) ? d : null;
}

export const formatPhone = (p: string | null) => (p && p.length === 10 ? `${p.slice(0, 5)} ${p.slice(5)}` : p ?? '—');

/** Turn a FastAPI error body (string detail or pydantic list) into one readable line. */
export async function errorMessage(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === 'string') return body.detail;
    if (Array.isArray(body.detail) && body.detail[0]?.msg) return body.detail[0].msg;
  } catch {}
  return fallback;
}

/** GET JSON with the session cookie; redirects on 401/403 like the other pages do. */
export async function getJSON<T>(path: string, signal?: AbortSignal): Promise<T | null> {
  const res = await fetch(path, { credentials: 'include', cache: 'no-store', signal });
  if (res.status === 401) {
    window.location.href = '/login';
    return null;
  }
  if (res.status === 403) {
    window.location.href = '/403';
    return null;
  }
  if (!res.ok) throw new Error(await errorMessage(res, `Request failed (${res.status})`));
  return res.json();
}
