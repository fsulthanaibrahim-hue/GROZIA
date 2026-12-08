'use client';

import { useState } from 'react';
import Link from 'next/link';
import { ArrowLeft, Download, Eye, FileClock, Printer, Search, ReceiptText } from 'lucide-react';
import { Bill, dateTime, downloadBillPdf, formatPhone, inr, paymentSummary } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { BillModal, FOCUS } from '@/components/billing';
import { usePaperSize } from '@/components/receipt';
import { canPrintBills } from '@/lib/permissions';
import { useCurrentUser } from '@/lib/user-context';
import { HeadingIcon, EmptyState } from '@/components/ui';

export default function BillingHistoryPage() {
  const [search, setSearch] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [returns, setReturns] = useState<'any' | 'with_returns' | 'without_returns'>('any');
  const [method, setMethod] = useState('');
  const [status, setStatus] = useState('');
  const canPrint = canPrintBills(useCurrentUser()?.role);
  const [actionError, setActionError] = useState('');
  const [open, setOpen] = useState<Bill | null>(null);
  const [pdfFor, setPdfFor] = useState<number | null>(null);
  const [paper] = usePaperSize();
  const term = useDebounced(search.trim(), 250);
  const badRange = !!from && !!to && from > to;
  const filters = { search: term, ...(from ? { date_from: from } : {}), ...(to ? { date_to: to } : {}), ...(method ? { payment_method: method } : {}), ...(status ? { status } : {}), returns };
  const list = usePagedList<Bill>(badRange ? 'invalid' : JSON.stringify(filters), (page, size) =>
    badRange ? null : `/api/bills?${new URLSearchParams({ ...filters, page: String(page), page_size: String(size) })}`);
  const filtered = !!(search || from || to || method || status || returns !== 'any');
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
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-6xl">
        <Link href="/billing" className={`mb-3 inline-flex items-center gap-1.5 py-1 text-sm font-semibold text-ink/70 hover:text-ink ${FOCUS}`}>
          <ArrowLeft size={16} /> Back to billing
        </Link>
        <header className="mb-6">
          <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
            <HeadingIcon icon={FileClock} />
            Billing history
          </h1>
          <p className="mt-1 text-ink/65">
            {canPrint ? 'Find any bill to view, reprint or download it. Reprints are marked as duplicates.' : 'Find any bill to view its items, payment, discounts and taxes. Bills are printed by cashiers.'}
          </p>
        </header>

        <div className="overflow-hidden rounded-lg border border-ink/15 bg-surface">
          <label className="flex items-center gap-3 border-b border-ink/15 px-4 py-3 focus-within:bg-mist">
            <Search size={18} className="text-ink/45" />
            <span className="sr-only">Search bills</span>
            <input
              autoFocus
              type="search"
              value={search}
              onChange={e => setSearch(e.target.value)}
              placeholder="Bill number (GZ-000123), phone number or customer name"
              className="w-full bg-transparent text-base outline-none placeholder:text-ink/45"
            />
          </label>
          <div className="flex flex-wrap items-end gap-3 border-b border-ink/15 px-4 py-3 text-sm">
            <label className="font-semibold text-ink/70">From
              <input type="date" value={from} max={to || undefined} onChange={e => setFrom(e.target.value)} className={`mt-1 block rounded-lg border border-ink/18 px-2.5 py-1.5 ${FOCUS}`} />
            </label>
            <label className="font-semibold text-ink/70">To
              <input type="date" value={to} min={from || undefined} onChange={e => setTo(e.target.value)} className={`mt-1 block rounded-lg border border-ink/18 px-2.5 py-1.5 ${FOCUS}`} />
            </label>
            <label className="font-semibold text-ink/70">Payment
              <select value={method} onChange={e => setMethod(e.target.value)} className={`mt-1 block rounded-lg border border-ink/18 bg-surface px-2.5 py-1.5 ${FOCUS}`}>
                <option value="">All methods</option>
                <option value="cash">Cash</option>
                <option value="upi">UPI</option>
                <option value="card">Card</option>
                <option value="split">Split</option>
              </select>
            </label>
            <label className="font-semibold text-ink/70">Status
              <select value={status} onChange={e => setStatus(e.target.value)} className={`mt-1 block rounded-lg border border-ink/18 bg-surface px-2.5 py-1.5 ${FOCUS}`}>
                <option value="">All bills</option>
                <option value="paid">Paid</option>
                <option value="cancelled">Cancelled</option>
              </select>
            </label>
            <label className="font-semibold text-ink/70">Returns
              <select value={returns} onChange={e => setReturns(e.target.value as typeof returns)} className={`mt-1 block rounded-lg border border-ink/18 bg-surface px-2.5 py-1.5 ${FOCUS}`}>
                <option value="any">All bills</option>
                <option value="with_returns">With returns</option>
                <option value="without_returns">Without returns</option>
              </select>
            </label>
            {(from || to || method || status || returns !== 'any') && (
              <button onClick={() => { setFrom(''); setTo(''); setMethod(''); setStatus(''); setReturns('any'); }} className={`rounded-md px-2.5 py-1.5 font-semibold text-ink/70 underline underline-offset-2 hover:text-ink ${FOCUS}`}>Clear filters</button>
            )}
            {badRange && <p role="alert" className="w-full text-sm text-danger-ink">The start date is after the end date.</p>}
          </div>

          {error && <p role="alert" className="m-4 rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}

          {bills === null && !error && <p className="px-4 py-12 text-center text-ink/60">Loading bills…</p>}

          {bills && bills.length > 0 && (
            <div className="overflow-x-auto">
              <table className="m-hide-2 m-hide-3 m-hide-4 m-hide-5 w-full text-left sm:min-w-[760px]">
                <thead>
                  <tr className="border-b border-ink/15 text-sm text-ink/60">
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
                    <tr key={b.id} className="border-b border-ink/10 last:border-b-0 hover:bg-mist">
                      <td className="whitespace-nowrap px-4 py-3 font-semibold tabular-nums">{b.bill_number}</td>
                      <td className="px-4 py-3 text-sm tabular-nums">{dateTime(b.created_at)}</td>
                      <td className="px-4 py-3">
                        <div className="font-medium">{b.customer?.name ?? '—'}</div>
                        <div className="text-xs tabular-nums text-ink/60">{formatPhone(b.customer?.phone ?? null)}</div>
                      </td>
                      <td className="px-4 py-3 text-right tabular-nums">{b.item_count}</td>
                      <td className="px-4 py-3 text-sm">
                        {paymentSummary(b)}{' '}
                        <span className={`rounded px-1.5 py-0.5 text-xs font-semibold capitalize ${b.payment_status === 'cancelled'
                          ? 'bg-danger-soft text-danger-strong' : 'bg-success/12 text-success-strong'}`}>{b.payment_status}</span>
                        {(b.returns ?? []).map(r => (
                          <Link key={r.id} href={`/returns/${r.id}`} className={`mt-1 block text-xs text-ink/70 underline-offset-2 hover:underline ${FOCUS}`}>
                            Return {r.quantity} × {r.product}: <b>{r.status_label}</b>
                          </Link>
                        ))}
                      </td>
                      <td className="font-display px-4 py-3 text-right text-base font-extrabold tabular-nums">{inr(b.total)}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap justify-end gap-2">
                          <button onClick={() => setOpen(b)} className={`flex items-center gap-1.5 rounded-lg border border-ink/18 px-3 py-1.5 text-sm font-semibold hover:bg-canvas ${FOCUS}`}>
                            {canPrint ? <><Printer size={15} /> View / reprint</> : <><Eye size={15} /> View</>}
                          </button>
                          {canPrint && b.payment_status !== 'cancelled' && <button
                            onClick={() => pdf(b)}
                            disabled={pdfFor === b.id}
                            aria-label={`Download ${b.bill_number} as PDF`}
                            className={`flex items-center gap-1.5 rounded-lg border border-ink/18 px-3 py-1.5 text-sm font-semibold hover:bg-canvas disabled:opacity-50 ${FOCUS}`}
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
            <EmptyState icon={ReceiptText} title={filtered ? 'No bills match these filters' : 'No bills yet'}
              text={filtered ? 'Check the bill number, phone or dates, or clear the filters.' : 'Completed bills appear here automatically.'} />
          )}

          {list.data && (
            <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Bills" />
          )}
        </div>
      </div>

      {open && <BillModal bill={open} reprint onClose={() => setOpen(null)} onChanged={() => list.reload()} />}
    </div>
  );
}
