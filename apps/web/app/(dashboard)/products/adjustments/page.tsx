'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Plus, SlidersHorizontal } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { InventoryTabs } from '@/components/inventory-ui';
import { Pagination } from '@/components/pagination';
import { Badge, EmptyState, PAGE, PageHeader } from '@/components/ui';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { ErrorBox, SMALL_INPUT } from '@/components/accounts-ui';
import { Notice, useNotice } from '@/components/notice';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { dateTime, errorMessage, getJSON, uuid4 } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';
import { shortDate, todayIST } from '@/lib/inventory';
import { qty } from '@/lib/units';
import { LOC_NAME, Loc, LocItem, MovementRow } from '@/lib/inventory-views';

/* Why a quantity changes; stored at the start of the ledger entry's reason, so reports can group by it. */
const REASONS = ['Damaged', 'Missing', 'Expired', 'Correction', 'Found / surplus', 'Other'] as const;
type Kind = 'count' | 'increase' | 'decrease';

/**
 * Inventory > Stock adjustments: every count and adjustment in the Store and the Godown (from the stock ledger: previous
 * quantity, new quantity, difference, reason, who and when), and a form for a new one. The form posts an ordinary stock
 * entry (POST /api/inventory/products/{id}/stock), the same service as Record stock; quantities are never overwritten
 * without a ledger entry. Owner and Store Manager.
 */
