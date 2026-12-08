'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { AlertTriangle, ArrowRight, CheckCircle2, PackageX } from 'lucide-react';
import { Modal, PRIMARY_BTN, SECONDARY_BTN, FOCUS } from '@/components/billing';
import { ErrorBox, Skeleton } from '@/components/accounts-ui';
import { errorMessage, getJSON } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';
import { shortDate } from '@/lib/inventory';
import { qty } from '@/lib/units';

type PBatch = { id: number; batch_number: string; units: number; manufactured_on: string | null; expires_on: string | null; days_to_expiry: number | null; unit_cost: number | null };
type Moving = { product_id: number; name: string; unit: string; store_before: number; godown_before: number; move: number; unbatched_units: number;
  batches: PBatch[]; store_after: number; godown_after: number };
type Excluded = { product_id: number; name: string; unit: string; units: number; reason: string; expired_batches: PBatch[] };
type Preview = {
  already_done: { id: number; ref: string; status: string; at: string | null } | null; as_of: string;
  products_checked: number; products_moving: number; batches_moving: number; units_moving: number;
  moving_by_unit: Record<string, number>; store_before_by_unit: Record<string, number>; store_after_by_unit: Record<string, number>;
  godown_before_by_unit: Record<string, number>;
  moving: Moving[]; excluded: Excluded[]; blockers: string[]; open_transfers: { ref: string; status: string; from: string; to: string }[];
};

const units = (m: Record<string, number>) => Object.entries(m).map(([u, n]) => qty(n, u)).join(' · ') || '0';

/**
 * Move all Store stock to the Godown (one time). Shows the server's preview first (GET /api/inventory/consolidation:
 * every product and batch that would move, what stays and why); nothing changes until the Owner ticks the
 * confirmation and presses Move. The move is one recorded Store -> Godown transfer; it runs only once.
 */
