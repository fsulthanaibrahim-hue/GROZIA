'use client';

import { useState } from 'react';
import Link from 'next/link';
import { ChevronRight, Plus, Search, Truck } from 'lucide-react';
import { inr } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Vendor } from '@/lib/vendors';
import { Pagination } from '@/components/pagination';
import { FOCUS, INPUT, PRIMARY_BTN } from '@/components/billing';
import { VendorForm } from '@/components/vendor-form';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { EmptyState, PageHeader } from '@/components/ui';

/** Vendors (suppliers): Owner and Accountant manage them; the Store Manager can look them up. */
export default function VendorsPage() {
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [status, setStatus] = useState<'active' | 'inactive' | 'all'>('active');
  const [adding, setAdding] = useState(false);
  const list = usePagedList<Vendor, { can_edit: boolean }>(`${search}|${status}`, (page, size) =>
    `/api/vendors?${new URLSearchParams({ page: String(page), page_size: String(size), search, status })}`);
  const canEdit = !!list.data?.can_edit;
  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 pb-10 pt-6 text-[#17261F] sm:px-6 lg:px-8">
      <div className="mx-auto max-w-6xl">
        <PageHeader icon={Truck} title="Vendors" description="Suppliers, what was bought from them, what is owed and what was paid. Balances follow the invoices and payments."
          actions={canEdit ? <button onClick={() => setAdding(true)} className={PRIMARY_BTN}><Plus size={18} /> Add vendor</button> : undefined} />
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <label className="relative min-w-[240px] flex-1">
            <span className="sr-only">Search vendors</span>
            <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#17261F]/45" />
            <input value={term} onChange={e => setTerm(e.target.value)} placeholder="Name, GSTIN, salesperson, phone or GRZ-VEN-…" className={`${INPUT} py-2 pl-9 text-sm`} />
          </label>
          <label className="sr-only" htmlFor="v-status">Status</label>
          <select id="v-status" value={status} onChange={e => setStatus(e.target.value as typeof status)} className={`${INPUT} w-auto py-2 text-sm`}>
            <option value="active">Active</option><option value="inactive">Inactive</option><option value="all">All</option>
          </select>
        </div>
        {list.error && <ErrorBox message={list.error} />}
        {list.items === null ? <Skeleton rows={4} h="h-16" /> : list.items.length === 0 ? (
          <div className={CARD}><EmptyState icon={Truck} title={search ? 'No vendor matches' : 'No vendors yet'} text={canEdit ? 'Add the suppliers you buy from.' : undefined} /></div>
        ) : (
          <ul className={`${CARD} divide-y divide-[#17261F]/8 overflow-hidden`}>
            {list.items.map(v => (
              <li key={v.id}>
                <Link href={`/vendors/${v.id}`} className={`flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3.5 hover:bg-[#F6F9F4] ${FOCUS}`}>
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold">{v.company_name} {!v.is_active && <span className="ml-1 text-xs font-normal text-[#9E2414]">inactive</span>}</p>
                    <p className="text-xs text-[#17261F]/60">{v.ref}{v.gstin ? ` · GSTIN ${v.gstin}` : ''}{v.salesperson_name ? ` · ${v.salesperson_name}` : ''}{v.phone ? ` · ${v.phone}` : ''}</p>
                  </div>
                  <div className="text-right text-sm">
                    <p className="font-semibold tabular-nums">{inr(v.summary.outstanding)} <span className="font-normal text-[#17261F]/60">payable</span></p>
                    {v.summary.overdue_invoices > 0 && <p className="text-xs font-semibold text-[#9E2414]">{v.summary.overdue_invoices} overdue · {inr(v.summary.overdue_amount)}</p>}
                  </div>
                  <ChevronRight size={16} className="text-[#17261F]/40" />
                </Link>
              </li>
            ))}
          </ul>
        )}
        {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Vendors" />}
      </div>
      {adding && <VendorForm onClose={() => setAdding(false)} />}
    </div>
  );
}
