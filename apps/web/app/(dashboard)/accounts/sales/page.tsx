'use client';

import { Suspense, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { Search, CheckCircle2, AlertTriangle, Eye, Wallet } from 'lucide-react';
import { Bill, PAYMENT_LABEL, dateTime, formatPhone, getJSON, inr } from '@/lib/billing';
import { Pnl, dateParam, longDate, todayIST } from '@/lib/accounts';
import { BillModal, FOCUS } from '@/components/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { CARD, DateStepper, ErrorBox, SMALL_INPUT, Skeleton, Stat, StatGrid } from '@/components/accounts-ui';

type Txn = {
  id: number; bill_number: string; created_at: string; customer_name: string | null; customer_phone: string | null;
  payment_method: Bill['payment_method']; payment_status: string; payment_reference: string | null;
  subtotal: number; discount: number; tax: number; total: number; cashier: string;
};
type SalesExtra = {
  date_from: string; date_to: string; summary: Pnl; statuses: string[];
  verification: {
    id: number; status: 'matched' | 'shortage' | 'excess'; difference: number; expected_cash: number; actual_cash: number;
    verified_at: string; verified_by: string | null; corrected: boolean; figures_changed: boolean;
  } | null;
};

const VERIFIED_LABEL = { matched: 'Matched', shortage: 'Shortage', excess: 'Excess' } as const;

export default function DailySalesPage() {
  return <Suspense fallback={<Skeleton rows={3} />}><DailySales /></Suspense>;
}

function DailySales() {
  // The selected day (or range) lives in the address bar, so "Verify cash" -> back, a reload or a shared link
  // all return to the same day: ?date=YYYY-MM-DD, or ?from=…&to=… for a range.
  const params = useSearchParams();
  const router = useRouter();
  const [from, setFrom] = useState(() => dateParam(params.get('date')) ?? dateParam(params.get('from')) ?? todayIST());
  const [to, setTo] = useState(() => { const t = dateParam(params.get('to')); return t && t >= from ? t : from; });
  const [range, setRange] = useState(() => !params.get('date') && !!dateParam(params.get('to')) && dateParam(params.get('to'))! > from);
  useEffect(() => {
    const qs = range && to !== from ? `from=${from}&to=${to}` : `date=${from}`;
    router.replace(`/accounts/sales?${qs}`, { scroll: false });
  }, [from, to, range, router]);
  const [method, setMethod] = useState('');
  const [status, setStatus] = useState('');
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState<Bill | null>(null);
  const [openError, setOpenError] = useState('');

  // Date range, payment method, status and search are applied by the server before paging.
  const term = useDebounced(search.trim());
  const end = range ? to : from;
  const filters = `${from}|${end}|${method}|${status}|${term}`;
  const list = usePagedList<Txn, SalesExtra>(filters, (page, size) => {
    if (end < from) return null;
    const p = new URLSearchParams({ date_from: from, date_to: end, page: String(page), page_size: String(size) });
    if (method) p.set('payment_method', method);
    if (status) p.set('status', status);
    if (term) p.set('search', term);
    return `/api/accounts/sales?${p}`;
  });
  const data = list.data;
  const rows = list.items ?? [];
  const error = list.error;

  const view = async (id: number) => {
    setOpenError('');
    try {
      const b = await getJSON<Bill>(`/api/bills/${id}`);
      if (b) setOpen(b);
    } catch (e) {
      setOpenError(e instanceof Error ? e.message : 'Could not open the bill.');
    }
  };

  const s = data?.summary;
  const single = !range || from === to;

  return (
    <div className="space-y-5">
      {/* ---------- Filters ---------- */}
      <div className={`${CARD} flex flex-wrap items-end gap-3 p-4`}>
        <div>
          <p className="mb-1 text-xs font-semibold text-[#17261F]/60">{range ? 'From' : 'Date'}</p>
          <DateStepper value={from} onChange={d => { setFrom(d); if (!range) setTo(d); }} />
        </div>
        {range && (
          <label className="text-xs font-semibold text-[#17261F]/60">To
            <input type="date" value={to} min={from} max={todayIST()} onChange={e => e.target.value && setTo(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`} />
          </label>
        )}
        <label className="flex items-center gap-2 pb-2 text-sm">
          <input type="checkbox" checked={range} onChange={e => { setRange(e.target.checked); setTo(from); }} className="h-4 w-4 accent-[#17261F]" />
          Date range
        </label>
        <label className="text-xs font-semibold text-[#17261F]/60">Payment
          <select value={method} onChange={e => setMethod(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`}>
            <option value="">All methods</option>
            <option value="cash">Cash</option>
            <option value="card">Card</option>
            <option value="upi">UPI</option>
          </select>
        </label>
        <label className="text-xs font-semibold text-[#17261F]/60">Status
          <select value={status} onChange={e => setStatus(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`}>
            <option value="">All statuses</option>
            {(data?.statuses ?? []).map(st => <option key={st} value={st} className="capitalize">{st}</option>)}
          </select>
        </label>
        <label className="min-w-[200px] flex-1 text-xs font-semibold text-[#17261F]/60">Search
          <span className="mt-1 flex items-center gap-2 rounded-md border border-[#17261F]/20 bg-white px-3 py-2 focus-within:ring-2 focus-within:ring-[#F2B705]">
            <Search size={15} className="text-[#17261F]/45" />
            <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Invoice no., phone or name" className="w-full bg-transparent py-1 text-sm font-normal text-[#17261F] outline-none" />
          </span>
        </label>
      </div>
      {range && to < from && <ErrorBox message="The end date is before the start date." />}
      {error && <ErrorBox message={error} />}

      {!data ? <Skeleton rows={2} /> : s && (
        <>
          <StatGrid>
            <Stat label={single ? 'Total daily sales' : 'Total sales'} value={inr(s.gross_sales)} hint="incl. GST, after discounts" />
            <Stat label="Transactions" value={s.transactions} />
            <Stat label="Cash sales" value={inr(s.cash_sales)} hint={`${s.cash_count} ${s.cash_count === 1 ? 'bill' : 'bills'}`} />
            <Stat label="Card sales" value={inr(s.card_sales)} hint={`${s.card_count} ${s.card_count === 1 ? 'bill' : 'bills'}`} />
            <Stat label="UPI sales" value={inr(s.upi_sales)} hint={`${s.upi_count} ${s.upi_count === 1 ? 'bill' : 'bills'}`} />
            <Stat label="Total discounts" value={inr(s.discounts)} />
            <Stat label="Total refunds" value={inr(s.refunds)} hint="Approved returns, by the day paid" />
            <Stat label="GST collected" value={inr(s.gst_collected)} />
          </StatGrid>

          {single && <CashStatus date={from} v={data.verification} cashBills={s.cash_count} />}

          <section className={`${CARD} overflow-hidden`} aria-label="Transactions">
            <div className="flex items-center justify-between border-b border-[#17261F]/10 px-5 py-3.5">
              <h2 className="font-display text-lg font-semibold">Transactions</h2>
              <span className="text-sm text-[#17261F]/60">{data.total} {data.total === 1 ? 'bill' : 'bills'}</span>
            </div>
            {openError && <div className="p-4"><ErrorBox message={openError} /></div>}
            {rows.length === 0 ? (
              <div className="px-5 py-12 text-center">
                <p className="font-display text-lg font-semibold">No sales {search || method || status ? 'match these filters' : 'recorded for this period'}</p>
                <p className="mt-1 text-sm text-[#17261F]/60">Bills completed at the till appear here automatically.</p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="m-hide-2 m-hide-3 m-hide-5 m-hide-6 m-hide-7 m-hide-9 w-full text-left text-sm sm:min-w-[920px]">
                  <thead>
                    <tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                      <th className="px-4 py-2.5 font-medium">Invoice</th>
                      <th className="px-4 py-2.5 font-medium">Date &amp; time</th>
                      <th className="px-4 py-2.5 font-medium">Customer</th>
                      <th className="px-4 py-2.5 font-medium">Payment</th>
                      <th className="px-4 py-2.5 text-right font-medium">Amount</th>
                      <th className="px-4 py-2.5 text-right font-medium">Discount</th>
                      <th className="px-4 py-2.5 text-right font-medium">GST incl.</th>
                      <th className="px-4 py-2.5 text-right font-medium">Payable</th>
                      <th className="px-4 py-2.5 font-medium">Status</th>
                      <th className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map(t => (
                      <tr key={t.id} className="border-b border-[#17261F]/8 last:border-b-0 hover:bg-[#F6F9F4]">
                        <td className="whitespace-nowrap px-4 py-3 font-semibold tabular-nums">{t.bill_number}</td>
                        <td className="px-4 py-3 tabular-nums text-[#17261F]/80">{dateTime(t.created_at)}</td>
                        <td className="px-4 py-3">
                          <div className="font-medium">{t.customer_name ?? '—'}</div>
                          {t.customer_phone && <div className="text-xs tabular-nums text-[#17261F]/55">{formatPhone(t.customer_phone)}</div>}
                        </td>
                        <td className="px-4 py-3">{PAYMENT_LABEL[t.payment_method]}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{inr(t.subtotal)}</td>
                        <td className="px-4 py-3 text-right tabular-nums">{t.discount ? `−${inr(t.discount)}` : '—'}</td>
                        <td className="px-4 py-3 text-right tabular-nums text-[#17261F]/70">{inr(t.tax)}</td>
                        <td className="px-4 py-3 text-right font-semibold tabular-nums">{inr(t.total)}</td>
                        <td className="px-4 py-3"><span className="rounded bg-[#3E8E5A]/12 px-2 py-0.5 text-xs font-semibold capitalize text-[#25673D]">{t.payment_status}</span></td>
                        <td className="px-4 py-3 text-right">
                          <button onClick={() => view(t.id)} aria-label={`View bill ${t.bill_number}`} className={`inline-flex items-center gap-1 rounded-md border border-[#17261F]/20 px-2.5 py-1.5 text-xs font-semibold hover:bg-[#EAEFE7] ${FOCUS}`}>
                            <Eye size={13} /> <span className="hidden sm:inline">View</span>
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <Pagination page={list.page} pages={data.pages} onPage={list.setPage} busy={list.loading} label="Bills" />
          </section>
        </>
      )}

      {open && <BillModal bill={open} reprint onClose={() => setOpen(null)} />}
    </div>
  );
}

/** Cash verification state for the selected day, linking to the Cash Verification page for that same date. */
function CashStatus({ date, v, cashBills }: { date: string; v: SalesExtra['verification']; cashBills: number }) {
  const href = `/accounts/cash?date=${date}`;
  if (!v) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#D9822B]/40 bg-[#D9822B]/10 px-4 py-3 text-sm text-[#6B3A0A]">
        <p className="flex items-center gap-2">
          <AlertTriangle size={18} className="shrink-0" />
          <span>
            Cash for this day has not been verified.
            {cashBills === 0 && <span className="text-[#6B3A0A]/80"> No cash bills on {longDate(date)}; count the till if cash was paid in or out.</span>}
          </span>
        </p>
        <Link href={href} className={`shrink-0 py-1 font-semibold underline underline-offset-2 ${FOCUS}`}>Verify cash →</Link>
      </div>
    );
  }
  const diff = v.difference;
  return (
    <div className="rounded-lg border border-[#3E8E5A]/30 bg-[#3E8E5A]/10 px-4 py-3 text-sm text-[#1F5A34]">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <CheckCircle2 size={18} className="shrink-0" />
          <b>Cash Verified</b>
          <span className={`rounded px-2 py-0.5 text-xs font-semibold ${v.status === 'matched' ? 'bg-[#3E8E5A]/15' : v.status === 'shortage' ? 'bg-[#C8321E]/12 text-[#9E2414]' : 'bg-[#2a78d6]/12 text-[#1c4f8f]'}`}>
            {VERIFIED_LABEL[v.status]}{diff !== 0 && ` ${diff > 0 ? '+' : '−'}${inr(Math.abs(diff))}`}
          </span>
          <span className="flex items-center gap-1 tabular-nums"><Wallet size={14} /> Counted {inr(v.actual_cash)} of {inr(v.expected_cash)} expected</span>
          <span className="text-[#1F5A34]/75">· {v.corrected ? 'Corrected' : 'Verified'} by {v.verified_by ?? '—'}, {dateTime(v.verified_at)}</span>
        </p>
        <Link href={href} className={`shrink-0 py-1 font-semibold underline underline-offset-2 ${FOCUS}`}>View verification →</Link>
      </div>
      {v.figures_changed && (
        <p className="mt-2 flex items-center gap-2 border-t border-[#3E8E5A]/20 pt-2 text-[#6B3A0A]">
          <AlertTriangle size={15} className="shrink-0" /> Cash bills or cash entries for this day changed after the count. The Owner can correct the verification.
        </p>
      )}
    </div>
  );
}
