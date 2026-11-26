'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowLeft, Search, Send } from 'lucide-react';
import { Bill, PAYMENT_LABEL, dateTime, errorMessage, getJSON, inr, uuid4 } from '@/lib/billing';
import { REASONS, ReturnRequest } from '@/lib/returns';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox } from '@/components/accounts-ui';

type Line = { bill_item_id: number; product_id: number | null; name: string; unit_price: number; quantity: number; returned: number;
              pending: number; returnable: number; net_paid: number; refund_per_unit: number };
type BillLines = { bill: { id: number; number: string; created_at: string; payment_method: Bill['payment_method']; total: number;
                           customer: { name: string; phone: string | null } | null }; lines: Line[] };

export default function NewReturnPage() {
  const router = useRouter();
  const [search, setSearch] = useState('');
  const [results, setResults] = useState<Bill[] | null>(null);
  const [searchError, setSearchError] = useState('');
  const [bill, setBill] = useState<BillLines | null>(null);
  const [lineId, setLineId] = useState<number | null>(null);
  const [qty, setQty] = useState('1');
  const [reason, setReason] = useState('');
  const [condition, setCondition] = useState<'resellable' | 'damaged'>('resellable');
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const key = useRef(uuid4());

  useEffect(() => {
    if (search.trim().length < 2) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- clearing results for a too-short query
      setResults(null);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      getJSON<Bill[]>(`/api/bills?limit=10&search=${encodeURIComponent(search.trim())}`, ctrl.signal)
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
        setLineId(b.lines.find(l => l.returnable > 0)?.bill_item_id ?? null);
        setQty('1');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not open the bill.');
    }
  };

  const line = bill?.lines.find(l => l.bill_item_id === lineId) ?? null;
  const n = parseInt(qty, 10);
  const estimate = line && Number.isInteger(n) && n > 0 ? Math.round(line.refund_per_unit * n * 100) / 100 : 0;

  const validate = () => {
    if (!line) return 'Choose the product being returned.';
    if (!Number.isInteger(n) || n < 1) return 'Enter how many units are being returned.';
    if (n > line.returnable) return `Only ${line.returnable} unit(s) of ${line.name} can be returned.`;
    if (!reason) return 'Choose a return reason.';
    return '';
  };

  const submit = async () => {
    if (!bill || !line) return;
    setSaving(true);
    try {
      const res = await fetch('/api/returns', {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ bill_id: bill.bill.id, bill_item_id: line.bill_item_id, quantity: n, reason, item_condition: condition,
                               description: description.trim() || null, client_request_id: key.current }),
      });
      if (res.ok) {
        const r: ReturnRequest = await res.json();
        router.push(`/returns/${r.id}?submitted=1`);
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
    <div className="min-h-full bg-[#EAEFE7] text-[#17261F]" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-4xl space-y-5 px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <Link href="/returns" className={`inline-flex items-center gap-1.5 py-1 text-sm font-semibold text-[#17261F]/70 hover:text-[#17261F] ${FOCUS}`}><ArrowLeft size={16} /> My return requests</Link>
        <h1 className="font-display text-3xl font-extrabold tracking-tight">New return request</h1>

        {/* Step 1: find the bill */}
        <section className={`${CARD} p-5`}>
          <h2 className="font-display mb-3 text-lg font-semibold">1. Find the original bill</h2>
          {bill ? (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-[#F6F9F4] px-4 py-3 text-sm">
              <div>
                <p className="font-semibold">{bill.bill.number} · {inr(bill.bill.total)} · {PAYMENT_LABEL[bill.bill.payment_method]}</p>
                <p className="text-[#17261F]/65">{dateTime(bill.bill.created_at)}{bill.bill.customer && ` · ${bill.bill.customer.name}`}</p>
              </div>
              <button onClick={() => { setBill(null); setLineId(null); }} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}>Change bill</button>
            </div>
          ) : (
            <>
              <label className="flex items-center gap-3 rounded-lg border border-[#17261F]/20 px-4 py-2.5 focus-within:ring-2 focus-within:ring-[#F2B705]">
                <Search size={18} className="text-[#17261F]/45" />
                <span className="sr-only">Bill number, phone or name</span>
                <input autoFocus type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Bill number (GZ-000123), customer phone or name" className="w-full bg-transparent outline-none" />
              </label>
              {searchError && <div className="mt-3"><ErrorBox message={searchError} /></div>}
              {results && (results.length === 0 ? (
                <p className="mt-3 text-sm text-[#17261F]/60">No bill matches &ldquo;{search}&rdquo;.</p>
              ) : (
                <ul className="mt-3 divide-y divide-[#17261F]/8 rounded-lg border border-[#17261F]/12">
                  {results.map(b => (
                    <li key={b.id}>
                      <button onClick={() => pickBill(b.id)} className={`flex w-full flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-left text-sm hover:bg-[#F6F9F4] ${FOCUS}`}>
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

        {/* Step 2: product and details */}
        {bill && (
          <section className={`${CARD} p-5`}>
            <h2 className="font-display mb-3 text-lg font-semibold">2. Product being returned</h2>
            <div className="overflow-x-auto">
              <table className="m-hide-3 m-hide-5 m-hide-6 w-full text-left text-sm tabular-nums sm:min-w-[560px]">
                <thead><tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                  <th className="py-2 pr-2 font-medium"><span className="sr-only">Select</span></th>
                  <th className="py-2 font-medium">Product</th><th className="py-2 text-right font-medium">Price</th>
                  <th className="py-2 text-right font-medium">Bought</th><th className="py-2 text-right font-medium">Returned</th>
                  <th className="py-2 text-right font-medium">Pending</th><th className="py-2 text-right font-medium">Can return</th>
                </tr></thead>
                <tbody>
                  {bill.lines.map(l => (
                    <tr key={l.bill_item_id} className={`border-b border-[#17261F]/8 last:border-b-0 ${l.returnable === 0 ? 'opacity-50' : ''}`}>
                      <td className="py-2.5 pr-2">
                        <input type="radio" name="line" aria-label={`Return ${l.name}`} disabled={l.returnable === 0} checked={lineId === l.bill_item_id}
                          onChange={() => { setLineId(l.bill_item_id); setQty('1'); }} className="h-4 w-4 accent-[#17261F]" />
                      </td>
                      <td className="py-2.5 font-medium">{l.name}{l.product_id && <span className="ml-1 text-xs text-[#17261F]/50">#{l.product_id}</span>}</td>
                      <td className="py-2.5 text-right">{inr(l.unit_price)}</td>
                      <td className="py-2.5 text-right">{l.quantity}</td>
                      <td className="py-2.5 text-right">{l.returned}</td>
                      <td className="py-2.5 text-right">{l.pending}</td>
                      <td className="py-2.5 text-right font-semibold">{l.returnable}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {bill.lines.every(l => l.returnable === 0) && <p className="mt-3 text-sm text-[#9E2414]">Everything on this bill has already been returned or has a pending request.</p>}

            {line && (
              <div className="mt-5 grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="qty" className="mb-1.5 block text-sm font-semibold">Return quantity (max {line.returnable})</label>
                  <input id="qty" inputMode="numeric" value={qty} onChange={e => setQty(e.target.value.replace(/\D/g, '').slice(0, 4))} className={`${INPUT} tabular-nums`} />
                </div>
                <div>
                  <label htmlFor="reason" className="mb-1.5 block text-sm font-semibold">Return reason</label>
                  <select id="reason" value={reason} onChange={e => setReason(e.target.value)} className={INPUT}>
                    <option value="">Choose a reason</option>
                    {Object.entries(REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  </select>
                </div>
                <fieldset className="sm:col-span-2">
                  <legend className="mb-1.5 text-sm font-semibold">Item condition</legend>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {([['resellable', 'Resellable', 'Unopened, can go back on the shelf'], ['damaged', 'Damaged / not resellable', 'Will not be put back for sale']] as const).map(([v, t, d]) => (
                      <label key={v} className={`cursor-pointer rounded-lg border px-3 py-2 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-[#F2B705] ${condition === v ? 'border-[#17261F] bg-[#F6F9F4]' : 'border-[#17261F]/20'}`}>
                        <input type="radio" name="cond" className="sr-only" checked={condition === v} onChange={() => setCondition(v)} />
                        <span className="font-semibold">{t}</span><span className="block text-xs text-[#17261F]/60">{d}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
                <div className="sm:col-span-2">
                  <label htmlFor="desc" className="mb-1.5 block text-sm font-semibold">Additional description <span className="font-normal text-[#17261F]/55">(optional)</span></label>
                  <textarea id="desc" rows={2} maxLength={500} value={description} onChange={e => setDescription(e.target.value)} className={INPUT} placeholder="What the customer reported" />
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg bg-[#F6F9F4] px-4 py-3 sm:col-span-2">
                  <span className="text-sm">Estimated refund <span className="text-xs text-[#17261F]/55">(what the customer paid, after discounts)</span></span>
                  <span className="font-display text-2xl font-extrabold tabular-nums">{inr(estimate)}</span>
                </div>
              </div>
            )}
            {error && <div className="mt-4"><ErrorBox message={error} /></div>}
            {line && (
              <button onClick={() => { const v = validate(); setError(v); if (!v) setConfirming(true); }} className={`mt-4 w-full ${PRIMARY_BTN}`}>
                <Send size={16} /> Submit for approval
              </button>
            )}
          </section>
        )}
      </div>

      {confirming && line && (
        <Modal title="Submit return request?" onClose={() => !saving && setConfirming(false)}
          footer={<>
            <button onClick={() => setConfirming(false)} disabled={saving} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
            <button onClick={submit} disabled={saving} className={`flex-1 ${PRIMARY_BTN}`}>{saving ? 'Submitting…' : 'Submit'}</button>
          </>}>
          <div className="space-y-2 px-6 py-5 text-sm">
            <p><b>{n} × {line.name}</b> from bill {bill?.bill.number}, reason: {REASONS[reason]}.</p>
            <p>Estimated refund <b className="tabular-nums">{inr(estimate)}</b>. The Manager and Owner will be alerted; no refund is given until one of them approves.</p>
          </div>
        </Modal>
      )}
    </div>
  );
}
