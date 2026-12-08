'use client';

import { useCallback, useEffect, useId, useState } from 'react';
import { CheckCircle2, Mail, MapPin, Pencil, Phone, UserRound } from 'lucide-react';
import { Bill, PAYMENT_LABEL, dateOnly, dateTime, formatPhone, getJSON, inr, sanitizeMobile } from '@/lib/billing';
import {
  COUNTRIES, Customer, CustomerForm, CustomerProfile, FIELD_LABEL, FormErrors, INDIAN_STATES, EMAIL_RE,
  fullAddress, toForm, toPayload, todayIST, validateCustomer,
} from '@/lib/customers';
import { send } from '@/lib/accounts';
import { usePagedList } from '@/lib/pagination';
import { BillModal, BillRow, FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN, PaymentStatusBadge, payStatus } from '@/components/billing';
import { PhoneInput } from '@/components/phone-input';
import { Pagination } from '@/components/pagination';
import { StatusBadge } from '@/components/returns';
import { CustomerAccountPanel } from '@/components/customer-account';

const LABEL = 'mb-1.5 block text-sm font-semibold';
const OPTIONAL = <span className="font-normal text-ink/55">(optional)</span>;
const ERR_BOX = 'rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink';

type Saved = { customer: Customer };

function FieldError({ id, message }: { id: string; message?: string }) {
  return message ? <p id={id} className="mt-1 text-xs text-danger-strong">{message}</p> : null;
}

/**
 * Add or edit a customer. Creating sends every field; editing sends only what changed, so saving one field never
 * blanks the others. Used on the Customers page (POST / PATCH /api/customers) and inside the returns workflow
 * (PATCH /api/returns/bills/{id}/customer), where the credit limit is hidden.
 */
