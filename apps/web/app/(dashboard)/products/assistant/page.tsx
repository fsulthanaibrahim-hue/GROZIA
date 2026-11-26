'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { AlertTriangle, Info, Sparkles, TrendingDown, TrendingUp, Minus } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { dateOnly, fetchShared } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { FOCUS } from '@/components/billing';
import { CARD, ErrorBox, Skeleton, SMALL_INPUT, Stat } from '@/components/accounts-ui';
import { AssistantChat } from '@/components/assistant-chat';
import { ASSISTANT_API, ASSISTANT_FOOTNOTE, ASSISTANT_GREETING, ASSISTANT_PLACEHOLDER } from '@/lib/assistant';
import { InventoryTabs } from '@/components/inventory-ui';
import {
  CONFIDENCE, Confidence, ForecastRow, Overview, RISK, ReorderRow, Risk, SLOW_FLAG, SlowRow, StockoutRow, TREND_LABEL, Trend,
  WINDOWS, Window, units,
} from '@/lib/inventory';

/**
 * AI Inventory Assistant (Inventory > AI Inventory Assistant). Every figure is calculated by GROZIA from the database
 * (services/api/inventory_data.py); Claude only explains them in the Q&A. Advisory only: nothing here changes stock -
 * stock is recorded on the Products tab by the Owner or Store Manager.
 */
