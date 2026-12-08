'use client';

import { HeadingIcon } from '@/components/ui';
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowLeft, Search, Send, Undo2 } from 'lucide-react';
import { Bill, PAYMENT_LABEL, dateTime, errorMessage, getJSON, inr, uuid4 } from '@/lib/billing';
import { CONDITIONS, Condition, REASONS, ReturnRequest } from '@/lib/returns';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox } from '@/components/accounts-ui';
import { ReturnCustomerPanel } from '@/components/customers';
import { EMAIL_RE, type Customer } from '@/lib/customers';

type Line = { bill_item_id: number; product_id: number | null; name: string; unit_price: number; quantity: number; returned: number;
              pending: number; returnable: number; net_paid: number; refund_per_unit: number };
type BillLines = { bill: { id: number; number: string; created_at: string; payment_method: Bill['payment_method']; total: number;
                           payments?: { method: 'cash' | 'card' | 'upi'; amount: number }[]; customer: Customer | null };
                   lines: Line[]; can_edit_customer: boolean };
/** What the cashier chose for one bill line (only selected lines are sent). */
type Pick = { selected: boolean; qty: string; condition: Condition; key: string };

export default function NewReturnPage() {
  const router = useRouter();
  const [search, setSearch] = useState('');
  const [results, setResults] = useState<Bill[] | null>(null);
  const [searchError, setSearchError] = useState('');
  const [bill, setBill] = useState<BillLines | null>(null);
  const [picks, setPicks] = useState<Record<number, Pick>>({});
  const [reason, setReason] = useState('');
  const [refundMethod, setRefundMethod] = useState<'' | 'cash' | 'card' | 'upi'>('');
  const [description, setDescription] = useState('');
  const [customerEmail, setCustomerEmail] = useState('');   // where the customer's return updates are emailed
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const submitted = useRef(false);

  useEffect(() => {
    if (search.trim().length < 2) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- clearing results for a too-short query
      setResults(null);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      // only paid bills: a cancelled bill has nothing to return
      getJSON<Bill[]>(`/api/bills?limit=10&status=paid&search=${encodeURIComponent(search.trim())}`, ctrl.signal)
        .then(r => { setResults(r ?? []); setSearchError(''); })
        .catch(e => e.name !== 'AbortError' && setSearchError(e.message));
    }, 300);
    return () => { clearTimeout(t); ctrl.abort(); };
  }, [search]);

  const pickBill = async (id: number) => {
    setError('');
    try {
      const b = await getJSON<BillLines>(`/api/returns/bills/${id}`);
      if (b) {
        setBill(b);
        const first = b.lines.find(l => l.returnable > 0)?.bill_item_id;
        setPicks(Object.fromEntries(b.lines.map(l => [l.bill_item_id, { selected: l.bill_item_id === first, qty: '1', condition: 'unopened', key: uuid4() }])));
        setRefundMethod(['cash', 'card', 'upi'].includes(b.bill.payment_method) ? b.bill.payment_method as 'cash' | 'card' | 'upi' : 'cash');
        setCustomerEmail(b.bill.customer?.email ?? '');   // the address already saved for this customer
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not open the bill.');
    }
  };

  const setPick = (id: number, patch: Partial<Pick>) => setPicks(p => ({ ...p, [id]: { ...p[id], ...patch } }));
  const chosen = (bill?.lines ?? []).filter(l => picks[l.bill_item_id]?.selected);
  const qtyOf = (l: Line) => parseInt(picks[l.bill_item_id]?.qty ?? '', 10);
  const estimate = Math.round(chosen.reduce((sum, l) => sum + (Number.isInteger(qtyOf(l)) && qtyOf(l) > 0 ? l.refund_per_unit * qtyOf(l) : 0), 0) * 100) / 100;

  const validate = () => {
    if (chosen.length === 0) return 'Choose at least one product being returned.';
    for (const l of chosen) {
      const n = qtyOf(l);
      if (!Number.isInteger(n) || n < 1) return `Enter how many units of ${l.name} are being returned.`;
      if (n > l.returnable) return `Only ${l.returnable} unit(s) of ${l.name} can be returned.`;
    }
    if (!reason) return 'Choose a return reason.';
    if (!refundMethod) return 'Choose how the refund should be paid.';
    if (!customerEmail.trim()) return 'Enter the customer’s email address: the return updates are sent there.';
    if (!EMAIL_RE.test(customerEmail.trim())) return 'Enter a valid customer email address, like name@example.com';
    return '';
  };

  const submit = async () => {
    if (!bill || submitted.current) return;
    setSaving(true);
    try {
      const res = await fetch('/api/returns/batch', {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          bill_id: bill.bill.id, reason, refund_method: refundMethod, description: description.trim() || null,
          customer_email: customerEmail.trim().toLowerCase(),
          lines: chosen.map(l => ({ bill_item_id: l.bill_item_id, quantity: qtyOf(l), item_condition: picks[l.bill_item_id].condition,
                                    client_request_id: picks[l.bill_item_id].key })),
        }),
      });
      if (res.ok) {
        submitted.current = true;
        const { requests } = (await res.json()) as { requests: ReturnRequest[] };
        router.push(requests.length === 1 ? `/returns/${requests[0].id}?submitted=1` : `/returns?submitted=${requests.length}`);
        return;
      }
      setError(await errorMessage(res, 'Could not submit the request.'));
    } catch {
      setError('Could not reach the server. Try again — it will not create a duplicate.');
    } finally {
      setSaving(false);
      setConfirming(false);
    }
  };

  return (
    <div className="min-h-full bg-canvas text-ink" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-4xl space-y-5 px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <Link href="/returns" className={`inline-flex items-center gap-1.5 py-1 text-sm font-semibold text-ink/70 hover:text-ink ${FOCUS}`}><ArrowLeft size={16} /> My return requests</Link>
        <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight"><HeadingIcon icon={Undo2} /> New return request</h1>

        {/* Step 1: find the bill */}
        <section className={`${CARD} p-5`}>
          <h2 className="font-display mb-3 text-lg font-semibold">1. Find the original bill</h2>
          {bill ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-mist px-4 py-3 text-sm">
              <div>
                <p className="font-semibold">{bill.bill.number} · {inr(bill.bill.total)} · {PAYMENT_LABEL[bill.bill.payment_method]}
                  {bill.bill.payment_method === 'split' && bill.bill.payments && <span className="font-normal text-ink/65"> ({bill.bill.payments.map(p => `${PAYMENT_LABEL[p.method]} ${inr(p.amount)}`).join(' + ')})</span>}
                </p>
                <p className="text-ink/65">{dateTime(bill.bill.created_at)}{bill.bill.customer && ` · ${bill.bill.customer.name}`}</p>
              </div>
              <button onClick={() => { setBill(null); setPicks({}); }} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}>Change bill</button>
            </div>
          ) : (
            <>
              <label className="flex items-center gap-3 rounded-lg border border-ink/20 px-4 py-2.5 focus-within:ring-2 focus-within:ring-accent">
                <Search size={18} className="text-ink/45" />
                <span className="sr-only">Bill number, phone or name</span>
                <input autoFocus type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Bill number (GZ-000123), customer phone or name" className="w-full bg-transparent outline-none" />
              </label>
              {searchError && <div className="mt-3"><ErrorBox message={searchError} /></div>}
              {results && (results.length === 0 ? (
                <p className="mt-3 text-sm text-ink/60">No paid bill matches &ldquo;{search}&rdquo;.</p>
              ) : (
                <ul className="mt-3 divide-y divide-ink/8 rounded-lg border border-ink/12">
                  {results.map(b => (
                    <li key={b.id}>
                      <button onClick={() => pickBill(b.id)} className={`flex w-full flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left text-sm hover:bg-mist ${FOCUS}`}>
                        <span><b>{b.bill_number}</b> · {dateTime(b.created_at)}{b.customer && ` · ${b.customer.name}`}</span>
                        <span className="tabular-nums">{inr(b.total)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              ))}
            </>
          )}
        </section>

        {/* The customer on the original bill: shown, and editable in place (return details below are kept) */}
        {bill && (
          <section className={`${CARD} p-5`} aria-labelledby="return-customer-h">
            <h2 id="return-customer-h" className="font-display mb-3 text-lg font-semibold">Customer</h2>
            <ReturnCustomerPanel billId={bill.bill.id} customer={bill.bill.customer} canEdit={bill.can_edit_customer}
              onChange={c => { setBill(b => (b ? { ...b, bill: { ...b.bill, customer: c } } : b)); if (c?.email) setCustomerEmail(c.email); }} />
          </section>
        )}

        {/* Step 2: products, quantities and condition */}
        {bill && (
          <section className={`${CARD} p-5`}>
            <h2 className="font-display mb-1 text-lg font-semibold">2. Products being returned</h2>
            <p className="mb-3 text-sm text-ink/60">Tick each product the customer brings back, with how many and their condition.</p>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-left text-sm tabular-nums">
                <thead><tr className="border-b border-ink/12 text-xs text-ink/60">
                  <th className="py-2 pr-2 font-medium"><span className="sr-only">Select</span></th>
                  <th className="py-2 font-medium">Product</th>
                  <th className="py-2 text-right font-medium">Bought</th><th className="py-2 text-right font-medium">Returned</th>
                  <th className="py-2 text-right font-medium">Pending</th><th className="py-2 text-right font-medium">Can return</th>
                  <th className="py-2 pl-3 font-medium">Quantity</th><th className="py-2 pl-3 font-medium">Condition</th>
                </tr></thead>
                <tbody>
                  {bill.lines.map(l => {
                    const pick = picks[l.bill_item_id];
                    const n = qtyOf(l);
                    const over = pick?.selected && Number.isInteger(n) && n > l.returnable;
                    return (
                      <tr key={l.bill_item_id} className={`border-b border-ink/8 last:border-b-0 ${l.returnable === 0 ? 'opacity-50' : ''}`}>
                        <td className="py-2.5 pr-2">
                          <input type="checkbox" aria-label={`Return ${l.name}`} disabled={l.returnable === 0} checked={!!pick?.selected}
                            onChange={e => setPick(l.bill_item_id, { selected: e.target.checked })} className="h-4 w-4 accent-ink" />
                        </td>
                        <td className="py-2.5 font-medium">{l.name}<span className="block text-xs font-normal text-ink/55">{inr(l.unit_price)} · refund about {inr(l.refund_per_unit)} each</span></td>
                        <td className="py-2.5 text-right">{l.quantity}</td>
                        <td className="py-2.5 text-right">{l.returned}</td>
                        <td className="py-2.5 text-right">{l.pending}</td>
                        <td className="py-2.5 text-right font-semibold">{l.returnable}</td>
                        <td className="py-2.5 pl-3">
                          <input inputMode="numeric" aria-label={`Quantity of ${l.name} to return (max ${l.returnable})`} disabled={!pick?.selected}
                            value={pick?.qty ?? ''} onChange={e => setPick(l.bill_item_id, { qty: e.target.value.replace(/\D/g, '').slice(0, 4) })}
                            aria-invalid={over || undefined}
                            className={`w-16 rounded-md border px-2 py-1 text-right disabled:opacity-40 ${over ? 'border-danger' : 'border-ink/25'} ${FOCUS}`} />
                        </td>
                        <td className="py-2.5 pl-3">
                          <select aria-label={`Condition of ${l.name}`} disabled={!pick?.selected} value={pick?.condition ?? 'unopened'}
                            onChange={e => setPick(l.bill_item_id, { condition: e.target.value as Condition })}
                            className={`rounded-lg border border-ink/18 bg-surface px-2 py-1 disabled:opacity-40 ${FOCUS}`}>
                            {(Object.keys(CONDITIONS) as Condition[]).map(c => <option key={c} value={c}>{CONDITIONS[c].label}</option>)}
                          </select>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <p className="mt-2 text-xs text-ink/55">
              {(Object.keys(CONDITIONS) as Condition[]).map(c => `${CONDITIONS[c].label}: ${CONDITIONS[c].help}`).join(' · ')}
            </p>
            {bill.lines.every(l => l.returnable === 0) && <p className="mt-3 text-sm text-danger-strong">Everything on this bill has already been returned or has a pending request.</p>}

            {chosen.length > 0 && (
              <div className="mt-5 grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="reason" className="mb-1.5 block text-sm font-semibold">Return reason</label>
                  <select id="reason" value={reason} onChange={e => setReason(e.target.value)} className={INPUT}>
                    <option value="">Choose a reason</option>
                    {Object.entries(REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="customer-email" className="mb-1.5 block text-sm font-semibold">Customer email <span className="text-danger-strong" aria-hidden="true">*</span></label>
                  <input id="customer-email" type="email" required aria-required="true" autoComplete="off" value={customerEmail}
                    onChange={e => setCustomerEmail(e.target.value)} placeholder="name@example.com" className={INPUT} aria-describedby="customer-email-help" />
                  <p id="customer-email-help" className="mt-1 text-xs text-ink/60">
                    {bill?.bill.customer?.email && customerEmail.trim().toLowerCase() === bill.bill.customer.email
                      ? 'Saved for this customer. The customer is emailed when the request is submitted, approved, rejected or cancelled, and when the refund is paid.'
                      : 'The customer is emailed when the request is submitted, approved, rejected or cancelled, and when the refund is paid. Saved on the customer’s record.'}
                  </p>
                </div>
                <div>
                  <label htmlFor="refund-method" className="mb-1.5 block text-sm font-semibold">Proposed refund method</label>
                  <select id="refund-method" value={refundMethod} onChange={e => setRefundMethod(e.target.value as typeof refundMethod)} className={INPUT}>
                    <option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option>
                  </select>
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="desc" className="mb-1.5 block text-sm font-semibold">Additional description <span className="font-normal text-ink/55">(optional)</span></label>
                  <textarea id="desc" rows={2} maxLength={500} value={description} onChange={e => setDescription(e.target.value)} className={INPUT} placeholder="What the customer reported" />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-mist px-4 py-3 sm:col-span-2">
                  <span className="text-sm">Estimated refund <span className="text-xs text-ink/55">(what the customer paid, after discounts; the final amount is worked out on approval)</span></span>
                  <span className="font-display text-2xl font-extrabold tabular-nums">{inr(estimate)}</span>
                </div>
              </div>
            )}
            {error && <div className="mt-4"><ErrorBox message={error} /></div>}
            {chosen.length > 0 && (
              <button onClick={() => { const v = validate(); setError(v); if (!v) setConfirming(true); }} className={`mt-4 w-full ${PRIMARY_BTN}`}>
                <Send size={16} /> Submit for approval
              </button>
            )}
          </section>
        )}
      </div>

      {confirming && bill && (
        <Modal title="Submit return request?" onClose={() => !saving && setConfirming(false)}
          footer={<>
            <button onClick={() => setConfirming(false)} disabled={saving} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
            <button onClick={submit} disabled={saving} className={`flex-1 ${PRIMARY_BTN}`}>{saving ? 'Submitting…' : 'Submit'}</button>
          </>}>
          <div className="space-y-2 px-6 py-5 text-sm">
            <p>From bill {bill.bill.number}, reason: <b>{REASONS[reason]}</b>:</p>
            <ul className="list-disc pl-5">
              {chosen.map(l => <li key={l.bill_item_id}><b>{qtyOf(l)} × {l.name}</b> ({CONDITIONS[picks[l.bill_item_id].condition].label.toLowerCase()})</li>)}
            </ul>
            <p>Estimated refund <b className="tabular-nums">{inr(estimate)}</b> by {PAYMENT_LABEL[refundMethod || 'cash']}. Each product gets its own request
              number. The Manager and Owner will be alerted; no refund is given and no stock changes until one of them approves.</p>
            <p>A confirmation email goes to <b>{customerEmail.trim().toLowerCase()}</b>.</p>
          </div>
        </Modal>
      )}
    </div>
  );
}
