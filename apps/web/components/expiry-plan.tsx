'use client';

import { useState } from 'react';
import Link from 'next/link';
import { ArrowRightLeft, CalendarClock, Lightbulb, Trash2 } from 'lucide-react';
import { FOCUS } from '@/components/billing';
import { SMALL_INPUT } from '@/components/accounts-ui';
import { Pagination } from '@/components/pagination';
import { Badge, EmptyState, TABLIST, tabClass } from '@/components/ui';
import { MoveStockModal } from '@/components/move-stock';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { shortDate } from '@/lib/inventory';
import { qty } from '@/lib/units';
import { BUCKETS, BUCKET_TONE, Bucket, PlanRow } from '@/lib/inventory-views';

const ADVICE_TONE: Record<PlanRow['advice']['action'], 'bad' | 'warn' | 'info' | 'good' | 'neutral'> = {
  write_off: 'bad', sell_first: 'warn', move_to_store: 'info', keep: 'good', none: 'neutral',
};

/**
 * Expiry plan: every batch with units left, in the Store and the Godown, by expiry, with a suggested action (move an
 * earlier-expiring Godown batch to the Store, keep later stock back, sell soon-to-expire stock first, quarantine and
 * write off expired stock). Suggestions never act on their own: "Move to Store" opens the move dialog for a person to
 * confirm (a Store Manager's move still needs the Owner's approval), and write-offs go through Damage & Loss.
 */
export function ExpiryPlan({ role, initialBucket, onNotice }: {
  role: string | undefined; initialBucket?: Bucket | ''; onNotice: (kind: 'success' | 'error', text: string) => void;
}) {
  const canManage = role === 'Owner' || role === 'Store Manager';
  const [bucket, setBucket] = useState<Bucket | ''>(initialBucket ?? '');
  const [location, setLocation] = useState('');
  const [query, setQuery] = useState('');
  const [moving, setMoving] = useState<PlanRow | null>(null);
  const term = useDebounced(query.trim());
  const list = usePagedList<PlanRow, { counts: Record<Bucket, number> }>(`${bucket}|${location}|${term}`, (page, size) =>
    `/api/inventory/expiry-plan?${new URLSearchParams({ page: String(page), page_size: String(size), search: term,
      ...(bucket ? { bucket } : {}), ...(location ? { location } : {}) })}`);
  const counts = list.data?.counts;

  return (
    <section className="overflow-hidden rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)]" aria-label="Expiry plan">
      <div className="flex flex-wrap items-center gap-2.5 border-b border-ink/8 px-4 py-3">
        <div role="group" aria-label="Expiry" className={TABLIST}>
          <button aria-pressed={bucket === ''} onClick={() => setBucket('')} className={tabClass(bucket === '')}>All</button>
          {BUCKETS.map(([k, l]) => (
            <button key={k} aria-pressed={bucket === k} onClick={() => setBucket(k)} className={tabClass(bucket === k)}>
              {l}{counts ? <span className="ml-1.5 tabular-nums opacity-70">{counts[k]}</span> : null}
            </button>
          ))}
        </div>
        <label className="sr-only" htmlFor="plan-loc">Location</label>
        <select id="plan-loc" value={location} onChange={e => setLocation(e.target.value)} className={SMALL_INPUT}>
          <option value="">Store and Godown</option><option value="store">Store</option><option value="godown">Godown</option>
        </select>
        <label className="sr-only" htmlFor="plan-search">Search</label>
        <input id="plan-search" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Product, barcode or batch"
          className={`${SMALL_INPUT} min-w-[12rem] flex-1`} />
      </div>
      <p className="flex items-start gap-2 border-b border-ink/8 bg-mist/70 px-4 py-2.5 text-xs text-ink/65">
        <Lightbulb size={14} className="mt-px shrink-0 text-warn-strong" aria-hidden="true" />
        Suggestions only: nothing moves or is written off until a person confirms it. Expired stock is never moved back for sale.
      </p>
      {list.error && <p role="alert" className="border-b border-danger/20 bg-danger-soft px-4 py-2.5 text-sm text-danger-ink">{list.error}</p>}
      {list.items === null ? (
        <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading">{[0, 1, 2].map(i => <div key={i} className="h-12 animate-pulse rounded-lg bg-canvas" />)}</div>
      ) : list.items.length === 0 ? (
        <EmptyState icon={CalendarClock} title="No batches here" text={bucket || location || term ? 'Nothing matches these filters.' : 'Batches appear when deliveries are recorded with their batch and expiry date.'} />
      ) : (
        <div className="overflow-x-auto">
          <table className="m-hide-3 m-hide-4 w-full text-left text-sm lg:min-w-[1000px]">
            <thead>
              <tr><th className="px-3 py-3">Product</th><th className="px-3 py-3">Batch</th><th className="px-3 py-3">Location</th>
                <th className="px-3 py-3 text-right">Remaining</th><th className="px-3 py-3">Expiry</th><th className="px-3 py-3">Days left</th>
                <th className="px-3 py-3">Recommended action</th><th className="px-3 py-3 text-right"><span className="sr-only">Act</span></th></tr>
            </thead>
            <tbody>
              {list.items.map(r => (
                <tr key={r.id} className="border-t border-ink/8 align-top">
                  <td className="px-3 py-2.5"><Link href={`/products/${r.product.id}`} className={`font-semibold hover:underline ${FOCUS}`}>{r.product.name}</Link></td>
                  <td className="px-3 py-2.5 font-semibold">{r.batch_number}</td>
                  <td className="px-3 py-2.5">{r.location}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right tabular-nums">{qty(r.remaining_quantity, r.product.unit)}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">{r.expires_on ? shortDate(r.expires_on) : 'None'}</td>
                  <td className="px-3 py-2.5"><Badge tone={BUCKET_TONE[r.bucket]}>{r.days_to_expiry === null ? 'No expiry' : r.days_to_expiry < 0 ? `${-r.days_to_expiry} days ago` : r.days_to_expiry === 0 ? 'Today' : `${r.days_to_expiry} days`}</Badge></td>
                  <td className="max-w-[24rem] px-3 py-2.5">
                    <Badge tone={ADVICE_TONE[r.advice.action]}>{r.advice.label}</Badge>
                    <p className="mt-1 text-xs leading-snug text-ink/65">{r.advice.text}</p>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right">
                    {canManage && r.advice.action === 'move_to_store' && (
                      <button onClick={() => setMoving(r)} className={`inline-flex items-center gap-1.5 rounded-lg border border-ink/15 bg-surface px-2.5 py-1.5 text-xs font-semibold hover:bg-mist ${FOCUS}`}>
                        <ArrowRightLeft size={14} aria-hidden="true" /> Move to Store…
                      </button>
                    )}
                    {canManage && r.advice.action === 'write_off' && (
                      <Link href="/damage" className={`inline-flex items-center gap-1.5 rounded-lg border border-danger/25 bg-surface px-2.5 py-1.5 text-xs font-semibold text-danger-strong hover:bg-danger-soft ${FOCUS}`}>
                        <Trash2 size={14} aria-hidden="true" /> Report write-off
                      </Link>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Expiry plan" />}
      {moving && (
        <MoveStockModal product={moving.product} from={moving.location_code} batchId={moving.id} isOwner={role === 'Owner'}
          onClose={() => setMoving(null)} onDone={m => { setMoving(null); onNotice('success', m); list.reload(); }} />
      )}
    </section>
  );
}