export default function InventoryAssistantPage() {
  const user = useCurrentUser();
  const allowed = !!user && user.role !== 'Cashier';
  const [windowDays, setWindowDays] = useState<Window>(30);
  const [category, setCategory] = useState('');
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);

  const query = (extra: Record<string, string> = {}) =>
    new URLSearchParams({ window_days: String(windowDays), ...(category ? { category } : {}), ...extra }).toString();
  const filterKey = `${windowDays}|${category}|${tick}`;

  useEffect(() => {
    if (!allowed) return;
    const ctrl = new AbortController();
    fetchShared(`/api/inventory/insights?${new URLSearchParams({ window_days: String(windowDays), ...(category ? { category } : {}) })}`, ctrl.signal)
      .then(r => {
        if (!r.ok) throw new Error(r.error || 'Could not load the inventory figures.');
        setOverview(r.data as Overview);
        setError('');
      })
      .catch(e => { if ((e as Error).name !== 'AbortError') setError((e as Error).message); });
    return () => ctrl.abort();
  }, [allowed, windowDays, category, tick]);

  if (user && !allowed) {
    return (
      <Shell>
        <p className={`${CARD} px-5 py-8 text-center text-[#17261F]/70`}>The AI Inventory Assistant is available to the Owner and Store Manager.</p>
      </Shell>
    );
  }

  const h = overview?.health;
  return (
    <Shell>
      <header className="mb-6">
        <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
          <Sparkles className="h-8 w-8 text-[#B8860B]" strokeWidth={1.75} /> AI Inventory Assistant
        </h1>
        <p className="mt-2 max-w-3xl text-[#17261F]/65">
          Stock health, stock-out predictions, reorder suggestions and demand forecasts, calculated from GROZIA&rsquo;s own stock and sales records.
          Suggestions are advice only: stock changes only when someone records it on the <Link href="/products" className="font-semibold underline underline-offset-2">Products</Link> tab.
        </p>
      </header>

      <div className="mb-5 flex flex-wrap items-end gap-3">
        <div>
          <p className="mb-1 text-xs font-semibold text-[#17261F]/70" id="window-label">Analysis period</p>
          <div role="radiogroup" aria-labelledby="window-label" className="inline-flex rounded-md border border-[#17261F]/20 bg-white p-0.5">
            {WINDOWS.map(w => (
              <button key={w} role="radio" aria-checked={windowDays === w} onClick={() => setWindowDays(w)}
                className={`min-h-[36px] rounded px-3 text-sm font-semibold ${FOCUS} ${windowDays === w ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-[#EAEFE7]'}`}>
                {w} days
              </button>
            ))}
          </div>
        </div>
        <label className="text-xs font-semibold text-[#17261F]/70">Category
          <select value={category} onChange={e => setCategory(e.target.value)} className={`mt-1 block min-w-[160px] ${SMALL_INPUT}`}>
            <option value="">All categories</option>
            {(overview?.categories ?? []).map(c => <option key={c}>{c}</option>)}
          </select>
        </label>
        {h && <p className="pb-2 text-xs text-[#17261F]/55">{dateOnly(h.date_from)} – {dateOnly(h.date_to)}</p>}
      </div>

      {error && <div className="mb-5"><ErrorBox message={error} onRetry={() => setTick(t => t + 1)} /></div>}

      <section aria-labelledby="health-h" className="mb-6">
        <h2 id="health-h" className="sr-only">Stock health</h2>
        {h ? (
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
            <Stat label="Products on sale" value={h.total_products} />
            <Stat label="Low stock" value={h.low_stock} tone={h.low_stock ? 'bad' : undefined} />
            <Stat label="Out of stock" value={h.out_of_stock} tone={h.out_of_stock ? 'bad' : undefined} />
            <Stat label="Sufficient" value={h.sufficient} tone={h.sufficient ? 'good' : undefined} />
            <Stat label="Excess stock" value={h.excess} />
            <Stat label="Not counted" value={h.not_recorded} hint={h.not_recorded ? 'Stock unknown' : undefined} />
            <Stat label="Declining demand" value={h.declining_demand} />
          </dl>
        ) : !error && <Skeleton rows={1} h="h-24" />}
      </section>

      {overview && <Notes overview={overview} />}

      <div className="space-y-6">
        <StockoutSection filterKey={filterKey} query={query} />
        <ReorderSection filterKey={filterKey} query={query} />
        <SlowSection filterKey={filterKey} query={query} />
        <ForecastSection filterKey={filterKey} query={query} totals={overview?.forecast_totals} />
        <section aria-labelledby="inventory-chat-title">
          <h2 id="inventory-chat-title" className="font-display mb-1 flex items-center gap-2 text-xl font-semibold">
            <Sparkles size={20} className="text-[#B38600]" aria-hidden="true" /> Chat with the AI Assistant
          </h2>
          <p className="mb-3 text-sm text-[#17261F]/65">
            Ask about stock, reorders, sales and demand. Answers come from the same GROZIA records as the figures above; the
            assistant explains them and never changes stock. Your conversations are saved and private to you.
          </p>
          <AssistantChat api={ASSISTANT_API} infoPath={`${ASSISTANT_API}/info`} page="inventory" title="GROZIA AI Assistant"
            fallbackGreeting={ASSISTANT_GREETING} placeholder={ASSISTANT_PLACEHOLDER} footnote={ASSISTANT_FOOTNOTE} />
        </section>
      </div>
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  const user = useCurrentUser();
  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-6xl">
        <InventoryTabs showAssistant={!!user && user.role !== 'Cashier'} />
        {children}
      </div>
    </div>
  );
}

function Notes({ overview }: { overview: Overview }) {
  return (
    <div className="mb-6 space-y-2">
      {overview.data_notes.length > 0 && (
        <div className="rounded-lg border border-[#F2B705]/50 bg-[#F2B705]/10 px-4 py-3 text-sm">
          <p className="mb-1 flex items-center gap-2 font-semibold"><AlertTriangle size={15} className="text-[#B8860B]" /> What these figures cannot show yet</p>
          <ul className="list-disc space-y-0.5 pl-5 text-[#17261F]/80">{overview.data_notes.map(n => <li key={n}>{n}</li>)}</ul>
        </div>
      )}
      <details className="rounded-lg border border-[#17261F]/10 bg-white/60 px-4 py-2 text-sm">
        <summary className={`flex cursor-pointer items-center gap-2 py-1 font-semibold ${FOCUS}`}><Info size={15} /> How these figures are calculated</summary>
        <dl className="mt-2 grid gap-x-6 gap-y-1.5 pb-2 sm:grid-cols-2">
          {Object.entries(overview.method).map(([k, v]) => (
            <div key={k}><dt className="text-xs font-semibold capitalize text-[#17261F]/60">{k.replace(/_/g, ' ')}</dt><dd className="text-[#17261F]/80">{v}</dd></div>
          ))}
        </dl>
      </details>
    </div>
  );
}