export function ConsolidateStock({ isOwner, onClose, onDone }: { isOwner: boolean; onClose: () => void; onDone: (message: string) => void }) {
  const [pv, setPv] = useState<Preview | null>(null);
  const [error, setError] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ id: number; ref: string } | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<Preview>('/api/inventory/consolidation', ctrl.signal).then(d => d && setPv(d)).catch(e => { if (e.name !== 'AbortError') setError(e.message); });
    return () => ctrl.abort();
  }, []);

  const run = async () => {
    if (!pv) return;
    setBusy(true);
    setError('');
    try {
      const res = await fetch('/api/inventory/consolidation', {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm: true, expected_units: pv.units_moving }),
      });
      if (res.status === 401) { hardRedirect('/login'); return; }
      if (!res.ok) throw new Error(await errorMessage(res, 'The stock could not be moved. Nothing was changed.'));
      const t: { id: number; ref: string } = await res.json();
      setResult(t);
      onDone(`All eligible Store stock was moved to the Godown: ${pv.units_moving} unit(s) of ${pv.products_moving} product(s) in transfer ${t.ref}.`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const canRun = isOwner && pv && !pv.already_done && !pv.blockers.length && pv.units_moving > 0 && !result;
  return (
    <Modal title="Move all Store stock to the Godown" size="xl" onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>{result ? 'Close' : 'Cancel'}</button>
      {canRun && (
        <button onClick={run} disabled={!confirmed || busy} className={`flex-1 ${PRIMARY_BTN}`}>
          {busy ? 'Moving…' : `Move ${pv!.units_moving} units to the Godown`}
        </button>
      )}
    </>}>
      <div className="space-y-5 px-6 py-5 text-sm">
        {error && <ErrorBox message={error} />}
        {!pv && !error && <Skeleton rows={4} h="h-12" />}
        {result && (
          <p role="status" className="flex items-center gap-2 rounded-xl bg-success-soft px-4 py-3 font-semibold text-success-strong">
            <CheckCircle2 size={18} aria-hidden="true" /> Done. Transfer <Link href={`/products/transfers/${result.id}`} className={`underline ${FOCUS}`}>{result.ref}</Link> records every unit moved.
          </p>
        )}
        {pv && (
          <>
            {pv.already_done && (
              <p className="rounded-xl bg-success-soft px-4 py-3 font-semibold text-success-strong">
                Already done by transfer <Link href={`/products/transfers/${pv.already_done.id}`} className={`underline ${FOCUS}`}>{pv.already_done.ref}</Link>
                {pv.already_done.at ? ` on ${shortDate(pv.already_done.at.slice(0, 10))}` : ''}. It runs only once.
              </p>
            )}
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {([['Products moving', `${pv.products_moving} of ${pv.products_checked}`], ['Batches moving', String(pv.batches_moving)],
                ['Units moving', units(pv.moving_by_unit)], ['Left in the Store', units(pv.store_after_by_unit)]] as const).map(([k, v]) => (
                <div key={k} className="rounded-xl bg-mist px-3.5 py-3 ring-1 ring-ink/8">
                  <dt className="text-xs font-semibold text-ink/60">{k}</dt><dd className="font-display mt-1 text-lg font-extrabold tabular-nums">{v}</dd>
                </div>
              ))}
            </dl>
            {pv.blockers.length > 0 && (
              <div role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-4 py-3 text-danger-ink">
                <p className="font-semibold">This cannot run until these are fixed:</p>
                <ul className="mt-1 list-disc pl-5">{pv.blockers.map(b => <li key={b}>{b}</li>)}</ul>
              </div>
            )}
            {pv.open_transfers.length > 0 && (
              <p className="rounded-xl bg-warn-soft px-4 py-3 text-warn-strong ring-1 ring-accent/30">
                Open transfers: {pv.open_transfers.map(t => `${t.ref} (${t.from} → ${t.to}, ${t.status})`).join(', ')}. They may not be able to complete afterwards.
              </p>
            )}
            {pv.moving.length > 0 && (
              <section aria-label="Stock that moves">
                <h3 className="mb-2 font-semibold">Moving, batch by batch (numbers, dates and cost are kept)</h3>
                <div className="overflow-x-auto rounded-xl ring-1 ring-ink/8">
                  <table className="w-full text-left text-xs">
                    <thead><tr><th className="px-3 py-2">Product</th><th className="px-3 py-2">Batch</th><th className="px-3 py-2">Mfd</th><th className="px-3 py-2">Expiry</th>
                      <th className="px-3 py-2 text-right">Units</th><th className="px-3 py-2 text-right">Store</th><th className="px-3 py-2 text-right">Godown</th></tr></thead>
                    <tbody>
                      {pv.moving.map(m => [
                        ...m.batches.map((b, k) => (
                          <tr key={`${m.product_id}-${b.id}`} className="border-t border-ink/6">
                            <td className="px-3 py-1.5 font-semibold">{k === 0 ? m.name : ''}</td><td className="px-3 py-1.5">{b.batch_number}</td>
                            <td className="px-3 py-1.5 tabular-nums">{b.manufactured_on ? shortDate(b.manufactured_on) : '—'}</td>
                            <td className="px-3 py-1.5 tabular-nums">{b.expires_on ? shortDate(b.expires_on) : 'None'}</td>
                            <td className="px-3 py-1.5 text-right tabular-nums">{qty(b.units, m.unit)}</td>
                            <td className="px-3 py-1.5 text-right tabular-nums">{k === 0 ? <>{m.store_before} <ArrowRight size={11} className="inline" aria-label="to" /> {m.store_after}</> : ''}</td>
                            <td className="px-3 py-1.5 text-right tabular-nums">{k === 0 ? <>{m.godown_before} <ArrowRight size={11} className="inline" aria-label="to" /> {m.godown_after}</> : ''}</td>
                          </tr>
                        )),
                        m.unbatched_units > 0 && (
                          <tr key={`${m.product_id}-nb`} className="border-t border-ink/6">
                            <td className="px-3 py-1.5 font-semibold">{m.batches.length ? '' : m.name}</td><td className="px-3 py-1.5 italic text-ink/60" colSpan={3}>No batch (counted before batches were recorded)</td>
                            <td className="px-3 py-1.5 text-right tabular-nums">{qty(m.unbatched_units, m.unit)}</td>
                            <td className="px-3 py-1.5 text-right tabular-nums">{m.batches.length ? '' : <>{m.store_before} → {m.store_after}</>}</td>
                            <td className="px-3 py-1.5 text-right tabular-nums">{m.batches.length ? '' : <>{m.godown_before} → {m.godown_after}</>}</td>
                          </tr>
                        ),
                      ])}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
            {pv.excluded.length > 0 && (
              <section aria-label="Stock that stays in the Store">
                <h3 className="mb-2 flex items-center gap-1.5 font-semibold"><PackageX size={15} aria-hidden="true" /> Stays in the Store</h3>
                <ul className="space-y-1.5">
                  {pv.excluded.map(e => (
                    <li key={`${e.product_id}-${e.reason}`} className="rounded-lg bg-warn-soft/60 px-3 py-2 ring-1 ring-accent/25">
                      <b>{e.name}</b>: {qty(e.units, e.unit)}. {e.reason}.
                      {e.expired_batches.length > 0 && <span className="text-ink/60"> ({e.expired_batches.map(b => `${b.batch_number} expired ${b.expires_on ? shortDate(b.expires_on) : ''}`).join(', ')})</span>}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {canRun && (
              <label className="flex items-start gap-3 rounded-xl border border-ink/15 p-3.5">
                <input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} className="mt-0.5 h-4 w-4 accent-ink" />
                <span><b>I have checked this list.</b> Move these units out of the Store into the Godown now. Billing will have no stock for them until they are moved back to the Store. This runs once and is recorded as one transfer.</span>
              </label>
            )}
            {!isOwner && !pv.already_done && (
              <p className="flex items-start gap-2 text-warn-strong"><AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" /> Only the Owner can run this move.</p>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
