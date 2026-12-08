'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { AlertTriangle, ArrowLeftRight, CalendarClock, IndianRupee, Package, PackageX, Store as StoreIcon, TrendingDown, Truck, Warehouse } from 'lucide-react';
import { getJSON, inr } from '@/lib/billing';
import { StatCard } from '@/components/ui';
import { ErrorBox } from '@/components/accounts-ui';
import { Overview, unitTotals } from '@/lib/inventory-views';
import { qty } from '@/lib/units';

/** Inventory summary cards, all counted by the server at request time (GET /api/inventory/overview). Quantities are
 * shown per unit (kg, litres, pieces ...), never added into one misleading number. */
export function InventoryOverviewCards() {
  const [o, setO] = useState<Overview | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<Overview>('/api/inventory/overview', ctrl.signal)
      .then(d => { if (d) { setO(d); setError(''); } })
      .catch(e => { if (e.name !== 'AbortError') setError(e.message || 'Could not load the inventory summary.'); });
    return () => ctrl.abort();
  }, [attempt]);

  if (error) return <div className="mb-6"><ErrorBox message={error} onRetry={() => setAttempt(a => a + 1)} /></div>;
  if (!o) {
    return <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4" aria-busy="true" aria-label="Loading the inventory summary">
      {Array.from({ length: 8 }, (_, i) => <div key={i} className="skeleton h-[118px] rounded-2xl ring-1 ring-ink/5" />)}</div>;
  }
  const soon = o.expiring_today.batches + o.expiring_7.batches;
  const v = o.valuation;
  const noCost = v.store.units_without_cost + v.godown.units_without_cost;
  const expired = o.unusable.expired_units.store + o.unusable.expired_units.godown;
  const damaged = o.unusable.pending_damage_units.store + o.unusable.pending_damage_units.godown;
  return (
    <>
    <dl className="animate-rise mb-3 grid grid-cols-2 gap-3 sm:mb-4 sm:gap-4 lg:grid-cols-4" aria-label="Inventory value">
      <StatCard label="Total inventory value" value={inr(v.total)} icon={IndianRupee} tone="good"
        hint={noCost ? `At cost · ${noCost} unit(s) have no cost recorded` : 'At purchase cost, Godown + Store + in transit'} />
      <StatCard label="Godown value" value={inr(v.godown.value)} icon={Warehouse} hint={unitTotals(o.godown.units, qty)} />
      <StatCard label="Store value" value={inr(v.store.value)} icon={StoreIcon} hint={unitTotals(o.store.units, qty)} />
      <StatCard label="In transit" value={inr(v.in_transit)} icon={Truck} tone={o.in_transit.transfers ? 'warn' : 'neutral'}
        hint={o.in_transit.transfers ? `${unitTotals(o.in_transit.units, qty)} on ${o.in_transit.transfers} transfer(s), counted in neither location` : 'Nothing on the way'} />
    </dl>
    <dl className="animate-rise mb-6 grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4" aria-label="Inventory summary">
      <StatCard label="Active products" value={o.active_products} icon={Package} hint={`${o.store.products} on the shelf · ${o.godown.products} in the Godown`} />
      <StatCard label="Godown stock" value={<span className="text-xl sm:text-2xl">{unitTotals(o.godown.units, qty)}</span>} icon={Warehouse}
        hint={`${o.godown.products} product${o.godown.products === 1 ? '' : 's'} stored`} href="/products/godown" />
      <StatCard label="Store stock" value={<span className="text-xl sm:text-2xl">{unitTotals(o.store.units, qty)}</span>} icon={StoreIcon} tone="good"
        hint="Available for billing" href="/products/store" />
      <StatCard label="Pending transfers" value={o.pending_transfers.total} icon={ArrowLeftRight} tone={o.pending_transfers.total ? 'warn' : 'neutral'}
        hint={`${o.pending_transfers.pending_approval} to approve · ${o.pending_transfers.approved} to dispatch · ${o.pending_transfers.in_transit} in transit`} href="/products/transfers?status=open" />
      <StatCard label="Low stock (Store)" value={o.low_stock} icon={TrendingDown} tone={o.low_stock ? 'warn' : 'neutral'}
        hint={o.restock_from_godown ? `${o.restock_from_godown} can be restocked from the Godown` : 'At or below reorder level'} href="/products/store?stock=low" />
      <StatCard label="Out of stock (Store)" value={o.out_of_stock} icon={PackageX} tone={o.out_of_stock ? 'bad' : 'neutral'} hint="Cannot be billed" href="/products/store?stock=out" />
      <StatCard label="Expired batches" value={o.expired_batches.batches} icon={AlertTriangle} tone={o.expired_batches.batches ? 'bad' : 'neutral'}
        hint={`${o.expired_batches.store} in Store · ${o.expired_batches.godown} in Godown`} href="/products/batches?bucket=expired" />
      <StatCard label="Expiring soon" value={soon} icon={CalendarClock} tone={soon ? 'warn' : 'neutral'}
        hint={`Batches within ${o.soon_days} days · ${o.expiring_30.batches} more within 30`} href="/products/batches?bucket=expiring_7" />
    </dl>
    {(expired > 0 || damaged > 0) && (
      <p className="mb-6 rounded-xl bg-danger-soft px-4 py-3 text-sm text-danger-ink ring-1 ring-danger/15">
        <b>Not for sale:</b> {expired} expired unit(s) ({o.unusable.expired_units.store} in the Store, {o.unusable.expired_units.godown} in the Godown)
        {damaged > 0 && <> and {damaged} unit(s) under a pending damage report</>}. Write them off in <Link href="/damage" className="font-semibold underline">Damage &amp; Loss</Link>.
      </p>
    )}
    </>
  );
}
