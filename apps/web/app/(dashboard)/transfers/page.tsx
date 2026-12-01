'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { ArrowLeftRight, ArrowRight, ChevronRight, Minus, Plus, Search, Trash2 } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { FILTERS, LocationCode, LocationProduct, STATUS_STYLE, Transfer } from '@/lib/transfers';
import { qty } from '@/lib/units';
import { Pagination } from '@/components/pagination';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { EmptyState, PageHeader } from '@/components/ui';
import { ProductThumb } from '@/components/product-image';

/** Stock transfers: Store <-> Godown requests, the Owner's approvals, dispatch and receipt. Owner and Store Manager only. */
export default function TransfersPage() {
  const params = useSearchParams();
  const [status, setStatus] = useState(params.get('status') ?? 'open');
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [creating, setCreating] = useState(false);
  const list = usePagedList<Transfer, { counts: Record<string, number>; can_approve: boolean }>(`${status}|${search}`, (page, size) => {
    const q = new URLSearchParams({ page: String(page), page_size: String(size) });
    if (status) q.set('status', status);
    if (search) q.set('search', search);
    return `/api/transfers?${q}`;
  });
  const counts = list.data?.counts;
  const count = (k: string) => !counts ? null : k === 'open' ? counts.pending_approval + counts.approved + counts.in_transit
    : k === '' ? Object.values(counts).reduce((a, b) => a + b, 0) : counts[k] ?? 0;

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 pb-10 pt-6 text-[#17261F] sm:px-6 lg:px-8">
      <div className="mx-auto max-w-6xl">
        <PageHeader icon={ArrowLeftRight} title="Stock Transfers"
          description={list.data?.can_approve
            ? 'Move stock between the Godown and the Store. You approve or reject each request; the Manager dispatches and receives it.'
            : 'Move stock between the Godown and the Store. The Owner approves each request; then you dispatch it and receive it at the other end.'}
          actions={<button onClick={() => setCreating(true)} className={PRIMARY_BTN}><Plus size={18} /> New transfer</button>} />

        {counts && counts.pending_approval > 0 && list.data?.can_approve && (
          <button onClick={() => setStatus('pending_approval')}
            className={`mb-4 w-full rounded-lg bg-[#FFF6DD] px-4 py-3 text-left text-sm font-semibold text-[#6B4E00] ${FOCUS}`}>
            {counts.pending_approval} transfer request{counts.pending_approval === 1 ? '' : 's'} waiting for your approval →
          </button>
        )}

        <div className="mb-4 flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-2">
            {FILTERS.map(([k, label]) => (
              <button key={k} aria-pressed={status === k} onClick={() => setStatus(k)}
                className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${status === k ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/15 bg-white text-[#17261F]/75 hover:border-[#17261F]/35'}`}>
                {label}{count(k) !== null ? ` (${count(k)})` : ''}
              </button>
            ))}
          </div>
          <label className="relative ml-auto min-w-[220px]">
            <span className="sr-only">Search transfers</span>
            <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#17261F]/45" />
            <input value={term} onChange={e => setTerm(e.target.value)} placeholder="TR-00012 or product" className={`${INPUT} py-2 pl-9 text-sm`} />
          </label>
        </div>

        {list.error && <ErrorBox message={list.error} />}
        {list.items === null ? <Skeleton rows={4} h="h-16" /> : list.items.length === 0 ? (
          <div className={CARD}>
            <EmptyState icon={ArrowLeftRight} title={status === 'open' ? 'No open transfers' : 'No transfers here'}
              text="Request one to move stock from the Godown to the Store (or back)."
              action={<button onClick={() => setCreating(true)} className={SECONDARY_BTN}><Plus size={16} /> New transfer</button>} />
          </div>
        ) : (
          <ul className={`${CARD} divide-y divide-[#17261F]/8 overflow-hidden`}>
            {list.items.map(t => (
              <li key={t.id}>
                <Link href={`/transfers/${t.id}`} className={`flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3.5 hover:bg-[#F6F9F4] ${FOCUS}`}>
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-2 font-semibold">
                      {t.ref}
                      <span className="inline-flex items-center gap-1 text-sm font-medium text-[#17261F]/75">{t.from.name} <ArrowRight size={14} aria-label="to" /> {t.to.name}</span>
                    </p>
                    <p className="text-xs text-[#17261F]/60">
                      {t.items.map(i => `${i.name} × ${i.approved ?? i.requested}`).join(', ').slice(0, 140)} · requested by {t.requested_by} · {dateTime(t.requested_at)}
                    </p>
                    {t.status === 'rejected' && t.decision_note && <p className="text-xs text-[#9E2414]">Rejected: {t.decision_note}</p>}
                    {t.has_discrepancy && <p className="text-xs font-semibold text-[#9E2414]">{t.totals.damaged} damaged, {t.totals.missing} missing</p>}
                  </div>
                  <span className="tabular-nums text-sm text-[#17261F]/70">{t.totals.approved || t.totals.requested} units</span>
                  <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${STATUS_STYLE[t.status]}`}>{t.status_label}</span>
                  <ChevronRight size={16} className="text-[#17261F]/40" />
                </Link>
              </li>
            ))}
          </ul>
        )}
        {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Transfers" />}
      </div>
      {creating && <NewTransfer onClose={() => setCreating(false)} />}
    </div>
  );
}

type Line = { product: LocationProduct; quantity: string };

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
  const avail = (p: LocationProduct) => (from === 'godown' ? p.godown : p.store ?? 0);

  useEffect(() => {
    const ctrl = new AbortController();
    const q = new URLSearchParams({ from, page: '1', page_size: '10' });
    if (search) q.set('search', search);
    getJSON<{ items: LocationProduct[] }>(`/api/locations/stock?${q}`, ctrl.signal).then(d => d && setFound(d.items)).catch(() => { if (!ctrl.signal.aborted) setFound([]); });
    return () => ctrl.abort();
  }, [from, search]);

  const switchFrom = (f: LocationCode) => { setFrom(f); setLines([]); setFound(null); };
  const add = (p: LocationProduct) => setLines(ls => ls.some(l => l.product.id === p.id) ? ls : [...ls, { product: p, quantity: '' }]);

  const submit = async () => {
    setError('');
    if (!lines.length) return setError('Add at least one product.');
    for (const l of lines) {
      const n = Number(l.quantity);
      if (!/^\d+$/.test(l.quantity) || n < 1) return setError(`Enter how many units of ${l.product.name} to move.`);
      if (n > avail(l.product)) return setError(`${l.product.name}: only ${avail(l.product)} in the ${from === 'godown' ? 'Godown' : 'Store'}.`);
    }
    if (reason.trim().length < 3) return setError('Say why the stock is being moved (for example: shelf running low).');
    setBusy(true);
    const r = await send<Transfer>('/api/transfers', 'POST', {
      from_location: from, to_location: to, reason: reason.trim(), notes: notes.trim() || null, client_request_id: requestId,
      items: lines.map(l => ({ product_id: l.product.id, quantity: Number(l.quantity) })),
    });
    setBusy(false);
    if (!r.ok) return setError(`${r.error} Nothing was saved.`);
    router.push(`/transfers/${r.data.id}?created=1`);
  };

  return (
    <Modal title="New stock transfer" size="xl" onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Sending…' : 'Send for Owner approval'}</button></>}>
      <div className="space-y-5 px-6 py-5">
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">Move stock</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {(['godown', 'store'] as const).map(f => (
              <label key={f} className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2.5 text-sm font-semibold ${from === f ? 'border-[#17261F] bg-[#F6F9F4]' : 'border-[#17261F]/20'}`}>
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
              <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#17261F]/45" />
              <input value={term} onChange={e => setTerm(e.target.value)} placeholder="Search by name or category" className={`${INPUT} py-2 pl-9 text-sm`} />
            </label>
            <ul className="mt-2 max-h-72 divide-y divide-[#17261F]/8 overflow-y-auto rounded-lg border border-[#17261F]/12">
              {found === null ? <li className="px-3 py-3 text-sm text-[#17261F]/60">Loading…</li>
                : found.length === 0 ? <li className="px-3 py-3 text-sm text-[#17261F]/60">No product has stock in the {from === 'godown' ? 'Godown' : 'Store'}{search ? ' matching that search' : ''}.</li>
                : found.map(p => (
                  <li key={p.id} className="flex items-center gap-3 px-3 py-2">
                    <ProductThumb src={p.image_url} name={p.name} size={32} />
                    <div className="min-w-0 flex-1 text-sm">
                      <p className="truncate font-semibold">{p.name}</p>
                      <p className="text-xs text-[#17261F]/60">Godown {qty(p.godown, p.unit)} · Store {p.store === null ? 'not counted' : qty(p.store, p.unit)}</p>
                    </div>
                    <button onClick={() => add(p)} disabled={lines.some(l => l.product.id === p.id)} aria-label={`Add ${p.name}`}
                      className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><Plus size={14} /> Add</button>
                  </li>
                ))}
            </ul>
          </section>

          <section aria-labelledby="lines-h">
            <h3 id="lines-h" className="mb-1.5 text-sm font-semibold">To transfer ({lines.length})</h3>
            {lines.length === 0 ? <p className="rounded-lg border border-dashed border-[#17261F]/20 px-3 py-6 text-center text-sm text-[#17261F]/55">Add products from the list.</p> : (
              <ul className="space-y-2">
                {lines.map((l, i) => (
                  <li key={l.product.id} className="flex items-center gap-2 rounded-lg border border-[#17261F]/12 px-3 py-2">
                    <div className="min-w-0 flex-1 text-sm">
                      <p className="truncate font-semibold">{l.product.name}</p>
                      <p className="text-xs text-[#17261F]/60">Available: {qty(avail(l.product), l.product.unit)}</p>
                    </div>
                    <button type="button" aria-label={`Fewer ${l.product.name}`} onClick={() => setLines(ls => ls.map((x, j) => j === i ? { ...x, quantity: String(Math.max(1, (Number(x.quantity) || 1) - 1)) } : x))}
                      className={`${SECONDARY_BTN} px-2 py-1.5`}><Minus size={14} /></button>
                    <label className="sr-only" htmlFor={`q-${l.product.id}`}>Units of {l.product.name}</label>
                    <input id={`q-${l.product.id}`} inputMode="numeric" value={l.quantity} placeholder="Qty"
                      onChange={e => setLines(ls => ls.map((x, j) => j === i ? { ...x, quantity: e.target.value.replace(/[^\d]/g, '') } : x))}
                      className={`${INPUT} w-20 py-1.5 text-center text-sm tabular-nums`} />
                    <button type="button" aria-label={`More ${l.product.name}`} onClick={() => setLines(ls => ls.map((x, j) => j === i ? { ...x, quantity: String(Math.min(avail(x.product), (Number(x.quantity) || 0) + 1)) } : x))}
                      className={`${SECONDARY_BTN} px-2 py-1.5`}><Plus size={14} /></button>
                    <button type="button" aria-label={`Remove ${l.product.name}`} onClick={() => setLines(ls => ls.filter((_, j) => j !== i))}
                      className={`rounded p-1.5 text-[#B42318] hover:bg-[#FDECEA] ${FOCUS}`}><Trash2 size={15} /></button>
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
                <label htmlFor="t-notes" className="mb-1 block text-sm font-semibold">Notes <span className="font-normal text-[#17261F]/55">(optional)</span></label>
                <textarea id="t-notes" value={notes} maxLength={500} rows={2} onChange={e => setNotes(e.target.value)} className={INPUT} />
              </div>
            </div>
          </section>
        </div>
        <p className="text-xs text-[#17261F]/60">Nothing moves yet: the Owner approves the request first. Stock leaves the {from === 'godown' ? 'Godown' : 'Store'} only when it is dispatched.</p>
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      </div>
    </Modal>
  );
}
