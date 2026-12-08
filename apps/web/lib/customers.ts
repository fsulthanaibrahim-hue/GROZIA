/**
 * Customer profiles: the shape every screen uses and the form rules. The rules match the API
 * (services/api/app/services/customers.py), which checks everything again.
 */
import { isValidMobile } from '@/lib/billing';

export type Customer = {
  id: number;
  name: string;
  phone: string | null;
  email: string | null;
  address: string | null;
  city: string | null;
  state: string | null;
  country: string | null;
  postal_code: string | null;
  date_of_birth: string | null; // YYYY-MM-DD
  notes: string | null;
  created_at: string | null;
  updated_at: string | null;
  credit_limit?: number;
  credit_days?: number;
};

export type CustomerReturn = {
  id: number; number: string; created_at: string; status: import('@/lib/returns').ReturnStatus;
  bill_id: number; bill_number: string; product_name: string; quantity: number; refund_amount: number; reason: string;
  refund_method: string | null; refunded_at: string | null;
};

export type CustomerProfile = {
  customer: Customer & { credit_limit: number; credit_days?: number };
  summary: { visits: number; total_spent: number; total_paid: number; outstanding: number; refunded: number;
             last_visit: string | null; first_visit: string | null };
  returns: CustomerReturn[];
  can: { edit: boolean; edit_credit_limit: boolean };
};

export const INDIA = 'India';

export const INDIAN_STATES = [
  'Andhra Pradesh', 'Arunachal Pradesh', 'Assam', 'Bihar', 'Chhattisgarh', 'Goa', 'Gujarat', 'Haryana',
  'Himachal Pradesh', 'Jharkhand', 'Karnataka', 'Kerala', 'Madhya Pradesh', 'Maharashtra', 'Manipur', 'Meghalaya',
  'Mizoram', 'Nagaland', 'Odisha', 'Punjab', 'Rajasthan', 'Sikkim', 'Tamil Nadu', 'Telangana', 'Tripura',
  'Uttar Pradesh', 'Uttarakhand', 'West Bengal',
  'Andaman and Nicobar Islands', 'Chandigarh', 'Dadra and Nagar Haveli and Daman and Diu', 'Delhi',
  'Jammu and Kashmir', 'Ladakh', 'Lakshadweep', 'Puducherry',
] as const;

/** Suggestions for the Country box; any other country can be typed. */
export const COUNTRIES = [
  'India', 'Bangladesh', 'Bhutan', 'Nepal', 'Sri Lanka', 'Maldives', 'United Arab Emirates', 'Saudi Arabia', 'Qatar',
  'Oman', 'Kuwait', 'Bahrain', 'Singapore', 'Malaysia', 'United Kingdom', 'United States', 'Canada', 'Australia',
];

/** The editable fields, as text (what the form holds). */
export type CustomerForm = {
  name: string; phone: string; email: string; address: string; city: string; state: string; country: string;
  postal_code: string; date_of_birth: string; notes: string; credit_limit: string; credit_days: string;
};
export type FormErrors = Partial<Record<keyof CustomerForm, string>>;

export const FIELD_LABEL: Record<keyof CustomerForm, string> = {
  name: 'Full name', phone: 'Mobile number', email: 'Email address', address: 'Address / house name',
  city: 'Place / city', state: 'State', country: 'Country', postal_code: 'PIN / postal code',
  date_of_birth: 'Date of birth', notes: 'Customer notes', credit_limit: 'Credit limit', credit_days: 'Days to pay',
};

const hasAddress = (c: Pick<Customer, 'address' | 'city' | 'state' | 'postal_code'>) =>
  !!(c.address || c.city || c.state || c.postal_code);

export function toForm(c: Customer | null): CustomerForm {
  // The shop is in India: a new customer, or one with no address yet (e.g. added at the till), starts with India.
  const country = !c || (!c.country && !hasAddress(c)) ? INDIA : c.country ?? '';
  return {
    name: c?.name ?? '', phone: c?.phone ?? '', email: c?.email ?? '', address: c?.address ?? '', city: c?.city ?? '',
    state: c?.state ?? '', country, postal_code: c?.postal_code ?? '',
    date_of_birth: c?.date_of_birth ?? '', notes: c?.notes ?? '',
    credit_limit: c?.credit_limit ? String(c.credit_limit) : '',
    credit_days: String(c?.credit_days ?? 30),
  };
}

const oneLine = (s: string) => s.trim().replace(/\s+/g, ' ');
const isIndia = (country: string) => oneLine(country).toLowerCase() === 'india';

export const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function todayIST(): string {
  return new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });
}

