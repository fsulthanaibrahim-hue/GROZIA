'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import {
  AlertTriangle, ArrowDownRight, ArrowUpRight, Banknote, BarChart3, ChevronDown, CircleAlert, ExternalLink, IndianRupee, Info, LineChart,
  Loader2, Minus, PackageSearch, PiggyBank, Receipt, RefreshCw, ShieldAlert, Sparkles, Wallet, X,
} from 'lucide-react';
import { dateOnly, dateTime, fetchShared, inr } from '@/lib/billing';
import { EXPENSE_CATEGORIES, pct, send, todayIST } from '@/lib/accounts';
import { FinanceAnalysis, FinanceInsights, Figures, ProductFigure, Signal, Totals } from '@/lib/finance';
import { FOCUS } from '@/components/billing';
import { BarChart, LOSS, PROFIT, SERIES, ShareBars } from '@/components/charts';
import { CARD, ErrorBox, Range, RangePicker, SMALL_INPUT, Skeleton, rangeFor } from '@/components/accounts-ui';
import { AskAI } from '@/components/ai-insights';
import { useCurrentUser } from '@/lib/user-context';
import { hardRedirect } from '@/lib/navigation';

/**
 * Accounts > Overview: the financial dashboard. Every figure is calculated by the API from the database
 * (/api/ai/finance/insights, the same rules as Profit & loss); this page only arranges them. Claude writes the optional
 * analysis and answers questions in the side panel; GROZIA's own findings are always labelled as calculated, not AI.
 */

const GOOD = 'text-[#1F7A4D]';
const BAD = 'text-[#B42318]';
const MUTED = 'text-[#17261F]/55';
const BTN = `inline-flex items-center gap-2 rounded-lg border border-[#17261F]/15 bg-white px-3 py-2 text-sm font-semibold hover:bg-[#F6F9F4] disabled:opacity-60 ${FOCUS}`;

const signed = (n: number) => `${n < 0 ? '−' : ''}${inr(Math.abs(n))}`;
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const catLabel = (k: string) => EXPENSE_CATEGORIES[k] ?? k;

/** A calendar month (to today for the current one), used by the "This month" month selector. */
function monthRange(month: string): Range {
  const [y, m] = month.split('-').map(Number);
  const last = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
  const today = todayIST();
  return { preset: 'month', from: `${month}-01`, to: last > today ? today : last };
}

/**
 * A percentage is shown only when it means something: the previous figure was above zero and the current one is not
 * negative. Otherwise (no earlier figure, or a change across zero, e.g. loss → profit) the previous amount is shown instead.
 */
function meaningfulPct(cur: number, prev: number, change: number | null | undefined): number | null {
  if (change === null || change === undefined) return null;
  return prev > 0 && cur >= 0 ? change : null;
}

/* ================================================================== page */

export default function AccountsOverviewPage() {
  const [range, setRange] = useState<Range>(rangeFor('month'));
  const [data, setData] = useState<FinanceInsights | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  const [aiOpen, setAiOpen] = useState(false);
  const [aiMounted, setAiMounted] = useState(false);
  const valid = range.to >= range.from;

  useEffect(() => {
    if (!valid) return;
    const ctrl = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading state for an external fetch
    setLoading(true);
    fetchShared(`/api/ai/finance/insights?date_from=${range.from}&date_to=${range.to}`, ctrl.signal)
      .then(r => {
        if (r.status === 401) { hardRedirect('/login'); return; }
        if (!r.ok) throw new Error(r.error || 'Could not load the financial figures.');
        setData(r.data as FinanceInsights);
        setError('');
      })
      .catch(e => { if ((e as Error).name !== 'AbortError') setError((e as Error).message); })
      .finally(() => { if (!ctrl.signal.aborted) setLoading(false); });
    return () => ctrl.abort();
  }, [range.from, range.to, valid, tick]);

  const f = data?.figures;
  // figures on screen belong to the selected range (never a previous range still on screen while the next loads)
  const current = f && f.range.date_from === range.from && f.range.date_to === range.to ? f : null;
  const openAI = () => { setAiMounted(true); setAiOpen(true); };

  return (
    <div className="space-y-5">
      {/* filters, refresh and the assistant: one compact bar */}
      <div className={`${CARD} flex flex-wrap items-center justify-between gap-3 px-3 py-2.5`}>
        <div className="flex flex-wrap items-center gap-2">
          <RangePicker value={range} onChange={setRange} />
          {range.preset === 'month' && (
            <label className="flex items-center gap-1.5 text-sm">
              <span className="sr-only sm:not-sr-only">Month</span>
              <input type="month" aria-label="Choose a month" value={range.from.slice(0, 7)} max={todayIST().slice(0, 7)}
                onChange={e => e.target.value && setRange(monthRange(e.target.value))} className={SMALL_INPUT} />
            </label>
          )}
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => setTick(t => t + 1)} disabled={loading || !valid} className={BTN}>
            <RefreshCw size={15} className={loading ? 'animate-spin' : ''} aria-hidden="true" /> Refresh figures
          </button>
          <button onClick={openAI} disabled={!data} aria-haspopup="dialog" aria-expanded={aiOpen}
            className={`inline-flex items-center gap-2 rounded-lg bg-[#17261F] px-3 py-2 text-sm font-semibold text-[#EAEFE7] hover:bg-[#25392F] disabled:opacity-60 ${FOCUS}`}>
            <Sparkles size={15} className="text-[#F2B705]" aria-hidden="true" /> Ask AI
          </button>
        </div>
      </div>

      {error && <ErrorBox message={error} onRetry={() => setTick(t => t + 1)} />}
      {!current ? (!error && valid && <Skeleton rows={4} h="h-28" />) : (
        <div className={`space-y-5 transition-opacity ${loading ? 'opacity-60' : ''}`} aria-busy={loading}>
          <p className={`text-sm ${MUTED}`}>
            <b className="text-[#17261F]">{current.range.label}</b> · compared with {current.range.compared_with}
          </p>
          <KpiCards f={current} />
          <AlertBanner f={current} />
          <div className="grid gap-5 xl:grid-cols-2">
            <ProfitLoss f={current} />
            <RevenueAnalysis f={current} />
          </div>
          <div className="grid gap-5 lg:grid-cols-2">
            <ExpenseInsights f={current} />
            <CashVerification f={current} />
          </div>
          <ProductProfitability f={current} />
          <AlertsAndInsights f={current} range={range} analysis={data!.analysis} configured={data!.ai.configured} model={data!.ai.model}
            onWritten={a => setData(d => (d ? { ...d, analysis: a } : d))} />
          <Trends f={current} />
        </div>
      )}

      {data && aiMounted && <AIPanel open={aiOpen} onClose={() => setAiOpen(false)} configured={data.ai.configured} />}
    </div>
  );
}

