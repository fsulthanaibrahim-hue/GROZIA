'use client';

import { Store as StoreIcon } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { Notice, useNotice } from '@/components/notice';
import { InventoryTabs } from '@/components/inventory-ui';
import { LocationInventory } from '@/components/location-inventory';
import { PAGE, PageHeader } from '@/components/ui';
import { Suspense } from 'react';

/** Inventory > Store inventory: what is on the shelf, the only stock billing can sell. */
export default function StorePage() {
  const user = useCurrentUser();
  const { notice, show } = useNotice();
  return (
    <div className={PAGE}>
      <div className="mx-auto max-w-7xl">
        <Notice notice={notice} />
        <InventoryTabs showAssistant={user?.role !== 'Cashier'} role={user?.role} />
        <PageHeader icon={StoreIcon} title="Store inventory"
          description="Stock on the shop floor, batch by batch. Only Store stock can be billed, first to expire sold first." />
        <Suspense fallback={null}><LocationInventory location="store" role={user?.role} onNotice={show} /></Suspense>
      </div>
    </div>
  );
}
