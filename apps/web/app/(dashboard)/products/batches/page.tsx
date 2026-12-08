'use client';

import { Suspense, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { CalendarClock, Pencil, Search, X } from 'lucide-react';
import { ExpiryPlan } from '@/components/expiry-plan';
import { BUCKETS, Bucket } from '@/lib/inventory-views';
import { TABLIST, tabClass } from '@/components/ui';
import { useCurrentUser } from '@/lib/user-context';
import { errorMessage } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { FOCUS, INPUT, Modal, PRIMARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { ExpiryBadge, InventoryTabs } from '@/components/inventory-ui';
import { Batch, DATE_ORDER_ERROR, EXPIRY, ExpiryStatus, ExpirySummary, batchDateError, dateOrderError, expiryMin, manufacturedMax, shortDate } from '@/lib/inventory';
import { HeadingIcon } from '@/components/ui';

import { qty } from '@/lib/units';
/**
 * Inventory > Expiry & batches: every delivery (batch) with its expiry date and the units it still has, first to
 * expire first. Figures come from /api/inventory/batches (services/api/batches.py). Owner and Store Manager can correct
 * a batch's number and dates; quantities change only through stock entries (Record stock).
 */

type Filter = ExpiryStatus | 'in_stock' | 'all' | 'near';
const FILTERS: [Filter, string][] = [
  ['in_stock', 'In stock'], ['near', 'Near expiry (today – 7 days)'], ['expired', 'Expired'], ['expiring_today', 'Expires today'], ['expiring_soon', 'Within 7 days'],
  ['valid', 'Valid'], ['no_expiry', 'No expiry date'], ['depleted', 'Used up'], ['all', 'All batches'],
];

export default function BatchesPage() {
  return (
    <Suspense fallback={null}>
      <Batches />
    </Suspense>
  );
}

function Batches() {
  const user = useCurrentUser();
  const canEdit = user?.role !== 'Cashier';
  const params = useSearchParams();
  const router = useRouter();
  const productId = params.get('product_id');
  const { notice, show } = useNotice();
  // ?status= / ?location= (e.g. the dashboard's Near Expiry card) open the list already filtered
  const [filter, setFilter] = useState<Filter>(() => (FILTERS.some(([k]) => k === params.get('status')) ? params.get('status') as Filter : 'in_stock'));
  const [location, setLocation] = useState(() => params.get('location') ?? '');
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<Batch | null>(null);
  // Expiry plan (both locations, with suggested actions) or the batch list. Cashiers have the list only.
  const planBucket = params.get('bucket') as Bucket | null;
  const [view, setView] = useState<'plan' | 'list'>(() => (canEdit && !productId && !params.get('status') ? 'plan' : 'list'));
  const term = useDebounced(query.trim());

  const list = usePagedList<Batch, { summary: ExpirySummary }>(`${filter}|${term}|${productId}|${location}|${view}`, (page, size) => view === 'plan' ? null :
    `/api/inventory/batches?${new URLSearchParams({
      page: String(page), page_size: String(size), search: term,
      ...(filter !== 'all' ? { status: filter } : {}), ...(productId ? { product_id: productId } : {}), ...(location ? { location } : {}),
    })}`);
  const s = list.data?.summary;
  const productName = productId && list.items?.[0]?.product.name;
  const oneUnit = productId ? list.items?.[0]?.product.unit : undefined;  // quantities add up only within one product

  const cards: [ExpiryStatus, string, number | undefined, number | undefined][] = [
    ['expired', 'Expired', s?.expired.units, s?.expired.batches],
    ['expiring_today', 'Expire today', s?.expiring_today.units, s?.expiring_today.batches],
    ['expiring_soon', `Within ${s?.soon_days ?? 7} days`, s?.expiring_soon.units, s?.expiring_soon.batches],
    ['valid', 'Valid', s?.valid.units, s?.valid.batches],
    ['no_expiry', 'No expiry date', s ? s.no_expiry.units + s.unbatched_units : undefined, s?.no_expiry.batches],
  ];

  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-7xl">
        <Notice notice={notice} />
        <InventoryTabs showAssistant={canEdit} role={user?.role} />
        <header className="mb-6">
          <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
            <HeadingIcon icon={CalendarClock} /> Expiry &amp; batches
          </h1>
          <p className="mt-2 text-ink/65">
            Units in stock by expiry date{s ? ` as of ${shortDate(s.as_of)}` : ''}. Sales use the batch that expires first.
            {canEdit && ' Record each delivery’s batch and expiry date with Record stock › Goods received.'}
          </p>
        </header>

        {canEdit && (
          <div role="tablist" aria-label="Expiry views" className={`${TABLIST} mb-5`}>
            <button role="tab" aria-selected={view === 'plan'} onClick={() => setView('plan')} className={tabClass(view === 'plan')}>Expiry plan &amp; suggestions</button>
            <button role="tab" aria-selected={view === 'list'} onClick={() => setView('list')} className={tabClass(view === 'list')}>All batches</button>
          </div>
        )}
        {view === 'plan' && canEdit ? (
          <ExpiryPlan role={user?.role} initialBucket={BUCKETS.some(([k]) => k === planBucket) ? planBucket! : ''} onNotice={show} />
        ) : <>
        <section aria-label="Expiry summary" className="mb-5 grid grid-cols-2 gap-3 sm:grid-cols-5">
          {cards.map(([key, label, units, n]) => (
            <button key={key} onClick={() => setFilter(key)} aria-pressed={filter === key}
              className={`rounded-xl border bg-surface p-4 text-left ${FOCUS} ${filter === key ? 'border-ink ring-1 ring-ink' : 'border-ink/12 hover:border-ink/35'}`}>
              <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ring-current/15 ${EXPIRY[key].className}`}>{label}</span>
              <p className="font-display mt-2 text-2xl font-extrabold tabular-nums">{n === undefined ? '…' : n.toLocaleString('en-IN')}</p>
              <p className="text-xs text-ink/55">{n === 1 ? 'batch' : 'batches'}{oneUnit && units !== undefined ? ` · ${qty(units, oneUnit)}` : ''}</p>
            </button>
          ))}
        </section>
        {s && s.unbatched_units > 0 && (
          <p className="mb-4 rounded-md bg-surface px-4 py-2.5 text-sm text-ink/70">
            Some stock on hand belongs to no batch (counted before batches were recorded), so its expiry date is unknown. It is
            included in &ldquo;No expiry date&rdquo; and is sold first.
          </p>
        )}

        <div className="overflow-hidden rounded-lg border border-ink/15 bg-surface">
          <div className="flex flex-wrap items-center gap-3 border-b border-ink/15 px-4 py-3">
            <Search size={18} className="shrink-0 text-ink/45" />
            <label className="sr-only" htmlFor="batch-search">Search batches</label>
            <input id="batch-search" type="search" value={query} onChange={e => setQuery(e.target.value)}
              placeholder="Search by product, barcode or batch number" className="min-w-0 flex-1 bg-transparent py-1 text-sm outline-none placeholder:text-ink/45" />
            {productId && (
              <button onClick={() => router.replace('/products/batches')} className={`inline-flex items-center gap-1 rounded-full bg-canvas px-3 py-1 text-xs font-semibold ${FOCUS}`}>
                {productName || 'One product'} <X size={13} aria-label="Show all products" />
              </button>
            )}
          </div>
          <div role="group" aria-label="Filter batches" className="flex flex-wrap gap-1.5 border-b border-ink/10 px-4 py-2.5">
            {FILTERS.map(([key, label]) => (
              <button key={key} onClick={() => setFilter(key)} aria-pressed={filter === key}
                className={`rounded-full px-3 py-1 text-xs font-semibold ${FOCUS} ${filter === key ? 'bg-primary text-on-primary' : 'bg-mist text-ink/70 hover:bg-canvas'}`}>
                {label}
              </button>
            ))}
            <label htmlFor="batch-location" className="sr-only">Location</label>
            <select id="batch-location" value={location} onChange={e => setLocation(e.target.value)}
              className={`ml-auto rounded-lg border border-ink/18 bg-surface px-2.5 py-1 text-xs font-semibold ${FOCUS}`}>
              <option value="">Store and Godown</option><option value="store">Store only</option><option value="godown">Godown only</option>
            </select>
          </div>
          {list.error && <p role="alert" className="border-b border-danger/20 bg-danger-soft px-4 py-2 text-sm text-danger-ink">{list.error}</p>}
          {list.items === null ? (
            <div className="space-y-2 p-4" aria-busy="true">{[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-canvas" />)}</div>
          ) : list.items.length === 0 ? (
            <div className="px-4 py-14 text-center">
              <p className="font-display text-xl font-semibold">No batches here</p>
              <p className="mt-1 text-sm text-ink/60">
                {filter === 'in_stock' && !term
                  ? 'Batches are created when goods are received. Record a delivery with its expiry date to start tracking expiry.'
                  : 'No batch matches this filter.'}
              </p>
              {canEdit && <Link href="/products" className={`mt-5 inline-flex ${PRIMARY_BTN} text-sm`}>Go to Products</Link>}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="m-hide-4 m-hide-6 m-hide-7 w-full text-left text-sm sm:min-w-[920px]">
                <thead>
                  <tr className="border-b border-ink/15 text-ink/60">
                    <th className="px-4 py-3 font-medium">Product</th>
                    <th className="px-4 py-3 font-medium">Batch</th>
                    <th className="px-4 py-3 font-medium">Location</th>
                    <th className="px-4 py-3 font-medium">Manufactured</th>
                    <th className="px-4 py-3 font-medium">Expiry</th>
                    <th className="px-4 py-3 text-right font-medium">Received</th>
                    <th className="px-4 py-3 font-medium">Received on</th>
                    <th className="px-4 py-3 text-right font-medium">Remaining</th>
                    {canEdit && <th className="px-4 py-3 text-right font-medium"><span className="sr-only">Actions</span></th>}
                  </tr>
                </thead>
                <tbody>
                  {list.items.map(b => (
                    <tr key={b.id} className={`border-b border-ink/10 last:border-b-0 ${b.status === 'depleted' ? 'opacity-60' : ''}`}>
                      <td className="px-4 py-3">
                        <div className="font-semibold">{b.product.name}</div>
                        <div className="text-xs text-ink/50">{b.product.category}{b.product.barcode ? ` · ${b.product.barcode}` : ''}</div>
                      </td>
                      <td className="px-4 py-3 font-semibold">{b.batch_number}</td>
                      <td className="px-4 py-3 text-sm">{b.location ?? 'Store'}</td>
                      <td className="px-4 py-3 tabular-nums">{shortDate(b.manufactured_on)}</td>
                      <td className="px-4 py-3">
                        <ExpiryBadge status={b.status} date={b.expires_on} />
                        {b.days_to_expiry !== null && b.status !== 'depleted' && (
                          <span className="mt-0.5 block text-[11px] text-ink/55">
                            {b.days_to_expiry < 0 ? `${-b.days_to_expiry} day(s) ago` : b.days_to_expiry === 0 ? 'today' : `in ${b.days_to_expiry} day(s)`}
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">{qty(b.received_quantity, b.product.unit)}</td>
                      <td className="px-4 py-3 tabular-nums">{shortDate(b.received_on)}</td>
                      <td className="px-4 py-3 text-right font-semibold tabular-nums">{qty(b.remaining_quantity, b.product.unit)}</td>
                      {canEdit && (
                        <td className="px-4 py-3 text-right">
                          <button onClick={() => setEditing(b)} aria-label={`Edit batch ${b.batch_number} of ${b.product.name}`}
                            className={`rounded p-2 text-ink/60 hover:bg-canvas hover:text-ink ${FOCUS}`}><Pencil size={16} /></button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Batches" />}
        </div>
        </>}
      </div>
      {editing && (
        <EditBatch batch={editing} onClose={() => setEditing(null)}
          onSaved={msg => { setEditing(null); show('success', msg); list.reload(); }} />
      )}
    </div>
  );
}

function EditBatch({ batch, onClose, onSaved }: { batch: Batch; onClose: () => void; onSaved: (message: string) => void }) {
  const [number, setNumber] = useState(batch.batch_number);
  const [manufactured, setManufactured] = useState(batch.manufactured_on ?? '');
  const [expires, setExpires] = useState(batch.expires_on ?? '');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (!number.trim()) return setError('Enter a batch number.');
    const dateError = batchDateError(manufactured, expires, true);  // a correction may record an expiry that has passed
    if (dateError) return setError(dateError);
    setSaving(true);
    try {
      const res = await fetch(`/api/inventory/batches/${batch.id}`, {
        method: 'PATCH', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ batch_number: number.trim(), manufactured_on: manufactured || null, expires_on: expires || null }),
      });
      if (!res.ok) throw new Error(await errorMessage(res, 'Could not save the batch.'));
      onSaved(`Batch ${number.trim()} of ${batch.product.name} was updated.`);
    } catch (err) {
      setError((err as Error).message);
      setSaving(false);
    }
  };

  return (
    <Modal title={`Edit batch · ${batch.product.name}`} onClose={() => !saving && onClose()}>
      <form onSubmit={submit} className="space-y-4 p-6">
        <div>
          <label htmlFor="b-number" className="mb-1.5 block text-sm font-semibold">Batch number</label>
          <input id="b-number" required maxLength={40} value={number} onChange={e => setNumber(e.target.value)} className={INPUT} autoFocus />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="b-mfg" className="mb-1.5 block text-sm font-semibold">Manufactured <span className="font-normal text-ink/55">optional</span></label>
            <input id="b-mfg" type="date" max={manufacturedMax(expires)} value={manufactured} onChange={e => setManufactured(e.target.value)} className={INPUT} />
          </div>
          <div>
            <label htmlFor="b-exp" className="mb-1.5 block text-sm font-semibold">Expiry date <span className="font-normal text-ink/55">optional</span></label>
            <input id="b-exp" type="date" min={expiryMin(manufactured)} value={expires} onChange={e => setExpires(e.target.value)} className={INPUT}
              aria-invalid={!!dateOrderError(manufactured, expires) || undefined} />
            {dateOrderError(manufactured, expires) && <p role="alert" className="mt-1 text-xs font-semibold text-danger-ink">{DATE_ORDER_ERROR}</p>}
          </div>
        </div>
        <p className="text-xs text-ink/60">
          Received {qty(batch.received_quantity, batch.product.unit)} on {shortDate(batch.received_on)}; {qty(batch.remaining_quantity, batch.product.unit)} left. Quantities change only through Record stock.
        </p>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
        <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Save changes'}</button>
      </form>
    </Modal>
  );
}