/* ================================================================== building blocks */

function Section({ id, icon: Icon, title, subtitle, action, children, className = '' }: {
  id?: string; icon: typeof Receipt; title: string; subtitle?: React.ReactNode; action?: React.ReactNode; children: React.ReactNode; className?: string;
}) {
  return (
    <section id={id} aria-labelledby={id ? `${id}-h` : undefined} className={`${CARD} min-w-0 scroll-mt-4 ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#17261F]/8 px-4 py-3 sm:px-5">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#E3F2E8] text-[#1F7A4D]"><Icon size={16} aria-hidden="true" /></span>
          <div className="min-w-0">
            <h2 id={id ? `${id}-h` : undefined} className="font-display text-base font-semibold leading-tight">{title}</h2>
            {subtitle && <p className={`truncate text-xs ${MUTED}`}>{subtitle}</p>}
          </div>
        </div>
        {action}
      </div>
      <div className="p-4 sm:p-5">{children}</div>
    </section>
  );
}

/** Change against the previous period: arrow + %, coloured by whether it is good news; neutral when not comparable. */
function Change({ cur, prev, change, invert = false, prevLabel, compact = false }: { cur: number; prev: number; change: number | null | undefined; invert?: boolean; prevLabel?: string; compact?: boolean }) {
  const p = meaningfulPct(cur, prev, change);
  if (p === null && compact) {
    const why = prev === 0 ? 'No earlier figure to compare' : `Previous ${signed(prev)}; a percentage would mislead`;
    return <span className={`text-xs ${MUTED}`} title={why}>{prev === 0 ? '—' : `was ${signed(prev)}`}<span className="sr-only"> {why}</span></span>;
  }
  if (p === null) {
    const none = prev === 0;
    return (
      <span className={`inline-flex items-center gap-1 text-xs ${MUTED}`}>
        <Minus size={12} aria-hidden="true" /> {none ? 'No earlier figure to compare' : `Previous ${signed(prev)}`}
      </span>
    );
  }
  const good = invert ? p < 0 : p > 0;
  const Icon = p > 0 ? ArrowUpRight : p < 0 ? ArrowDownRight : Minus;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1.5 text-xs">
      <span className={`inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 font-semibold ${p === 0 ? 'bg-[#17261F]/6 text-[#17261F]/70' : good ? 'bg-[#E3F2E8] text-[#1F7A4D]' : 'bg-[#FDECEA] text-[#B42318]'}`}>
        <Icon size={12} aria-hidden="true" /> {p > 0 ? '+' : ''}{p.toFixed(1)}%
      </span>
      {!compact && <span className={MUTED}>vs {signed(prev)}{prevLabel ? ` ${prevLabel}` : ''}</span>}
    </span>
  );
}

function MiniStat({ label, value, hint, tone }: { label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: 'good' | 'bad' | 'warn' }) {
  return (
    <div className="min-w-0 rounded-lg bg-[#F6F9F4] px-3 py-2.5">
      <dt className={`truncate text-xs ${MUTED}`}>{label}</dt>
      <dd className={`font-display mt-0.5 truncate text-lg font-bold tabular-nums ${tone === 'good' ? GOOD : tone === 'bad' ? BAD : tone === 'warn' ? 'text-[#9A6700]' : ''}`}>{value}</dd>
      {hint && <dd className={`truncate text-[11px] ${MUTED}`}>{hint}</dd>}
    </div>
  );
}

const Empty = ({ children }: { children: React.ReactNode }) => <p className={`py-3 text-sm ${MUTED}`}>{children}</p>;

/* ================================================================== B. overview cards */

function KpiCards({ f }: { f: Figures }) {
  const { current: c, previous: p, change_pct: ch } = f.overview;
  const cards: { key: keyof Totals & string; label: string; icon: typeof Receipt; value: string; invert?: boolean; tone?: 'good' | 'bad'; hint: React.ReactNode }[] = [
    { key: 'gross_sales', label: 'Gross sales', icon: IndianRupee, value: inr(c.gross_sales),
      hint: `${plural(c.transactions, 'bill')} · after discounts` },
    { key: 'net_revenue', label: 'Net revenue', icon: Receipt, value: inr(c.net_revenue), hint: 'After refunds and GST' },
    { key: 'operating_expenses', label: 'Operating expenses', icon: Wallet, value: inr(c.operating_expenses), invert: true,
      hint: c.expense_ratio === null ? 'No revenue to compare' : `${pct(c.expense_ratio)} of net revenue` },
    { key: 'net_profit', label: c.net_profit < 0 ? 'Net loss' : 'Net profit', icon: PiggyBank, value: signed(c.net_profit),
      tone: c.net_profit > 0 ? 'good' : c.net_profit < 0 ? 'bad' : undefined,
      hint: c.cogs_complete
        ? (c.profit_margin === null ? 'No revenue to compare' : `Net margin ${pct(c.profit_margin)}`)
        : <span className="font-semibold text-[#9A6700]">Overstated: some purchase costs missing</span> },
  ];
  return (
    <dl className="grid grid-cols-2 gap-3 xl:grid-cols-4">
      {cards.map(k => {
        const Icon = k.icon;
        return (
          <div key={k.key} className={`${CARD} min-w-0 p-3 sm:p-4`}>
            <div className="flex items-start justify-between gap-2">
              <dt className="text-sm font-medium text-[#17261F]/70">{k.label}</dt>
              <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${k.tone === 'bad' ? 'bg-[#FDECEA] text-[#B42318]' : 'bg-[#E3F2E8] text-[#1F7A4D]'}`}>
                <Icon size={16} aria-hidden="true" />
              </span>
            </div>
            <dd className={`font-display mt-1 truncate text-lg font-extrabold tabular-nums sm:text-2xl ${k.tone === 'good' ? GOOD : k.tone === 'bad' ? BAD : ''}`}>{k.value}</dd>
            <dd className="mt-1.5"><Change cur={c[k.key] as number} prev={p[k.key] as number} change={ch[k.key]} invert={k.invert} /></dd>
            <dd className={`mt-1 truncate text-xs ${MUTED}`}>{k.hint}</dd>
          </div>
        );
      })}
    </dl>
  );
}

