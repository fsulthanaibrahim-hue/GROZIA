'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { AlertTriangle, ArrowLeftRight, ArrowRight, CalendarClock, Clock, PackageMinus, Undo2, Warehouse, Store } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { FOCUS } from '@/components/billing';
import { CARD } from '@/components/accounts-ui';

type Counts = { batches: number; units: number };
type Ops = {
  as_of: string;
  cards: { low_stock: number; pending_transfers: number; near_expiry: number; pending_returns: number };
  store: { ok: number; low: number; out: number; not_recorded: number; units: number };
  godown: { products: number; units: number };
  expiry: { store: Record<'expired' | 'expiring_today' | 'expiring_7_days' | 'expiring_30_days', Counts>;
            godown: Record<'expired' | 'expiring_today' | 'expiring_7_days' | 'expiring_30_days', Counts>; soon_days: number };
  transfers: Record<string, number> & { incoming_store: number; incoming_godown: number };
  complaints_open: number;
  active_shifts: { id: number; cashier: string; opened_at: string }[];
  recent_movements: { id: number; product_id: number; product: string; label: string; change: number; location: string; by: string | null; at: string }[];
};

/** Daily operations for the Store Manager (and Owner): every figure from GET /api/dashboard/operations, Store and Godown apart. */
export function OperationsPanel({ canAlerts }: { canAlerts: boolean }) {
  const [d, setD] = useState<Ops | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<Ops>('/api/dashboard/operations', ctrl.signal).then(x => x && setD(x))
      .catch(e => { if (!ctrl.signal.aborted) setError(e.message); });  // a cancelled request (page left / re-run) is not an error
    return () => ctrl.abort();
  }, []);
  if (error) return <p role="alert" className="mb-6 rounded-lg bg-[#FDECEA] px-4 py-3 text-sm text-[#8A1F11]">Operations figures could not be loaded: {error}</p>;
  if (!d) return <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4" aria-busy="true">{Array.from({ length: 4 }, (_, i) => <div key={i} className="h-28 animate-pulse rounded-2xl bg-white/70" />)}</div>;

  const cards = [
    { label: 'Low Stock Products', value: d.cards.low_stock, hint: 'Store shelf at or below reorder level', href: '/products?stock=low', icon: PackageMinus, tone: 'text-[#9E2414]' },
    { label: 'Pending Transfers', value: d.cards.pending_transfers, hint: `${d.transfers.pending_approval} to approve · ${d.transfers.approved} to dispatch · ${d.transfers.in_transit} in transit`, href: '/transfers?status=open', icon: ArrowLeftRight, tone: 'text-[#4A2C82]' },
    { label: 'Near Expiry', value: d.cards.near_expiry, hint: `Products expiring within ${d.expiry.soon_days} days (Store or Godown)`, href: '/products/batches?status=near', icon: CalendarClock, tone: 'text-[#8A5A00]' },
    { label: 'Pending Returns', value: d.cards.pending_returns, hint: 'Return requests waiting for a decision', href: canAlerts ? '/alerts?alert_type=return_request&status=pending_action' : null, icon: Undo2, tone: 'text-[#1c4f8f]' },
  ];
  const exp = (k: 'expired' | 'expiring_today' | 'expiring_7_days' | 'expiring_30_days') => d.expiry.store[k].units + d.expiry.godown[k].units;

  return (
    <section aria-labelledby="ops-h" className="mb-6 space-y-4">
      <h2 id="ops-h" className="font-display text-xl font-bold">Today&rsquo;s operations</h2>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {cards.map(c => {
          const body = (
            <>
              <span className="flex items-center justify-between text-sm font-semibold text-[#17261F]/70">{c.label} <c.icon size={18} className={c.tone} aria-hidden /></span>
              <span className={`font-display mt-2 block text-4xl font-extrabold tabular-nums ${c.value ? c.tone : 'text-[#17261F]'}`}>{c.value}</span>
              <span className="mt-1 block text-xs text-[#17261F]/60">{c.hint}</span>
            </>
          );
          return c.href
            ? <Link key={c.label} href={c.href} aria-label={`${c.label}: ${c.value}. Open the list`} className={`${CARD} block p-4 transition hover:-translate-y-0.5 hover:shadow-md ${FOCUS}`}>{body}</Link>
            : <div key={c.label} className={`${CARD} p-4`}>{body}</div>;
        })}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className={`${CARD} p-4`}>
          <h3 className="mb-2 flex items-center gap-2 font-semibold"><Store size={17} aria-hidden /> Store stock</h3>
          <dl className="grid grid-cols-2 gap-y-1.5 text-sm">
            <dt className="text-[#17261F]/65">Units on the shelf</dt><dd className="text-right font-semibold tabular-nums">{d.store.units.toLocaleString('en-IN')}</dd>
            <dt className="text-[#17261F]/65">In stock</dt><dd className="text-right tabular-nums">{d.store.ok}</dd>
            <dt className="text-[#17261F]/65"><Link href="/products?stock=low" className="underline-offset-2 hover:underline">Low</Link></dt><dd className="text-right tabular-nums text-[#9E2414]">{d.store.low}</dd>
            <dt className="text-[#17261F]/65"><Link href="/products?stock=out" className="underline-offset-2 hover:underline">Out of stock</Link></dt><dd className="text-right tabular-nums text-[#9E2414]">{d.store.out}</dd>
            <dt className="text-[#17261F]/65">Never counted</dt><dd className="text-right tabular-nums">{d.store.not_recorded}</dd>
            <dt className="text-[#17261F]/65">Incoming transfers</dt><dd className="text-right tabular-nums">{d.transfers.incoming_store}</dd>
          </dl>
        </div>
        <div className={`${CARD} p-4`}>
          <h3 className="mb-2 flex items-center gap-2 font-semibold"><Warehouse size={17} aria-hidden /> Godown stock</h3>
          <dl className="grid grid-cols-2 gap-y-1.5 text-sm">
            <dt className="text-[#17261F]/65">Units stored</dt><dd className="text-right font-semibold tabular-nums">{d.godown.units.toLocaleString('en-IN')}</dd>
            <dt className="text-[#17261F]/65"><Link href="/products?in_godown=1" className="underline-offset-2 hover:underline">Products held</Link></dt><dd className="text-right tabular-nums">{d.godown.products}</dd>
            <dt className="text-[#17261F]/65">Incoming transfers</dt><dd className="text-right tabular-nums">{d.transfers.incoming_godown}</dd>
            <dt className="text-[#17261F]/65">Expired units</dt><dd className="text-right tabular-nums text-[#9E2414]">{d.expiry.godown.expired.units}</dd>
            <dt className="text-[#17261F]/65">Expiring in 30 days</dt><dd className="text-right tabular-nums">{d.expiry.godown.expiring_30_days.units}</dd>
          </dl>
        </div>
        <div className={`${CARD} p-4`}>
          <h3 className="mb-2 flex items-center gap-2 font-semibold"><AlertTriangle size={17} aria-hidden /> Expiry (units, both locations)</h3>
          <dl className="grid grid-cols-2 gap-y-1.5 text-sm">
            <dt className="text-[#17261F]/65"><Link href="/products/batches?status=expired" className="underline-offset-2 hover:underline">Expired</Link></dt><dd className="text-right tabular-nums text-[#9E2414]">{exp('expired')}</dd>
            <dt className="text-[#17261F]/65"><Link href="/products/batches?status=expiring_today" className="underline-offset-2 hover:underline">Expiring today</Link></dt><dd className="text-right tabular-nums">{exp('expiring_today')}</dd>
            <dt className="text-[#17261F]/65"><Link href="/products/batches?status=near" className="underline-offset-2 hover:underline">Within {d.expiry.soon_days} days</Link></dt><dd className="text-right tabular-nums">{exp('expiring_7_days')}</dd>
            <dt className="text-[#17261F]/65">Within 30 days</dt><dd className="text-right tabular-nums">{exp('expiring_30_days')}</dd>
            <dt className="text-[#17261F]/65"><Link href="/complaints" className="underline-offset-2 hover:underline">Open complaints</Link></dt><dd className="text-right tabular-nums">{d.complaints_open}</dd>
          </dl>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className={`${CARD} p-4 lg:col-span-2`}>
          <h3 className="mb-2 font-semibold">Recent stock movements</h3>
          {d.recent_movements.length === 0 ? <p className="text-sm text-[#17261F]/60">No stock has moved yet.</p> : (
            <ul className="divide-y divide-[#17261F]/8 text-sm">
              {d.recent_movements.map(m => (
                <li key={m.id} className="flex flex-wrap items-center gap-x-3 py-1.5">
                  <Link href={`/products/${m.product_id}`} className="min-w-0 flex-1 truncate font-semibold hover:underline">{m.product}</Link>
                  <span className="text-xs text-[#17261F]/60">{m.label} · {m.location} · {dateTime(m.at)}{m.by ? ` · ${m.by}` : ''}</span>
                  <span className={`w-14 text-right font-semibold tabular-nums ${m.change < 0 ? 'text-[#9E2414]' : 'text-[#1F5A34]'}`}>{m.change > 0 ? `+${m.change}` : m.change}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className={`${CARD} p-4`}>
          <h3 className="mb-2 flex items-center gap-2 font-semibold"><Clock size={17} aria-hidden /> Active cashier shifts ({d.active_shifts.length})</h3>
          {d.active_shifts.length === 0 ? <p className="text-sm text-[#17261F]/60">No shift is open right now.</p> : (
            <ul className="space-y-1 text-sm">
              {d.active_shifts.map(s => <li key={s.id} className="flex justify-between gap-2"><span className="truncate">{s.cashier}</span><span className="text-xs text-[#17261F]/60">since {dateTime(s.opened_at)}</span></li>)}
            </ul>
          )}
          <Link href="/transfers?status=open" className={`mt-4 inline-flex items-center gap-1 text-sm font-semibold text-[#17261F]/75 hover:text-[#17261F] ${FOCUS}`}>Stock transfers <ArrowRight size={14} /></Link>
        </div>
      </div>
    </section>
  );
}
