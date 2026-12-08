'use client';

import { useEffect, useMemo, useState } from 'react';
import { ArrowRight, Warehouse, Store as StoreIcon, ShieldCheck, Clock } from 'lucide-react';
import { Modal, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { errorMessage, getJSON, uuid4 } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';
import { shortDate, todayIST } from '@/lib/inventory';
import { qty, unitWord } from '@/lib/units';
import { BUCKET_TONE, LOC_NAME, Loc, LocBatch } from '@/lib/inventory-views';
import { Badge } from '@/components/ui';

/**
 * Move to Store / Move to Godown: one batch of one product between the two locations, through the transfer workflow.
 *   Owner          "Move now": approved, dispatched and received at once (one database transaction).
 *   Store Manager  a transfer request: the Owner approves it, then it is dispatched and received (Stock Transfers).
 * The batch keeps its number, manufacturing and expiry dates. Expired batches are never offered (they are written off
 * in Damage & Loss). The quantity is checked here and again by the server, which has the final word.
 */
export function MoveStockModal({ product, from, batchId, isOwner, onClose, onDone }: {
  product: { id: number; name: string; unit: string };
  from: Loc;
  /** preselect this batch (from a batch row or an expiry suggestion) */
  batchId?: number | null;
  isOwner: boolean;
  onClose: () => void;
  onDone: (message: string) => void;
}) {
  const to: Loc = from === 'godown' ? 'store' : 'godown';
  const [batches, setBatches] = useState<LocBatch[] | null>(null);
  const [chosen, setChosen] = useState<string>(batchId ? String(batchId) : '');
  const [amount, setAmount] = useState('');
  const [all, setAll] = useState(false);   // the whole eligible quantity of the chosen batch
  const [reason, setReason] = useState(from === 'godown' ? 'Needed on the shelf for sale' : '');
  const [notes, setNotes] = useState('');
  const [now, setNow] = useState(isOwner);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [requestId] = useState(uuid4);   // one id per dialog: a double click cannot move twice

  useEffect(() => {
    const ctrl = new AbortController();
    // the product's batches with units left at the source
    getJSON<{ items: (LocBatch & { status: string; location_id: number })[] }>(
      `/api/inventory/batches?product_id=${product.id}&location=${from}&status=in_stock&page=1&page_size=100`, ctrl.signal)
      .then(d => {
        if (!d) return;
        const today = todayIST();
        const list = d.items.filter(b => !b.expires_on || b.expires_on >= today).map(b => ({
          ...b, bucket: (b.days_to_expiry === null ? 'no_expiry' : b.days_to_expiry === 0 ? 'expiring_today' : b.days_to_expiry <= 7 ? 'expiring_7'
            : b.days_to_expiry <= 30 ? 'expiring_30' : 'valid') as LocBatch['bucket'],
        }));
        setBatches(list);
        if (!batchId && list.length) setChosen(String(list[0].id));   // first to expire first
      })
      .catch(e => { if (e.name !== 'AbortError') setBatches([]); });
    return () => ctrl.abort();
  }, [product.id, from, batchId]);

  const batch = useMemo(() => batches?.find(b => String(b.id) === chosen) ?? null, [batches, chosen]);
  const amountNow = all && batch ? String(batch.remaining_quantity) : amount;
  const expiredChosen = batchId && batches && !batches.some(b => b.id === batchId);
  const n = Number(amountNow);
  const invalid = !/^\d+$/.test(amountNow) || n < 1 ? 'Enter a whole number of units, at least 1.'
    : batch && n > batch.remaining_quantity ? `Batch ${batch.batch_number} has only ${qty(batch.remaining_quantity, product.unit)} in the ${LOC_NAME[from]}.` : '';

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (!batch) return setError(`Choose the batch to move from the ${LOC_NAME[from]}.`);
    if (invalid) return setError(invalid);
    if (reason.trim().length < 3) return setError('Give a reason (at least 3 characters).');
    setBusy(true);
    try {
      const res = await fetch('/api/transfers', {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          from_location: from, to_location: to, reason: reason.trim(), notes: notes.trim() || null, client_request_id: requestId,
          move_now: isOwner && now, items: [{ product_id: product.id, quantity: n, batch_id: batch.id }],
        }),
      });
      if (res.status === 401) { hardRedirect('/login'); return; }
      if (!res.ok) throw new Error(await errorMessage(res, 'The move could not be saved.'));
      const t: { ref: string; status: string } = await res.json();
      onDone(t.status === 'received'
        ? `Moved ${qty(n, product.unit)} of ${product.name} (batch ${batch.batch_number}) from the ${LOC_NAME[from]} to the ${LOC_NAME[to]}. Transfer ${t.ref}.`
        : `Transfer ${t.ref} requested: ${qty(n, product.unit)} of ${product.name} (batch ${batch.batch_number}) to the ${LOC_NAME[to]}. It moves after the Owner approves it.`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  const FromIcon = from === 'godown' ? Warehouse : StoreIcon;
  const ToIcon = to === 'godown' ? Warehouse : StoreIcon;
  return (
    <Modal title={`Move to ${LOC_NAME[to]}`} onClose={() => !busy && onClose()} size="lg"
      footer={<>
        <button type="button" onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button type="submit" form="move-stock" disabled={busy || !batch} className={`flex-1 ${PRIMARY_BTN}`}>
          {busy ? 'Saving…' : isOwner && now ? `Move ${n > 0 ? qty(n, product.unit) : ''} now` : 'Send transfer request'}
        </button>
      </>}>
      <form id="move-stock" onSubmit={submit} className="space-y-5 p-6">
        <div className="flex flex-wrap items-center gap-3 rounded-xl bg-mist p-4 ring-1 ring-ink/8">
          <span className="min-w-0 flex-1">
            <span className="block text-xs font-semibold uppercase tracking-wide text-ink/55">Product</span>
            <span className="font-display text-lg font-semibold">{product.name}</span>
          </span>
          <span className="flex items-center gap-2 text-sm font-semibold">
            <span className="inline-flex items-center gap-1.5 rounded-lg bg-surface px-2.5 py-1.5 ring-1 ring-ink/10"><FromIcon size={15} aria-hidden="true" /> {LOC_NAME[from]}</span>
            <ArrowRight size={16} aria-label="to" />
            <span className="inline-flex items-center gap-1.5 rounded-lg bg-primary px-2.5 py-1.5 text-on-primary"><ToIcon size={15} aria-hidden="true" /> {LOC_NAME[to]}</span>
          </span>
        </div>

        {batches === null ? <div className="skeleton h-24 rounded-xl ring-1 ring-ink/5" aria-busy="true" /> : batches.length === 0 ? (
          <p role="alert" className="rounded-xl border border-accent/40 bg-warn-soft px-3.5 py-2.5 text-sm text-warn-strong">
            {product.name} has no unexpired batch in the {LOC_NAME[from]} to move. Units without a batch can be moved from Stock Transfers.
          </p>
        ) : (
          <fieldset>
            <legend className="mb-1.5 text-sm font-semibold">Batch (first to expire listed first)</legend>
            <div className="space-y-2">
              {batches.map(b => (
                <label key={b.id} className={`flex cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border px-3.5 py-2.5 text-sm ${chosen === String(b.id) ? 'border-ink bg-mist' : 'border-ink/15 hover:border-ink/35'}`}>
                  <input type="radio" name="batch" value={b.id} checked={chosen === String(b.id)} onChange={() => { setChosen(String(b.id)); setError(''); }}
                    className="h-4 w-4 accent-ink" aria-label={`Batch ${b.batch_number}`} />
                  <span className="min-w-[7rem] font-semibold">{b.batch_number}</span>
                  <span className="tabular-nums text-ink/70">{qty(b.remaining_quantity, product.unit)} available</span>
                  <span className="text-ink/60">Mfd {b.manufactured_on ? shortDate(b.manufactured_on) : '—'}</span>
                  <span className="text-ink/60">Exp {b.expires_on ? shortDate(b.expires_on) : 'none'}</span>
                  <Badge tone={BUCKET_TONE[b.bucket]} className="ml-auto">{b.days_to_expiry === null ? 'No expiry' : b.days_to_expiry === 0 ? 'Expires today' : `${b.days_to_expiry} days left`}</Badge>
                </label>
              ))}
            </div>
            {expiredChosen && <p className="mt-2 text-xs text-danger-strong">The batch you picked has expired: expired stock is never moved. Report it in Damage &amp; Loss.</p>}
          </fieldset>
        )}

        <div className="grid gap-4 sm:grid-cols-3">
          <label className="block text-sm font-semibold">Quantity to move <span className="font-normal text-ink/55">({unitWord(product.unit)})</span>
            <input inputMode="numeric" value={amountNow} disabled={all} onChange={e => { setAmount(e.target.value.replace(/[^\d]/g, '')); setError(''); }} autoFocus
              aria-invalid={!!amountNow && !!invalid || undefined} placeholder={batch ? `1 – ${batch.remaining_quantity}` : 'Units'} className={`${INPUT} mt-1.5 font-normal tabular-nums`} />
            <span className="mt-2 flex items-center gap-2 font-normal">
              <input type="checkbox" checked={all} onChange={e => { setAll(e.target.checked); setError(''); }} className="h-4 w-4 accent-ink" aria-label="Move all available stock of this batch" />
              Move all available stock{batch ? ` (${batch.remaining_quantity})` : ''}
            </span>
          </label>
          <div className="text-sm">
            <span className="block font-semibold">Available in {LOC_NAME[from]}</span>
            <span className="mt-1.5 block font-display text-2xl font-extrabold tabular-nums">{batch ? qty(batch.remaining_quantity, product.unit) : '—'}</span>
            {batch && n > 0 && n <= batch.remaining_quantity && <span className="text-xs text-ink/60">{qty(batch.remaining_quantity - n, product.unit)} stay in this batch</span>}
          </div>
          <div className="text-sm">
            <span className="block font-semibold">Transfer date</span>
            <span className="mt-1.5 block tabular-nums">{shortDate(todayIST())}</span>
            <span className="text-xs text-ink/60">recorded when it is saved</span>
          </div>
        </div>
        {amountNow && invalid && <p role="alert" className="-mt-2 text-xs font-semibold text-danger-strong">{invalid}</p>}

        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block text-sm font-semibold">Reason
            <input maxLength={300} value={reason} onChange={e => setReason(e.target.value)} required className={`${INPUT} mt-1.5 font-normal`}
              placeholder={from === 'store' ? 'e.g. Close to expiry: keep back in the Godown' : 'e.g. Shelf is running low'} />
          </label>
          <label className="block text-sm font-semibold">Notes <span className="font-normal text-ink/55">optional</span>
            <input maxLength={500} value={notes} onChange={e => setNotes(e.target.value)} className={`${INPUT} mt-1.5 font-normal`} />
          </label>
        </div>

        {isOwner ? (
          <label className="flex items-start gap-3 rounded-xl border border-ink/12 p-3.5 text-sm">
            <input type="checkbox" checked={now} onChange={e => setNow(e.target.checked)} className="mt-0.5 h-4 w-4 accent-ink" />
            <span><span className="flex items-center gap-1.5 font-semibold"><ShieldCheck size={15} className="text-success" aria-hidden="true" /> Move now (I approve it)</span>
              <span className="text-ink/60">Approved, dispatched and received in one step. Untick to send it through the usual approval and dispatch steps.</span></span>
          </label>
        ) : (
          <p className="flex items-start gap-2.5 rounded-xl bg-warn-soft px-3.5 py-3 text-sm text-warn-strong ring-1 ring-accent/30">
            <Clock size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
            This sends a transfer request to the Owner. Stock moves after approval, when it is dispatched and received (Stock Transfers).
          </p>
        )}
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </form>
    </Modal>
  );
}