/* ================================================================== J. alerts (computed once, shown in one place) */

type Alert = { id: string; severity: 'high' | 'medium' | 'low'; title: string; detail?: string; href?: string; action?: string };
const RANK = { high: 0, medium: 1, low: 2 } as const;

const MONEY_KEYS = /(sales|revenue|profit|cost|expenses|amount|previous$|increase|refunds|discounts|shortage|value|average_previous_3|average_before)/;
const PCT_KEYS = /(_pct|margin|_rate)$/;

/** A finding's figures as one line: money as ₹, percentages as %, counts as numbers. */
function evidenceText(e: Record<string, unknown>): string {
  return Object.entries(e).filter(([k]) => !['note', 'effect', 'category', 'product'].includes(k)).map(([k, v]) => {
    const label = k.replace(/_/g, ' ');
    if (v === null || v === undefined) return `${label}: —`;
    if (Array.isArray(v)) return `${label}: ${v.join(', ')}`;
    if (typeof v === 'object') {
      const o = v as { date?: string; difference?: number };
      return `${label}: ${o.difference !== undefined ? signed(o.difference) : ''}${o.date ? ` on ${dateOnly(o.date)}` : ''}`;
    }
    if (typeof v === 'number') {
      if (PCT_KEYS.test(k)) return `${label}: ${v}%`;
      if (/(count|units|lines|days)/.test(k) || !MONEY_KEYS.test(k)) return `${label}: ${v}`;
      return `${label}: ${signed(v)}`;
    }
    return `${label}: ${String(v)}`;
  }).join(' · ');
}

const SIGNAL_LINK: Record<string, [string, string]> = {
  missing_costs: ['/products', 'Set purchase costs'], low_margin_product: ['/products', 'Review prices'],
  cash_shortage: ['/accounts/cash', 'Open cash verification'], expense_increase: ['/accounts/expenses', 'Open expenses'],
  unusual_expense: ['/accounts/expenses', 'Open expenses'], high_refunds: ['/returns', 'Open returns'],
};

function buildAlerts(f: Figures, pages: string[]): Alert[] {
  const can = (href: string) => pages.includes(href.split('/')[1]);
  const out: Alert[] = f.signals.map((sg: Signal) => {
    const link = SIGNAL_LINK[sg.kind];
    const title = (sg.kind === 'expense_increase' || sg.kind === 'unusual_expense')
      ? sg.title.replace(String(sg.evidence.category), catLabel(String(sg.evidence.category))) : sg.title;
    return { id: sg.id, severity: sg.severity, title, detail: evidenceText(sg.evidence), ...(link && can(link[0]) ? { href: link[0], action: link[1] } : {}) };
  });
  const c = f.overview.current;
  if (f.cash.unverified_count > 0) {
    const first = f.cash.unverified_cash_days[0];
    out.push({ id: 'unverified', severity: 'medium', title: `${plural(f.cash.unverified_count, 'day')} with cash sales not verified`,
      detail: f.cash.unverified_cash_days.slice(0, 4).map(d => dateOnly(d)).join(', ') + (f.cash.unverified_count > 4 ? '…' : ''),
      href: `/accounts/cash?date=${first}`, action: 'Verify cash' });
  }
  if (c.lines_without_gst_rate > 0) {
    out.push({ id: 'gst', severity: 'low', title: `${plural(c.lines_without_gst_rate, 'sold line')} without a GST rate`, detail: 'GST collected may be understated.',
      ...(can('/products') ? { href: '/products', action: 'Set GST rates' } : {}) });
  }
  if (!c.transactions && !c.refunds && !c.operating_expenses) {
    out.push({ id: 'empty', severity: 'low', title: 'No sales, refunds or expenses in this period' });
  } else if (f.overview.previous.transactions === 0) {
    out.push({ id: 'noprev', severity: 'low', title: 'No sales in the previous period', detail: `${f.range.compared_with}: percentage changes are not available.` });
  }
  return out.sort((a, b) => RANK[a.severity] - RANK[b.severity]);
}

const SEVERITY_STYLE = {
  high: { badge: 'bg-[#FDECEA] text-[#B42318]', icon: ShieldAlert, label: 'High' },
  medium: { badge: 'bg-[#FFF4D6] text-[#8A5A00]', icon: AlertTriangle, label: 'Medium' },
  low: { badge: 'bg-[#17261F]/6 text-[#17261F]/70', icon: Info, label: 'Low' },
} as const;

