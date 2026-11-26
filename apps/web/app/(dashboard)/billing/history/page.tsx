'use client';

import { useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, Download, Eye, FileClock, Printer, Search } from 'lucide-react';
import { Bill, PAYMENT_LABEL, dateTime, downloadBillPdf, formatPhone, inr } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { BillModal, FOCUS } from '@/components/billing';
import { usePaperSize } from '@/components/receipt';
import { canPrintBills } from '@/lib/permissions';
import { useCurrentUser } from '@/lib/user-context';

export default function BillingHistoryPage() {
  const [search, setSearch] = useState('');
  const canPrint = canPrintBills(useCurrentUser()?.role);
  const [actionError, setActionError] = useState('');
  const [open, setOpen] = useState<Bill | null>(null);
  const [pdfFor, setPdfFor] = useState<number | null>(null);
  const [paper] = usePaperSize();
  const term = useDebounced(search.trim(), 250);
  const list = usePagedList<Bill>(term, (page, size) =>
    `/api/bills?${new URLSearchParams({ search: term, page: String(page), page_size: String(size) })}`);
  const bills = list.items;
  const error = actionError || list.error;
  const setError = setActionError;

  const pdf = async (bill: Bill) => {
    setPdfFor(bill.id);
    setError('');
    try {
      await downloadBillPdf(bill, paper, true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not create the PDF.');
    } finally {
      setPdfFor(null);
    }
  };

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-6 text-[#17261F] sm:px-8 sm:py-8" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-6xl">
        <Link href="/billing" className={`mb-3 inline-flex items-center gap-1.5 py-1 text-sm font-semibold text-[#17261F]/70 hover:text-[#17261F] ${FOCUS}`}>
          <ArrowLeft size={16} /> Back to billing
        </Link>
        <header className="mb-6">
          <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight">
            <FileClock className="h-8 w-8 text-[#17261F]/40" strokeWidth={1.75} />
            Billing history
          </h1>
          <p className="mt-1 text-[#17261F]/65">
            {canPrint ? 'Find any bill to view, reprint or download it. Reprints are marked as duplicates.' : 'Find any bill to view its items, payment, discounts and taxes. Bills are printed by cashiers.'}
          </p>
        </header>

        <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
          <label className="flex items-center gap-3 border-b border-[#17261F]/15 px-4 py-3 focus-within:bg-[#F6F9F4]">
            <Search size={18} className="text-[#17261F]/45" />
            <span className="sr-only">Search bills</span>
            <input
              autoFocus
              type="search"
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Bill number (GZ-000123), phone number or customer name"
              className="w-full bg-transparent text-base outline-none placeholder:text-[#17261F]/45"
            />
          </label>

          {error && <p role="alert" className="m-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

          {bills === null && !error && <p className="px-4 py-12 text-center text-[#17261F]/60">Loading bills…</p>}

          {bills && bills.length > 0 && (
            <div className="overflow-x-auto">
              <table className="m-hide-2 m-hide-3 m-hide-4 m-hide-5 w-full text-left sm:min-w-[760px]">
                <thead>
                  <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                    <th className="px-4 py-3 font-medium">Bill</th>
                    <th className="px-4 py-3 font-medium">Date &amp; time</th>
                    <th className="px-4 py-3 font-medium">Customer</th>
                    <th className="px-4 py-3 text-right font-medium">Items</th>
                    <th className="px-4 py-3 font-medium">Payment</th>
                    <th className="px-4 py-3 text-right font-medium">Total</th>
                    <th className="px-4 py-3 text-right font-medium">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {bills.map(b => (
                    <tr key={b.id} className="border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]">
                      <td className="whitespace-nowrap px-4 py-3 font-semibold tabular-nums">{b.bill_number}</td>
                      <td className="px-4 py-3 text-sm tabular-nums">{dateTime(b.created_at)}</td>
                      <td className="px-4 py-3">
                        <div className="font-medium">{b.customer?.name ?? '—'}</div>
                        <div className="text-xs tabular-nums text-[#17261F]/60">{formatPhone(b.customer?.phone ?? null)}</div>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">{b.item_count}</td>
                      <td className="px-4 py-3 text-sm">
                        {PAYMENT_LABEL[b.payment_method]}{' '}
                        <span className="rounded bg-[#3E8E5A]/12 px-1.5 py-0.5 text-xs font-semibold capitalize text-[#25673D]">{b.payment_status}</span>
                      </td>
                      <td className="font-display px-4 py-3 text-right text-base font-extrabold tabular-nums">{inr(b.total)}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap justify-end gap-2">
                          <button onClick={() => setOpen(b)} className={`flex items-center gap-1.5 rounded-md border border-[#17261F]/25 px-3 py-1.5 text-sm font-semibold hover:bg-[#EAEFE7] ${FOCUS}`}>
                            {canPrint ? <><Printer size={15} /> View / reprint</> : <><Eye size={15} /> View</>}
                          </button>
                          {canPrint && <button
                            onClick={() => pdf(b)}
                            disabled={pdfFor === b.id}
                            aria-label={`Download ${b.bill_number} as PDF`}
                            className={`flex items-center gap-1.5 rounded-md border border-[#17261F]/25 px-3 py-1.5 text-sm font-semibold hover:bg-[#EAEFE7] disabled:opacity-50 ${FOCUS}`}
                          >
                            <Download size={15} /> {pdfFor === b.id ? '…' : 'PDF'}
                          </button>}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {bills && bills.length === 0 && (
            <div className="px-4 py-14 text-center">
              <p className="font-display text-xl font-semibold">{search ? `No bill matches “${search}”` : 'No bills yet'}</p>
              <p className="mt-1 text-sm text-[#17261F]/60">
                {search ? 'Check the bill number or phone, or search by name.' : 'Completed bills appear here automatically.'}
              </p>
            </div>
          )}

          {list.data && (
            <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Bills" />
          )}
        </div>
      </div>

      {open && <BillModal bill={open} reprint onClose={() => setOpen(null)} />}
    </div>
  );
}
