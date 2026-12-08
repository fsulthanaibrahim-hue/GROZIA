'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowRight, ChevronRight, History, Minus, Plus, Search, Trash2 } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { FILTERS, LocationCode, LocationProduct, STATUS_STYLE, Transfer } from '@/lib/transfers';
import { qty } from '@/lib/units';
import { Pagination } from '@/components/pagination';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { ErrorBox, SMALL_INPUT, Skeleton } from '@/components/accounts-ui';
import { EmptyState, HeadingIcon, PAGE } from '@/components/ui';
import { useCurrentUser } from '@/lib/user-context';
import { InventoryTabs } from '@/components/inventory-ui';
import { shortDate, todayIST } from '@/lib/inventory';
import { ProductThumb } from '@/components/product-image';

/**
 * Inventory > Transfer History: every stock transfer between the Godown and the Store, newest first, with its products,
 * quantity, route, date and status; a transfer opens its details (approve / reject for the Owner, dispatch / receive for
 * the Store Manager, discrepancies, cancellation) on /products/transfers/{id}. New transfer for the Owner and Store
 * Manager; an Accountant reads only; Cashiers have no access (the API enforces the same).
 */
export default function TransferHistoryPage() {
  return <Suspense fallback={null}><TransferHistory /></Suspense>;
}