function AlertBanner({ f }: { f: Figures }) {
  const user = useCurrentUser();
  const alerts = buildAlerts(f, user?.pages ?? []);
  const high = alerts.filter(a => a.severity === 'high').length;
  const medium = alerts.filter(a => a.severity === 'medium').length;
  if (!high && !medium) return null;
  const top = alerts[0];
  return (
    <a href="#financial-alerts" className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border px-4 py-2.5 text-sm ${high ? 'border-[#B42318]/25 bg-[#FDECEA]/60' : 'border-[#F2B705]/40 bg-[#FFF8E1]'} hover:brightness-[0.98] ${FOCUS}`}>
      <CircleAlert size={17} className={high ? BAD : 'text-[#9A6700]'} aria-hidden="true" />
      <b>{plural(high + medium, 'financial alert')} {high + medium === 1 ? 'needs' : 'need'} attention</b>
      <span className="min-w-0 flex-1 truncate text-[#17261F]/70">{top.title}{high + medium > 1 ? ` and ${high + medium - 1} more` : ''}</span>
      <span className="inline-flex items-center gap-1 font-semibold">View <ChevronDown size={14} aria-hidden="true" /></span>
    </a>
  );
}

/* ================================================================== D. profit and loss */

function ProfitLoss({ f, className }: { f: Figures; className?: string }) {
  const { current: c, previous: p, change_pct: ch } = f.overview;
  type Row = { key: keyof Totals & string; label: string; kind: 'line' | 'less' | 'info' | 'total' | 'result'; invert?: boolean; note?: string };
  const rows: Row[] = [
    { key: 'gross_sales', label: 'Gross sales', kind: 'line' },
    { key: 'discounts', label: 'Discounts given', kind: 'info', invert: true, note: 'already deducted' },
    { key: 'refunds', label: 'Refunds', kind: 'less', invert: true },
    { key: 'gst_collected', label: 'GST collected', kind: 'less' },
    { key: 'net_revenue', label: 'Net revenue', kind: 'total' },
    { key: 'cogs', label: 'Cost of goods sold', kind: 'less', invert: true, note: c.cogs_complete ? undefined : 'incomplete' },
    { key: 'gross_profit', label: 'Gross profit', kind: 'total' },
    { key: 'operating_expenses', label: 'Operating expenses', kind: 'less', invert: true },
    { key: 'net_profit', label: c.net_profit < 0 ? 'Net loss' : 'Net profit', kind: 'result' },
  ];
  return (
    <Section icon={BarChart3} title="Profit & loss" subtitle={`${f.range.label} vs ${f.range.compared_with}`} className={className}
      action={<Link href="/accounts/profit-loss" className={`inline-flex items-center gap-1 text-xs font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>Full statement <ExternalLink size={12} aria-hidden="true" /></Link>}>
      <table className="w-full text-sm">
        <caption className="sr-only">Profit and loss for {f.range.label}</caption>
        <thead>
          <tr className={`text-xs ${MUTED}`}>
            <th scope="col" className="pb-2 text-left font-medium">Item</th>
            <th scope="col" className="pb-2 text-right font-medium">Amount</th>
            <th scope="col" className="hidden pb-2 pl-3 text-right font-medium sm:table-cell">vs previous</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => {
            const v = c[r.key] as number;
            const result = r.kind === 'result';
            return (
              <tr key={r.key} className={`${r.kind === 'total' || result ? 'border-t border-[#17261F]/12 font-semibold' : ''} ${result ? (v < 0 ? 'bg-[#FDECEA]/60' : 'bg-[#E3F2E8]/60') : ''}`}>
                <th scope="row" className={`py-1.5 text-left font-[inherit] ${r.kind === 'less' || r.kind === 'info' ? 'pl-3 font-normal text-[#17261F]/80' : ''} ${result ? 'pl-2' : ''}`}>
                  {r.kind === 'less' && <span className={MUTED}>Less </span>}{r.label}
                  {r.note && <span className={`ml-1.5 whitespace-nowrap rounded px-1 py-px text-[10px] font-semibold ${r.note === 'incomplete' ? 'bg-[#FFF4D6] text-[#8A5A00]' : 'text-[#17261F]/50'}`}>{r.note === 'incomplete' ? r.note : `(${r.note})`}</span>}
                </th>
                <td className={`whitespace-nowrap py-1.5 pl-2 text-right tabular-nums ${r.kind === 'info' ? MUTED : ''} ${result ? `pr-2 ${v < 0 ? BAD : GOOD}` : ''}`}>
                  {r.kind === 'less' && v !== 0 ? `−${inr(Math.abs(v))}` : signed(v)}
                </td>
                <td className="hidden whitespace-nowrap py-1.5 pl-3 text-right sm:table-cell">
                  <Change compact cur={v} prev={p[r.key] as number} change={ch[r.key]} invert={r.invert} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {!c.cogs_complete && (
        <p className="mt-3 rounded-md bg-[#FFF8E1] px-3 py-2 text-xs text-[#6B4E00]">
          {plural(c.uncosted_lines, 'sold line')} ({inr(c.uncosted_sales_value)}) have no purchase cost, so their profit can&rsquo;t be determined;
          cost of goods sold leaves them out rather than counting them as zero.
        </p>
      )}
    </Section>
  );
}

/* ================================================================== E. revenue analysis */

function RevenueAnalysis({ f, className }: { f: Figures; className?: string }) {
  const r = f.revenue;
  const c = f.overview.current;
  const per = r.group === 'day' ? 'day' : r.group === 'week' ? 'week' : 'month';
  const [allCats, setAllCats] = useState(false);
  const cats = allCats ? r.by_category : r.by_category.slice(0, 5);
  return (
    <Section icon={LineChart} title="Revenue analysis" subtitle={f.range.label} className={className}>
      <dl className="grid grid-cols-3 gap-2">
        <MiniStat label="Average bill" value={r.average_bill !== null ? inr(r.average_bill) : '—'} hint={plural(c.transactions, 'bill')} />
        <MiniStat label="Discounts given" value={inr(c.discounts)} hint={r.discount_rate === null ? 'no sales' : `${pct(r.discount_rate)} of list price`} />
        <MiniStat label="Refund rate" value={pct(r.refund_rate)} hint={`${plural(c.refund_count, 'refund')} · ${inr(c.refunds)}`}
          tone={r.refund_rate !== null && r.refund_rate >= 5 ? 'warn' : undefined} />
      </dl>
      <div className="mt-4">
        {r.series.length === 0 ? <Empty>No sales in this period.</Empty> : (
          <BarChart ariaLabel={`Net revenue and gross profit per ${per}`} height={200}
            groups={r.series.map(s => ({ label: s.label, values: [s.net_revenue, s.gross_profit] }))}
            series={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }]}
            legend={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }]} format={inr} />
        )}
      </div>
      <div className="mt-5 grid gap-5 border-t border-[#17261F]/8 pt-4 md:grid-cols-2">
        <div>
          <h3 className="mb-2.5 text-sm font-semibold">Payment methods</h3>
          {r.payment_mix.every(m => !m.amount) ? <Empty>No payments in this period.</Empty> : (
            <ShareBars format={inr} rows={r.payment_mix.map(m => ({ label: m.method === 'upi' ? 'UPI' : m.method[0].toUpperCase() + m.method.slice(1), amount: m.amount, note: plural(m.bills, 'bill') }))} />
          )}
        </div>
        <div>
          <h3 className="mb-1.5 text-sm font-semibold">Category-wise sales</h3>
          {r.by_category.length === 0 ? <Empty>No product sales.</Empty> : (
            <>
              <table className="w-full text-sm">
                <thead><tr className={`text-xs ${MUTED}`}><th scope="col" className="py-1 text-left font-medium">Category</th><th scope="col" className="py-1 text-right font-medium">Sales</th><th scope="col" className="py-1 text-right font-medium">Gross profit</th></tr></thead>
                <tbody>
                  {cats.map(x => (
                    <tr key={x.category} className="border-t border-[#17261F]/6">
                      <td className="max-w-0 truncate py-1.5 pr-2">{x.category} <span className={`text-xs ${MUTED}`}>{pct(x.share_pct)}</span></td>
                      <td className="py-1.5 text-right tabular-nums">{inr(x.net_sales)}</td>
                      <td className={`py-1.5 pl-2 text-right tabular-nums ${x.gross_profit !== null && x.gross_profit < 0 ? BAD : ''}`}>
                        {x.gross_profit === null ? <span className={`text-xs ${MUTED}`}>Unknown</span> : signed(x.gross_profit)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {r.by_category.length > 5 && (
                <button onClick={() => setAllCats(v => !v)} className={`mt-1.5 text-xs font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>
                  {allCats ? 'Show fewer' : `Show all ${r.by_category.length} categories`}
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </Section>
  );
}

/* ================================================================== G. expenses */

function ExpenseInsights({ f }: { f: Figures }) {
  const e = f.expenses;
  const used = e.by_category.filter(r => r.amount > 0);
  return (
    <Section icon={Wallet} title="Expenses" subtitle={`${f.range.label} vs ${f.range.compared_with}`}
      action={<Link href="/accounts/expenses" className={`inline-flex items-center gap-1 text-xs font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>Open expenses <ExternalLink size={12} aria-hidden="true" /></Link>}>
      <dl className="grid grid-cols-3 gap-2">
        <MiniStat label="Total expenses" value={inr(e.total)} hint={<Change compact cur={e.total} prev={e.previous_total} change={e.change_pct} invert />} />
        <MiniStat label="Expense count" value={e.entries} hint={e.expense_ratio === null ? 'no revenue' : `${pct(e.expense_ratio)} of revenue`} />
        <MiniStat label="Categories" value={used.length} hint={e.largest && e.largest.amount > 0 ? `Largest: ${catLabel(e.largest.category)}` : 'none yet'} />
      </dl>
      <h3 className="mb-2.5 mt-4 text-sm font-semibold">Breakdown</h3>
      {used.length === 0 ? <Empty>No expenses recorded in this period.</Empty> : (
        <ShareBars format={inr} rows={used.map(r => ({
          label: catLabel(r.category), amount: r.amount,
          note: r.change_pct === null ? (r.previous ? undefined : 'new') : `${r.change_pct > 0 ? '+' : ''}${r.change_pct.toFixed(0)}%`,
        }))} />
      )}
      <div className="mt-4 grid gap-4 border-t border-[#17261F]/8 pt-3 sm:grid-cols-2">
        <div>
          <h3 className="mb-1 text-sm font-semibold">Rising vs previous period</h3>
          {e.increasing.length === 0 ? <p className={`text-sm ${MUTED}`}>No category increased.</p> : (
            <ul className="space-y-1 text-sm">
              {e.increasing.map(r => (
                <li key={r.category} className="flex justify-between gap-2">
                  <span className="truncate">{catLabel(r.category)}</span>
                  <span className={`shrink-0 tabular-nums ${BAD}`}>+{inr(r.increase)}{r.change_pct !== null && <span className="text-xs"> ({r.change_pct}%)</span>}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="mb-1 text-sm font-semibold">Unusual changes</h3>
          {e.unusual.length === 0 ? <p className={`text-sm ${MUTED}`}>Nothing unusual against {e.baseline}.</p> : (
            <ul className="space-y-1 text-sm">
              {e.unusual.map(r => (
                <li key={r.category}><b>{catLabel(r.category)}</b> <span className="tabular-nums">{inr(r.amount)}</span> <span className={`block text-xs ${MUTED}`}>{r.reason}</span></li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Section>
  );
}

/* ================================================================== H. cash verification */

function CashVerification({ f }: { f: Figures }) {
  const c = f.cash;
  return (
    <Section icon={Banknote} title="Cash verification" subtitle="Counted cash vs expected cash · separate from profit"
      action={<Link href="/accounts/cash" className={`inline-flex items-center gap-1 text-xs font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>Open cash verification <ExternalLink size={12} aria-hidden="true" /></Link>}>
      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <MiniStat label="Matched days" value={c.matched} tone={c.matched ? 'good' : undefined} />
        <MiniStat label="Short days" value={c.shortage} tone={c.shortage ? 'bad' : undefined} />
        <MiniStat label="Excess days" value={c.excess} tone={c.excess ? 'warn' : undefined} />
        <MiniStat label="Unverified days" value={c.unverified_count} tone={c.unverified_count ? 'warn' : undefined} />
      </dl>
      <dl className="mt-3 divide-y divide-[#17261F]/6 text-sm">
        <div className="flex justify-between gap-3 py-2">
          <dt>Total cash difference</dt>
          <dd className={`font-semibold tabular-nums ${c.net_difference < 0 ? BAD : c.net_difference > 0 ? 'text-[#9A6700]' : ''}`}>{signed(c.net_difference)}</dd>
        </div>
        <div className="flex justify-between gap-3 py-2"><dt>Days verified</dt><dd className="tabular-nums">{c.days_verified}</dd></div>
        {c.largest_shortage && (
          <div className="flex justify-between gap-3 py-2">
            <dt>Largest shortage</dt>
            <dd><Link href={`/accounts/cash?date=${c.largest_shortage.date}`} className={`font-semibold tabular-nums ${BAD} hover:underline ${FOCUS}`}>
              {signed(c.largest_shortage.difference)} on {dateOnly(c.largest_shortage.date)}</Link></dd>
          </div>
        )}
      </dl>
      {c.unverified_count > 0 ? (
        <div className="mt-3">
          <h3 className="mb-1.5 text-xs font-semibold text-[#17261F]/70">Cash sales not yet verified</h3>
          <ul className="flex flex-wrap gap-1.5">
            {c.unverified_cash_days.slice(0, 8).map(d => (
              <li key={d}><Link href={`/accounts/cash?date=${d}`} className={`inline-block rounded-md border border-[#F2B705]/50 bg-[#FFF8E1] px-2 py-1 text-xs font-semibold text-[#6B4E00] hover:border-[#9A6700] ${FOCUS}`}>{dateOnly(d)}</Link></li>
            ))}
            {c.unverified_count > 8 && <li className={`px-1 py-1 text-xs ${MUTED}`}>+{c.unverified_count - 8} more</li>}
          </ul>
        </div>
      ) : c.days_verified > 0 && <p className={`mt-3 text-xs ${MUTED}`}>Every day with cash sales has been verified.</p>}
    </Section>
  );
}

/* ================================================================== F. product profitability */

type Tab = 'revenue' | 'profit' | 'low' | 'declining' | 'missing';

function ProductProfitability({ f }: { f: Figures }) {
  const r = f.revenue;
  const user = useCurrentUser();
  const [tab, setTab] = useState<Tab>('revenue');
  const tabs: [Tab, string, number][] = [
    ['revenue', 'Best revenue', r.top_revenue_products.length], ['profit', 'Most profitable', r.top_profit_products.length],
    ['low', 'Low margin', r.low_margin_products.length], ['declining', 'Declining', f.profit_changes.length],
    ['missing', 'Missing cost', r.products_without_cost.length],
  ];
  const profitCell = (p: ProductFigure) => p.gross_profit === null
    ? <span className={`text-xs ${MUTED}`} title="No purchase cost recorded">Can&rsquo;t determine</span>
    : <span className={p.gross_profit < 0 ? BAD : ''}>{signed(p.gross_profit)}</span>;
  const table = (rows: ProductFigure[], empty: string) => rows.length === 0 ? <Empty>{empty}</Empty> : (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[460px] text-sm">
        <thead><tr className={`text-xs ${MUTED}`}>
          <th scope="col" className="py-1.5 text-left font-medium">Product</th><th scope="col" className="py-1.5 text-right font-medium">Sold</th>
          <th scope="col" className="py-1.5 text-right font-medium">Sales</th><th scope="col" className="py-1.5 text-right font-medium">Gross profit</th>
          <th scope="col" className="py-1.5 text-right font-medium">Margin</th>
        </tr></thead>
        <tbody>
          {rows.map(p => (
            <tr key={`${p.product_id}-${p.name}`} className="border-t border-[#17261F]/6">
              <td className="py-2 pr-2">{p.name}{p.category && <>{' '}<span className={`ml-1.5 text-xs ${MUTED}`}>{p.category}</span></>}</td>
              <td className="py-2 text-right tabular-nums">{p.units_sold}</td>
              <td className="py-2 text-right tabular-nums">{inr(p.net_sales)}</td>
              <td className="py-2 text-right tabular-nums">{profitCell(p)}</td>
              <td className="py-2 text-right tabular-nums">{p.margin_pct === null ? <span className={MUTED}>—</span> : pct(p.margin_pct)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
  return (
    <Section icon={PackageSearch} title="Product profitability" subtitle={`${f.range.label} · profit is never estimated for products without a purchase cost`}>
      <div role="tablist" aria-label="Product lists" className="-mx-1 mb-3 flex gap-1 overflow-x-auto px-1 pb-1">
        {tabs.map(([key, label, n]) => (
          <button key={key} role="tab" id={`pp-${key}`} aria-selected={tab === key} aria-controls="pp-panel" onClick={() => setTab(key)}
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-semibold ${FOCUS} ${tab === key ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-[#F6F9F4]'}`}>
            {label}
            <span className={`rounded px-1.5 text-[11px] ${tab === key ? 'bg-white/15' : key === 'missing' && n ? 'bg-[#FFF4D6] text-[#8A5A00]' : 'bg-[#17261F]/6'}`}>{n}</span>
          </button>
        ))}
      </div>
      <div role="tabpanel" id="pp-panel" aria-labelledby={`pp-${tab}`}>
        {tab === 'revenue' && table(r.top_revenue_products, 'No product sales in this period.')}
        {tab === 'profit' && table(r.top_profit_products, 'No sold product has a purchase cost yet, so profit cannot be ranked.')}
        {tab === 'low' && table(r.low_margin_products, `Every costed product earns at least ${r.low_margin_threshold_pct}% margin.`)}
        {tab === 'declining' && (f.profit_changes.length === 0 ? <Empty>No product&rsquo;s gross profit fell by 25% or more.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[460px] text-sm">
              <thead><tr className={`text-xs ${MUTED}`}>
                <th scope="col" className="py-1.5 text-left font-medium">Product</th><th scope="col" className="py-1.5 text-right font-medium">Units sold</th>
                <th scope="col" className="py-1.5 text-right font-medium">Gross profit</th><th scope="col" className="py-1.5 text-right font-medium">Change</th>
              </tr></thead>
              <tbody>
                {f.profit_changes.map(p => (
                  <tr key={`${p.product_id}-${p.name}`} className="border-t border-[#17261F]/6">
                    <td className="py-2 pr-2">{p.name}</td>
                    <td className="py-2 text-right tabular-nums">{p.previous_units_sold} → {p.units_sold}</td>
                    <td className="py-2 text-right tabular-nums">{signed(p.previous_gross_profit)} → <span className={p.gross_profit < 0 ? BAD : ''}>{signed(p.gross_profit)}</span></td>
                    <td className={`py-2 text-right font-semibold tabular-nums ${BAD}`}>{p.change_pct === null ? '—' : `${p.change_pct}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {tab === 'missing' && (r.products_without_cost.length === 0 ? <Empty>Every product sold in this period has a purchase cost.</Empty> : (
          <div>
            <p className="mb-2 text-sm text-[#17261F]/75">Profit can&rsquo;t be determined for these products: no purchase cost is recorded. They are left out of cost of goods sold (never counted as zero cost).</p>
            <ul className="flex flex-wrap gap-1.5">
              {r.products_without_cost.map(n => <li key={n} className="rounded-md bg-[#FFF8E1] px-2 py-1 text-xs font-semibold text-[#6B4E00]">{n}</li>)}
            </ul>
            {user?.pages.includes('products') && (
              <Link href="/products" className={`mt-3 inline-flex items-center gap-1 text-sm font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>Set purchase costs in Inventory <ExternalLink size={13} aria-hidden="true" /></Link>
            )}
          </div>
        ))}
      </div>
    </Section>
  );
}

/* ================================================================== J + K. alerts and the AI analysis */

const PRIORITY: Record<string, string> = { high: SEVERITY_STYLE.high.badge, medium: SEVERITY_STYLE.medium.badge, low: SEVERITY_STYLE.low.badge };

function AlertsAndInsights({ f, range, analysis, configured, model, onWritten }: {
  f: Figures; range: Range; analysis: FinanceAnalysis | null; configured: boolean; model: string; onWritten: (a: FinanceAnalysis) => void;
}) {
  const user = useCurrentUser();
  const alerts = buildAlerts(f, user?.pages ?? []);
  const [all, setAll] = useState(false);
  const shown = all ? alerts : alerts.slice(0, 6);
  return (
    <Section id="financial-alerts" icon={ShieldAlert} title="Financial alerts & insights" subtitle={`${f.range.label} · calculated by GROZIA from your records`}>
      <div className="grid gap-5 lg:grid-cols-5">
        <div className="lg:col-span-3">
          {alerts.length === 0 ? (
            <p className="rounded-lg bg-[#E3F2E8]/60 px-3 py-3 text-sm text-[#1F5A34]">Nothing needs attention: no drop in sales or margin, no unusual expenses, refund spikes, missing costs or unverified cash.</p>
          ) : (
            <ul className="divide-y divide-[#17261F]/8">
              {shown.map(a => {
                const s = SEVERITY_STYLE[a.severity];
                return (
                  <li key={a.id} className="flex items-start gap-3 py-2.5 first:pt-0">
                    <span className={`mt-0.5 inline-flex w-[70px] shrink-0 items-center justify-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-semibold ${s.badge}`}>
                      <s.icon size={11} aria-hidden="true" /> {s.label}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-semibold">{a.title}</p>
                      {a.detail && <p className={`break-words text-xs ${MUTED}`}>{a.detail}</p>}
                    </div>
                    {a.href && <Link href={a.href} className={`shrink-0 text-xs font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>{a.action}</Link>}
                  </li>
                );
              })}
            </ul>
          )}
          {alerts.length > 6 && (
            <button onClick={() => setAll(v => !v)} className={`mt-2 text-xs font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>
              {all ? 'Show fewer' : `Show all ${alerts.length} alerts`}
            </button>
          )}
        </div>
        <AnalysisCard key={`${range.from}|${range.to}`} range={range} analysis={analysis} configured={configured} model={model} onWritten={onWritten} />
      </div>
    </Section>
  );
}

function AnalysisCard({ range, analysis, configured, model, onWritten }: {
  range: Range; analysis: FinanceAnalysis | null; configured: boolean; model: string; onWritten: (a: FinanceAnalysis) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [open, setOpen] = useState(false);
  const inFlight = useRef(false);

  const generate = useCallback(async () => {
    if (inFlight.current) return; // one request at a time, even on a double click
    inFlight.current = true;
    setBusy(true);
    setError('');
    const r = await send<{ analysis: FinanceAnalysis }>('/api/ai/finance/insights/generate', 'POST', { date_from: range.from, date_to: range.to });
    inFlight.current = false;
    setBusy(false);
    if (r.ok) { onWritten(r.data.analysis); setOpen(true); } else setError(r.error);
  }, [range.from, range.to, onWritten]);

  const c = analysis?.content;
  const list = (title: string, items: string[]) => items.length > 0 && (
    <div>
      <h4 className="mb-0.5 text-xs font-semibold uppercase tracking-wide text-[#17261F]/60">{title}</h4>
      <ul className="list-disc space-y-0.5 pl-4 text-sm text-[#17261F]/85">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </div>
  );
  return (
    <div className="rounded-xl border border-[#17261F]/10 bg-[#FBFCFA] p-4 lg:col-span-2 lg:self-start">
      <div className="flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-semibold">
          <Sparkles size={15} className="text-[#B8860B]" aria-hidden="true" /> AI analysis
          <span className="rounded bg-[#F2B705]/20 px-1.5 py-px text-[10px] font-bold uppercase tracking-wide text-[#6B4E00]">AI</span>
        </h3>
        {configured && (
          <button onClick={generate} disabled={busy}
            className={`inline-flex items-center gap-1.5 rounded-md bg-[#17261F] px-2.5 py-1.5 text-xs font-semibold text-[#EAEFE7] hover:bg-[#25392F] disabled:opacity-60 ${FOCUS}`}>
            {busy ? <Loader2 size={13} className="animate-spin" aria-hidden="true" /> : <Sparkles size={13} aria-hidden="true" />}
            {busy ? 'Analysing…' : analysis ? (analysis.up_to_date ? 'Write again' : 'Update') : 'Analyse period'}
          </button>
        )}
      </div>
      {!configured ? (
        <p role="status" className="mt-2 text-sm text-[#17261F]/75">
          AI analysis is unavailable right now. The alerts on the left are calculated by GROZIA from your records, not written by AI.
        </p>
      ) : (
        <div className="mt-2 space-y-2">
          {error && <ErrorBox message={error} onRetry={generate} />}
          {!c ? (!busy && <p className="text-sm text-[#17261F]/70">No analysis for this period yet. AI reads these figures and suggests actions; it never changes your records.</p>) : (
            <>
              {!analysis.up_to_date && <p className="rounded-md bg-[#FFF8E1] px-2.5 py-1.5 text-xs">Figures changed after this analysis was written. Update it to include the latest records.</p>}
              <p className="text-sm font-semibold">{c.headline}</p>
              <button onClick={() => setOpen(v => !v)} aria-expanded={open} className={`inline-flex items-center gap-1 text-xs font-semibold text-[#1F7A4D] hover:underline ${FOCUS}`}>
                {open ? 'Hide details' : `Show details${c.recommendations.length ? ` · ${plural(c.recommendations.length, 'recommendation')}` : ''}`}
                <ChevronDown size={13} className={`transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
              </button>
              {open && (
                <div className="space-y-3 border-t border-[#17261F]/8 pt-2">
                  {list('Revenue', c.revenue_insights)}
                  {list('Profit', c.profit_insights)}
                  {list('Expenses', c.expense_insights)}
                  {c.recommendations.length > 0 && (
                    <div>
                      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-[#17261F]/60">Recommendations</h4>
                      <ul className="space-y-2">
                        {c.recommendations.map((r, i) => (
                          <li key={i} className="rounded-lg border border-[#17261F]/8 bg-white p-2.5">
                            <div className="flex items-start justify-between gap-2">
                              <p className="text-sm font-semibold">{r.title}</p>
                              <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold capitalize ${PRIORITY[r.priority]}`}>{r.priority}</span>
                            </div>
                            <p className="mt-0.5 text-xs text-[#17261F]/80">{r.explanation}</p>
                            {(r.supporting ?? []).length > 0 && (
                              <p className={`mt-1 text-[11px] ${MUTED}`}>Based on: {(r.supporting ?? []).map(sg => sg.title).join('; ')}</p>
                            )}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {list('Risks to watch', c.risks)}
                  {list('Data gaps', c.data_gaps)}
                </div>
              )}
              <p className={`text-[11px] ${MUTED}`}>
                Written by AI ({analysis.model || model}) from GROZIA&rsquo;s figures for {dateOnly(analysis.date_from)} – {dateOnly(analysis.date_to)} · {dateTime(analysis.created_at)}. Advice only.
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}

/* ================================================================== I. six-month trends */

function Trends({ f }: { f: Figures }) {
  const [open, setOpen] = useState(false);
  const last = f.trend[f.trend.length - 1];
  return (
    <section aria-labelledby="trends-h" className={CARD}>
      <button onClick={() => setOpen(v => !v)} aria-expanded={open} aria-controls="trends-body"
        className={`flex w-full flex-wrap items-center justify-between gap-2 rounded-xl px-4 py-3 text-left hover:bg-[#F6F9F4]/60 sm:px-5 ${FOCUS}`}>
        <span className="flex min-w-0 items-center gap-2.5">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-[#E3F2E8] text-[#1F7A4D]"><LineChart size={16} aria-hidden="true" /></span>
          <span className="min-w-0">
            <span id="trends-h" className="font-display block text-base font-semibold leading-tight">Revenue, profit & expense trends</span>
            <span className={`block truncate text-xs ${MUTED}`}>Last six months up to {dateOnly(f.range.date_to)}{last ? ` · ${last.month}: net profit ${signed(last.net_profit)}` : ''}</span>
          </span>
        </span>
        <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#1F7A4D]">
          {open ? 'Hide' : 'Show'} <ChevronDown size={14} className={`transition-transform ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
        </span>
      </button>
      {open && (
        <div id="trends-body" className="border-t border-[#17261F]/8 p-4 sm:p-5">
          <div className="grid gap-5 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <BarChart ariaLabel="Net revenue, gross profit and operating expenses per month" height={220}
                groups={f.trend.map(m => ({ label: m.month, values: [m.net_revenue, m.gross_profit, m.operating_expenses] }))}
                series={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }, { name: 'Operating expenses', color: SERIES[2] }]}
                legend={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }, { name: 'Operating expenses', color: SERIES[2] }]}
                format={inr} />
            </div>
            <div>
              <h3 className="mb-1 text-sm font-semibold">Net profit per month</h3>
              <BarChart ariaLabel="Net profit per month" height={200} groups={f.trend.map(m => ({ label: m.month, values: [m.net_profit] }))}
                series={[{ name: 'Net profit', color: PROFIT }]} colorFor={v => (v < 0 ? LOSS : PROFIT)} format={inr} />
            </div>
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[560px] text-sm">
              <caption className="sr-only">Monthly financial summary</caption>
              <thead><tr className={`border-b border-[#17261F]/10 text-xs ${MUTED}`}>
                {['Month', 'Net revenue', 'Gross profit', 'Expenses', 'Net profit', 'Margin'].map(h => <th key={h} scope="col" className={`py-2 font-medium ${h === 'Month' ? 'text-left' : 'text-right'}`}>{h}</th>)}
              </tr></thead>
              <tbody>
                {f.trend.map(m => (
                  <tr key={m.key} className="border-b border-[#17261F]/6 last:border-b-0">
                    <td className="py-2">{m.month}</td>
                    <td className="py-2 text-right tabular-nums">{inr(m.net_revenue)}</td>
                    <td className="py-2 text-right tabular-nums">{signed(m.gross_profit)}</td>
                    <td className="py-2 text-right tabular-nums">{inr(m.operating_expenses)}</td>
                    <td className={`py-2 text-right font-semibold tabular-nums ${m.net_profit < 0 ? BAD : m.net_profit > 0 ? GOOD : ''}`}>{signed(m.net_profit)}</td>
                    <td className="py-2 text-right tabular-nums">{pct(m.profit_margin)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}

/* ================================================================== K. assistant side panel */

const SUGGESTIONS = [
  "What is today's total revenue?", 'What is my net profit this month?', 'Which expense category has the highest spending?',
  'Why has my profit decreased?', "Compare this month's revenue with last month.", 'Which products have low profit margins?',
];

/** The finance assistant in a side panel: mounted on first open and kept, so the conversation survives closing it. */
function AIPanel({ open, onClose, configured }: { open: boolean; onClose: () => void; configured: boolean }) {
  const panelRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const back = document.activeElement as HTMLElement | null;
    panelRef.current?.querySelector<HTMLElement>('textarea, button')?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); back?.focus(); };
  }, [open, onClose]);
  return (
    <div className={open ? 'fixed inset-0 z-50' : 'hidden'} aria-hidden={!open}>
      <button aria-label="Close the assistant" tabIndex={-1} onClick={onClose} className="absolute inset-0 bg-[#17261F]/30" />
      <div ref={panelRef} role="dialog" aria-modal="true" aria-label="AI financial assistant"
        className="absolute inset-y-0 right-0 flex w-full max-w-md flex-col bg-white shadow-2xl">
        <button onClick={onClose} aria-label="Close" title="Close"
          className={`absolute right-3 top-2.5 z-10 rounded-md p-1.5 text-[#17261F]/60 hover:bg-[#F6F9F4] hover:text-[#17261F] ${FOCUS}`}>
          <X size={18} aria-hidden="true" />
        </button>
        <AskAI fill configured={configured} profit base="/api/ai/finance" title="AI financial assistant"
          intro="Answers are calculated by GROZIA from your bills, refunds, expenses and cash records; AI explains them and cannot change any record."
          placeholder="e.g. Why did net profit fall this month?" suggestions={SUGGESTIONS} />
      </div>
    </div>
  );
}