/* ------------------------------------------------------------------ building blocks */

type SectionProps = { filterKey: string; query: (extra?: Record<string, string>) => string };

function Section({ title, subtitle, action, children }: { title: string; subtitle?: string; action?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className={CARD}>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#17261F]/10 px-5 py-3.5">
        <div>
          <h2 className="font-display text-lg font-semibold">{title}</h2>
          {subtitle && <p className="text-xs text-[#17261F]/60">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function Chips<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map(([k, l]) => (
        <button key={k} role="radio" aria-checked={value === k} onClick={() => onChange(k)}
          className={`min-h-[32px] rounded-full border px-3 text-xs font-semibold ${FOCUS} ${value === k ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/20 bg-white text-[#17261F]/75 hover:border-[#17261F]/45'}`}>
          {l}
        </button>
      ))}
    </div>
  );
}

function Table<T>({ list, empty, head, row, hide, label }: {
  list: ReturnType<typeof usePagedList<T>>; empty: string; head: string[]; row: (r: T) => React.ReactNode; hide: string; label: string;
}) {
  if (list.error) return <div className="p-4"><ErrorBox message={list.error} onRetry={list.reload} /></div>;
  if (list.items === null) return <div className="p-4"><Skeleton rows={3} h="h-10" /></div>;
  if (list.items.length === 0) return <p className="px-5 py-10 text-center text-sm text-[#17261F]/60">{empty}</p>;
  return (
    <>
      <div className="overflow-x-auto">
        <table className={`${hide} w-full text-left text-sm sm:min-w-[760px]`}>
          <thead><tr className="border-b border-[#17261F]/10 text-xs text-[#17261F]/60">{head.map(h => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
          <tbody>{list.items.map(row)}</tbody>
        </table>
      </div>
      {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label={label} />}
    </>
  );
}

const TR = 'border-b border-[#17261F]/8 align-top last:border-b-0';
const TD = 'px-4 py-3';

function RiskBadge({ risk }: { risk: Risk | null }) {
  if (!risk) return <span className="text-xs text-[#17261F]/50">—</span>;
  return <span className={`inline-block rounded px-2 py-0.5 text-xs font-semibold ${RISK[risk].className}`}>{RISK[risk].label}</span>;
}

function Conf({ c }: { c: Confidence }) {
  return <span className={`text-xs ${c === 'insufficient' ? 'text-[#9E2414]' : 'text-[#17261F]/70'}`}>{CONFIDENCE[c]}</span>;
}

function Name({ r }: { r: { name: string; category: string } }) {
  return <><div className="font-semibold">{r.name}</div><div className="text-xs text-[#17261F]/55">{r.category}</div></>;
}

/* ------------------------------------------------------------------ B. low-stock prediction */

function StockoutSection({ filterKey, query }: SectionProps) {
  const [risk, setRisk] = useState<'at_risk' | Risk | 'all'>('at_risk');
  const list = usePagedList<StockoutRow>(`${filterKey}|${risk}`, (page, size) =>
    `/api/inventory/insights/stockout?${query({ page: String(page), page_size: String(size), ...(risk !== 'all' ? { risk } : {}) })}`);
  return (
    <Section title="Low-stock prediction" subtitle="When counted products will run out at their current rate of sale"
      action={<Chips label="Risk" value={risk} onChange={setRisk}
        options={[['at_risk', 'At risk'], ['critical', 'Critical'], ['high', 'High'], ['medium', 'Medium'], ['low', 'Low'], ['all', 'All counted']]} />}>
      <Table list={list} label="Stock-out predictions" hide="m-hide-3 m-hide-5 m-hide-7"
        empty={risk === 'at_risk' ? 'No counted product is at risk of running out.' : 'No products match this filter.'}
        head={['Product', 'Stock', 'Avg sold / day', 'Days left', 'Runs out', 'Risk', 'Why']}
        row={r => (
          <tr key={r.product_id} className={TR}>
            <td className={TD}><Name r={r} /></td>
            <td className={`${TD} tabular-nums`}>{units(r.stock, 0)}</td>
            <td className={`${TD} tabular-nums`}>{units(r.average_daily_sales)}</td>
            <td className={`${TD} tabular-nums`}>{units(r.days_until_stockout)}</td>
            <td className={`${TD} whitespace-nowrap`}>{r.stockout_date ? dateOnly(r.stockout_date) : '—'}</td>
            <td className={TD}><RiskBadge risk={r.risk} /></td>
            <td className={`${TD} max-w-[300px] text-xs text-[#17261F]/75`}>{r.reason}</td>
          </tr>
        )} />
    </Section>
  );
}

/* ------------------------------------------------------------------ C. reorder suggestions */

function ReorderSection({ filterKey, query }: SectionProps) {
  const list = usePagedList<ReorderRow>(filterKey, (page, size) =>
    `/api/inventory/insights/reorder?${query({ page: String(page), page_size: String(size) })}`);
  return (
    <Section title="Reorder suggestions" subtitle="Advisory: record goods received on the Products tab when they arrive">
      <Table list={list} label="Reorder suggestions" hide="m-hide-3 m-hide-5 m-hide-6"
        empty="Nothing needs reordering: every counted product is above its reorder point."
        head={['Product', 'Stock', 'Avg demand / day', 'Suggested order', 'Covers after order', 'Confidence', 'Reason']}
        row={r => (
          <tr key={r.product_id} className={TR}>
            <td className={TD}><Name r={r} /></td>
            <td className={`${TD} tabular-nums`}>{units(r.stock, 0)}</td>
            <td className={`${TD} tabular-nums`}>{units(r.average_daily_demand)}</td>
            <td className={TD}>
              {r.suggested_quantity !== null
                ? <span className="font-display text-base font-extrabold tabular-nums">{r.suggested_quantity.toLocaleString('en-IN')}</span>
                : <span className="rounded bg-slate-100 px-1.5 py-0.5 text-xs font-semibold text-slate-700">Incomplete</span>}
            </td>
            <td className={`${TD} tabular-nums`}>{r.coverage_after_days !== null ? `${units(r.coverage_after_days)} days` : '—'}</td>
            <td className={TD}><Conf c={r.confidence} /></td>
            <td className={`${TD} max-w-[340px] text-xs text-[#17261F]/75`}>
              {r.reason}
              {r.assumptions.map(a => <span key={a} className="mt-1 block font-semibold text-[#6B4E00]">{a}</span>)}
            </td>
          </tr>
        )} />
    </Section>
  );
}

/* ------------------------------------------------------------------ D. slow-moving and excess */

function SlowSection({ filterKey, query }: SectionProps) {
  const list = usePagedList<SlowRow, { too_new_to_judge: number; min_days: number }>(filterKey, (page, size) =>
    `/api/inventory/insights/slow-moving?${query({ page: String(page), page_size: String(size) })}`);
  const tooNew = list.data?.too_new_to_judge ?? 0;
  return (
    <Section title="Slow-moving and excess stock"
      subtitle={tooNew ? `${tooNew} product(s) are too new (or have too little history) to judge and are not listed` : 'Products with little or no recent sales, or more stock than they sell'}>
      <Table list={list} label="Slow-moving products" hide="m-hide-3 m-hide-4 m-hide-5"
        empty="No slow-moving or excess stock found."
        head={['Product', 'Stock', 'Sold in period', 'Last sold', 'Flags', 'Why']}
        row={r => (
          <tr key={r.product_id} className={TR}>
            <td className={TD}><Name r={r} /></td>
            <td className={`${TD} tabular-nums`}>{units(r.stock, 0)}</td>
            <td className={`${TD} tabular-nums`}>{r.units_sold} <span className="text-xs text-[#17261F]/55">in {r.analysis_days} days</span></td>
            <td className={`${TD} whitespace-nowrap`}>{r.last_sold ? dateOnly(r.last_sold) : 'Never'}</td>
            <td className={TD}>
              <div className="flex flex-wrap gap-1">
                {r.flags.map(f => (
                  <span key={f} className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${f === 'dead_stock_risk' ? 'bg-[#C8321E]/12 text-[#9E2414]' : 'bg-[#F2B705]/25 text-[#6B4E00]'}`}>{SLOW_FLAG[f]}</span>
                ))}
              </div>
            </td>
            <td className={`${TD} max-w-[320px] text-xs text-[#17261F]/75`}>{r.reason}</td>
          </tr>
        )} />
    </Section>
  );
}

/* ------------------------------------------------------------------ E. demand forecast */

const TREND_ICON: Record<Trend, React.ReactNode> = {
  increasing: <TrendingUp size={14} className="text-[#0E6B48]" />, decreasing: <TrendingDown size={14} className="text-[#9E2414]" />,
  stable: <Minus size={14} className="text-[#17261F]/55" />, insufficient: null,
};

function ForecastSection({ filterKey, query, totals }: SectionProps & { totals?: Overview['forecast_totals'] }) {
  const [trend, setTrend] = useState<Trend | 'all'>('all');
  const list = usePagedList<ForecastRow>(`${filterKey}|${trend}`, (page, size) =>
    `/api/inventory/insights/forecast?${query({ page: String(page), page_size: String(size), ...(trend !== 'all' ? { trend } : {}) })}`);
  return (
    <Section title="Demand forecast" subtitle="Expected units sold, from each product's own sales history"
      action={<Chips label="Trend" value={trend} onChange={setTrend}
        options={[['all', 'All'], ['increasing', 'Increasing'], ['stable', 'Stable'], ['decreasing', 'Decreasing'], ['insufficient', 'Not enough data']]} />}>
      {totals && (
        <dl className="grid grid-cols-2 gap-3 border-b border-[#17261F]/10 p-4 sm:grid-cols-5">
          <Stat label="Next 7 days" value={totals.products_forecast ? `${units(totals.units_next_7_days)} units` : '—'} />
          <Stat label="Next 30 days" value={totals.products_forecast ? `${units(totals.units_next_30_days)} units` : '—'}
            hint={totals.products_unavailable ? `${totals.products_unavailable} product(s) without a forecast` : undefined} />
          <Stat label="Increasing" value={totals.increasing} />
          <Stat label="Stable" value={totals.stable} />
          <Stat label="Decreasing" value={totals.decreasing} />
        </dl>
      )}
      {totals && totals.products_forecast === 0 && (
        <p className="border-b border-[#17261F]/10 px-5 py-3 text-sm text-[#17261F]/70">
          Forecasting is not available yet: no product has at least 7 days of sales history. GROZIA will not guess.
        </p>
      )}
      <Table list={list} label="Demand forecast" hide="m-hide-2 m-hide-4 m-hide-6"
        empty="No products match this filter."
        head={['Product', 'Avg / day', 'Next 7 days', 'Next 30 days', 'Trend', 'Confidence']}
        row={r => (
          <tr key={r.product_id} className={TR}>
            <td className={TD}><Name r={r} /></td>
            <td className={`${TD} tabular-nums`}>{units(r.average_daily_demand)}</td>
            <td className={`${TD} font-semibold tabular-nums`}>{r.forecast_7_days !== null ? units(r.forecast_7_days) : <span className="text-xs font-normal text-[#17261F]/55">{r.note}</span>}</td>
            <td className={`${TD} tabular-nums`}>{units(r.forecast_30_days)}</td>
            <td className={TD}>
              <span className="inline-flex items-center gap-1">{TREND_ICON[r.trend]} {TREND_LABEL[r.trend]}</span>
              {r.recent_daily !== null && r.earlier_daily !== null && r.trend !== 'insufficient' && (
                <span className="block text-[11px] text-[#17261F]/55">{units(r.earlier_daily)} → {units(r.recent_daily)} / day</span>
              )}
            </td>
            <td className={TD}><Conf c={r.confidence} /></td>
          </tr>
        )} />
    </Section>
  );
}
