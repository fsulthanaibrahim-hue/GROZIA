'use client';

import { useEffect, useState } from 'react';
import { FileText, FileSpreadsheet } from 'lucide-react';
import { getJSON, inr } from '@/lib/billing';
import { Pnl, SeriesPoint, download, longDate, pct, todayIST } from '@/lib/accounts';
import { useCurrentUser } from '@/lib/user-context';
import { FOCUS, SECONDARY_BTN } from '@/components/billing';
import { BarChart, SERIES, ShareBars } from '@/components/charts';
import { CARD, DataNotes, ErrorBox, Panel, SMALL_INPUT, Skeleton, Stat } from '@/components/accounts-ui';
import { useClientPage } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';

type Period = 'daily' | 'weekly' | 'monthly' | 'custom';
type Report = {
  period: Period; title: string; date_from: string; date_to: string; breakdown_unit: 'day' | 'week' | 'month';
  summary: Pnl; breakdown: SeriesPoint[];
  payment_methods: { method: string; count: number; amount: number; share: number }[];
  expenses_by_category: { category: string; label: string; amount: number }[];
  cash: { days: number; verified_days: number; matched: number; shortage: number; excess: number; total_difference: number;
          unverified_dates_with_cash_sales: string[]; records: { date: string; status: string; expected: number; actual: number; difference: number; verified_by: string | null }[] };
  returns: {
    refunds: { number: string; date: string; bill: string; product: string; quantity: number; method: string | null; condition: string; amount: number }[];
    refund_total: number;
    cancelled: { number: string; date: string; bill: string; product: string; quantity: number; reason: string | null }[];
    pending_now: number;
  };
};

