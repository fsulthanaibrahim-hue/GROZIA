'use client';

import { useRef, useState } from 'react';
import { inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { qty } from '@/lib/units';
import { INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';

type Result = { unit_cost: number; previous_cost: number | null; updated_batches: number[]; journal_entries: string[] };
const LABEL = 'mb-1 block text-sm font-semibold';

/** Record a purchase cost that was never captured (or correct a wrong one) for one batch. Owner, Store Manager and
 *  Accountant only (checked again by the server). The same lot at the other location gets the same cost; a batch on a
 *  posted supplier invoice is corrected through the invoice instead (the server explains). */
export function BatchCostModal({ product, unit, batch, onClose, onSaved }: {
  product: string;
  unit: string;
  batch: { id: number; batch_number: string; remaining_quantity: number; unit_cost?: number | null };
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const [cost, setCost] = useState(batch.unit_cost != null ? String(batch.unit_cost) : '');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  const n = Number(cost);
  const valid = /^\d+(\.\d{1,2})?$/.test(cost.trim());
  const missing = batch.unit_cost == null;

  const save = async () => {
    if (!valid) return setError('Enter the purchase cost per unit, like 42 or 42.50.');
    if (reason.trim().length < 3) return setError('Say where the cost comes from (for example the supplier bill number).');
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError('');
    const r = await send<Result>(`/api/inventory/batches/${batch.id}/cost`, 'PUT', { unit_cost: n, reason: reason.trim() });
    inFlight.current = false;
    setBusy(false);
    if (!r.ok) return setError(r.error);
    const others = r.data.updated_batches.length - 1;
    onSaved(`${product} batch ${batch.batch_number}: purchase cost ${missing ? 'recorded' : 'corrected'} at ${inr(r.data.unit_cost)} per unit`
      + (others > 0 ? ` (also on the same lot at the other location)` : '') + (r.data.journal_entries.length ? `; ledger adjustment ${r.data.journal_entries.join(', ')}.` : '.'));
  };

  return (
    <Modal title={`${missing ? 'Record' : 'Correct'} purchase cost`} onClose={() => !busy && onClose()} footer={
      <div className="flex gap-2">
        <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button onClick={save} disabled={busy} className={`flex-[2] ${PRIMARY_BTN}`}>{busy ? 'Saving…' : 'Save purchase cost'}</button>
      </div>}>
      <form onSubmit={e => { e.preventDefault(); save(); }} className="space-y-4 px-6 py-5">
        <dl className="grid grid-cols-2 gap-3 rounded-lg bg-mist p-3 text-sm">
          <div><dt className="text-xs text-ink/60">Product</dt><dd className="font-semibold">{product}</dd></div>
          <div><dt className="text-xs text-ink/60">Batch</dt><dd className="font-semibold">{batch.batch_number}</dd></div>
          <div><dt className="text-xs text-ink/60">Left in the Godown</dt><dd className="font-semibold tabular-nums">{qty(batch.remaining_quantity, unit)}</dd></div>
          <div><dt className="text-xs text-ink/60">Current cost</dt><dd className={`font-semibold ${missing ? 'text-warn-strong' : ''}`}>{missing ? 'Purchase cost missing' : inr(batch.unit_cost!)}</dd></div>
        </dl>
        <div>
          <label htmlFor="bc-cost" className={LABEL}>Purchase cost per unit (₹)</label>
          <input id="bc-cost" autoFocus inputMode="decimal" value={cost} disabled={busy} onChange={e => setCost(e.target.value.replace(/[^\d.]/g, ''))} className={`${INPUT} tabular-nums`} />
          <p className="mt-1.5 text-sm" aria-live="polite">Batch value: <b className="tabular-nums">{valid ? inr(n * batch.remaining_quantity) : '—'}</b>
            {valid && <span className="text-ink/60"> ({qty(batch.remaining_quantity, unit)} × {inr(n)})</span>}</p>
        </div>
        <div>
          <label htmlFor="bc-reason" className={LABEL}>Where the cost comes from</label>
          <input id="bc-reason" maxLength={300} value={reason} disabled={busy} onChange={e => setReason(e.target.value)} placeholder="e.g. Supplier bill 4471 dated 3 Dec" className={INPUT} />
        </div>
        <p className="text-xs text-ink/65">
          Use the cost from the supplier&rsquo;s bill: never a guess. Who saved it and when is recorded with the old and new cost. The ledger is not
          rewritten: a separate, labelled adjustment is posted for the original delivery.
        </p>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </form>
    </Modal>
  );
}