export default function AdjustmentsPage() {
  const user = useCurrentUser();
  const staff = user?.role === 'Owner' || user?.role === 'Store Manager';
  const { notice, show } = useNotice();
  const [location, setLocation] = useState('');
  const [kind, setKind] = useState('adjustment');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const term = useDebounced(query.trim());
  const list = usePagedList<MovementRow>(`${location}|${kind}|${term}`, (page, size) => !staff ? null
    : `/api/inventory/movements?${new URLSearchParams({ page: String(page), page_size: String(size), search: term, type: kind, ...(location ? { location } : {}) })}`);

  return (
    <div className={PAGE}>
      <div className="mx-auto max-w-7xl">
        <Notice notice={notice} />
        <InventoryTabs showAssistant={user?.role !== 'Cashier'} role={user?.role} />
        <PageHeader icon={SlidersHorizontal} title="Stock adjustments"
          description="Counts, increases and decreases in the Store and the Godown, each with the quantity before and after, the reason, who and when. Every change is a new ledger entry; nothing is overwritten."
          actions={staff ? <button onClick={() => setOpen(true)} className={PRIMARY_BTN}><Plus size={18} /> New adjustment</button> : undefined} />
        {!staff ? <p className="rounded-2xl bg-surface p-6 text-ink/70 shadow-[var(--shadow-card)]">Stock adjustments are made by the Owner and the Store Manager.</p> : (
          <section className="overflow-hidden rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)]" aria-label="Adjustments">
            <div className="flex flex-wrap items-center gap-2.5 border-b border-ink/8 px-4 py-3">
              <label className="sr-only" htmlFor="adj-search">Search</label>
              <input id="adj-search" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Product, reason or reference" className={`${SMALL_INPUT} min-w-[14rem] flex-1`} />
              <label className="sr-only" htmlFor="adj-kind">Type</label>
              <select id="adj-kind" value={kind} onChange={e => setKind(e.target.value)} className={SMALL_INPUT}>
                <option value="adjustment">Adjustments (increase / decrease)</option><option value="writeoff">Decreases only (write-offs)</option>
                <option value="count">Stock counts</option>
              </select>
              <label className="sr-only" htmlFor="adj-loc">Location</label>
              <select id="adj-loc" value={location} onChange={e => setLocation(e.target.value)} className={SMALL_INPUT}>
                <option value="">Store and Godown</option><option value="store">Store</option><option value="godown">Godown</option>
              </select>
            </div>
            {list.error ? <div className="p-4"><ErrorBox message={list.error} onRetry={list.reload} /></div>
              : list.items === null ? <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading">{[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded-lg bg-canvas" />)}</div>
              : list.items.length === 0 ? <EmptyState icon={SlidersHorizontal} title="No adjustments here" text="Counts and adjustments appear here as they are recorded." />
              : (
                <div className="overflow-x-auto">
                  <table className="m-hide-1 m-hide-6 w-full text-left text-sm lg:min-w-[980px]">
                    <thead><tr><th className="px-3 py-3">When</th><th className="px-3 py-3">Product</th><th className="px-3 py-3">Location</th>
                      <th className="px-3 py-3 text-right">Before</th><th className="px-3 py-3 text-right">After</th><th className="px-3 py-3 text-right">Difference</th>
                      <th className="px-3 py-3">Batch</th><th className="px-3 py-3">Reason</th><th className="px-3 py-3">By</th></tr></thead>
                    <tbody>
                      {list.items.map(m => (
                        <tr key={m.id} className="border-t border-ink/8 align-top">
                          <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">{dateTime(m.created_at)}</td>
                          <td className="px-3 py-2.5"><Link href={`/products/${m.product.id}`} className={`font-semibold hover:underline ${FOCUS}`}>{m.product.name}</Link></td>
                          <td className="px-3 py-2.5">{m.location}</td>
                          <td className="px-3 py-2.5 text-right tabular-nums">{m.quantity_before}</td>
                          <td className="px-3 py-2.5 text-right font-semibold tabular-nums">{qty(m.quantity_after, m.product.unit)}</td>
                          <td className="px-3 py-2.5 text-right"><Badge tone={m.change < 0 ? 'bad' : m.change > 0 ? 'good' : 'neutral'}>{m.change > 0 ? '+' : m.change < 0 ? '−' : '±'}{Math.abs(m.change)}</Badge></td>
                          <td className="px-3 py-2.5 text-xs">{m.batches.join(', ') || '—'}</td>
                          <td className="max-w-[18rem] px-3 py-2.5 text-xs text-ink/75">{m.reason || '—'}</td>
                          <td className="px-3 py-2.5 text-xs">{m.by ?? '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            {list.data && !list.error && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Adjustments" />}
          </section>
        )}
      </div>
      {open && <NewAdjustment onClose={() => setOpen(false)} onDone={m => { setOpen(false); show('success', m); list.reload(); }} />}
    </div>
  );
}

type SrcBatch = { id: number; batch_number: string; remaining_quantity: number; expires_on: string | null };

function NewAdjustment({ onClose, onDone }: { onClose: () => void; onDone: (m: string) => void }) {
  const [location, setLocation] = useState<Loc>('godown');
  const [search, setSearch] = useState('');
  const term = useDebounced(search.trim());
  const [found, setFound] = useState<LocItem[] | null>(null);
  const [item, setItem] = useState<LocItem | null>(null);
  const [batches, setBatches] = useState<SrcBatch[]>([]);
  const [batchId, setBatchId] = useState('');
  const [kind, setKind] = useState<Kind>('decrease');
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState<(typeof REASONS)[number]>('Damaged');
  const [note, setNote] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [requestId] = useState(uuid4);

  useEffect(() => {
    const ctrl = new AbortController();
    // every product at this location, including ones at 0 (a count can find stock that was never recorded)
    getJSON<{ items: LocItem[] }>(`/api/inventory/locations/${location}?search=${encodeURIComponent(term)}&page=1&page_size=20`, ctrl.signal)
      .then(d => d && setFound(d.items)).catch(() => { if (!ctrl.signal.aborted) setFound([]); });
    return () => ctrl.abort();
  }, [location, term]);
  useEffect(() => {
    if (!item) return;
    const ctrl = new AbortController();
    getJSON<{ items: SrcBatch[] }>(`/api/inventory/batches?product_id=${item.id}&location=${location}&status=in_stock&page=1&page_size=100`, ctrl.signal)
      .then(d => d && setBatches(d.items)).catch(() => {});
    return () => ctrl.abort();
  }, [item, location]);

  const current = item?.quantity ?? 0;
  const n = Number(amount);
  const valid = /^\d+$/.test(amount) && (kind === 'count' ? n >= 0 : n >= 1);
  const after = !valid ? null : kind === 'count' ? n : kind === 'increase' ? current + n : current - n;
  const batch = batches.find(b => String(b.id) === batchId);
  const problem = !item ? 'Choose a product.' : !valid ? (kind === 'count' ? 'Enter the counted quantity.' : 'Enter at least 1 unit.')
    : after !== null && after < 0 ? `Only ${current} on hand: ${n} cannot be removed.`
    : batch && kind === 'decrease' && n > batch.remaining_quantity ? `Batch ${batch.batch_number} has only ${batch.remaining_quantity} left.`
    : reason === 'Other' && note.trim().length < 3 ? 'Describe the reason.' : '';

  const save = async () => {
    if (!item || problem) return;
    setBusy(true);
    setError('');
    const text = `${reason}${note.trim() ? `: ${note.trim()}` : ''}`;
    try {
      const res = await fetch(`/api/inventory/products/${item.id}/stock`, {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ kind: kind === 'count' ? 'count' : 'adjustment', location, client_request_id: requestId,
          quantity: kind === 'count' ? n : kind === 'increase' ? n : -n, reason: text,
          ...(kind !== 'count' && batchId ? { batch_id: Number(batchId) } : {}) }),
      });
      if (res.status === 401) { hardRedirect('/login'); return; }
      if (!res.ok) throw new Error(await errorMessage(res, 'The adjustment was not saved.'));
      onDone(`${item.name} in the ${LOC_NAME[location]}: ${current} → ${after} (${reason}).`);
    } catch (e) {
      setError((e as Error).message);
      setConfirming(false);
      setBusy(false);
    }
  };

  return (
    <Modal title={confirming ? 'Confirm the adjustment' : 'New stock adjustment'} size="lg" onClose={() => !busy && onClose()} footer={<>
      <button onClick={() => confirming ? setConfirming(false) : onClose()} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>{confirming ? 'Back' : 'Cancel'}</button>
      {confirming
        ? <button onClick={save} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : 'Save adjustment'}</button>
        : <button onClick={() => { setError(problem); if (!problem) setConfirming(true); }} className={`flex-1 ${PRIMARY_BTN}`}>Review</button>}
    </>}>
      <div className="space-y-4 px-6 py-5 text-sm">
        {confirming && item ? (
          <dl className="grid grid-cols-2 gap-x-6 gap-y-2 rounded-xl bg-mist p-4 ring-1 ring-ink/8">
            <dt className="text-ink/60">Product</dt><dd className="font-semibold">{item.name}</dd>
            <dt className="text-ink/60">Location</dt><dd>{LOC_NAME[location]}</dd>
            {batch && <><dt className="text-ink/60">Batch</dt><dd>{batch.batch_number}</dd></>}
            <dt className="text-ink/60">Previous quantity</dt><dd className="tabular-nums">{qty(current, item.unit)}</dd>
            <dt className="text-ink/60">New quantity</dt><dd className="font-semibold tabular-nums">{qty(after ?? 0, item.unit)}</dd>
            <dt className="text-ink/60">Difference</dt><dd className="tabular-nums">{(after ?? 0) - current > 0 ? '+' : ''}{(after ?? 0) - current}</dd>
            <dt className="text-ink/60">Reason</dt><dd>{reason}{note.trim() ? `: ${note.trim()}` : ''}</dd>
            <dt className="text-ink/60">Date</dt><dd>{shortDate(todayIST())}, recorded under your name</dd>
          </dl>
        ) : (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block font-semibold">Location
                <select value={location} onChange={e => { setLocation(e.target.value as Loc); setItem(null); setBatchId(''); }} className={`${INPUT} mt-1 font-normal`}>
                  <option value="godown">Godown</option><option value="store">Store</option>
                </select>
              </label>
              <label className="block font-semibold">Find the product
                <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Name, barcode or batch" className={`${INPUT} mt-1 font-normal`} />
              </label>
            </div>
            <ul className="max-h-44 divide-y divide-ink/8 overflow-y-auto rounded-xl ring-1 ring-ink/10" aria-label="Products">
              {found === null ? <li className="px-3 py-2 text-ink/60">Loading…</li>
                : found.length === 0 ? <li className="px-3 py-2 text-ink/60">No product with stock in the {LOC_NAME[location]} matches. (Use a stock count from the product&rsquo;s Record stock for a product never stored here.)</li>
                : found.map(p => (
                  <li key={p.id}>
                    <button type="button" onClick={() => { setItem(p); setBatchId(''); }} aria-pressed={item?.id === p.id}
                      className={`flex w-full justify-between gap-3 px-3 py-2 text-left ${item?.id === p.id ? 'bg-success-soft font-semibold' : 'hover:bg-mist'} ${FOCUS}`}>
                      <span>{p.name}</span><span className="tabular-nums text-ink/65">{qty(p.quantity ?? 0, p.unit)}</span>
                    </button>
                  </li>
                ))}
            </ul>
            {item && (
              <>
                <div role="radiogroup" aria-label="Type" className="grid grid-cols-3 gap-1 rounded-xl bg-canvas p-1">
                  {([['decrease', 'Decrease'], ['increase', 'Increase'], ['count', 'Physical count']] as const).map(([k, l]) => (
                    <button key={k} type="button" role="radio" aria-checked={kind === k} onClick={() => setKind(k)}
                      className={`rounded-lg px-2 py-2 font-semibold ${FOCUS} ${kind === k ? 'bg-surface shadow-sm' : 'text-ink/65'}`}>{l}</button>
                  ))}
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block font-semibold">{kind === 'count' ? 'Counted quantity' : 'Units'}
                    <input inputMode="numeric" value={amount} onChange={e => setAmount(e.target.value.replace(/[^\d]/g, ''))} className={`${INPUT} mt-1 font-normal tabular-nums`} />
                    <span className="mt-1 block text-xs font-normal text-ink/60">Now {qty(current, item.unit)}{after !== null ? ` → ${qty(Math.max(after, 0), item.unit)}` : ''}</span>
                  </label>
                  {kind !== 'count' && batches.length > 0 && (
                    <label className="block font-semibold">Batch
                      <select value={batchId} onChange={e => setBatchId(e.target.value)} className={`${INPUT} mt-1 font-normal`}>
                        <option value="">No particular batch (earliest expiry first)</option>
                        {batches.map(b => <option key={b.id} value={b.id}>{b.batch_number} · {b.remaining_quantity} left{b.expires_on ? ` · exp ${shortDate(b.expires_on)}` : ''}</option>)}
                      </select>
                    </label>
                  )}
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="block font-semibold">Reason
                    <select value={reason} onChange={e => setReason(e.target.value as (typeof REASONS)[number])} className={`${INPUT} mt-1 font-normal`}>
                      {REASONS.map(r => <option key={r}>{r}</option>)}
                    </select>
                  </label>
                  <label className="block font-semibold">Details <span className="font-normal text-ink/55">{reason === 'Other' ? 'required' : 'optional'}</span>
                    <input maxLength={200} value={note} onChange={e => setNote(e.target.value)} className={`${INPUT} mt-1 font-normal`} placeholder="e.g. 2 packets torn" />
                  </label>
                </div>
                <p className="text-xs text-ink/60">Damaged or expired stock that needs the Owner&rsquo;s approval and a cost write-off goes through <Link href="/damage" className="font-semibold underline">Damage &amp; Loss</Link>.</p>
              </>
            )}
          </>
        )}
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}