export default function ReportsPage() {
  const user = useCurrentUser();
  const canFixCosts = (user?.pages ?? []).includes('products') && user?.role !== 'Cashier';
  const [period, setPeriod] = useState<Period>('daily');
  const [date, setDate] = useState(todayIST());
  const [from, setFrom] = useState(todayIST());
  const [to, setTo] = useState(todayIST());
  const [report, setReport] = useState<Report | null>(null);
  // Both tables cover the chosen period only (bounded), so they are paged in the browser.
  const reportKey = `${report?.breakdown.length}|${report?.breakdown[0]?.key ?? ''}`;
  const breakdown = useClientPage(report?.breakdown, reportKey);
  const cashRows = useClientPage(report?.cash.records, reportKey);
  const refundRows = useClientPage(report?.returns.refunds, reportKey);
  const [error, setError] = useState('');
  const [exporting, setExporting] = useState<'pdf' | 'xlsx' | null>(null);

  const params = () => {
    const p = new URLSearchParams({ period });
    if (period === 'custom') { p.set('date_from', from); p.set('date_to', to); } else p.set('report_date', date);
    return p;
  };

  useEffect(() => {
    if (period === 'custom' && to < from) return;
    const ctrl = new AbortController();
    const p = new URLSearchParams({ period });
    if (period === 'custom') { p.set('date_from', from); p.set('date_to', to); } else p.set('report_date', date);
    getJSON<Report>(`/api/accounts/reports?${p}`, ctrl.signal)
      .then(r => { if (r) { setReport(r); setError(''); } })
      .catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [period, date, from, to]);

  const exportAs = async (format: 'pdf' | 'xlsx') => {
    setExporting(format);
    try {
      const p = params();
      p.set('format', format);
      await download(`/api/accounts/reports/export?${p}`, `grozia-report.${format}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Export failed.');
    } finally {
      setExporting(null);
    }
  };

  const s = report?.summary;
  const unit = report?.breakdown_unit === 'week' ? 'Week' : report?.breakdown_unit === 'month' ? 'Month' : 'Day';

  return (
    <div className="space-y-5">
      <div className={`${CARD} flex flex-wrap items-end justify-between gap-3 p-4`}>
        <div className="flex flex-wrap items-end gap-3">
          <div role="group" aria-label="Report type" className="inline-flex flex-wrap rounded-lg border border-[#17261F]/15 bg-white p-1">
            {(['daily', 'weekly', 'monthly', 'custom'] as const).map(p => (
              <button key={p} aria-pressed={period === p} onClick={() => setPeriod(p)}
                className={`rounded-md px-3 py-1.5 text-sm font-semibold capitalize ${FOCUS} ${period === p ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-[#F6F9F4]'}`}>{p}</button>
            ))}
          </div>
          {period === 'custom' ? (
            <>
              <label className="text-xs font-semibold text-[#17261F]/60">From<input type="date" value={from} max={todayIST()} onChange={e => e.target.value && setFrom(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`} /></label>
              <label className="text-xs font-semibold text-[#17261F]/60">To<input type="date" value={to} max={todayIST()} onChange={e => e.target.value && setTo(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`} /></label>
            </>
          ) : (
            <label className="text-xs font-semibold text-[#17261F]/60">{period === 'daily' ? 'Day' : period === 'weekly' ? 'Any day in the week' : 'Any day in the month'}
              <input type="date" value={date} max={todayIST()} onChange={e => e.target.value && setDate(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`} />
            </label>
          )}
        </div>
        <div className="flex gap-2">
          <button onClick={() => exportAs('pdf')} disabled={!report || exporting !== null} className={`${SECONDARY_BTN} px-3 py-2 text-sm`}><FileText size={16} /> {exporting === 'pdf' ? 'Preparing…' : 'PDF'}</button>
          <button onClick={() => exportAs('xlsx')} disabled={!report || exporting !== null} className={`${SECONDARY_BTN} px-3 py-2 text-sm`}><FileSpreadsheet size={16} /> {exporting === 'xlsx' ? 'Preparing…' : 'Excel'}</button>
        </div>
      </div>
      {period === 'custom' && to < from && <ErrorBox message="The end date is before the start date." />}
      {error && <ErrorBox message={error} />}

      {!report || !s ? <Skeleton rows={3} /> : (
        <>
          <div>
            <h2 className="font-display text-2xl font-extrabold">{report.title}</h2>
            <p className="text-sm text-[#17261F]/60">{report.date_from === report.date_to ? longDate(report.date_from) : `${longDate(report.date_from)} – ${longDate(report.date_to)}`}</p>
          </div>
          <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Total sales" value={inr(s.gross_sales)} hint={`${s.transactions} ${s.transactions === 1 ? 'bill' : 'bills'}`} />
            <Stat label="Net revenue" value={inr(s.net_revenue)} hint={`after ${inr(s.gst_collected)} GST`} />
            <Stat label="Cost of goods sold" value={inr(s.cogs)} hint={s.cogs_complete ? undefined : 'incomplete – see note'} />
            <Stat label="Gross profit" value={inr(s.gross_profit)} />
            <Stat label="Operating expenses" value={inr(s.operating_expenses)} />
            <Stat label={s.net_profit < 0 ? 'Net loss' : 'Net profit'} value={`${s.net_profit < 0 ? '−' : ''}${inr(Math.abs(s.net_profit))}`} tone={s.result === 'profit' ? 'good' : s.result === 'loss' ? 'bad' : undefined} />
            <Stat label="Profit margin" value={pct(s.profit_margin)} />
            <Stat label="Discounts / refunds" value={inr(s.discounts)} hint={`refunds ${inr(s.refunds)}`} />
          </dl>
          <DataNotes pnl={s} canFixCosts={canFixCosts} />

          {report.breakdown.length > 1 && (
            <Panel title={`${unit}-wise sales`}>
              <BarChart ariaLabel={`Gross sales per ${unit.toLowerCase()}`}
                groups={report.breakdown.map(b => ({ label: b.label, values: [b.gross_sales] }))}
                series={[{ name: 'Gross sales', color: SERIES[0] }]} format={inr} height={200} />
            </Panel>
          )}

          <Panel title={`${unit}-wise breakdown`}>
            <div className="-m-5"><div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-left text-sm tabular-nums">
                <thead>
                  <tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                    {[unit, 'Bills', 'Gross sales', 'Cash', 'Card', 'UPI', 'COGS', 'Expenses', 'Net profit'].map((h, i) => (
                      <th key={h} className={`px-4 py-2.5 font-medium ${i ? 'text-right' : ''}`}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {breakdown.pageRows.map(b => (
                    <tr key={b.key} className="border-b border-[#17261F]/8 last:border-b-0">
                      <td className="px-4 py-2.5 font-medium">{b.label}</td>
                      <td className="px-4 py-2.5 text-right">{b.transactions}</td>
                      <td className="px-4 py-2.5 text-right">{inr(b.gross_sales)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(b.cash_sales)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(b.card_sales)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(b.upi_sales)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(b.cogs)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(b.operating_expenses)}</td>
                      <td className={`px-4 py-2.5 text-right font-semibold ${b.net_profit < 0 ? 'text-[#9E2414]' : ''}`}>{b.net_profit < 0 ? '−' : ''}{inr(Math.abs(b.net_profit))}</td>
                    </tr>
                  ))}
                  <tr className="border-t-2 border-[#17261F] font-semibold">
                    <td className="px-4 py-2.5">Total</td>
                    <td className="px-4 py-2.5 text-right">{s.transactions}</td>
                    <td className="px-4 py-2.5 text-right">{inr(s.gross_sales)}</td>
                    <td className="px-4 py-2.5 text-right">{inr(s.cash_sales)}</td>
                    <td className="px-4 py-2.5 text-right">{inr(s.card_sales)}</td>
                    <td className="px-4 py-2.5 text-right">{inr(s.upi_sales)}</td>
                    <td className="px-4 py-2.5 text-right">{inr(s.cogs)}</td>
                    <td className="px-4 py-2.5 text-right">{inr(s.operating_expenses)}</td>
                    <td className={`px-4 py-2.5 text-right ${s.net_profit < 0 ? 'text-[#9E2414]' : ''}`}>{s.net_profit < 0 ? '−' : ''}{inr(Math.abs(s.net_profit))}</td>
                  </tr>
                </tbody>
              </table>
            </div>
            <Pagination page={breakdown.page} pages={breakdown.pages} onPage={breakdown.setPage} label="Periods" /></div>
          </Panel>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Payment methods">
              {s.transactions === 0 ? <p className="text-sm text-[#17261F]/60">No sales in this period.</p> : (
                <ShareBars format={inr} rows={report.payment_methods.map(p => ({ label: p.method, amount: p.amount, note: `${p.count} ${p.count === 1 ? 'bill' : 'bills'}` }))} />
              )}
            </Panel>
            <Panel title="Operating expenses">
              {report.expenses_by_category.length === 0 ? <p className="text-sm text-[#17261F]/60">No expenses recorded in this period.</p> : (
                <dl className="space-y-1.5 text-sm tabular-nums">
                  {report.expenses_by_category.map(e => <div key={e.category} className="flex justify-between"><dt>{e.label}</dt><dd>{inr(e.amount)}</dd></div>)}
                  <div className="flex justify-between border-t border-[#17261F]/12 pt-1.5 font-semibold"><dt>Total</dt><dd>{inr(s.operating_expenses)}</dd></div>
                </dl>
              )}
            </Panel>
          </div>

          <Panel title="Cash verification">
            <p className="text-sm">
              <b>{report.cash.verified_days}</b> of {report.cash.days} {report.cash.days === 1 ? 'day' : 'days'} verified · matched {report.cash.matched} · shortage {report.cash.shortage} · excess {report.cash.excess} ·
              total difference <b className="tabular-nums">{report.cash.total_difference > 0 ? '+' : report.cash.total_difference < 0 ? '−' : ''}{inr(Math.abs(report.cash.total_difference))}</b>
            </p>
            {report.cash.unverified_dates_with_cash_sales.length > 0 && (
              <p className="mt-2 text-sm text-[#6B3A0A]">Not verified despite cash sales: {report.cash.unverified_dates_with_cash_sales.map(d => longDate(d)).join(', ')}</p>
            )}
            {report.cash.records.length > 0 && (
              <div className="-mx-5 -mb-5 mt-4 border-t border-[#17261F]/10"><div className="overflow-x-auto">
                <table className="w-full min-w-[620px] text-left text-sm tabular-nums">
                  <thead><tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                    {['Date', 'Expected', 'Counted', 'Difference', 'Status', 'Verified by'].map((h, i) => <th key={h} className={`px-4 py-2.5 font-medium ${i >= 1 && i <= 3 ? 'text-right' : ''}`}>{h}</th>)}
                  </tr></thead>
                  <tbody>
                    {cashRows.pageRows.map(r => (
                      <tr key={r.date} className="border-b border-[#17261F]/8 last:border-b-0">
                        <td className="px-4 py-2.5">{longDate(r.date)}</td>
                        <td className="px-4 py-2.5 text-right">{inr(r.expected)}</td>
                        <td className="px-4 py-2.5 text-right">{inr(r.actual)}</td>
                        <td className="px-4 py-2.5 text-right font-semibold">{r.difference > 0 ? '+' : r.difference < 0 ? '−' : ''}{inr(Math.abs(r.difference))}</td>
                        <td className="px-4 py-2.5 capitalize">{r.status}</td>
                        <td className="px-4 py-2.5">{r.verified_by}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pagination page={cashRows.page} pages={cashRows.pages} onPage={cashRows.setPage} label="Verifications" /></div>
            )}
          </Panel>
          <Panel title="Returns and refunds">
            <p className="text-sm">
              <b>{report.returns.refunds.length}</b> refund{report.returns.refunds.length === 1 ? '' : 's'} paid · <b className="tabular-nums">{inr(report.returns.refund_total)}</b>
              {' '}· {report.returns.cancelled.length} cancelled (no refund){report.returns.pending_now > 0 && ` · ${report.returns.pending_now} still open now`}
            </p>
            {report.returns.refunds.length > 0 && (
              <div className="-mx-5 mt-4 border-t border-[#17261F]/10"><div className="overflow-x-auto">
                <table className="w-full min-w-[620px] text-left text-sm tabular-nums">
                  <thead><tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                    {['Return', 'Paid on', 'Bill', 'Product', 'Qty', 'Method', 'Amount'].map((h, i) => <th key={h} className={`px-4 py-2.5 font-medium ${i >= 4 && i !== 5 ? 'text-right' : ''}`}>{h}</th>)}
                  </tr></thead>
                  <tbody>
                    {refundRows.pageRows.map(r => (
                      <tr key={r.number} className="border-b border-[#17261F]/8 last:border-b-0">
                        <td className="px-4 py-2.5 font-semibold">{r.number}</td>
                        <td className="px-4 py-2.5">{longDate(r.date)}</td>
                        <td className="px-4 py-2.5">{r.bill}</td>
                        <td className="px-4 py-2.5">{r.product}{r.condition === 'damaged' && <span className="text-xs text-[#17261F]/55"> (damaged)</span>}</td>
                        <td className="px-4 py-2.5 text-right">{r.quantity}</td>
                        <td className="px-4 py-2.5 uppercase">{r.method}</td>
                        <td className="px-4 py-2.5 text-right font-semibold">{inr(r.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Pagination page={refundRows.page} pages={refundRows.pages} onPage={refundRows.setPage} label="Refunds" /></div>
            )}
            {report.returns.cancelled.length > 0 && (
              <ul className="mt-4 space-y-1 text-sm text-[#17261F]/75">
                {report.returns.cancelled.map(c => (
                  <li key={c.number}>{c.number} · {longDate(c.date)} · {c.quantity} × {c.product} (bill {c.bill}) cancelled: {c.reason}</li>
                ))}
              </ul>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