/** Field-by-field problems with the form (empty object: ready to save). */
export function validateCustomer(f: CustomerForm, opts: { creditLimit?: 'required' | 'optional' | 'hidden'; phoneOptional?: boolean } = {}): FormErrors {
  const e: FormErrors = {};
  if (!oneLine(f.name)) e.name = 'Enter the customer’s full name.';
  else if (oneLine(f.name).length > 200) e.name = 'Full name can be at most 200 characters.';
  if (!f.phone) { if (!opts.phoneOptional) e.phone = 'Mobile number is required.'; }
  else if (!isValidMobile(f.phone)) e.phone = 'Enter a valid 10-digit mobile number starting with 6, 7, 8 or 9.';
  const email = f.email.trim();
  if (email && !EMAIL_RE.test(email)) e.email = 'Enter a valid email address, like name@example.com.';
  if (f.address.trim().length > 300) e.address = 'Address can be at most 300 characters.';
  if (oneLine(f.city).length > 100) e.city = 'Place / city can be at most 100 characters.';
  if (oneLine(f.country).length > 100) e.country = 'Country can be at most 100 characters.';
  if (isIndia(f.country) && f.state && !INDIAN_STATES.some(s => s.toLowerCase() === oneLine(f.state).toLowerCase()))
    e.state = 'Choose a state or union territory of India.';
  else if (oneLine(f.state).length > 100) e.state = 'State can be at most 100 characters.';
  const pin = oneLine(f.postal_code);
  if (pin) {
    if (isIndia(f.country)) { if (!/^[1-9]\d{5}$/.test(pin)) e.postal_code = 'An Indian PIN code is 6 digits and does not start with 0.'; }
    else if (!/^[A-Za-z0-9][A-Za-z0-9 -]{1,9}$/.test(pin)) e.postal_code = 'Use 2–10 letters, digits, spaces or dashes.';
  }
  if (f.date_of_birth) {
    if (f.date_of_birth > todayIST()) e.date_of_birth = 'Date of birth cannot be in the future.';
    else if (f.date_of_birth < '1900-01-01') e.date_of_birth = 'Enter a date after 1900.';
  }
  if (f.notes.trim().length > 1000) e.notes = 'Notes can be at most 1000 characters.';
  if (opts.creditLimit && opts.creditLimit !== 'hidden') {
    const raw = f.credit_limit.trim();
    const n = Number(raw);
    if (!raw) { if (opts.creditLimit === 'required') e.credit_limit = 'Enter a credit limit above ₹0.'; }
    else if (!Number.isFinite(n) || n < 0) e.credit_limit = 'Credit limit must be ₹0 or more.';
    else if (opts.creditLimit === 'required' && n <= 0) e.credit_limit = 'Enter a credit limit above ₹0.';
    const d = Number(f.credit_days.trim() || '30');
    if (!Number.isInteger(d) || d < 0 || d > 365) e.credit_days = 'Days to pay must be a whole number from 0 to 365.';
  }
  return e;
}

/** The request body. With `original`, only the fields that changed (a partial update never blanks the others). */
export function toPayload(f: CustomerForm, original: Customer | null, withCredit: boolean): Record<string, unknown> {
  const india = isIndia(f.country);
  const next: Record<string, unknown> = {
    name: oneLine(f.name),
    phone: f.phone || null,
    email: f.email.trim().toLowerCase() || null,
    address: oneLine(f.address) || null,
    city: oneLine(f.city) || null,
    state: oneLine(f.state) || null,
    country: india ? INDIA : oneLine(f.country) || null,
    postal_code: oneLine(f.postal_code).toUpperCase() || null,
    date_of_birth: f.date_of_birth || null,
    notes: f.notes.trim() || null,
  };
  if (withCredit) {
    next.credit_limit = f.credit_limit.trim() ? Number(f.credit_limit) : 0;
    next.credit_days = f.credit_days.trim() ? Number(f.credit_days) : 30;
  }
  if (!original) {
    if (next.country === INDIA && !hasAddress(next as Customer)) next.country = null; // the default alone is not an address
    return next;
  }
  const changed: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(next)) {
    const before = (original as Record<string, unknown>)[k] ?? (k === 'credit_limit' ? 0 : k === 'credit_days' ? 30 : null);
    if (v !== before) changed[k] = v;
  }
  if (changed.phone === null && original.phone === null) delete changed.phone; // older record without a mobile
  // The India default alone is not an address: only save a country when some part of the address is filled in.
  if (!original.country && !hasAddress({ address: next.address as string | null, city: next.city as string | null,
                                          state: next.state as string | null, postal_code: next.postal_code as string | null }))
    delete changed.country;
  return changed;
}

/** "Rose Villa, MG Road, Kochi, Kerala 682016, India" (parts that are missing are left out). */
export function fullAddress(c: Pick<Customer, 'address' | 'city' | 'state' | 'postal_code' | 'country'>): string | null {
  const region = [c.state, c.postal_code].filter(Boolean).join(' ');
  const parts = [c.address, c.city, region, c.country].filter(Boolean);
  return parts.length ? parts.join(', ') : null;
}
