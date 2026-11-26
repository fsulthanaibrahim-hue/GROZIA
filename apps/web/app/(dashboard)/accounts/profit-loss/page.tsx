'use client';

import { useEffect, useState } from 'react';
import { TrendingUp, TrendingDown, Minus } from 'lucide-react';
import { getJSON, inr } from '@/lib/billing';
import { EXPENSE_CATEGORIES, Pnl, SeriesPoint, pct } from '@/lib/accounts';
import { useCurrentUser } from '@/lib/user-context';
import { FOCUS } from '@/components/billing';
import { BarChart, LOSS, PROFIT, SERIES } from '@/components/charts';
import { CARD, DataNotes, ErrorBox, Panel, Range, RangePicker, Skeleton, rangeFor } from '@/components/accounts-ui';
import { useClientPage } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';

type PnlResponse = { date_from: string; date_to: string; group: string; totals: Pnl; series: SeriesPoint[]; products_without_cost: { id: number; name: string }[] };
type Group = 'day' | 'week' | 'month';

export default function ProfitLossPage() {
  const user = useCurrentUser();
  const canFixCosts = (user?.pages ?? []).includes('products') && user?.role !== 'Cashier';
  const [range, setRange] = useState<Range>(rangeFor('month'));
  const [group, setGroup] = useState<Group>('day');
  const [data, setData] = useState<PnlResponse | null>(null);
  // The breakdown is computed for the whole period (at most ~1 year of rows); it is paged in the browser.
  const breakdown = useClientPage(data?.series, `${data?.series.length}|${data?.series[0]?.key ?? ''}|${data?.group ?? ''}`);
  const [error, setError] = useState('');
  const [reload, setReload] = useState(0);

  useEffect(() => {
    if (range.to < range.from) return;
    const ctrl = new AbortController();
    getJSON<PnlResponse>(`/api/accounts/pnl?date_from=${range.from}&date_to=${range.to}&group=${group}`, ctrl.signal)
      .then(r => {
        if (r) {
          setData(r);
          setError('');
        }
      })
      .catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [range, group, reload]);

  const t = data?.totals;
  const resultTone = t?.result === 'profit' ? 'good' : t?.result === 'loss' ? 'bad' : undefined;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <RangePicker value={range} onChange={setRange} />
        <label className="flex items-center gap-2 text-sm">Group by
          <select value={group} onChange={e => setGroup(e.target.value as Group)} className={`rounded-md border border-[#17261F]/20 bg-white px-3 py-2 ${FOCUS}`}>
            <option value="day">Day</option>
            <option value="week">Week</option>
            <option value="month">Month</option>
          </select>
        </label>
      </div>

      {error && <ErrorBox message={error} onRetry={() => setReload(n => n + 1)} />}
      {!data || !t ? <Skeleton rows={3} /> : (
        <>
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
            {/* ---------- Result ---------- */}
            <section className={`${CARD} p-6 ${t.result === 'loss' ? 'border-l-4 border-l-[#C8321E]' : t.result === 'profit' ? 'border-l-4 border-l-[#3E8E5A]' : ''}`}>
              <p className="flex items-center gap-2 text-sm font-semibold">
                {t.result === 'profit' ? <TrendingUp size={18} className="text-[#25673D]" /> : t.result === 'loss' ? <TrendingDown size={18} className="text-[#C8321E]" /> : <Minus size={18} />}
                <span className={resultTone === 'good' ? 'text-[#1F5A34]' : resultTone === 'bad' ? 'text-[#9E2414]' : ''}>
                  {t.result === 'profit' ? 'Net profit' : t.result === 'loss' ? 'Net loss' : 'Break-even'}
                </span>
              </p>
              <p className={`font-display mt-1 text-4xl font-extrabold tabular-nums sm:text-5xl ${resultTone === 'bad' ? 'text-[#9E2414]' : ''}`}>
                {t.net_profit < 0 ? '−' : ''}{inr(Math.abs(t.net_profit))}
              </p>
              <p className="mt-1 text-sm text-[#17261F]/65">
                Profit margin <b className="text-[#17261F]">{pct(t.profit_margin)}</b>
                {t.profit_margin === null && ' (no revenue in this period)'} · {t.transactions} {t.transactions === 1 ? 'bill' : 'bills'}
              </p>
              <div className="mt-4"><DataNotes pnl={t} canFixCosts={canFixCosts} /></div>
            </section>

            {/* ---------- Statement ---------- */}
            <section className={`${CARD} p-6`} aria-label="Profit and loss statement">
              <h2 className="font-display mb-3 text-lg font-semibold">Statement</h2>
              <dl className="space-y-1.5 text-sm tabular-nums">
                {([
                  ['Gross sales', t.gross_sales, ''],
                  ['Less refunds', -t.refunds, 'sub'],
                  ['Less GST collected', -t.gst_collected, 'sub'],
                  ['Net revenue', t.net_revenue, 'total'],
                  ['Less cost of goods sold', -t.cogs, 'sub'],
                  ['Gross profit', t.gross_profit, 'total'],
                  ['Less operating expenses', -t.operating_expenses, 'sub'],
                  ['Net profit / loss', t.net_profit, 'grand'],
                ] as const).map(([label, v, kind]) => (
                  <div key={label} className={`flex justify-between gap-4 ${kind === 'total' ? 'border-t border-[#17261F]/12 pt-1.5 font-semibold' : ''} ${kind === 'grand' ? 'border-t-2 border-[#17261F] pt-2 text-base font-extrabold' : ''}`}>
                    <dt className={kind === 'sub' ? 'pl-3 text-[#17261F]/65' : ''}>{label}</dt>
                    <dd className={v < 0 && kind === 'grand' ? 'text-[#9E2414]' : ''}>{v < 0 ? '−' : ''}{inr(Math.abs(v))}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-3 text-xs text-[#17261F]/55">Discounts already reduce gross sales: {inr(t.discounts)} given in this period.</p>
            </section>
          </div>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Revenue and costs">
              <BarChart
                ariaLabel="Net revenue, cost of goods sold and operating expenses per period"
                groups={data.series.map(p => ({ label: p.label, values: [p.net_revenue, p.cogs, p.operating_expenses] }))}
                series={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Cost of goods sold', color: SERIES[1] }, { name: 'Operating expenses', color: SERIES[2] }]}
                format={inr}
              />
            </Panel>
            <Panel title="Net profit">
              <BarChart
                ariaLabel="Net profit or loss per period"
                groups={data.series.map(p => ({ label: p.label, values: [p.net_profit] }))}
                series={[{ name: 'Net profit', color: PROFIT }]}
                colorFor={v => (v < 0 ? LOSS : PROFIT)}
                legend={[{ name: 'Profit', color: PROFIT }, { name: 'Loss', color: LOSS }]}
                format={v => `${v < 0 ? '−' : ''}${inr(Math.abs(v))}`}
              />
            </Panel>
          </div>

          <Panel title={`Breakdown by ${data.group}`}>
            <div className="-m-5"><div className="overflow-x-auto">
              <table className="w-full min-w-[760px] text-left text-sm tabular-nums">
                <thead>
                  <tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                    {['Period', 'Bills', 'Gross sales', 'GST', 'Net revenue', 'COGS', 'Gross profit', 'Expenses', 'Net profit', 'Margin'].map((h, i) => (
                      <th key={h} className={`px-4 py-2.5 font-medium ${i ? 'text-right' : ''}`}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {breakdown.pageRows.map(p => (
                    <tr key={p.key} className="border-b border-[#17261F]/8 last:border-b-0">
                      <td className="px-4 py-2.5 font-medium">{p.label}</td>
                      <td className="px-4 py-2.5 text-right">{p.transactions}</td>
                      <td className="px-4 py-2.5 text-right">{inr(p.gross_sales)}</td>
                      <td className="px-4 py-2.5 text-right text-[#17261F]/65">{inr(p.gst_collected)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(p.net_revenue)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(p.cogs)}{!p.cogs_complete && <span title="Some lines had no purchase cost" className="ml-1 text-[#B45309]">*</span>}</td>
                      <td className="px-4 py-2.5 text-right">{inr(p.gross_profit)}</td>
                      <td className="px-4 py-2.5 text-right">{inr(p.operating_expenses)}</td>
                      <td className={`px-4 py-2.5 text-right font-semibold ${p.net_profit < 0 ? 'text-[#9E2414]' : ''}`}>{p.net_profit < 0 ? '−' : ''}{inr(Math.abs(p.net_profit))}</td>
                      <td className="px-4 py-2.5 text-right">{pct(p.profit_margin)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={breakdown.page} pages={breakdown.pages} onPage={breakdown.setPage} label="Periods" /></div>
          </Panel>

          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Operating expenses by category">
              {Object.keys(t.expenses_by_category).length === 0 ? (
                <p className="text-sm text-[#17261F]/60">No expenses recorded in this period. Add them under <b>Expenses</b>.</p>
              ) : (
                <dl className="space-y-1.5 text-sm tabular-nums">
                  {Object.entries(t.expenses_by_category).map(([k, v]) => (
                    <div key={k} className="flex justify-between"><dt>{EXPENSE_CATEGORIES[k] ?? k}</dt><dd>{inr(v)}</dd></div>
                  ))}
                  <div className="flex justify-between border-t border-[#17261F]/12 pt-1.5 font-semibold"><dt>Total</dt><dd>{inr(t.operating_expenses)}</dd></div>
                </dl>
              )}
            </Panel>
            <Panel title="Products without a purchase cost">
              {data.products_without_cost.length === 0 ? (
                <p className="text-sm text-[#17261F]/60">Every product on sale has a purchase cost, so new sales are fully costed.</p>
              ) : (
                <>
                  <p className="mb-2 text-sm text-[#17261F]/65">Sales of these products can&rsquo;t be costed until a purchase cost is set{canFixCosts ? ' in Inventory' : ''}:</p>
                  <ul className="flex flex-wrap gap-2">
                    {data.products_without_cost.map(p => <li key={p.id} className="rounded-full bg-[#D9822B]/12 px-3 py-1 text-sm text-[#6B3A0A]">{p.name}</li>)}
                  </ul>
                </>
              )}
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