export function CustomerFormModal({
  title, customer, endpoint, method, creditLimit = 'hidden', initial, onClose, onSaved,
}: {
  title: string;
  customer: Customer | null;
  /** Starting values for a new customer (e.g. the mobile number already typed at the till). */
  initial?: Partial<CustomerForm>;
  endpoint: string;
  method: 'POST' | 'PATCH';
  creditLimit?: 'required' | 'optional' | 'hidden';
  onClose: () => void;
  onSaved: (c: Customer, message: string) => void;
}) {
  const uid = useId();
  const [form, setForm] = useState<CustomerForm>(() => ({ ...toForm(customer), ...initial }));
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const opts = { creditLimit, phoneOptional: customer !== null && !customer.phone };
  const errors: FormErrors = submitted ? validateCustomer(form, opts) : {};
  const india = form.country.trim().toLowerCase() === 'india';

  const set = <K extends keyof CustomerForm>(k: K, v: CustomerForm[K]) => setForm(f => ({ ...f, [k]: v }));
  const id = (k: keyof CustomerForm) => `${uid}-${k}`;
  const aria = (k: keyof CustomerForm) => (errors[k] ? { 'aria-invalid': true, 'aria-describedby': `${id(k)}-err` } : {});
  const cls = (k: keyof CustomerForm) => `${INPUT} ${errors[k] ? 'border-danger' : ''}`;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    setError('');
    const problems = validateCustomer(form, opts);
    if (Object.keys(problems).length) {
      document.getElementById(id(Object.keys(problems)[0] as keyof CustomerForm))?.focus();
      return;
    }
    const body = toPayload(form, customer, creditLimit !== 'hidden');
    if (customer && Object.keys(body).length === 0) {
      setError('Nothing has changed.');
      return;
    }
    setSaving(true);
    const r = await send<Saved>(endpoint, method, body);
    setSaving(false);
    if (!r.ok) return setError(r.error);
    const name = r.data.customer.name;
    onSaved(r.data.customer, customer ? `${name}'s details were saved.` : `${name} was added.`);
  };

  return (
    <Modal title={title} onClose={() => !saving && onClose()} size="lg"
      footer={<>
        <button type="button" onClick={onClose} disabled={saving} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button type="submit" form={`${uid}-form`} disabled={saving} className={`flex-1 ${PRIMARY_BTN}`}>
          {saving ? 'Saving…' : customer ? 'Save changes' : 'Add customer'}
        </button>
      </>}>
      <form id={`${uid}-form`} onSubmit={submit} noValidate className="space-y-6 px-6 py-5">
        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-3 text-xs font-semibold uppercase tracking-wide text-ink/55">Customer</legend>
          <div>
            <label htmlFor={id('name')} className={LABEL}>Full name</label>
            <input id={id('name')} autoFocus autoComplete="off" maxLength={200} value={form.name} onChange={e => set('name', e.target.value)}
              placeholder="e.g. Priya Menon" className={cls('name')} {...aria('name')} />
            <FieldError id={`${id('name')}-err`} message={errors.name} />
          </div>
          <div>
            <label htmlFor={id('phone')} className={LABEL}>Mobile number {opts.phoneOptional && OPTIONAL}</label>
            <PhoneInput id={id('phone')} value={form.phone} onChange={v => set('phone', sanitizeMobile(v))} required={!opts.phoneOptional}
              status={errors.phone ? <span className="text-danger-strong">{errors.phone}</span> : undefined} />
          </div>
          <div className="sm:col-span-2">
            <label htmlFor={id('email')} className={LABEL}>Email address {OPTIONAL}</label>
            <input id={id('email')} type="email" inputMode="email" autoComplete="off" maxLength={254} value={form.email}
              onChange={e => set('email', e.target.value)} placeholder="name@example.com" className={cls('email')} {...aria('email')} />
            <FieldError id={`${id('email')}-err`} message={errors.email} />
          </div>
        </fieldset>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-3 text-xs font-semibold uppercase tracking-wide text-ink/55">Address {OPTIONAL}</legend>
          <div className="sm:col-span-2">
            <label htmlFor={id('address')} className={LABEL}>{FIELD_LABEL.address}</label>
            <input id={id('address')} autoComplete="off" maxLength={300} value={form.address} onChange={e => set('address', e.target.value)}
              placeholder="House name, street, area" className={cls('address')} {...aria('address')} />
            <FieldError id={`${id('address')}-err`} message={errors.address} />
          </div>
          <div>
            <label htmlFor={id('city')} className={LABEL}>{FIELD_LABEL.city}</label>
            <input id={id('city')} autoComplete="off" maxLength={100} value={form.city} onChange={e => set('city', e.target.value)}
              placeholder="e.g. Kochi" className={cls('city')} {...aria('city')} />
            <FieldError id={`${id('city')}-err`} message={errors.city} />
          </div>
          <div>
            <label htmlFor={id('country')} className={LABEL}>{FIELD_LABEL.country}</label>
            <input id={id('country')} list={`${uid}-countries`} autoComplete="off" maxLength={100} value={form.country}
              onChange={e => set('country', e.target.value)} placeholder="India" className={cls('country')} {...aria('country')} />
            <datalist id={`${uid}-countries`}>{COUNTRIES.map(c => <option key={c} value={c} />)}</datalist>
            <FieldError id={`${id('country')}-err`} message={errors.country} />
          </div>
          <div>
            <label htmlFor={id('state')} className={LABEL}>{india ? 'State / union territory' : FIELD_LABEL.state}</label>
            {india ? (
              <select id={id('state')} value={INDIAN_STATES.find(s => s.toLowerCase() === form.state.trim().toLowerCase()) ?? form.state}
                onChange={e => set('state', e.target.value)} className={cls('state')} {...aria('state')}>
                <option value="">Choose a state</option>
                {form.state && !INDIAN_STATES.some(s => s.toLowerCase() === form.state.trim().toLowerCase()) && <option value={form.state}>{form.state}</option>}
                {INDIAN_STATES.map(s => <option key={s} value={s}>{s}</option>)}
              </select>
            ) : (
              <input id={id('state')} autoComplete="off" maxLength={100} value={form.state} onChange={e => set('state', e.target.value)}
                placeholder="State, province or region" className={cls('state')} {...aria('state')} />
            )}
            <FieldError id={`${id('state')}-err`} message={errors.state} />
          </div>
          <div>
            <label htmlFor={id('postal_code')} className={LABEL}>{india ? 'PIN code' : FIELD_LABEL.postal_code}</label>
            <input id={id('postal_code')} autoComplete="off" inputMode={india ? 'numeric' : 'text'} maxLength={india ? 6 : 10}
              value={form.postal_code}
              onChange={e => set('postal_code', india ? e.target.value.replace(/\D/g, '').slice(0, 6) : e.target.value)}
              placeholder={india ? '682016' : 'Postal code'} className={`${cls('postal_code')} tabular-nums`} {...aria('postal_code')} />
            <FieldError id={`${id('postal_code')}-err`} message={errors.postal_code} />
          </div>
        </fieldset>

        <fieldset className="grid gap-4 sm:grid-cols-2">
          <legend className="mb-3 text-xs font-semibold uppercase tracking-wide text-ink/55">More details {OPTIONAL}</legend>
          <div>
            <label htmlFor={id('date_of_birth')} className={LABEL}>{FIELD_LABEL.date_of_birth}</label>
            <input id={id('date_of_birth')} type="date" min="1900-01-01" max={todayIST()} value={form.date_of_birth}
              onChange={e => set('date_of_birth', e.target.value)} className={cls('date_of_birth')} {...aria('date_of_birth')} />
            <FieldError id={`${id('date_of_birth')}-err`} message={errors.date_of_birth} />
          </div>
          {creditLimit !== 'hidden' && (
            <div>
              <label htmlFor={id('credit_limit')} className={LABEL}>
                Credit limit (₹) {creditLimit === 'optional' && OPTIONAL}
              </label>
              <input id={id('credit_limit')} type="number" min="0" step="any" inputMode="decimal" value={form.credit_limit}
                onChange={e => set('credit_limit', e.target.value)} placeholder={creditLimit === 'optional' ? 'No credit' : 'e.g. 5000'}
                className={`${cls('credit_limit')} tabular-nums`} {...aria('credit_limit')} />
              <FieldError id={`${id('credit_limit')}-err`} message={errors.credit_limit} />
            </div>
          )}
          {creditLimit !== 'hidden' && (
            <div>
              <label htmlFor={id('credit_days')} className={LABEL}>Days to pay a bill on account</label>
              <input id={id('credit_days')} type="number" min="0" max="365" step="1" inputMode="numeric" value={form.credit_days}
                onChange={e => set('credit_days', e.target.value)} className={`${cls('credit_days')} tabular-nums`} {...aria('credit_days')} />
              <FieldError id={`${id('credit_days')}-err`} message={errors.credit_days} />
            </div>
          )}
          <div className="sm:col-span-2">
            <label htmlFor={id('notes')} className={LABEL}>{FIELD_LABEL.notes}</label>
            <textarea id={id('notes')} rows={2} maxLength={1000} value={form.notes} onChange={e => set('notes', e.target.value)}
              placeholder="Preferences or anything staff should know" className={cls('notes')} {...aria('notes')} />
            <FieldError id={`${id('notes')}-err`} message={errors.notes} />
          </div>
        </fieldset>

        {submitted && Object.keys(errors).length > 0 && (
          <p role="alert" className={ERR_BOX}>Check the highlighted {Object.keys(errors).length === 1 ? 'field' : 'fields'}.</p>
        )}
        {error && <p role="alert" className={ERR_BOX}>{error}</p>}
      </form>
    </Modal>
  );
}

