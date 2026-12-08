'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Vendor } from '@/lib/vendors';
import { useCurrentUser } from '@/lib/user-context';
import { INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';

const FIELDS: [keyof Vendor | 'opening_balance', string, string?][] = [
  ['company_name', 'Company name'], ['gstin', 'GSTIN', '33ABCDE1234F1Z5'], ['registration_number', 'Registration no.'], ['phone', 'Company phone', 'Mobile or 044 2345 6789'],
  ['email', 'Company email'], ['address', 'Address'], ['salesperson_name', 'Salesperson'], ['salesperson_phone', 'Salesperson phone', '10-digit mobile'],
  ['salesperson_email', 'Salesperson email'], ['alternative_contact', 'Alternative contact'], ['bank_account_name', 'Bank account name'],
  ['bank_account_number', 'Account number'], ['bank_ifsc', 'IFSC', 'HDFC0001234'], ['bank_name', 'Bank'], ['upi_id', 'UPI ID'],
  ['payment_terms_days', 'Payment terms (days)'], ['credit_limit', 'Credit limit ₹'], ['logo_url', 'Logo URL', 'https://…/logo.png'],
];

/** Add (or, with `vendor`, edit) a vendor. The opening balance is Owner-only and only when adding. */
export function VendorForm({ vendor, onClose, onSaved }: { vendor?: Vendor; onClose: () => void; onSaved?: (v: Vendor) => void }) {
  const router = useRouter();
  const me = useCurrentUser();
  const [f, setF] = useState<Record<string, string>>(() => Object.fromEntries(FIELDS.map(([k]) => [k, vendor && k in vendor && vendor[k as keyof Vendor] != null ? String(vendor[k as keyof Vendor]) : ''])));
  const [categories, setCategories] = useState((vendor?.categories ?? []).join(', '));
  const [notes, setNotes] = useState(vendor?.notes ?? '');
  const [active, setActive] = useState(vendor?.is_active ?? true);
  const [opening, setOpening] = useState('');
  const [error, setError] = useState('');
  // the field the server (or the checks below) found wrong: its message is shown under it
  const [fieldError, setFieldError] = useState<{ field: string; message: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = (field: string, message: string) => { setFieldError({ field, message }); setError(`${message} Nothing was saved.`); };
  const submit = async () => {
    if (busy) return;                       // one save at a time
    setError('');
    setFieldError(null);
    if (f.company_name.trim().length < 2) return fail('company_name', 'Company name: at least 2 characters.');
    if (f.payment_terms_days.trim() && !/^\d{1,3}$/.test(f.payment_terms_days.trim())) return fail('payment_terms_days', 'Payment terms: a whole number of days, like 30.');
    if (f.credit_limit.trim() && !/^[\d,]+(\.\d{1,2})?$/.test(f.credit_limit.trim().replace(/^₹\s*/, ''))) return fail('credit_limit', 'Credit limit: an amount like 50000 or 50,000.00.');
    if (opening.trim() && !/^[\d,]+(\.\d{1,2})?$/.test(opening.trim())) return fail('opening_balance', 'Opening balance: an amount like 12500 or 12,500.00.');
    const body: Record<string, unknown> = { ...Object.fromEntries(FIELDS.map(([k]) => [k, f[k]?.trim() || null])), notes: notes.trim() || null, is_active: active,
      categories: categories.split(',').map(c => c.trim()).filter(Boolean) };
    body.payment_terms_days = f.payment_terms_days.trim() ? Number(f.payment_terms_days.trim()) : null;
    if (!vendor && opening.trim()) body.opening_balance = opening.trim().replace(/,/g, '');
    setBusy(true);
    try {
      const res = await fetch(vendor ? `/api/vendors/${vendor.id}` : '/api/vendors', {
        method: vendor ? 'PUT' : 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        // a validation error names its field: show the message under that field and keep everything typed
        const first = Array.isArray(data?.detail) ? data.detail[0] : null;
        const field = first?.loc?.[first.loc.length - 1];
        const message = first ? String(first.msg).replace(/^Value error, /, '') : typeof data?.detail === 'string' ? data.detail
          : res.status === 403 ? 'You do not have permission to do this.' : 'Could not save. Try again.';
        if (typeof field === 'string') return fail(field, message);
        return setError(`${message} Nothing was saved.`);
      }
      if (onSaved) onSaved(data as Vendor); else router.push(`/vendors/${(data as Vendor).id}?added=1`);
    } catch {
      setError('Could not reach the server. Nothing was saved; your entries are kept.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={vendor ? `Edit ${vendor.company_name}` : 'Add vendor'} size="xl" onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : vendor ? 'Save changes' : 'Add vendor'}</button></>}>
      <div className="grid gap-3 px-6 py-5 sm:grid-cols-2 lg:grid-cols-3">
        {FIELDS.map(([k, label, ph]) => (
          <label key={k} className="text-sm font-semibold">{label}
            <input value={f[k] ?? ''} placeholder={ph} aria-invalid={fieldError?.field === k || undefined}
              aria-describedby={fieldError?.field === k ? `vf-${k}-err` : undefined}
              onChange={e => { setF(s => ({ ...s, [k]: e.target.value })); if (fieldError?.field === k) setFieldError(null); }}
              className={`${INPUT} mt-1 py-2 text-sm ${fieldError?.field === k ? 'border-danger-strong ring-2 ring-danger-strong/20' : ''}`} />
            {fieldError?.field === k && <span id={`vf-${k}-err`} className="mt-1 block text-xs font-medium text-danger-strong">{fieldError.message}</span>}
          </label>
        ))}
        <label className="text-sm font-semibold sm:col-span-2">Product categories (comma separated)
          <input value={categories} onChange={e => setCategories(e.target.value)} placeholder="Dairy, Grocery" className={`${INPUT} mt-1 py-2 text-sm`} />
        </label>
        {!vendor && me?.role === 'Owner' && (
          <label className="text-sm font-semibold">Opening balance owed ₹
            <input value={opening} inputMode="decimal" onChange={e => setOpening(e.target.value)} placeholder="0" className={`${INPUT} mt-1 py-2 text-sm`} />
          </label>
        )}
        <label className="text-sm font-semibold sm:col-span-2 lg:col-span-3">Notes
          <textarea value={notes} maxLength={1000} rows={2} onChange={e => setNotes(e.target.value)} className={`${INPUT} mt-1 text-sm`} />
        </label>
        <label className="flex items-center gap-2 text-sm font-semibold"><input type="checkbox" checked={active} onChange={e => setActive(e.target.checked)} className="h-4 w-4 accent-ink" /> Active</label>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink sm:col-span-2 lg:col-span-3">{error}</p>}
      </div>
    </Modal>
  );
}