function TransferHistory() {
  const params = useSearchParams();
  // ?status= from a link (e.g. the dashboard's Pending Transfers card: open); default: the whole history
  const [status, setStatus] = useState(() => (FILTERS.some(([k]) => k === params.get('status')) ? params.get('status')! : ''));
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [creating, setCreating] = useState(false);
  const user = useCurrentUser();
  const canRequest = user?.role === 'Owner' || user?.role === 'Store Manager';
  const list = usePagedList<Transfer, { counts: Record<string, number>; can_approve: boolean; can_request: boolean }>(`${status}|${search}`, (page, size) => {
    const q = new URLSearchParams({ page: String(page), page_size: String(size) });
    if (status) q.set('status', status);
    if (search) q.set('search', search);
    return `/api/transfers?${q}`;
  });
  const counts = list.data?.counts;
  const count = (k: string) => !counts || list.error ? null : k === 'open' ? counts.pending_approval + counts.approved + counts.in_transit
    : k === '' ? Object.values(counts).reduce((x, y) => x + y, 0) : counts[k] ?? 0;
  const units = (t: Transfer) => t.totals.received || t.totals.dispatched || t.totals.approved || t.totals.requested;

  return (
    <div className={PAGE}>
      <div className="mx-auto max-w-7xl">
        <InventoryTabs showAssistant={user?.role !== 'Cashier'} role={user?.role} />
        <header className="mb-5 flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
              <HeadingIcon icon={History} /> Transfer History
            </h1>
            <p className="mt-2 text-[15px] text-ink/62">Stock moved between the Godown and the Store{user?.role === 'Accountant' ? ' (read-only)' : ''}. Open a transfer for its details and next step.</p>
          </div>
          {canRequest && <button onClick={() => setCreating(true)} className={PRIMARY_BTN}><Plus size={18} /> New transfer</button>}
        </header>

        {counts && counts.pending_approval > 0 && list.data?.can_approve && status !== 'pending_approval' && (
          <button onClick={() => setStatus('pending_approval')}
            className={`mb-4 w-full rounded-xl bg-warn-soft px-4 py-3 text-left text-sm font-semibold text-warn-strong ring-1 ring-accent/30 ${FOCUS}`}>
            {counts.pending_approval} transfer request{counts.pending_approval === 1 ? '' : 's'} waiting for your approval →
          </button>
        )}

        <section className="overflow-hidden rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)]" aria-label="Transfer history">
          <div className="flex flex-wrap items-center gap-2.5 border-b border-ink/8 px-4 py-3">
            <label className="relative min-w-[220px] flex-1">
              <span className="sr-only">Search transfers</span>
              <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
              <input value={term} onChange={e => setTerm(e.target.value)} placeholder="TR-00012 or product" className={`${SMALL_INPUT} w-full pl-9`} />
            </label>
            <label className="sr-only" htmlFor="tr-status">Status</label>
            <select id="tr-status" value={status} onChange={e => setStatus(e.target.value)} className={SMALL_INPUT}>
              {[...FILTERS.filter(([k]) => k === ''), ...FILTERS.filter(([k]) => k !== '')].map(([k, label]) => (
                <option key={k || 'all'} value={k}>{k === '' ? 'All transfers' : label}{count(k) !== null ? ` (${count(k)})` : ''}</option>
              ))}
            </select>
          </div>
          {/* a failed request is an error with a retry, never an empty list with zero counts */}
          {list.error ? <div className="p-4"><ErrorBox message={`The transfers could not be loaded: ${list.error}`} onRetry={list.reload} /></div>
            : list.items === null ? <div className="p-4"><Skeleton rows={4} h="h-12" /></div> : list.items.length === 0 ? (
              <EmptyState icon={History} title={search ? `No transfer matches “${search}”` : status ? 'No transfers with this status' : 'No transfers yet'}
                text={search ? 'Search by number (TR-00012) or product name.' : canRequest ? 'Move stock from the Godown to the Store (or back) with New transfer.' : 'Transfers appear here when the Owner or Store Manager moves stock.'}
                action={canRequest && !search && !status ? <button onClick={() => setCreating(true)} className={SECONDARY_BTN}><Plus size={16} /> New transfer</button> : undefined} />
            ) : (
              <div className="overflow-x-auto">
                <table className="m-hide-2 m-hide-5 w-full text-left text-sm lg:min-w-[920px]">
                  <thead><tr><th className="px-4 py-3">Reference</th><th className="px-4 py-3">Products</th><th className="px-4 py-3 text-right">Quantity</th>
                    <th className="px-4 py-3">From → To</th><th className="px-4 py-3">Date</th><th className="px-4 py-3">Status</th><th className="px-4 py-3"><span className="sr-only">Open</span></th></tr></thead>
                  <tbody>
                    {list.items.map(t => (
                      <tr key={t.id} className="border-t border-ink/8 align-top">
                        <td className="px-4 py-3 font-semibold">{t.ref}</td>
                        <td className="max-w-[22rem] px-4 py-3">
                          <span className="block truncate">{t.items.map(i => i.name).join(', ')}</span>
                          {t.status === 'rejected' && t.decision_note && <span className="block text-xs text-danger-strong">Rejected: {t.decision_note}</span>}
                          {t.has_discrepancy && <span className="block text-xs font-semibold text-danger-strong">{t.totals.damaged} damaged, {t.totals.missing} missing</span>}
                          {t.status === 'cancelled' && t.cancel_reason && <span className="block text-xs text-ink/60">Cancelled: {t.cancel_reason}</span>}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-right tabular-nums">{units(t)} unit{units(t) === 1 ? '' : 's'}</td>
                        <td className="whitespace-nowrap px-4 py-3">{t.from.name} <ArrowRight size={13} className="inline" aria-label="to" /> {t.to.name}</td>
                        <td className="whitespace-nowrap px-4 py-3 tabular-nums text-ink/70">{dateTime(t.requested_at)}</td>
                        <td className="px-4 py-3"><span className={`whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ring-current/15 ${STATUS_STYLE[t.status]}`}>{t.status_label}</span></td>
                        <td className="px-4 py-3 text-right">
                          <Link href={`/products/transfers/${t.id}`} aria-label={`View transfer ${t.ref}`}
                            className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-success hover:bg-mist ${FOCUS}`}>View <ChevronRight size={14} /></Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          {list.data && !list.error && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Transfers" />}
        </section>
      </div>
      {creating && <NewTransfer onClose={() => setCreating(false)} />}
    </div>
  );
}

type SrcBatch = { id: number; batch_number: string; remaining_quantity: number; manufactured_on: string | null; expires_on: string | null; unit_cost: number | null };
/** batchId '' = no particular batch: dispatch takes units first-expiry-first-out (expired units never) */
type Line = { product: LocationProduct; quantity: string; batchId: string; batches: SrcBatch[] | null };

function NewTransfer({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const [from, setFrom] = useState<LocationCode>('godown');
  const to: LocationCode = from === 'godown' ? 'store' : 'godown';
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [found, setFound] = useState<LocationProduct[] | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [reason, setReason] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [requestId] = useState(() => crypto.randomUUID());   // one request, however many clicks
  const me = useCurrentUser();
  const today = todayIST();
  const avail = (p: LocationProduct) => (from === 'godown' ? p.godown : p.store ?? 0);
  const chosenBatch = (l: Line) => l.batches?.find(b => String(b.id) === l.batchId) ?? null;
  const limit = (l: Line) => chosenBatch(l)?.remaining_quantity ?? avail(l.product);

  useEffect(() => {
    const ctrl = new AbortController();
    const q = new URLSearchParams({ from, page: '1', page_size: '10' });
    if (search) q.set('search', search);
    getJSON<{ items: LocationProduct[] }>(`/api/locations/stock?${q}`, ctrl.signal).then(d => d && setFound(d.items)).catch(() => { if (!ctrl.signal.aborted) setFound([]); });
    return () => ctrl.abort();
  }, [from, search]);

  const switchFrom = (f: LocationCode) => { setFrom(f); setLines([]); setFound(null); };
  const add = (p: LocationProduct) => {
    if (lines.some(l => l.product.id === p.id)) return;
    setLines(ls => [...ls, { product: p, quantity: '', batchId: '', batches: null }]);
    // the product's batches with units left at the source (expired ones are listed but cannot be chosen)
    getJSON<{ items: SrcBatch[] }>(`/api/inventory/batches?product_id=${p.id}&location=${from}&status=in_stock&page=1&page_size=100`)
      .then(d => setLines(ls => ls.map(l => l.product.id === p.id ? { ...l, batches: d?.items ?? [] } : l)))
      .catch(() => setLines(ls => ls.map(l => l.product.id === p.id ? { ...l, batches: [] } : l)));
  };

  const submit = async () => {
    setError('');
    if (!lines.length) return setError('Add at least one product.');
    for (const l of lines) {
      const n = Number(l.quantity);
      if (!/^\d+$/.test(l.quantity) || n < 1) return setError(`Enter how many units of ${l.product.name} to move.`);
      const b = chosenBatch(l);
      if (n > limit(l)) return setError(b ? `${l.product.name}: batch ${b.batch_number} has only ${b.remaining_quantity} left.`
        : `${l.product.name}: only ${avail(l.product)} in the ${from === 'godown' ? 'Godown' : 'Store'}.`);
    }
    if (reason.trim().length < 3) return setError('Say why the stock is being moved (for example: shelf running low).');
    setBusy(true);
    const r = await send<Transfer>('/api/transfers', 'POST', {
      from_location: from, to_location: to, reason: reason.trim(), notes: notes.trim() || null, client_request_id: requestId,
      items: lines.map(l => ({ product_id: l.product.id, quantity: Number(l.quantity), ...(l.batchId ? { batch_id: Number(l.batchId) } : {}) })),
    });
    setBusy(false);
    if (!r.ok) return setError(`${r.error} Nothing was saved.`);
    router.push(`/products/transfers/${r.data.id}?created=1`);
  };

  return (
    <Modal title="New stock transfer" size="xl" onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Sending…' : 'Send for Owner approval'}</button></>}>
      <div className="space-y-5 px-6 py-5">
        <dl className="grid gap-3 rounded-xl bg-mist px-4 py-3 text-sm ring-1 ring-ink/8 sm:grid-cols-3">
          <div><dt className="text-xs font-semibold uppercase tracking-wide text-ink/55">Transfer number</dt><dd className="font-semibold">Given when saved (TR-…)</dd></div>
          <div><dt className="text-xs font-semibold uppercase tracking-wide text-ink/55">Requested by</dt><dd className="truncate font-semibold">{me?.email ?? '—'}</dd></div>
          <div><dt className="text-xs font-semibold uppercase tracking-wide text-ink/55">Request date</dt><dd className="font-semibold tabular-nums">{shortDate(today)}</dd></div>
        </dl>
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">Move stock</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {(['godown', 'store'] as const).map(f => (
              <label key={f} className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2.5 text-sm font-semibold ${from === f ? 'border-ink bg-mist' : 'border-ink/20'}`}>
                <input type="radio" name="from" className="sr-only" checked={from === f} onChange={() => switchFrom(f)} />
                {f === 'godown' ? 'Godown' : 'Store'} <ArrowRight size={15} aria-label="to" /> {f === 'godown' ? 'Store' : 'Godown'}
              </label>
            ))}
          </div>
        </fieldset>

        <div className="grid gap-5 lg:grid-cols-2">
          <section aria-labelledby="pick-h">
            <h3 id="pick-h" className="mb-1.5 text-sm font-semibold">Products in the {from === 'godown' ? 'Godown' : 'Store'}</h3>
            <label className="relative block">
              <span className="sr-only">Search products</span>
              <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
              <input value={term} onChange={e => setTerm(e.target.value)} placeholder="Search by name or category" className={`${INPUT} py-2 pl-9 text-sm`} />
            </label>
            <ul className="mt-2 max-h-72 divide-y divide-ink/8 overflow-y-auto rounded-lg border border-ink/12">
              {found === null ? <li className="px-3 py-3 text-sm text-ink/60">Loading…</li>
                : found.length === 0 ? <li className="px-3 py-3 text-sm text-ink/60">No product has stock in the {from === 'godown' ? 'Godown' : 'Store'}{search ? ' matching that search' : ''}.</li>
                : found.map(p => (
                  <li key={p.id} className="flex items-center gap-3 px-3 py-2">
                    <ProductThumb src={p.image_url} name={p.name} size={32} />
                    <div className="min-w-0 flex-1 text-sm">
                      <p className="truncate font-semibold">{p.name}</p>
                      <p className="text-xs text-ink/60">Godown {qty(p.godown, p.unit)} · Store {p.store === null ? 'not counted' : qty(p.store, p.unit)}</p>
                    </div>
                    <button onClick={() => add(p)} disabled={lines.some(l => l.product.id === p.id)} aria-label={`Add ${p.name}`}
                      className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><Plus size={14} /> Add</button>
                  </li>
                ))}
            </ul>
          </section>

          <section aria-labelledby="lines-h">
            <h3 id="lines-h" className="mb-1.5 text-sm font-semibold">To transfer ({lines.length})</h3>
            {lines.length === 0 ? <p className="rounded-lg border border-dashed border-ink/20 px-3 py-6 text-center text-sm text-ink/55">Add products from the list.</p> : (
              <ul className="space-y-2">
                {lines.map((l, i) => (
                  <li key={l.product.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-ink/12 px-3 py-2">
                    <div className="min-w-0 flex-1 text-sm">
                      <p className="truncate font-semibold">{l.product.name}</p>
                      <p className="text-xs text-ink/60">Available{chosenBatch(l) ? ' in this batch' : ''}: {qty(limit(l), l.product.unit)}</p>
                    </div>
                    <button type="button" aria-label={`Fewer ${l.product.name}`} onClick={() => setLines(ls => ls.map((x, j) => j === i ? { ...x, quantity: String(Math.max(1, (Number(x.quantity) || 1) - 1)) } : x))}
                      className={`${SECONDARY_BTN} px-2 py-1.5`}><Minus size={14} /></button>
                    <label className="sr-only" htmlFor={`q-${l.product.id}`}>Units of {l.product.name}</label>
                    <input id={`q-${l.product.id}`} inputMode="numeric" value={l.quantity} placeholder="Qty"
                      onChange={e => setLines(ls => ls.map((x, j) => j === i ? { ...x, quantity: e.target.value.replace(/[^\d]/g, '') } : x))}
                      className={`${INPUT} w-20 py-1.5 text-center text-sm tabular-nums`} />
                    <button type="button" aria-label={`More ${l.product.name}`} onClick={() => setLines(ls => ls.map((x, j) => j === i ? { ...x, quantity: String(Math.min(limit(x), (Number(x.quantity) || 0) + 1)) } : x))}
                      className={`${SECONDARY_BTN} px-2 py-1.5`}><Plus size={14} /></button>
                    <button type="button" aria-label={`Remove ${l.product.name}`} onClick={() => setLines(ls => ls.filter((_, j) => j !== i))}
                      className={`rounded p-1.5 text-danger-strong hover:bg-danger-soft ${FOCUS}`}><Trash2 size={15} /></button>
                    <div className="w-full">
                      <label htmlFor={`b-${l.product.id}`} className="sr-only">Batch of {l.product.name}</label>
                      <select id={`b-${l.product.id}`} value={l.batchId} disabled={l.batches === null}
                        onChange={e => setLines(ls => ls.map((x, j) => j === i ? { ...x, batchId: e.target.value } : x))}
                        className={`${INPUT} py-1.5 text-xs`}>
                        <option value="">{l.batches === null ? 'Loading batches…' : 'Any batch: first to expire goes first'}</option>
                        {(l.batches ?? []).map(b => {
                          const expired = !!b.expires_on && b.expires_on < today;
                          return (
                            <option key={b.id} value={b.id} disabled={expired}>
                              {b.batch_number} · {qty(b.remaining_quantity, l.product.unit)}{b.manufactured_on ? ` · mfd ${shortDate(b.manufactured_on)}` : ''}
                              {b.expires_on ? ` · exp ${shortDate(b.expires_on)}` : ' · no expiry'}{expired ? ' (expired: cannot be moved)' : ''}
                            </option>
                          );
                        })}
                      </select>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-4 space-y-3">
              <div>
                <label htmlFor="t-reason" className="mb-1 block text-sm font-semibold">Reason</label>
                <input id="t-reason" value={reason} maxLength={300} onChange={e => setReason(e.target.value)} placeholder="For example: shelf running low" className={INPUT} />
              </div>
              <div>
                <label htmlFor="t-notes" className="mb-1 block text-sm font-semibold">Notes <span className="font-normal text-ink/55">(optional)</span></label>
                <textarea id="t-notes" value={notes} maxLength={500} rows={2} onChange={e => setNotes(e.target.value)} className={INPUT} />
              </div>
            </div>
          </section>
        </div>
        <p className="text-xs text-ink/60">Nothing moves yet: the Owner approves the request first. Stock leaves the {from === 'godown' ? 'Godown' : 'Store'} only when it is dispatched.</p>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}
