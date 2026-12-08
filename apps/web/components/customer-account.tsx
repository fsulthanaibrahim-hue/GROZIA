'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, FileDown, FileText, Wallet } from 'lucide-react';
import { dateOnly, getJSON, inr, uuid4 } from '@/lib/billing';
import { download, send } from '@/lib/accounts';
import { todayIST } from '@/lib/customers';
import { FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';

type OpenBill = { bill_id: number; bill_number: string; created_at: string; total: number; credit_amount: number; received: number;
                  outstanding: number; due_date: string; days_overdue: number; overdue: boolean };
export type Receipt = { id: number; number: string; receipt_date: string; amount: number; method: 'cash' | 'card' | 'upi' | 'bank';
                        reference: string | null; notes: string | null; status: 'posted' | 'voided'; created_by: string | null;
                        allocations: { bill_id: number; bill_number: string; amount: number }[];
                        void: { at: string; by: string | null; reason: string } | null };
type Account = { totals: { credit_limit: number; credit_days: number; outstanding: number; overdue: number; available_credit: number; open_bills: number };
                 open_bills: OpenBill[]; receipts: Receipt[]; can: { receive: boolean; void: boolean } };
type StatementLine = { date: string; kind: string; reference: string; description: string; debit: number; credit: number; balance: number };
type Statement = { opening_balance: number; closing_balance: number; total_debit: number; total_credit: number; lines: StatementLine[] };

export const RECEIPT_METHOD: Record<Receipt['method'], string> = { cash: 'Cash', card: 'Card', upi: 'UPI', bank: 'Bank transfer' };
const LABEL = 'mb-1 block text-sm font-semibold';
const ERR = 'rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink';
const day = (iso: string) => dateOnly(`${iso}T12:00:00+05:30`);

/** A credit customer's account: what they owe (by bill and due date), recording a payment, receipts and statements. */
export function CustomerAccountPanel({ customerId, onChanged }: { customerId: number; onChanged?: () => void }) {
  const [acct, setAcct] = useState<Account | null>(null);
  const [error, setError] = useState('');
  const [paying, setPaying] = useState(false);
  const [done, setDone] = useState('');

  const load = useCallback(async () => {
    try {
      const a = await getJSON<Account>(`/api/customers/${customerId}/account`);
      if (a) { setAcct(a); setError(''); }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the account.');
    }
  }, [customerId]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    load();
  }, [load]);

  if (error) return <p role="alert" className={ERR}>{error}</p>;
  if (!acct) return <p className="py-6 text-center text-sm text-ink/60" aria-busy="true">Loading account…</p>;
  const t = acct.totals;
  const changed = async (message: string) => { setDone(message); await load(); onChanged?.(); };

  return (
    <div className="space-y-5">
      <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-ink/15 bg-ink/15 sm:grid-cols-4">
        {([['Owes now', inr(t.outstanding), t.outstanding > 0], ['Overdue', inr(t.overdue), t.overdue > 0],
           ['Available credit', inr(t.available_credit), false], ['Credit limit', `${inr(t.credit_limit)} · ${t.credit_days} days`, false]] as const).map(([k, v, red]) => (
          <div key={k} className="bg-surface px-3 py-2.5">
            <dt className="text-xs text-ink/60">{k}</dt>
            <dd className={`font-display truncate text-base font-extrabold tabular-nums ${red ? 'text-danger-strong' : ''}`}>{v}</dd>
          </div>
        ))}
      </dl>
      {done && <p role="status" className="flex items-center gap-2 rounded-md border border-success/30 bg-success/10 px-3 py-2 text-sm text-success-strong"><CheckCircle2 size={16} />{done}</p>}

      <section aria-labelledby="open-bills-h">
        <div className="mb-2 flex items-center justify-between gap-2">
          <h3 id="open-bills-h" className="text-sm font-semibold text-ink/70">Bills not yet paid</h3>
          {acct.can.receive && t.outstanding > 0 && !paying && (
            <button onClick={() => { setDone(''); setPaying(true); }} className={`${PRIMARY_BTN} px-3 py-1.5 text-sm`}><Wallet size={15} /> Record payment</button>
          )}
        </div>
        {paying && <RecordPayment customerId={customerId} owed={t.outstanding} onCancel={() => setPaying(false)}
                                  onSaved={r => { setPaying(false); changed(`${r.number} saved: ${inr(r.amount)} received by ${RECEIPT_METHOD[r.method]}.`); }} />}
        {acct.open_bills.length === 0 ? (
          <p className="rounded-lg border border-ink/15 px-4 py-6 text-center text-sm text-ink/60">Nothing owed.</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-ink/15">
            <table className="w-full min-w-[620px] text-left text-sm tabular-nums">
              <thead><tr className="border-b border-ink/15 text-xs text-ink/60">
                <th className="px-3 py-2 font-medium">Bill</th><th className="px-3 py-2 font-medium">Date</th>
                <th className="px-3 py-2 text-right font-medium">On account</th><th className="px-3 py-2 text-right font-medium">Received</th>
                <th className="px-3 py-2 text-right font-medium">Owes</th><th className="px-3 py-2 font-medium">Due</th>
              </tr></thead>
              <tbody>
                {acct.open_bills.map(b => (
                  <tr key={b.bill_id} className="border-b border-ink/10 last:border-b-0">
                    <td className="px-3 py-2 font-semibold">{b.bill_number}</td>
                    <td className="px-3 py-2">{dateOnly(b.created_at)}</td>
                    <td className="px-3 py-2 text-right">{inr(b.credit_amount)}</td>
                    <td className="px-3 py-2 text-right">{inr(b.received)}</td>
                    <td className="px-3 py-2 text-right font-semibold">{inr(b.outstanding)}</td>
                    <td className="px-3 py-2">{day(b.due_date)}{b.overdue && <span className="ml-2 rounded bg-danger-soft px-1.5 py-0.5 text-xs font-semibold text-danger-ink">{b.days_overdue} days overdue</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <Receipts receipts={acct.receipts} canVoid={acct.can.void} onVoided={r => changed(`${r.number} voided. The amount is owed again.`)} />
      <StatementBox customerId={customerId} />
    </div>
  );
}

function RecordPayment({ customerId, owed, onCancel, onSaved }: { customerId: number; owed: number; onCancel: () => void; onSaved: (r: Receipt) => void }) {
  const [amount, setAmount] = useState(String(owed));
  const [method, setMethod] = useState<Receipt['method']>('cash');
  const [reference, setReference] = useState('');
  const [date, setDate] = useState(todayIST());
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const txn = useRef(uuid4());  // one id for this form: a double click or a retry records one receipt

  const n = Number(amount);
  const problem = !amount.trim() || !Number.isFinite(n) || n <= 0 ? 'Enter the amount received.'
    : n > owed ? `The customer owes ${inr(owed)}; the payment cannot be more.`
    : method !== 'cash' && !reference.trim() ? 'Enter the transaction reference.' : '';

  const save = async () => {
    if (problem || inFlight.current) { setError(problem); return; }
    inFlight.current = true;
    setBusy(true);
    setError('');
    const r = await send<Receipt>(`/api/customers/${customerId}/receipts`, 'POST', {
      amount: n, method, reference: reference.trim() || null, receipt_date: date, notes: notes.trim() || null, client_txn_id: txn.current });
    inFlight.current = false;
    setBusy(false);
    if (r.ok) onSaved(r.data);
    else setError(r.error);
  };

  return (
    <form onSubmit={e => { e.preventDefault(); save(); }} aria-label="Record payment" className="mb-3 space-y-3 rounded-lg border border-ink/20 bg-mist p-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <label htmlFor="rcp-amount" className={LABEL}>Amount received ₹</label>
          <input id="rcp-amount" inputMode="decimal" value={amount} onChange={e => setAmount(e.target.value.replace(/[^\d.]/g, ''))} className={`${INPUT} tabular-nums`} disabled={busy} />
        </div>
        <div>
          <label htmlFor="rcp-method" className={LABEL}>Paid by</label>
          <select id="rcp-method" value={method} onChange={e => setMethod(e.target.value as Receipt['method'])} className={INPUT} disabled={busy}>
            {(Object.keys(RECEIPT_METHOD) as Receipt['method'][]).map(m => <option key={m} value={m}>{RECEIPT_METHOD[m]}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="rcp-date" className={LABEL}>Date</label>
          <input id="rcp-date" type="date" max={todayIST()} value={date} onChange={e => setDate(e.target.value)} className={INPUT} disabled={busy} />
        </div>
        {method !== 'cash' && (
          <div>
            <label htmlFor="rcp-ref" className={LABEL}>Transaction reference</label>
            <input id="rcp-ref" maxLength={60} value={reference} onChange={e => setReference(e.target.value)} className={INPUT} disabled={busy} />
          </div>
        )}
        <div className={method !== 'cash' ? 'sm:col-span-2' : 'sm:col-span-3'}>
          <label htmlFor="rcp-notes" className={LABEL}>Notes <span className="font-normal text-ink/55">(optional)</span></label>
          <input id="rcp-notes" maxLength={300} value={notes} onChange={e => setNotes(e.target.value)} className={INPUT} disabled={busy} />
        </div>
      </div>
      <p className="text-xs text-ink/65">Applied to the oldest due bills first.</p>
      {error && <p role="alert" className={ERR}>{error}</p>}
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} disabled={busy} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}>Cancel</button>
        <button type="submit" disabled={busy} className={`${PRIMARY_BTN} px-3 py-1.5 text-sm`}>{busy ? 'Saving…' : 'Save payment'}</button>
      </div>
    </form>
  );
}

function Receipts({ receipts, canVoid, onVoided }: { receipts: Receipt[]; canVoid: boolean; onVoided: (r: Receipt) => void }) {
  const [voiding, setVoiding] = useState<number | null>(null);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const doVoid = async (r: Receipt) => {
    if (reason.trim().length < 3) { setError('Enter the reason (at least 3 characters).'); return; }
    if (busy) return;
    setBusy(true);
    const res = await send<Receipt>(`/api/customer-receipts/${r.id}/void`, 'POST', { reason: reason.trim() });
    setBusy(false);
    if (res.ok) { setVoiding(null); setReason(''); setError(''); onVoided(res.data); }
    else setError(res.error);
  };
  return (
    <section aria-labelledby="receipts-h">
      <h3 id="receipts-h" className="mb-2 text-sm font-semibold text-ink/70">Payments received</h3>
      {receipts.length === 0 ? (
        <p className="rounded-lg border border-ink/15 px-4 py-6 text-center text-sm text-ink/60">No payments recorded yet.</p>
      ) : (
        <ul className="divide-y divide-ink/10 rounded-lg border border-ink/15 text-sm">
          {receipts.map(r => (
            <li key={r.id} className="px-4 py-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2 tabular-nums">
                <span>
                  <b>{r.number}</b> · {day(r.receipt_date)} · {RECEIPT_METHOD[r.method]}{r.reference && ` · ref ${r.reference}`}
                  <span className="block text-xs text-ink/55">Applied to {r.allocations.map(a => `${a.bill_number} ${inr(a.amount)}`).join(', ')}</span>
                  {r.void && <span className="block text-xs text-danger-ink">Voided by {r.void.by}: {r.void.reason}</span>}
                </span>
                <span className="flex items-center gap-2">
                  <span className={`font-semibold ${r.status === 'voided' ? 'text-ink/45 line-through' : ''}`}>{inr(r.amount)}</span>
                  <a href={`/api/customer-receipts/${r.id}/pdf`} target="_blank" rel="noreferrer" className={`${SECONDARY_BTN} px-2 py-1 text-xs`}><FileText size={13} /> Receipt PDF</a>
                  {canVoid && r.status === 'posted' && voiding !== r.id && (
                    <button onClick={() => { setVoiding(r.id); setReason(''); setError(''); }} className={`${SECONDARY_BTN} px-2 py-1 text-xs`}>Void</button>
                  )}
                </span>
              </div>
              {voiding === r.id && (
                <div className="mt-2 space-y-2 rounded-md border border-danger/25 bg-danger-soft p-3">
                  <label htmlFor={`void-${r.id}`} className={LABEL}>Reason for voiding {r.number}</label>
                  <input id={`void-${r.id}`} value={reason} maxLength={500} onChange={e => setReason(e.target.value)} className={INPUT} disabled={busy} />
                  <p className="text-xs text-ink/65">The receipt is kept and marked voided; its amount is owed again and the ledger entry is reversed.</p>
                  {error && <p role="alert" className={ERR}>{error}</p>}
                  <div className="flex justify-end gap-2">
                    <button onClick={() => setVoiding(null)} disabled={busy} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}>Keep receipt</button>
                    <button onClick={() => doVoid(r)} disabled={busy} className={`${PRIMARY_BTN} px-3 py-1.5 text-sm`}>{busy ? 'Voiding…' : 'Void receipt'}</button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function StatementBox({ customerId }: { customerId: number }) {
  const [from, setFrom] = useState('');
  const [to, setTo] = useState(todayIST());
  const [st, setSt] = useState<Statement | null>(null);
  const [error, setError] = useState('');
  const q = `date_to=${to}${from ? `&date_from=${from}` : ''}`;
  const save = async (format: 'csv') => {
    try { setError(''); await download(`/api/customers/${customerId}/statement?${q}&format=${format}`, `statement.${format}`); }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not create the file.'); }
  };
  const show = async () => {
    try {
      setError('');
      setSt(await getJSON<Statement>(`/api/customers/${customerId}/statement?${q}`));
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load the statement.'); }
  };
  return (
    <section aria-labelledby="statement-h" className="space-y-2">
      <h3 id="statement-h" className="text-sm font-semibold text-ink/70">Account statement</h3>
      <div className="flex flex-wrap items-end gap-2">
        <div><label htmlFor="st-from" className="mb-1 block text-xs">From <span className="text-ink/55">(optional)</span></label>
          <input id="st-from" type="date" value={from} max={to} onChange={e => setFrom(e.target.value)} className={`${INPUT} py-1.5 text-sm`} /></div>
        <div><label htmlFor="st-to" className="mb-1 block text-xs">To</label>
          <input id="st-to" type="date" value={to} max={todayIST()} onChange={e => setTo(e.target.value)} className={`${INPUT} py-1.5 text-sm`} /></div>
        <button onClick={show} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}>Show statement</button>
        <a href={`/api/customers/${customerId}/statement?${q}&format=pdf`} target="_blank" rel="noreferrer" className={`${SECONDARY_BTN} px-3 py-1.5 text-sm ${FOCUS}`}><FileDown size={14} /> PDF</a>
        <button onClick={() => save('csv')} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}><FileDown size={14} /> CSV</button>
      </div>
      {error && <p role="alert" className={ERR}>{error}</p>}
      {st && (
        <div className="overflow-x-auto rounded-lg border border-ink/15">
          <table className="w-full min-w-[640px] text-left text-sm tabular-nums">
            <thead><tr className="border-b border-ink/15 text-xs text-ink/60">
              <th className="px-3 py-2 font-medium">Date</th><th className="px-3 py-2 font-medium">Reference</th><th className="px-3 py-2 font-medium">Description</th>
              <th className="px-3 py-2 text-right font-medium">Debit</th><th className="px-3 py-2 text-right font-medium">Credit</th><th className="px-3 py-2 text-right font-medium">Balance</th>
            </tr></thead>
            <tbody>
              <tr className="border-b border-ink/10"><td colSpan={5} className="px-3 py-2 text-ink/65">Opening balance</td><td className="px-3 py-2 text-right">{inr(st.opening_balance)}</td></tr>
              {st.lines.map((l, i) => (
                <tr key={i} className="border-b border-ink/10">
                  <td className="px-3 py-2">{day(l.date)}</td><td className="px-3 py-2">{l.reference}</td><td className="px-3 py-2">{l.description}</td>
                  <td className="px-3 py-2 text-right">{l.debit ? inr(l.debit) : ''}</td><td className="px-3 py-2 text-right">{l.credit ? inr(l.credit) : ''}</td>
                  <td className="px-3 py-2 text-right font-semibold">{inr(l.balance)}</td>
                </tr>
              ))}
              <tr><td colSpan={3} className="px-3 py-2 font-semibold">Closing balance</td><td className="px-3 py-2 text-right">{inr(st.total_debit)}</td>
                <td className="px-3 py-2 text-right">{inr(st.total_credit)}</td><td className="px-3 py-2 text-right font-extrabold">{inr(st.closing_balance)}</td></tr>
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
