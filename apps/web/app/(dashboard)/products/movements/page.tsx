'use client';

import { Suspense, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import Link from 'next/link';
import { ArrowLeftRight, History, X } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { InventoryTabs } from '@/components/inventory-ui';
import { Pagination } from '@/components/pagination';
import { Badge, EmptyState, PAGE, PageHeader } from '@/components/ui';
import { FOCUS } from '@/components/billing';
import { SMALL_INPUT } from '@/components/accounts-ui';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { dateTime } from '@/lib/billing';
import { qty } from '@/lib/units';
import { MovementRow } from '@/lib/inventory-views';

const TYPES: [string, string][] = [
  ['', 'All movements'], ['transfer', 'Godown ↔ Store transfers'], ['received', 'Goods received'], ['sale', 'Sales'],
  ['return', 'Customer returns'], ['cancellation', 'Cancelled bills'], ['adjustment', 'Adjustments'], ['writeoff', 'Write-offs (damage / expiry)'],
  ['count', 'Stock counts'],
];
const TONE: Record<string, 'good' | 'bad' | 'info' | 'warn' | 'neutral'> = {
  received: 'good', transfer_in: 'info', transfer_out: 'info', sale: 'neutral', return: 'good', cancellation: 'good', adjustment: 'warn', count: 'neutral',
};

/** Inventory > Stock movements: the stock ledger of every product, newest first. Entries are never edited or deleted
 * (a mistake is corrected by a new entry), so this is the audit trail of where every unit went. */
export default function MovementsPage() {
  return <Suspense fallback={null}><Movements /></Suspense>;
}

function Movements() {
  const user = useCurrentUser();
  const staff = user?.role !== 'Cashier';
  const params = useSearchParams();
  const router = useRouter();
  const productId = params.get('product_id');
  const [type, setType] = useState('');
  const [location, setLocation] = useState(() => (['store', 'godown'].includes(params.get('location') ?? '') ? params.get('location')! : ''));
  const [query, setQuery] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const term = useDebounced(query.trim());
  const badRange = !!(from && to && to < from);
  const list = usePagedList<MovementRow>(`${type}|${location}|${term}|${from}|${to}|${productId}`, (page, size) => !staff || badRange ? null
    : `/api/inventory/movements?${new URLSearchParams({ page: String(page), page_size: String(size), search: term,
      ...(type ? { type } : {}), ...(location ? { location } : {}), ...(from ? { from } : {}), ...(to ? { to } : {}),
      ...(productId ? { product_id: productId } : {}) })}`);
  const productName = productId ? list.items?.[0]?.product.name : null;

  return (
    <div className={PAGE}>
      <div className="mx-auto max-w-7xl">
        <InventoryTabs showAssistant={staff} role={user?.role} />
        <PageHeader icon={History} title="Stock history"
          description="Every change to stock in the Store and the Godown: transfers, deliveries, sales, returns, adjustments and write-offs, with who did it and why." />
        {!staff ? <p className="rounded-2xl bg-surface p-6 text-ink/70 shadow-[var(--shadow-card)]">Stock movements are kept by the Owner and the Store Manager.</p> : (
          <section className="overflow-hidden rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)]" aria-label="Stock movements">
            <div className="flex flex-wrap items-center gap-2.5 border-b border-ink/8 px-4 py-3">
              <label className="sr-only" htmlFor="mv-search">Search</label>
              <input id="mv-search" type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Product, barcode, reference or reason"
                className={`${SMALL_INPUT} min-w-[14rem] flex-1`} />
              <label className="sr-only" htmlFor="mv-type">Movement type</label>
              <select id="mv-type" value={type} onChange={e => setType(e.target.value)} className={SMALL_INPUT}>
                {TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
              <label className="sr-only" htmlFor="mv-loc">Location</label>
              <select id="mv-loc" value={location} onChange={e => setLocation(e.target.value)} className={SMALL_INPUT}>
                <option value="">Store and Godown</option><option value="store">Store</option><option value="godown">Godown</option>
              </select>
              <label className="flex items-center gap-1.5 text-sm">From <input type="date" value={from} onChange={e => setFrom(e.target.value)} className={SMALL_INPUT} /></label>
              <label className="flex items-center gap-1.5 text-sm">To <input type="date" value={to} onChange={e => setTo(e.target.value)} className={SMALL_INPUT} aria-invalid={badRange || undefined} /></label>
              {productId && (
                <button onClick={() => router.replace('/products/movements')} className={`inline-flex items-center gap-1 rounded-full bg-canvas px-3 py-1 text-xs font-semibold ${FOCUS}`}>
                  {productName ?? 'One product'} <X size={13} aria-label="Show all products" />
                </button>
              )}
              {badRange && <span role="alert" className="text-xs font-semibold text-danger-strong">The end date is before the start date.</span>}
            </div>
            {list.error && <p role="alert" className="border-b border-danger/20 bg-danger-soft px-4 py-2.5 text-sm text-danger-ink">{list.error}</p>}
            {list.items === null && !badRange ? (
              <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading">{[0, 1, 2, 3, 4].map(i => <div key={i} className="h-10 animate-pulse rounded-lg bg-canvas" />)}</div>
            ) : !list.items?.length ? (
              <EmptyState icon={ArrowLeftRight} title="No stock movements" text={type || location || term || from || to ? 'Nothing matches these filters.' : 'Movements appear as stock is received, moved and sold.'} />
            ) : (
              <div className="overflow-x-auto">
                <table className="m-hide-1 m-hide-4 m-hide-8 m-hide-9 w-full text-left text-sm lg:min-w-[1080px]">
                  <thead>
                    <tr>
                      <th className="px-3 py-3">ID</th><th className="px-3 py-3">When</th><th className="px-3 py-3">Product</th><th className="px-3 py-3">Batch</th>
                      <th className="px-3 py-3">Movement</th><th className="px-3 py-3">From → To</th><th className="px-3 py-3 text-right">Quantity</th>
                      <th className="px-3 py-3">Reason / reference</th><th className="px-3 py-3">By</th><th className="px-3 py-3">Approval</th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.items.map(m => (
                      <tr key={m.id} className="border-t border-ink/8 align-top">
                        <td className="px-3 py-2.5 tabular-nums text-ink/50">#{m.id}</td>
                        <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">{dateTime(m.created_at)}</td>
                        <td className="px-3 py-2.5"><Link href={`/products/${m.product.id}`} className={`font-semibold hover:underline ${FOCUS}`}>{m.product.name}</Link></td>
                        <td className="px-3 py-2.5 text-xs">{m.batches.length ? m.batches.join(', ') : <span className="text-ink/40">—</span>}</td>
                        <td className="px-3 py-2.5"><Badge tone={TONE[m.type] ?? 'neutral'}>{m.type === 'adjustment' && m.change < 0 ? 'Write-off / adjustment' : m.label}</Badge></td>
                        <td className="whitespace-nowrap px-3 py-2.5">{m.from === m.to ? m.location : <>{m.from} <span aria-hidden="true">→</span><span className="sr-only">to</span> {m.to}</>}</td>
                        <td className={`whitespace-nowrap px-3 py-2.5 text-right font-semibold tabular-nums ${m.change > 0 ? 'text-success-strong' : m.change < 0 ? 'text-danger-strong' : ''}`}>
                          {m.change > 0 ? '+' : m.change < 0 ? '−' : '±'}{qty(Math.abs(m.change), m.product.unit)}
                          <span className="block text-[11px] font-normal text-ink/55">{m.location}: {m.quantity_before} → {qty(m.quantity_after, m.product.unit)}</span>
                        </td>
                        <td className="max-w-[16rem] px-3 py-2.5 text-xs text-ink/75">
                          {m.reason || '—'}{m.reference && <span className="block text-ink/55">Ref {m.reference}</span>}
                          {m.bill_id && <span className="block text-ink/55">Bill #{m.bill_id}</span>}
                        </td>
                        <td className="px-3 py-2.5 text-xs">{m.by ?? 'System'}</td>
                        <td className="px-3 py-2.5 text-xs">{m.transfer
                          ? <Link href={`/products/transfers/${m.transfer.id}`} className={`font-semibold text-success hover:underline ${FOCUS}`}>{m.transfer.ref} · {m.transfer.status}</Link>
                          : <span className="text-ink/40">—</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Stock movements" />}
          </section>
        )}
      </div>
    </div>
  );
}
