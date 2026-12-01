'use client';

import { useCallback, useEffect, useState } from 'react';
import { Check, Loader2, Pencil, Plus, X } from 'lucide-react';
import { errorMessage, getJSON, uuid4 } from '@/lib/billing';
import { FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { ExpiryBadge } from '@/components/inventory-ui';
import { Batch, DATE_ORDER_ERROR, ProductExpiry, batchDateError, dateOrderError, expiryMin, manufacturedMax, shortDate, todayIST } from '@/lib/inventory';

import { qty as unitQty, unitWord } from '@/lib/units';
/**
 * Batch & Expiry Details inside the Edit Product modal. Everything here is saved straight to the API as you act, never
 * with "Save changes" of the product, so editing a product can never duplicate or overwrite batches:
 *   - edit a batch's number / manufacturing date / expiry date   PATCH /api/inventory/batches/{id}
 *   - add a batch for stock already on the shelf (stock unchanged)  POST /api/inventory/products/{id}/batches
 *   - add a batch as a new delivery (adds to stock)                 POST /api/inventory/products/{id}/stock (received)
 * Received and remaining quantities change only through stock entries, sales and refunds, so they are shown, not edited.
 */

type Data = { product: { id: number; name: string; stock_quantity: number | null; unit?: string }; batches: Batch[]; unbatched_units: number; expiry: ProductExpiry };

async function send(url: string, method: string, body: unknown): Promise<unknown> {
  const res = await fetch(url, { method, credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error(await errorMessage(res, 'Could not save. Please try again.'));
  return res.json();
}

export function BatchManager({ productId, canEdit, onChanged }: { productId: number; canEdit: boolean; onChanged: (msg: string) => void }) {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await getJSON<Data>(`/api/inventory/products/${productId}/batches`));
      setError('');
    } catch (e) {
      setError((e as Error).message);
    }
  }, [productId]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
  useEffect(() => { load(); }, [load]);

  const changed = (msg: string) => { setEditing(null); setAdding(false); load(); onChanged(msg); };

  return (
    <section aria-labelledby="batches-title" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="batches-title" className="text-sm font-bold uppercase tracking-wide text-[#17261F]/60">Batch &amp; expiry details</h3>
        {canEdit && data && !adding && (
          <button type="button" onClick={() => { setAdding(true); setEditing(null); }} className={`${SECONDARY_BTN} py-1.5 text-sm`}>
            <Plus size={15} /> Add batch
          </button>
        )}
      </div>
      {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {!data ? (
        <div className="h-16 animate-pulse rounded bg-[#EAEFE7]" />
      ) : (
        <>
          {data.batches.length === 0 ? (
            <p className="rounded-md bg-[#F6F9F4] px-3 py-3 text-sm text-[#17261F]/70">
              <b>No batches recorded.</b>{' '}
              {data.product.stock_quantity === null
                ? 'Stock has not been counted yet.'
                : `${unitQty(data.unbatched_units, data.product.unit)} on hand ${data.unbatched_units === 1 ? 'has' : 'have'} no batch, so the expiry date is unknown.`}
              {canEdit && ' Use Add batch to record their batch and expiry date.'}
            </p>
          ) : (
            <div className="overflow-x-auto rounded-md border border-[#17261F]/12">
              <table className="w-full min-w-[560px] text-left text-sm">
                <thead className="bg-[#F6F9F4] text-xs text-[#17261F]/60">
                  <tr>
                    <th className="px-3 py-2 font-medium">Batch</th><th className="px-3 py-2 font-medium">Manufactured</th>
                    <th className="px-3 py-2 font-medium">Expiry</th><th className="px-3 py-2 text-right font-medium">Received</th>
                    <th className="px-3 py-2 text-right font-medium">Remaining</th>{canEdit && <th className="px-3 py-2"><span className="sr-only">Edit</span></th>}
                  </tr>
                </thead>
                <tbody>
                  {data.batches.map(b => editing === b.id ? (
                    <EditRow key={b.id} batch={b} onCancel={() => setEditing(null)} onSaved={changed} />
                  ) : (
                    <tr key={b.id} className={`border-t border-[#17261F]/8 ${b.status === 'depleted' ? 'opacity-60' : ''}`}>
                      <td className="px-3 py-2 font-semibold">{b.batch_number}</td>
                      <td className="px-3 py-2 tabular-nums">{shortDate(b.manufactured_on)}</td>
                      <td className="px-3 py-2"><ExpiryBadge status={b.status} date={b.expires_on} /></td>
                      <td className="px-3 py-2 text-right tabular-nums">{unitQty(b.received_quantity, data.product.unit)}</td>
                      <td className="px-3 py-2 text-right font-semibold tabular-nums">{unitQty(b.remaining_quantity, data.product.unit)}</td>
                      {canEdit && (
                        <td className="px-3 py-2 text-right">
                          <button type="button" onClick={() => { setEditing(b.id); setAdding(false); }} aria-label={`Edit batch ${b.batch_number}`}
                            className={`rounded p-1.5 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}><Pencil size={15} /></button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {data.batches.length > 0 && data.unbatched_units > 0 && (
            <p className="text-xs text-[#17261F]/60">{unitQty(data.unbatched_units, data.product.unit)} more on hand {data.unbatched_units === 1 ? 'is' : 'are'} not in any batch (expiry unknown).</p>
          )}
          <p className="text-[11px] text-[#17261F]/50">Remaining quantities follow sales, refunds and stock entries (sold first-to-expire first).</p>
          {adding && <AddBatch data={data} onCancel={() => setAdding(false)} onSaved={changed} />}
        </>
      )}
    </section>
  );
}

function EditRow({ batch, onCancel, onSaved }: { batch: Batch; onCancel: () => void; onSaved: (msg: string) => void }) {
  const [number, setNumber] = useState(batch.batch_number);
  const [mfg, setMfg] = useState(batch.manufactured_on ?? '');
  const [exp, setExp] = useState(batch.expires_on ?? '');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const save = async () => {
    setError('');
    if (!number.trim()) return setError('Enter a batch number.');
    const dateError = batchDateError(mfg, exp, true);
    if (dateError) return setError(dateError);
    setSaving(true);
    try {
      await send(`/api/inventory/batches/${batch.id}`, 'PATCH', { batch_number: number.trim(), manufactured_on: mfg || null, expires_on: exp || null });
      onSaved(`Batch ${number.trim()} updated.`);
    } catch (e) {
      setError((e as Error).message);
      setSaving(false);
    }
  };
  return (
    <tr className="border-t border-[#17261F]/8 bg-[#FFFBEA]">
      <td className="px-2 py-2"><input aria-label="Batch number" maxLength={40} value={number} onChange={e => setNumber(e.target.value)} className={`${INPUT} py-1.5 text-sm`} /></td>
      <td className="px-2 py-2"><input aria-label="Manufacturing date" type="date" max={manufacturedMax(exp)} value={mfg} onChange={e => setMfg(e.target.value)} className={`${INPUT} py-1.5 text-sm`} /></td>
      <td className="px-2 py-2">
        <input aria-label="Expiry date" type="date" min={expiryMin(mfg)} value={exp} onChange={e => setExp(e.target.value)} className={`${INPUT} py-1.5 text-sm`}
          aria-invalid={!!dateOrderError(mfg, exp) || undefined} />
        {dateOrderError(mfg, exp) && <p role="alert" className="mt-1 text-[11px] leading-tight font-semibold text-red-800">{DATE_ORDER_ERROR}</p>}
      </td>
      <td className="px-3 py-2 text-right tabular-nums">{batch.received_quantity}</td>
      <td className="px-3 py-2 text-right tabular-nums">{batch.remaining_quantity}</td>
      <td className="px-2 py-2">
        <div className="flex justify-end gap-1">
          <button type="button" onClick={save} disabled={saving} aria-label="Save batch" className={`rounded p-1.5 hover:bg-white ${FOCUS}`}>
            {saving ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />}
          </button>
          <button type="button" onClick={onCancel} aria-label="Cancel" className={`rounded p-1.5 hover:bg-white ${FOCUS}`}><X size={15} /></button>
        </div>
        {error && <p role="alert" className="mt-1 text-xs text-red-800">{error}</p>}
      </td>
    </tr>
  );
}

function AddBatch({ data, onCancel, onSaved }: { data: Data; onCancel: () => void; onSaved: (msg: string) => void }) {
  const counted = data.product.stock_quantity !== null;
  const [mode, setMode] = useState<'shelf' | 'delivery'>(data.unbatched_units > 0 ? 'shelf' : 'delivery');
  const [number, setNumber] = useState('');
  const [mfg, setMfg] = useState('');
  const [exp, setExp] = useState('');
  const [qty, setQty] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [requestId] = useState(uuid4);

  const save = async () => {
    setError('');
    const n = Number(qty);
    if (!/^\d+$/.test(qty) || n < 1) return setError('Enter the quantity (at least 1 unit).');
    if (mode === 'shelf' && n > data.unbatched_units) return setError(`Only ${unitQty(data.unbatched_units, data.product.unit)} on hand ${data.unbatched_units === 1 ? 'is' : 'are'} not in a batch yet.`);
    const dateError = batchDateError(mfg, exp, mode === 'shelf');  // goods received cannot already be expired
    if (dateError) return setError(dateError);
    setSaving(true);
    const batch = { batch_number: number.trim() || null, manufactured_on: mfg || null, expires_on: exp || null };
    try {
      if (mode === 'shelf') {
        const b = await send(`/api/inventory/products/${data.product.id}/batches`, 'POST', { quantity: n, ...batch }) as Batch;
        onSaved(`Batch ${b.batch_number}: ${n} unit(s) on hand recorded.`);
      } else {
        const r = await send(`/api/inventory/products/${data.product.id}/stock`, 'POST',
          { kind: 'received', quantity: n, client_request_id: requestId, ...batch }) as { stock_quantity: number; batch: { batch_number: string } };
        onSaved(`Batch ${r.batch.batch_number}: ${n} unit(s) received. ${data.product.name} now has ${r.stock_quantity} in stock.`);
      }
    } catch (e) {
      setError((e as Error).message);
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3 rounded-md border border-[#17261F]/15 p-3">
      <div role="radiogroup" aria-label="What is this batch?" className="grid gap-1 rounded-md bg-[#EAEFE7] p-1 sm:grid-cols-2">
        {([['shelf', 'Stock already on the shelf', data.unbatched_units > 0], ['delivery', 'New delivery (adds to stock)', counted]] as const).map(([key, label, ok]) => (
          <button key={key} type="button" role="radio" aria-checked={mode === key} disabled={!ok} onClick={() => { setMode(key); setError(''); }}
            className={`rounded px-2 py-2 text-xs font-semibold disabled:opacity-40 sm:text-sm ${FOCUS} ${mode === key ? 'bg-white shadow-sm' : 'text-[#17261F]/65'}`}>
            {label}
          </button>
        ))}
      </div>
      <p className="text-xs text-[#17261F]/60">
        {mode === 'shelf'
          ? `Gives a batch and expiry date to stock already counted (${unitQty(data.unbatched_units, data.product.unit)} not in a batch). Stock on hand does not change.`
          : counted ? 'Records goods received: the quantity is added to stock as a new batch.' : 'Count this product’s stock first (Record stock).'}
      </p>
      <div className="grid gap-2 sm:grid-cols-2">
        <label className="text-xs font-semibold text-[#17261F]/70">Batch number <span className="font-normal">(optional)</span>
          <input maxLength={40} value={number} onChange={e => setNumber(e.target.value)} placeholder="Generated if blank" className={`${INPUT} mt-1 font-normal`} />
        </label>
        <label className="text-xs font-semibold text-[#17261F]/70">{mode === 'shelf' ? 'Quantity on hand' : 'Received quantity'} <span className="font-normal">({unitWord(data.product.unit)})</span>
          <input inputMode="numeric" value={qty} onChange={e => setQty(e.target.value.replace(/[^\d]/g, ''))} placeholder="Units" className={`${INPUT} mt-1 font-normal tabular-nums`} />
        </label>
        <label className="text-xs font-semibold text-[#17261F]/70">Manufactured <span className="font-normal">(optional)</span>
          <input type="date" max={manufacturedMax(exp)} value={mfg} onChange={e => setMfg(e.target.value)} className={`${INPUT} mt-1 font-normal`} />
        </label>
        <label className="text-xs font-semibold text-[#17261F]/70">Expiry date <span className="font-normal">(optional)</span>
          <input type="date" min={expiryMin(mfg, mode === 'delivery' ? todayIST() : '')} value={exp} onChange={e => setExp(e.target.value)} className={`${INPUT} mt-1 font-normal`}
            aria-invalid={!!dateOrderError(mfg, exp) || undefined} />
          {dateOrderError(mfg, exp) && <p role="alert" className="mt-1 text-xs font-semibold text-red-800">{DATE_ORDER_ERROR}</p>}
        </label>
      </div>
      {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      <div className="flex gap-2">
        <button type="button" onClick={save} disabled={saving || (mode === 'delivery' && !counted)} className={`flex-1 ${PRIMARY_BTN} py-2 text-sm`}>
          {saving ? 'Saving…' : 'Save batch'}
        </button>
        <button type="button" onClick={onCancel} className={`${SECONDARY_BTN} py-2 text-sm`}>Cancel</button>
      </div>
    </div>
  );
}