/** Label/value pairs for a customer's details. */
function DetailList({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <dt className="text-xs text-ink/60">{k}</dt>
          <dd className="break-words text-sm font-medium">{v || <span className="font-normal text-ink/45">Not added</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

export type ProfileTab = 'details' | 'account' | 'purchases' | 'payments' | 'returns';

/** Full customer profile: details, purchase and payment history, balance, returns, and Edit for permitted roles. */
export function CustomerProfileModal({ customerId, onClose, onChanged, initialTab = 'details' }: {
  customerId: number;
  onClose: () => void;
  onChanged?: () => void;
  initialTab?: ProfileTab;
}) {
  const [profile, setProfile] = useState<CustomerProfile | null>(null);
  const [error, setError] = useState('');
  const [tab, setTab] = useState<ProfileTab>(initialTab);
  const [editing, setEditing] = useState(false);
  const [saved, setSaved] = useState('');
  const [receipt, setReceipt] = useState<Bill | null>(null);
  const bills = usePagedList<Bill>(String(customerId), (page, size) =>
    `/api/customers/${customerId}/history?page=${page}&page_size=${size}`);

  const load = useCallback(async () => {
    try {
      const p = await getJSON<CustomerProfile>(`/api/customers/${customerId}`);
      if (p) { setProfile(p); setError(''); }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the customer.');
    }
  }, [customerId]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    load();
  }, [load]);

  if (receipt) return <BillModal bill={receipt} reprint onClose={() => setReceipt(null)} />;
  if (editing && profile) {
    return (
      <CustomerFormModal title={`Edit ${profile.customer.name}`} customer={profile.customer} method="PATCH"
        endpoint={`/api/customers/${customerId}`} creditLimit={!profile.can.edit_credit_limit ? 'hidden' : profile.customer.credit_limit > 0 ? 'required' : 'optional'}
        onClose={() => setEditing(false)}
        onSaved={async (_c, message) => { setEditing(false); setSaved(message); await load(); onChanged?.(); }} />
    );
  }

  const c = profile?.customer;
  const s = profile?.summary;
  const hasAccount = !!c && (c.credit_limit > 0 || (s?.outstanding ?? 0) > 0);
  const tabs: [ProfileTab, string][] = [['details', 'Details'], ...(hasAccount ? [['account', 'Credit account'] as [ProfileTab, string]] : []),
    ['purchases', 'Purchases'], ['payments', 'Payments'],
    ['returns', `Returns${profile?.returns.length ? ` (${profile.returns.length})` : ''}`]];

  return (
    <Modal title={c ? c.name : 'Customer'} onClose={onClose} size="xl">
      {!profile && !error && <p className="px-6 py-10 text-center text-ink/60" aria-busy="true">Loading customer…</p>}
      {error && <p role="alert" className={`m-6 ${ERR_BOX}`}>{error}</p>}
      {c && s && profile && (
        <div className="space-y-5 px-6 py-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink/70">
              <span className="inline-flex items-center gap-1.5 font-semibold tabular-nums text-ink"><Phone size={14} />{formatPhone(c.phone)}</span>
              {c.email && <span className="inline-flex items-center gap-1.5"><Mail size={14} />{c.email}</span>}
              <span>Registered {dateOnly(c.created_at)}</span>
            </p>
            {profile.can.edit && (
              <button onClick={() => { setSaved(''); setEditing(true); }} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}>
                <Pencil size={15} /> Edit customer
              </button>
            )}
          </div>
          {saved && <p role="status" className="flex items-center gap-2 rounded-md border border-success/30 bg-success/10 px-3 py-2 text-sm text-success-strong"><CheckCircle2 size={16} />{saved}</p>}

          <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-ink/15 bg-ink/15 sm:grid-cols-5">
            {([['Visits', String(s.visits)], ['Total purchases', inr(s.total_spent)], ['Total paid', inr(s.total_paid)],
               ['Outstanding credit', inr(s.outstanding)], ['Refunded', inr(s.refunded)]] as const).map(([k, v]) => (
              <div key={k} className="bg-surface px-3 py-2.5">
                <dt className="text-xs text-ink/60">{k}</dt>
                <dd className={`font-display truncate text-base font-extrabold tabular-nums ${k === 'Outstanding credit' && s.outstanding > 0 ? 'text-danger-strong' : ''}`}>{v}</dd>
              </div>
            ))}
          </dl>

          <div role="tablist" aria-label="Customer profile" className="flex gap-1 border-b border-ink/15">
            {tabs.map(([k, label]) => (
              <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                className={`-mb-px border-b-2 px-3 py-2 text-sm font-semibold ${FOCUS} ${tab === k ? 'border-ink text-ink' : 'border-transparent text-ink/60 hover:text-ink'}`}>
                {label}
              </button>
            ))}
          </div>

          {tab === 'details' && (
            <DetailList rows={[
              ['Full name', c.name],
              ['Mobile number', c.phone ? formatPhone(c.phone) : null],
              ['Email address', c.email],
              ['Full address', fullAddress(c)],
              ['Address / house name', c.address],
              ['Place / city', c.city],
              ['State', c.state],
              ['Country', c.country],
              ['PIN / postal code', c.postal_code],
              ['Date of birth', c.date_of_birth ? dateOnly(`${c.date_of_birth}T12:00:00+05:30`) : null],
              ['Credit limit', c.credit_limit > 0 ? `${inr(c.credit_limit)} · ${c.credit_days ?? 30} days to pay` : 'No credit'],
              ['Registered on', dateTime(c.created_at)],
              ['Last updated', c.updated_at ? dateTime(c.updated_at) : 'Never edited'],
              ['Customer notes', c.notes ? <span className="whitespace-pre-wrap">{c.notes}</span> : null],
            ]} />
          )}

          {tab === 'account' && <CustomerAccountPanel customerId={c.id} onChanged={async () => { await load(); bills.reload(); onChanged?.(); }} />}

          {(tab === 'purchases' || tab === 'payments') && (
            bills.error ? <p role="alert" className={ERR_BOX}>{bills.error}</p>
            : !bills.data ? <p className="py-6 text-center text-sm text-ink/60" aria-busy="true">Loading bills…</p>
            : bills.data.items.length === 0 ? <p className="rounded-lg border border-ink/15 px-4 py-8 text-center text-sm text-ink/60">No bills yet.</p>
            : (
              <div className="overflow-hidden rounded-lg border border-ink/15">
                {tab === 'purchases' ? (
                  <ul>{bills.data.items.map(b => <BillRow key={b.id} bill={b} onOpen={setReceipt} />)}</ul>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[600px] text-left text-sm tabular-nums">
                      <thead><tr className="border-b border-ink/15 text-xs text-ink/60">
                        <th className="px-4 py-2.5 font-medium">Date</th><th className="px-4 py-2.5 font-medium">Bill</th>
                        <th className="px-4 py-2.5 font-medium">Method</th><th className="px-4 py-2.5 text-right font-medium">Paid</th>
                        <th className="px-4 py-2.5 text-right font-medium">Balance</th><th className="px-4 py-2.5 font-medium">Status</th>
                      </tr></thead>
                      <tbody>
                        {bills.data.items.map(b => (
                          <tr key={b.id} className="border-b border-ink/10 last:border-b-0">
                            <td className="px-4 py-2.5">{dateTime(b.created_at)}</td>
                            <td className="px-4 py-2.5"><button onClick={() => setReceipt(b)} className={`font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{b.bill_number}</button></td>
                            <td className="px-4 py-2.5">{PAYMENT_LABEL[b.payment_method]}{b.payment_reference && <span className="block text-xs text-ink/55">Ref {b.payment_reference}</span>}</td>
                            <td className="px-4 py-2.5 text-right">{inr(b.amount_paid ?? 0)}</td>
                            <td className={`px-4 py-2.5 text-right ${(b.balance_due ?? 0) > 0 ? 'font-semibold text-danger-strong' : 'text-ink/55'}`}>{inr(b.balance_due ?? 0)}</td>
                            <td className="px-4 py-2.5"><PaymentStatusBadge status={payStatus(b.total, b.amount_paid ?? 0)} /></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <Pagination page={bills.page} pages={bills.data.pages} onPage={bills.setPage} busy={bills.loading} label="Bills" />
              </div>
            )
          )}
          {tab === 'payments' && profile.returns.some(r => r.refunded_at) && (
            <section>
              <h3 className="mb-2 text-sm font-semibold text-ink/70">Refunds paid to the customer</h3>
              <ul className="divide-y divide-ink/10 rounded-lg border border-ink/15 text-sm">
                {profile.returns.filter(r => r.refunded_at).map(r => (
                  <li key={r.id} className="flex flex-wrap justify-between gap-2 px-4 py-2.5 tabular-nums">
                    <span>{dateTime(r.refunded_at)} · {r.number} · {r.bill_number} · {PAYMENT_LABEL[r.refund_method as Bill['payment_method']] ?? r.refund_method}</span>
                    <span className="font-semibold">−{inr(r.refund_amount)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {tab === 'returns' && (profile.returns.length === 0 ? (
            <p className="rounded-lg border border-ink/15 px-4 py-8 text-center text-sm text-ink/60">No returns.</p>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-ink/15">
              <table className="w-full min-w-[640px] text-left text-sm tabular-nums">
                <thead><tr className="border-b border-ink/15 text-xs text-ink/60">
                  <th className="px-4 py-2.5 font-medium">Return</th><th className="px-4 py-2.5 font-medium">Bill</th>
                  <th className="px-4 py-2.5 font-medium">Product</th><th className="px-4 py-2.5 font-medium">Reason</th>
                  <th className="px-4 py-2.5 text-right font-medium">Refund</th><th className="px-4 py-2.5 font-medium">Status</th>
                </tr></thead>
                <tbody>
                  {profile.returns.map(r => (
                    <tr key={r.id} className="border-b border-ink/10 last:border-b-0">
                      <td className="px-4 py-2.5"><span className="font-semibold">{r.number}</span><span className="block text-xs text-ink/55">{dateOnly(r.created_at)}</span></td>
                      <td className="px-4 py-2.5">{r.bill_number}</td>
                      <td className="px-4 py-2.5">{r.quantity} × {r.product_name}</td>
                      <td className="px-4 py-2.5">{r.reason}</td>
                      <td className="px-4 py-2.5 text-right font-semibold">{inr(r.refund_amount)}</td>
                      <td className="px-4 py-2.5"><StatusBadge status={r.status} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
}

/**
 * The customer on the bill being returned. Shows their details, lets permitted staff add a missing email in place
 * or edit details in a modal. Saving updates the existing customer record only; the caller keeps all return state.
 */
export function ReturnCustomerPanel({ billId, customer, canEdit, onChange }: {
  billId: number;
  customer: Customer | null;
  canEdit: boolean;
  onChange: (c: Customer) => void;
}) {
  const uid = useId();
  const [editing, setEditing] = useState(false);
  const [email, setEmail] = useState('');
  const [emailError, setEmailError] = useState('');
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState('');
  const endpoint = `/api/returns/bills/${billId}/customer`;

  if (!customer) {
    return <p className="text-sm text-ink/65">No customer is linked to this bill.</p>;
  }

  const saveEmail = async (e: React.FormEvent) => {
    e.preventDefault();
    const value = email.trim().toLowerCase();
    if (!value) return setEmailError('Enter the email address.');
    if (!EMAIL_RE.test(value)) return setEmailError('Enter a valid email address, like name@example.com.');
    setSaving(true);
    setEmailError('');
    const r = await send<Saved>(endpoint, 'PATCH', { email: value });
    setSaving(false);
    if (!r.ok) return setEmailError(r.error);
    setEmail('');
    setSaved('Email saved to the customer’s profile.');
    onChange(r.data.customer);
  };

  const address = fullAddress(customer);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1 text-sm">
          <p className="flex items-center gap-2 font-semibold"><UserRound size={15} className="text-ink/55" />{customer.name}</p>
          <p className="flex items-center gap-2 tabular-nums text-ink/75"><Phone size={15} className="text-ink/55" />{formatPhone(customer.phone)}</p>
          {customer.email && <p className="flex items-center gap-2 break-all text-ink/75"><Mail size={15} className="shrink-0 text-ink/55" />{customer.email}</p>}
          <p className="flex items-start gap-2 text-ink/75"><MapPin size={15} className="mt-0.5 shrink-0 text-ink/55" />{address ?? <span className="text-ink/50">No address added</span>}</p>
        </div>
        {canEdit && (
          <button type="button" onClick={() => { setSaved(''); setEditing(true); }} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}>
            <Pencil size={15} /> Edit customer details
          </button>
        )}
      </div>

      {!customer.email && canEdit && (
        <form onSubmit={saveEmail} noValidate className="rounded-lg border border-dashed border-ink/25 bg-mist p-3">
          <label htmlFor={`${uid}-email`} className="mb-1.5 block text-sm font-semibold">No email on file. Add the customer’s email</label>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input id={`${uid}-email`} type="email" inputMode="email" autoComplete="off" maxLength={254} value={email}
              onChange={e => { setEmail(e.target.value); setEmailError(''); }} placeholder="name@example.com"
              aria-invalid={emailError ? true : undefined} aria-describedby={emailError ? `${uid}-email-err` : undefined}
              className={`${INPUT} py-2 ${emailError ? 'border-danger' : ''}`} />
            <button type="submit" disabled={saving} className={`${PRIMARY_BTN} shrink-0 py-2`}>{saving ? 'Saving…' : 'Save email'}</button>
          </div>
          {emailError && <p id={`${uid}-email-err`} role="alert" className="mt-1.5 text-xs text-danger-strong">{emailError}</p>}
        </form>
      )}
      {saved && <p role="status" className="flex items-center gap-2 text-sm text-success-strong"><CheckCircle2 size={16} />{saved}</p>}

      {editing && (
        <CustomerFormModal title="Edit customer details" customer={customer} endpoint={endpoint} method="PATCH"
          onClose={() => setEditing(false)}
          onSaved={(c, message) => { setEditing(false); setSaved(message); onChange(c); }} />
      )}
    </div>
  );
}
