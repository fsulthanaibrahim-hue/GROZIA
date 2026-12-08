'use client';

import { Fragment, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import {
  ArrowRightLeft, ChevronDown, ChevronRight, ClipboardList, Eye, History, MoreHorizontal, PackagePlus, Pencil, Search, Store as StoreIcon, Archive, Warehouse,
} from 'lucide-react';
import { AddStockModal } from '@/components/add-stock';
import { FOCUS, SECONDARY_BTN } from '@/components/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { Badge, EmptyState } from '@/components/ui';
import { ProductThumb } from '@/components/product-image';
import { ArchiveProductModal, CATEGORY_STYLES, Product, ProductForm } from '@/components/product-form';
import { StockModal } from '@/components/inventory-ui';
import { MoveStockModal } from '@/components/move-stock';
import { BatchCostModal } from '@/components/batch-cost';
import { BUCKETS, BUCKET_TONE, Bucket, LOC_NAME, Loc, LocBatch, LocItem, LocTotals } from '@/lib/inventory-views';
import { getJSON, inr } from '@/lib/billing';
import { shortDate } from '@/lib/inventory';
import { qty } from '@/lib/units';

const STATUS: Record<LocItem['stock_status'], [string, 'good' | 'warn' | 'bad' | 'neutral']> = {
  ok: ['In stock', 'good'], low: ['Low stock', 'warn'], out: ['Out of stock', 'bad'], not_recorded: ['Never counted', 'neutral'],
};
const STICKY_ACTIONS = 'sticky-actions';   // globals.css: stays visible at the right while the table scrolls sideways
const SELECT = `rounded-lg border border-ink/18 bg-surface px-3 py-1.5 text-sm font-medium ${FOCUS}`;

function ExpiryCell({ b }: { b: LocBatch | null }) {
  if (!b) return <span className="text-xs text-ink/45">No batch</span>;
  return (
    <span className="flex flex-col items-start gap-1">
      <span className="whitespace-nowrap tabular-nums">{b.expires_on ? shortDate(b.expires_on) : 'No expiry'}</span>
      {b.expires_on && <Badge tone={BUCKET_TONE[b.bucket]}>{b.days_to_expiry! < 0 ? 'Expired' : b.days_to_expiry === 0 ? 'Today' : `${b.days_to_expiry} days`}</Badge>}
    </span>
  );
}

/**
 * Godown inventory or Store inventory: products held at one location, each with its batches there (first to expire
 * first). Figures come from GET /api/inventory/locations/{store|godown}. Actions: details, record stock, edit, archive
 * and Move to Store / Move to Godown (Owner and Store Manager). Cashiers see the Store read-only, without costs.
 */
export function LocationInventory({ location, role, onNotice, refreshKey = 0, onAddStock }: {
  location: Loc;
  role: string | undefined;
  onNotice: (kind: 'success' | 'error', text: string) => void;
  /** change it to reload the list (e.g. after Add stock on the page header) */
  refreshKey?: number;
  /** the page shows its own Add stock form (in the page); without it the row opens a pop-up */
  onAddStock?: (item: LocItem) => void;
}) {
  const router = useRouter();
  const canManage = role === 'Owner' || role === 'Store Manager';
  const accountant = role === 'Accountant';   // reads quantities and value; no actions, no product pages
  const showValue = role !== 'Cashier';
  const canEditCost = role === 'Owner' || role === 'Store Manager' || role === 'Accountant';   // never Cashiers (server checks too)
  const [costing, setCosting] = useState<{ item: LocItem; batch: LocBatch } | null>(null);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');
  // ?stock= / ?expiry= (from a summary card) open the list already filtered
  const params = useSearchParams();
  const [expiry, setExpiry] = useState<Bucket | ''>(() => (BUCKETS.some(([k]) => k === params.get('expiry')) ? params.get('expiry') as Bucket : ''));
  const [stock, setStock] = useState(() => (['ok', 'low', 'out', 'not_recorded'].includes(params.get('stock') ?? '') ? params.get('stock')! : ''));
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const [menu, setMenu] = useState<number | null>(null);
  const [moving, setMoving] = useState<{ item: LocItem; batchId?: number } | null>(null);
  const [editing, setEditing] = useState<Product | null>(null);
  const [archiving, setArchiving] = useState<LocItem | null>(null);
  const [recording, setRecording] = useState<LocItem | null>(null);
  const [adding, setAdding] = useState<LocItem | null>(null);
  const term = useDebounced(query.trim());
  const list = usePagedList<LocItem, { categories: { name: string; count: number }[]; totals?: LocTotals }>(
    `${location}|${term}|${category}|${expiry}|${stock}|${refreshKey}`, (page, size) => `/api/inventory/locations/${location}?${new URLSearchParams({
      page: String(page), page_size: String(size), search: term, ...(category ? { category } : {}), ...(expiry ? { expiry } : {}), ...(stock ? { stock } : {}),
    })}`);
  const items = list.items;
  // a change from the page (e.g. Add stock in the header) refetches the list; the first render needs no extra request
  const { reload } = list;
  const firstKey = useRef(refreshKey);
  useEffect(() => { if (refreshKey !== firstKey.current) reload(); }, [refreshKey, reload]);
  const other: Loc = location === 'godown' ? 'store' : 'godown';
  const Here = location === 'godown' ? Warehouse : StoreIcon;
  const filtered = !!(term || category || expiry || stock);

  const openEdit = async (it: LocItem) => {
    setMenu(null);
    // the full product record (cost, lead time ...) for the form
    const p = await getJSON<Product[]>(`/api/products?search=${encodeURIComponent(String(it.id))}`).catch(() => null);
    const found = p?.find(x => x.id === it.id);
    if (found) setEditing(found);
    else onNotice('error', `Could not open ${it.name} for editing.`);
  };

  const action = (label: string, Icon: typeof Eye, run: () => void, danger = false) => (
    <button role="menuitem" onClick={() => { setMenu(null); run(); }}
      className={`flex w-full items-center gap-2.5 px-3.5 py-2 text-left text-sm ${danger ? 'text-danger-strong hover:bg-danger-soft' : 'hover:bg-mist'} ${FOCUS}`}>
      <Icon size={15} aria-hidden="true" /> {label}
    </button>
  );

  return (
    <>
      <section className="overflow-hidden rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)]" aria-label={`${LOC_NAME[location]} inventory`}>
        <div className="flex flex-wrap items-center gap-3 border-b border-ink/8 px-4 py-3">
          <Search size={18} className="shrink-0 text-ink/45" aria-hidden="true" />
          <label className="sr-only" htmlFor={`${location}-search`}>Search {LOC_NAME[location]} products</label>
          <input id={`${location}-search`} type="search" value={query} onChange={e => setQuery(e.target.value)}
            placeholder="Search name, barcode, batch or ID" className="min-w-[10rem] flex-1 bg-transparent py-1 text-sm outline-none" />
          <label className="sr-only" htmlFor={`${location}-cat`}>Category</label>
          <select id={`${location}-cat`} value={category} onChange={e => setCategory(e.target.value)} className={SELECT}>
            <option value="">All categories</option>
            {(list.data?.categories ?? []).map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
          </select>
          <label className="sr-only" htmlFor={`${location}-exp`}>Expiry</label>
          <select id={`${location}-exp`} value={expiry} onChange={e => setExpiry(e.target.value as Bucket | '')} className={SELECT}>
            <option value="">All expiry</option>
            {BUCKETS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
          <label className="sr-only" htmlFor={`${location}-stock`}>Stock status</label>
          <select id={`${location}-stock`} value={stock} onChange={e => setStock(e.target.value)} className={SELECT}>
            <option value="">All products here</option><option value="in_stock">In stock only</option><option value="ok">Above reorder level</option>
            <option value="low">Low stock</option><option value="out">Out of stock (0)</option>{location === 'store' && <option value="not_recorded">Never counted</option>}
          </select>
        </div>
        {showValue && list.data?.totals && (
          <dl className="flex flex-wrap items-center gap-x-8 gap-y-1 border-b border-ink/8 bg-mist/70 px-4 py-3 text-sm" aria-label={`${LOC_NAME[location]} value`}>
            <div className="flex items-baseline gap-2"><dt className="text-ink/60">{LOC_NAME[location]} stock value</dt>
              <dd className="font-display text-lg font-extrabold tabular-nums">{inr(list.data.totals.stock_value)}</dd></div>
            <div className="flex items-baseline gap-2"><dt className="text-ink/60">Products valued</dt><dd className="font-semibold tabular-nums">{list.data.totals.products_valued}</dd></div>
            {list.data.totals.units_without_cost > 0 && (
              <div className="flex items-baseline gap-2 text-warn-strong"><dt>Not valued</dt>
                <dd className="font-semibold">{list.data.totals.units_without_cost} unit(s) of {list.data.totals.products_without_cost} product(s) have no purchase cost</dd></div>
            )}
            <span className="text-xs text-ink/50">At purchase cost, batch by batch: units × each batch&rsquo;s own cost</span>
          </dl>
        )}
        {filtered && list.data && (
          <p className="border-b border-ink/8 px-4 py-2 text-xs text-ink/60">{list.data.total} {list.data.total === 1 ? 'product' : 'products'} match</p>
        )}
        {list.error && <p role="alert" className="border-b border-danger/20 bg-danger-soft px-4 py-2.5 text-sm text-danger-ink">{list.error}</p>}

        {items === null ? (
          <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading">{[0, 1, 2, 3].map(i => <div key={i} className="h-12 animate-pulse rounded-lg bg-canvas" />)}</div>
        ) : items.length === 0 ? (
          <EmptyState icon={Here} title={filtered ? 'Nothing matches these filters' : `Nothing in the ${LOC_NAME[location]} yet`}
            text={filtered ? 'Change the search or filters.' : location === 'godown'
              ? 'Receive deliveries into the Godown from Overview > Record stock, or move stock back from the Store.'
              : 'Move stock here from the Godown. Only Store stock can be billed.'}
            action={filtered ? <button onClick={() => { setQuery(''); setCategory(''); setExpiry(''); setStock(''); }} className={`${SECONDARY_BTN} text-sm`}>Clear filters</button> : undefined} />
        ) : (
          <div className="overflow-x-auto">
            <table className="m-hide-3 m-hide-5 m-hide-6 m-hide-8 w-full text-left text-sm lg:min-w-[1040px]">
              <thead>
                <tr>
                  <th className="w-8 px-2 py-3"><span className="sr-only">Batches</span></th>
                  <th className="px-3 py-3">Product</th>
                  <th className="px-3 py-3">Category</th>
                  <th className="px-3 py-3">{LOC_NAME[location]} qty</th>
                  <th className="px-3 py-3">Batch</th>
                  <th className="px-3 py-3">Mfd</th>
                  <th className="px-3 py-3">Expiry</th>
                  <th className="px-3 py-3 text-right">{location === 'godown' ? 'Purchase cost' : 'Selling price'}</th>
                  {showValue && <th className="px-3 py-3 text-right">Stock value</th>}
                  <th className="px-3 py-3">Last received</th>
                  <th className={`${STICKY_ACTIONS} z-[1] px-3 py-3 text-right`}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map(it => {
                  const [label, tone] = STATUS[it.stock_status];
                  const nb = it.next_batch;
                  const expanded = !!open[it.id];
                  return (
                    <Fragment key={it.id}>
                      <tr className="border-t border-ink/8 align-middle">
                        <td className="px-2 py-3">
                          {it.batch_count > 0 && (
                            <button onClick={() => setOpen(o => ({ ...o, [it.id]: !expanded }))} aria-expanded={expanded}
                              aria-label={`${expanded ? 'Hide' : 'Show'} batches of ${it.name}`} className={`rounded-md p-1 text-ink/60 hover:bg-canvas ${FOCUS}`}>
                              {expanded ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                            </button>
                          )}
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex items-center gap-3">
                            <ProductThumb src={it.image_url} name={it.name} size={40} />
                            <div className="min-w-0">
                              {accountant ? <span className="font-semibold">{it.name}</span>
                                : <Link href={`/products/${it.id}`} className={`font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{it.name}</Link>}
                              <div className="text-xs tabular-nums text-ink/50">#{String(it.id).padStart(3, '0')}{it.barcode ? ` · ${it.barcode}` : ''}</div>
                            </div>
                          </div>
                        </td>
                        <td className="px-3 py-3"><span className={`whitespace-nowrap rounded-md px-2 py-0.5 text-xs font-semibold ${CATEGORY_STYLES[it.category] ?? 'bg-mist text-ink'}`}>{it.category}</span></td>
                        <td className="px-3 py-3">
                          <span className="block whitespace-nowrap font-semibold tabular-nums">{it.quantity === null ? '—' : qty(it.quantity, it.unit)}</span>
                          <Badge tone={tone} className="mt-1">{label}</Badge>
                          {it.other_location_quantity ? <span className="mt-1 block whitespace-nowrap text-[11px] text-ink/55">{LOC_NAME[other]}: {qty(it.other_location_quantity, it.unit)}</span> : null}
                        </td>
                        <td className="px-3 py-3">
                          {nb ? <><span className="font-semibold">{nb.batch_number}</span>{it.batch_count > 1 && <span className="block text-[11px] text-ink/55">+{it.batch_count - 1} more</span>}</>
                            : it.unbatched_units ? <span className="text-xs text-ink/45">{qty(it.unbatched_units, it.unit)} without batch</span>
                            : it.last_batch ? <span className="text-xs text-ink/55"><span className="font-semibold text-ink/70">{it.last_batch.batch_number}</span><span className="block">used up</span></span>
                            : <span className="text-xs text-ink/45">No batch</span>}
                        </td>
                        <td className="whitespace-nowrap px-3 py-3 tabular-nums text-ink/70">{nb?.manufactured_on ? shortDate(nb.manufactured_on) : '—'}</td>
                        <td className="px-3 py-3">{nb || !it.last_batch ? <ExpiryCell b={nb} /> : <span className="text-xs text-ink/45">—</span>}</td>
                        <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">
                          {location === 'godown'
                            ? it.cost_range ? (it.cost_range.min === it.cost_range.max ? inr(it.cost_range.min)
                              : <><span>{inr(it.cost_range.min)} – {inr(it.cost_range.max)}</span><span className="block text-[11px] text-ink/55">different batch costs</span></>)
                              : it.purchase_cost != null && !it.quantity ? <span className="text-ink/55">{inr(it.purchase_cost)}</span>
                              // nothing held here: no cost is missing - show what the last batch cost, or a dash
                              : !it.quantity ? (it.last_batch?.unit_cost != null
                                ? <span className="text-ink/55">{inr(it.last_batch.unit_cost)}<span className="block text-[11px]">last cost</span></span>
                                : <span className="text-ink/45">—</span>)
                              : <span className="font-semibold text-warn-strong">Purchase cost missing</span>
                            : <b>{inr(it.price)}</b>}
                        </td>
                        {showValue && (
                          <td className="whitespace-nowrap px-3 py-3 text-right tabular-nums">
                            {it.units_without_cost && !it.stock_value ? <span className="text-xs font-semibold text-warn-strong">Not valued</span>
                              : it.stock_value != null ? inr(it.stock_value) : '—'}
                            {!!it.units_without_cost && <span className="block text-[11px] text-warn-strong">{qty(it.units_without_cost, it.unit)} without a cost</span>}
                            {canEditCost && !!it.batches_without_cost && !expanded && (
                              <button onClick={() => setOpen(o => ({ ...o, [it.id]: true }))} className={`mt-0.5 block w-full text-right text-[11px] font-semibold text-success underline-offset-2 hover:underline ${FOCUS}`}>Record cost</button>
                            )}
                          </td>
                        )}
                        <td className="whitespace-nowrap px-3 py-3 tabular-nums text-ink/70">{it.last_received_at ? shortDate(it.last_received_at.slice(0, 10)) : '—'}</td>
                        <td className={`${STICKY_ACTIONS} px-3 py-3 ${menu === it.id ? 'z-20' : 'z-[1]'}`}>
                          <div className="flex items-center justify-end gap-1.5">
                            {canManage && (
                              <button onClick={() => setMoving({ item: it })} disabled={!it.quantity}
                                title={it.quantity ? undefined : `Nothing in the ${LOC_NAME[location]} to move`}
                                className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-ink/15 bg-surface px-2.5 py-1.5 text-xs font-semibold shadow-[0_1px_2px_rgba(0,0,0,0.05)] hover:bg-mist disabled:cursor-not-allowed disabled:opacity-45 ${FOCUS}`}>
                                <ArrowRightLeft size={14} aria-hidden="true" /> Move to {LOC_NAME[other]}
                              </button>
                            )}
                            {!accountant && <div className="relative">
                              <button onClick={() => setMenu(menu === it.id ? null : it.id)} aria-haspopup="menu" aria-expanded={menu === it.id}
                                aria-label={`More actions for ${it.name}`} className={`rounded-lg p-1.5 text-ink/60 hover:bg-canvas hover:text-ink ${FOCUS}`}>
                                <MoreHorizontal size={18} />
                              </button>
                              {menu === it.id && (
                                <>
                                  <button aria-hidden="true" tabIndex={-1} className="fixed inset-0 z-10 cursor-default" onClick={() => setMenu(null)} />
                                  <div role="menu" className="animate-pop absolute right-0 z-20 mt-1 w-52 overflow-hidden rounded-xl border border-ink/10 bg-surface py-1 shadow-[var(--shadow-raise)]">
                                    {action('View product', Eye, () => router.push(`/products/${it.id}`))}
                                    {canManage && action('Edit product', Pencil, () => openEdit(it))}
                                    {canManage && location === 'godown' && action('Add stock', PackagePlus, () => (onAddStock ? onAddStock(it) : setAdding(it)))}
                                    {canManage && !!it.quantity && action(`Move to ${LOC_NAME[other]}`, ArrowRightLeft, () => setMoving({ item: it }))}
                                    {role !== 'Cashier' && action('Stock history', History, () => router.push(`/products/movements?product_id=${it.id}&location=${location}`))}
                                    {canManage && action('Count / adjust', ClipboardList, () => setRecording(it))}
                                    {canManage && action('Archive product', Archive, () => setArchiving(it), true)}
                                  </div>
                                </>
                              )}
                            </div>}
                          </div>
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="bg-mist/60">
                          <td />
                          <td colSpan={showValue ? 10 : 9} className="px-3 pb-3 pt-1">
                            <table className="w-full text-xs">
                              <thead>
                                <tr><th className="px-2 py-1.5 text-left">Batch</th><th className="px-2 py-1.5 text-right">Units</th><th className="px-2 py-1.5 text-left">Mfd</th>
                                  <th className="px-2 py-1.5 text-left">Expiry</th><th className="px-2 py-1.5 text-left">Received</th>
                                  {location === 'godown' && <><th className="px-2 py-1.5 text-right">Cost / unit</th><th className="px-2 py-1.5 text-right">Value</th></>}<th className="px-2 py-1.5" /></tr>
                              </thead>
                              <tbody>
                                {it.batches.map(b => (
                                  <tr key={b.id} className="border-t border-ink/6">
                                    <td className="px-2 py-1.5 font-semibold">{b.batch_number}</td>
                                    <td className="px-2 py-1.5 text-right tabular-nums">{qty(b.remaining_quantity, it.unit)}</td>
                                    <td className="px-2 py-1.5 tabular-nums">{b.manufactured_on ? shortDate(b.manufactured_on) : '—'}</td>
                                    <td className="px-2 py-1.5"><span className="mr-2 tabular-nums">{b.expires_on ? shortDate(b.expires_on) : 'No expiry'}</span><Badge tone={BUCKET_TONE[b.bucket]}>{b.bucket_label}</Badge></td>
                                    <td className="px-2 py-1.5 tabular-nums">{shortDate(b.received_on)}</td>
                                    {location === 'godown' && <>
                                      <td className="px-2 py-1.5 text-right tabular-nums">
                                        {b.unit_cost != null ? inr(b.unit_cost) : <span className="font-semibold text-warn-strong">Purchase cost missing</span>}
                                        {canEditCost && (
                                          <button onClick={() => setCosting({ item: it, batch: b })} aria-label={`${b.unit_cost == null ? 'Record' : 'Correct'} the purchase cost of batch ${b.batch_number}`}
                                            className={`ml-2 rounded-md px-1.5 py-0.5 font-semibold text-success hover:bg-surface ${FOCUS}`}>{b.unit_cost == null ? 'Record cost' : 'Correct'}</button>
                                        )}
                                      </td>
                                      <td className="px-2 py-1.5 text-right font-semibold tabular-nums">{b.stock_value != null ? inr(b.stock_value) : '—'}</td>
                                    </>}
                                    <td className="px-2 py-1.5 text-right">
                                      {canManage && b.bucket !== 'expired' && (
                                        <button onClick={() => setMoving({ item: it, batchId: b.id })} aria-label={`Move batch ${b.batch_number} to the ${LOC_NAME[other]}`}
                                          className={`rounded-md px-2 py-1 font-semibold text-success hover:bg-surface ${FOCUS}`}>Move</button>
                                      )}
                                      {b.bucket === 'expired' && canManage && <Link href="/damage" className={`rounded-md px-2 py-1 font-semibold text-danger-strong hover:bg-surface ${FOCUS}`}>Write off</Link>}
                                    </td>
                                  </tr>
                                ))}
                                {it.unbatched_units > 0 && (
                                  <tr className="border-t border-ink/6 text-ink/60">
                                    <td className="px-2 py-1.5 italic">No batch</td><td className="px-2 py-1.5 text-right tabular-nums">{qty(it.unbatched_units, it.unit)}</td>
                                    <td colSpan={3} className="px-2 py-1.5">Counted before batches were recorded: expiry unknown (moved from Stock Transfers).</td>
                                    {location === 'godown' && <>
                                      <td className="px-2 py-1.5 text-right tabular-nums">{it.unbatched_cost != null ? inr(it.unbatched_cost) : <span className="font-semibold text-warn-strong">Purchase cost missing</span>}</td>
                                      <td className="px-2 py-1.5 text-right font-semibold tabular-nums">{it.unbatched_cost != null ? inr(it.unbatched_cost * it.unbatched_units) : '—'}</td>
                                    </>}
                                    <td />
                                  </tr>
                                )}
                              </tbody>
                            </table>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label={`${LOC_NAME[location]} products`} />}
      </section>

      {costing && (
        <BatchCostModal product={costing.item.name} unit={costing.item.unit} batch={costing.batch} onClose={() => setCosting(null)}
          onSaved={m => { setCosting(null); onNotice('success', m); list.reload(); }} />
      )}
      {moving && (
        <MoveStockModal product={moving.item} from={location} batchId={moving.batchId} isOwner={role === 'Owner'}
          onClose={() => setMoving(null)} onDone={m => { setMoving(null); onNotice('success', m); list.reload(); }} />
      )}
      {editing && (
        <ProductForm product={editing} onClose={() => setEditing(null)}
          onSaved={m => { setEditing(null); onNotice('success', m); list.reload(); }}
          onBatchChanged={m => { onNotice('success', m); list.reload(); }} />
      )}
      {adding && (
        <AddStockModal location={location} product={{ id: adding.id, name: adding.name, category: adding.category, unit: adding.unit }}
          onClose={() => setAdding(null)} onDone={m => { setAdding(null); onNotice('success', m); list.reload(); }} />
      )}
      {archiving && (
        <ArchiveProductModal product={archiving} onClose={() => setArchiving(null)}
          onArchived={m => { setArchiving(null); onNotice('success', m); list.reload(); }} />
      )}
      {recording && (
        <StockModal product={{ id: recording.id, name: recording.name, unit: recording.unit, reorder_level: recording.reorder_level,
          stock_quantity: location === 'store' ? recording.quantity : recording.other_location_quantity,
          godown_quantity: location === 'godown' ? recording.quantity ?? 0 : recording.other_location_quantity ?? 0 }}
          canEdit={canManage} initialLocation={location} onClose={() => { setRecording(null); list.reload(); }} onSaved={m => onNotice('success', m)} />
      )}
    </>
  );
}
