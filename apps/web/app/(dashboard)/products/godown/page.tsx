'use client';

import { Warehouse } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { Notice, useNotice } from '@/components/notice';
import { InventoryTabs } from '@/components/inventory-ui';
import { LocationInventory } from '@/components/location-inventory';
import { PAGE, PageHeader } from '@/components/ui';
import { Suspense, useState } from 'react';
import { ConsolidateStock } from '@/components/consolidate-stock';
import { InventoryOverviewCards } from '@/components/inventory-overview';
import { PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { AddStockModal } from '@/components/add-stock';
import { History, PackagePlus, Plus } from 'lucide-react';
import Link from 'next/link';
import { ProductForm } from '@/components/product-form';
import { getJSON } from '@/lib/billing';

/** Inventory > Godown inventory: stored stock, not for sale until it is moved to the Store. Owner / Store Manager. */
export default function GodownPage() {
  const user = useCurrentUser();
  const { notice, show } = useNotice();
  const staff = user?.role !== 'Cashier';
  const [consolidating, setConsolidating] = useState(false);
  // the form shown in the page, below the header and above the list (never a pop-up)
  const [panel, setPanel] = useState<null | { kind: 'product' } | { kind: 'stock'; product: { id: number; name: string; category: string; unit: string } | null }>(null);
  const [version, setVersion] = useState(0);   // reloads the list after the move
  return (
    <div className={PAGE}>
      <div className="mx-auto max-w-7xl">
        <Notice notice={notice} />
        <InventoryTabs showAssistant={staff} role={user?.role} />
        <PageHeader icon={Warehouse} title="Godown inventory"
          description="Stock stored in the Godown, batch by batch. It is never sold from here: move it to the Store when the shelf needs it."
          actions={user?.role === 'Accountant' ? <Link href="/products/movements" className={SECONDARY_BTN}><History size={18} /> Stock history</Link>
            : user?.role === 'Owner' || user?.role === 'Store Manager' ? <>
            <Link href="/products/movements" className={SECONDARY_BTN}><History size={18} /> Stock history</Link>
            <button onClick={() => setConsolidating(true)} className={SECONDARY_BTN}>Move all Store stock here…</button>
            <button onClick={() => setPanel({ kind: 'product' })} aria-expanded={panel?.kind === 'product'} className={SECONDARY_BTN}><PackagePlus size={18} /> Add product</button>
            <button onClick={() => setPanel({ kind: 'stock', product: null })} aria-expanded={panel?.kind === 'stock'} className={PRIMARY_BTN}><Plus size={18} strokeWidth={2.5} /> Add stock</button>
          </> : undefined} />
        {user?.role === 'Accountant' && <InventoryOverviewCards />}
        {panel?.kind === 'product' && (
          <ProductForm product={null} inline onClose={() => setPanel(null)} onBatchChanged={() => {}}
            onSaved={async (message, createdId) => {
              setVersion(v => v + 1);
              if (!createdId) { setPanel(null); show('success', message); return; }
              // the new product is saved: carry straight on to receiving its stock into the Godown
              const list = await getJSON<{ id: number; name: string; category: string; unit: string }[]>(`/api/products?search=${createdId}`).catch(() => null);
              const made = list?.find(x => x.id === createdId) ?? null;
              show('success', `${message} Now add its stock to the Godown.`);
              setPanel(made ? { kind: 'stock', product: made } : null);
            }} />
        )}
        {panel?.kind === 'stock' && (
          <AddStockModal key={panel.product?.id ?? 'any'} inline location="godown" product={panel.product} onClose={() => setPanel(null)}
            onDone={m => { setPanel(null); show('success', m); setVersion(v => v + 1); }} />
        )}
        {staff ? <Suspense fallback={null}><LocationInventory location="godown" role={user?.role} onNotice={show} refreshKey={version}
          onAddStock={it => setPanel({ kind: 'stock', product: { id: it.id, name: it.name, category: it.category, unit: it.unit } })} /></Suspense>
          : <p className="rounded-2xl bg-surface p-6 text-ink/70 shadow-[var(--shadow-card)]">The Godown is managed by the Owner and the Store Manager.</p>}
      </div>
      {consolidating && <ConsolidateStock isOwner={user?.role === 'Owner'} onClose={() => setConsolidating(false)}
        onDone={m => { show('success', m); setVersion(v => v + 1); }} />}
    </div>
  );
}
