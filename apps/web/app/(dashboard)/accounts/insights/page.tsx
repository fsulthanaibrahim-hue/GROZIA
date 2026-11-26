'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, Lightbulb, Loader2, RefreshCw, Search, Sparkles, TrendingDown, TrendingUp, Minus } from 'lucide-react';
import { dateOnly, dateTime, fetchShared, inr } from '@/lib/billing';
import { EXPENSE_CATEGORIES, pct, send, todayIST } from '@/lib/accounts';
import { FinanceAnalysis, FinanceInsights, Figures, ProductFigure, Signal } from '@/lib/finance';
import { FOCUS } from '@/components/billing';
import { BarChart, LOSS, PROFIT, SERIES, ShareBars } from '@/components/charts';
import { CARD, ErrorBox, Panel, Range, RangePicker, SMALL_INPUT, Skeleton, rangeFor } from '@/components/accounts-ui';
import { AskAI } from '@/components/ai-insights';
import { hardRedirect } from '@/lib/navigation';

/** A whole calendar month (to today for the current month): the "Monthly" filter. */
function monthRange(month: string): Range {
  const [y, m] = month.split('-').map(Number);
  const last = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
  const today = todayIST();
  return { preset: 'custom', from: `${month}-01`, to: last > today ? today : last };
}

/**
 * Accounts > AI insights. Every figure is calculated by the API from the database (/api/ai/finance/insights, the same
 * rules as Profit & loss); Claude writes the analysis and answers questions from those figures only.
 */
export default function FinanceInsightsPage() {
  const [range, setRange] = useState<Range>(rangeFor('month'));
  const [data, setData] = useState<FinanceInsights | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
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
  // figures on screen belong to the selected range (not a previous one still on screen while the next loads)
  const current = f && f.range.date_from === range.from && f.range.date_to === range.to ? f : null;

  return (
    <div className="space-y-5">
      {f && <Glance f={f} />}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <RangePicker value={range} onChange={setRange} />
          <label className="flex items-center gap-1.5 text-sm">Month
            <input type="month" aria-label="Choose a month" value={range.from.slice(0, 7)} max={todayIST().slice(0, 7)}
              onChange={e => e.target.value && setRange(monthRange(e.target.value))} className={SMALL_INPUT} />
          </label>
        </div>
        <button onClick={() => setTick(t => t + 1)} disabled={loading || !valid}
          className={`inline-flex items-center gap-2 rounded-md border border-[#17261F]/20 bg-white px-3 py-2 text-sm font-semibold hover:bg-[#F6F9F4] disabled:opacity-60 ${FOCUS}`}>
          <RefreshCw size={15} className={loading ? 'animate-spin' : ''} /> Refresh figures
        </button>
      </div>

      {error && <ErrorBox message={error} onRetry={() => setTick(t => t + 1)} />}
      {!current ? (!error && <Skeleton rows={3} />) : (
        <div className={`space-y-5 transition-opacity ${loading ? 'opacity-60' : ''}`} aria-busy={loading}>
          <p className="text-sm text-[#17261F]/65">
            <b className="text-[#17261F]">{current.range.label}</b> compared with {current.overview.previous.label}
          </p>
          <OverviewCards f={current} />
          {current.data_notes.length > 0 && <Notes notes={current.data_notes} />}
          <FindingsPanel f={current} />
          <AnalysisPanel key={`${range.from}|${range.to}`} range={range} analysis={data!.analysis} configured={data!.ai.configured}
            model={data!.ai.model} onWritten={a => setData(d => (d ? { ...d, analysis: a } : d))} />
          <RevenuePanel f={current} />
          <ProfitPanel f={current} />
          <ProductsPanel f={current} />
          <div className="grid gap-5 lg:grid-cols-2">
            <ExpensePanel f={current} />
            <CashPanel f={current} />
          </div>
          <TrendPanel f={current} />
        </div>
      )}

      {data && (
        <AskAI configured={data.ai.configured} profit base="/api/ai/finance" title="Ask AI about your finances"
          intro="Answers are calculated by GROZIA from your bills, refunds, expenses and cash records; the AI explains them and cannot change any record."
          placeholder="e.g. Why did net profit fall this month?"
          suggestions={[
            "What is today's total revenue?", 'What is my current gross profit?', 'What is my net profit this month?',
            'Which expense category has the highest spending?', 'Why has my profit decreased?', "Compare this month's revenue with last month.",
            'Which products generate the highest revenue?', 'Which products have low profit margins?',
            "How can I improve my supermarket's profitability?", 'Are my operating expenses increasing?',
          ]} />
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ building blocks */

function Change({ value, invert = false }: { value: number | null | undefined; invert?: boolean }) {
  if (value === null || value === undefined) return <span className="text-xs text-[#17261F]/50">no earlier figure</span>;
  const good = invert ? value < 0 : value > 0;
  const Icon = value > 0 ? TrendingUp : value < 0 ? TrendingDown : Minus;
  return (
    <span className={`inline-flex items-center gap-1 text-xs font-semibold ${value === 0 ? 'text-[#17261F]/60' : good ? 'text-[#1F5A34]' : 'text-[#9E2414]'}`}>
      <Icon size={13} /> {value > 0 ? '+' : ''}{value.toFixed(1)}%
    </span>
  );
}

const signed = (n: number) => `${n < 0 ? '−' : ''}${inr(Math.abs(n))}`;

/** Panel heading with the analysis period and what it is compared with. */
function Titled({ title, f }: { title: string; f: Figures }) {
  return (
    <span className="flex flex-col">
      <span>{title}</span>
      <span className="text-xs font-normal text-[#17261F]/55">{f.range.label} · compared with {f.range.compared_with}</span>
    </span>
  );
}

function Glance({ f }: { f: Figures }) {
  return (
    <section aria-label="Revenue at a glance" className="grid gap-3 sm:grid-cols-3">
      {f.at_a_glance.map(g => (
        <div key={g.period} className={`${CARD} px-4 py-3`}>
          <p className="text-xs font-medium text-[#17261F]/60">{g.label} revenue <span className="font-normal">· {g.range}</span></p>
          <p className="font-display mt-0.5 text-xl font-extrabold tabular-nums">{inr(g.gross_sales)}</p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-[#17261F]/60">
            <Change value={g.change_pct} /> vs {g.compared_with} ({inr(g.previous_gross_sales)})
          </p>
        </div>
      ))}
    </section>
  );
}

const MONEY_KEYS = /(sales|revenue|profit|cost|expenses|amount|previous$|increase|refunds|discounts|shortage|value|average_previous_3|average_before)/;
const PCT_KEYS = /(_pct|margin|_rate)$/;

/** A finding's figures as text: money as ₹, percentages as %, counts as numbers. */
function evidenceText(e: Record<string, unknown>): string {
  return Object.entries(e).filter(([k]) => k !== 'note' && k !== 'effect').map(([k, v]) => {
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
    return `${label}: ${EXPENSE_CATEGORIES[String(v)] ?? String(v)}`;
  }).join(' · ');
}

const SEVERITY: Record<string, string> = { high: 'bg-[#C8321E]/12 text-[#9E2414]', medium: 'bg-[#F2B705]/25 text-[#6B4E00]', low: 'bg-[#EAEFE7] text-[#17261F]/75' };

function FindingsPanel({ f }: { f: Figures }) {
  return (
    <Panel title={<span className="flex items-center gap-2"><Search size={16} /> <Titled title="What GROZIA found in the figures" f={f} /></span>}>
      {f.signals.length === 0 ? (
        <p className="text-sm text-[#17261F]/65">Nothing stands out for this period: no drop in sales or margin, no unusual expenses, low-margin products, discount or refund spikes.</p>
      ) : (
        <ul className="space-y-2.5">
          {f.signals.map(sg => <SignalRow key={sg.id} sg={sg} />)}
        </ul>
      )}
      <p className="mt-3 text-xs text-[#17261F]/55">Calculated by GROZIA from your records; AI recommendations must be based on these findings.</p>
    </Panel>
  );
}

function SignalRow({ sg }: { sg: Signal }) {
  return (
    <li className="flex items-start gap-2.5 text-sm">
      <span className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold capitalize ${SEVERITY[sg.severity]}`}>{sg.severity}</span>
      <span className="min-w-0">
        <b>{sg.kind === 'expense_increase' || sg.kind === 'unusual_expense'
          ? sg.title.replace(String(sg.evidence.category), EXPENSE_CATEGORIES[String(sg.evidence.category)] ?? String(sg.evidence.category))
          : sg.title}</b>
        <span className="block break-words text-xs text-[#17261F]/65">{evidenceText(sg.evidence)}</span>
      </span>
    </li>
  );
}

function OverviewCards({ f }: { f: Figures }) {
  const { current: c, change_pct: ch } = f.overview;
  const cards: { label: string; value: string; key: string; hint?: string; invert?: boolean; tone?: 'good' | 'bad' }[] = [
    { label: 'Gross sales', value: inr(c.gross_sales), key: 'gross_sales', hint: `${c.transactions} bills · avg ${c.average_bill !== null ? inr(c.average_bill) : '—'}` },
    { label: 'Net revenue', value: inr(c.net_revenue), key: 'net_revenue', hint: 'After refunds and GST' },
    { label: 'Gross profit', value: signed(c.gross_profit), key: 'gross_profit', hint: `Gross margin ${pct(c.gross_margin)}` },
    { label: 'Net profit', value: signed(c.net_profit), key: 'net_profit', hint: `Net margin ${pct(c.profit_margin)}`,
      tone: c.result === 'profit' ? 'good' : c.result === 'loss' ? 'bad' : undefined },
    { label: 'Operating expenses', value: inr(c.operating_expenses), key: 'operating_expenses', invert: true, hint: `${pct(c.expense_ratio)} of net revenue` },
    { label: 'Refunds paid', value: inr(c.refunds), key: 'refunds', invert: true, hint: `${c.refund_count} refund(s) · ${pct(c.refund_rate)} of sales` },
  ];
  return (
    <dl className="grid grid-cols-2 gap-3 md:grid-cols-3">
      {cards.map(k => (
        <div key={k.key} className={`${CARD} px-4 py-3.5`}>
          <dt className="text-xs font-medium text-[#17261F]/60">{k.label}</dt>
          <dd className={`font-display mt-1 break-words text-lg font-extrabold tabular-nums sm:text-xl ${k.tone === 'good' ? 'text-[#1F5A34]' : k.tone === 'bad' ? 'text-[#9E2414]' : ''}`}>{k.value}</dd>
          <dd className="mt-0.5"><Change value={ch[k.key]} invert={k.invert} /></dd>
          {k.hint && <dd className="mt-0.5 text-xs text-[#17261F]/55">{k.hint}</dd>}
        </div>
      ))}
    </dl>
  );
}

function Notes({ notes }: { notes: string[] }) {
  return (
    <div className="rounded-lg border border-[#F2B705]/50 bg-[#F2B705]/10 px-4 py-3 text-sm">
      <p className="mb-1 flex items-center gap-2 font-semibold"><AlertTriangle size={15} className="text-[#B8860B]" /> Before relying on these figures</p>
      <ul className="list-disc space-y-0.5 pl-5 text-[#17261F]/80">{notes.map(n => <li key={n}>{n}</li>)}</ul>
    </div>
  );
}

const PRIORITY: Record<string, string> = { high: 'bg-[#C8321E]/12 text-[#9E2414]', medium: 'bg-[#F2B705]/25 text-[#6B4E00]', low: 'bg-[#EAEFE7] text-[#17261F]/75' };

function AnalysisPanel({ range, analysis, configured, model, onWritten }: {
  range: Range; analysis: FinanceAnalysis | null; configured: boolean; model: string; onWritten: (a: FinanceAnalysis) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inFlight = useRef(false);

  const generate = useCallback(async () => {
    if (inFlight.current) return; // one request at a time, even on a double click
    inFlight.current = true;
    setBusy(true);
    setError('');
    const r = await send<{ analysis: FinanceAnalysis }>('/api/ai/finance/insights/generate', 'POST', { date_from: range.from, date_to: range.to });
    inFlight.current = false;
    setBusy(false);
    if (r.ok) onWritten(r.data.analysis);
    else setError(r.error);
  }, [range.from, range.to, onWritten]);

  const c = analysis?.content;
  const list = (title: string, items: string[]) => items.length > 0 && (
    <div>
      <h4 className="mb-1 text-sm font-semibold">{title}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm text-[#17261F]/85">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </div>
  );
  return (
    <Panel title={<span className="flex items-center gap-2"><Sparkles size={17} className="text-[#B8860B]" /> AI financial analysis</span>}
      action={configured && (
        <button onClick={generate} disabled={busy}
          className={`inline-flex items-center gap-2 rounded-md bg-[#17261F] px-3 py-2 text-sm font-semibold text-[#EAEFE7] hover:bg-[#25392F] disabled:opacity-60 ${FOCUS}`}>
          {busy ? <Loader2 size={15} className="animate-spin" /> : <Sparkles size={15} />}
          {busy ? 'Analysing…' : analysis ? (analysis.up_to_date ? 'Write again' : 'Update analysis') : 'Analyse this period'}
        </button>
      )}>
      {!configured ? (
        <p className="text-sm text-[#17261F]/65">The figures above work without AI. The written analysis and recommendations turn on when ANTHROPIC_API_KEY is added to services/api/.env.</p>
      ) : (
        <div className="space-y-4">
          {error && <ErrorBox message={error} onRetry={generate} />}
          {!c ? (
            !busy && <p className="text-sm text-[#17261F]/65">No analysis for this period yet. The AI reads the figures on this page and writes insights and recommendations; it never changes your records.</p>
          ) : (
            <>
              {!analysis.up_to_date && (
                <p className="rounded-md bg-[#F2B705]/15 px-3 py-2 text-sm">The figures changed after this analysis was written. Update it to include the latest records.</p>
              )}
              <p className="font-display text-lg font-semibold">{c.headline}</p>
              <div className="grid gap-4 md:grid-cols-3">
                {list('Revenue', c.revenue_insights)}
                {list('Profit', c.profit_insights)}
                {list('Expenses', c.expense_insights)}
              </div>
              {c.recommendations.length === 0 && (
            <p className="text-sm text-[#17261F]/65">No recommendations: the AI only recommends what GROZIA&rsquo;s findings support.</p>
          )}
          {c.recommendations.length > 0 && (
                <div>
                  <h4 className="mb-2 flex items-center gap-2 text-sm font-semibold"><Lightbulb size={15} className="text-[#B8860B]" /> Recommendations</h4>
                  <ul className="grid gap-3 md:grid-cols-2">
                    {c.recommendations.map((r, i) => (
                      <li key={i} className="rounded-lg border border-[#17261F]/10 p-3">
                        <div className="flex items-start justify-between gap-2">
                          <p className="font-semibold">{r.title}</p>
                          <span className={`shrink-0 rounded px-1.5 py-0.5 text-[11px] font-semibold capitalize ${PRIORITY[r.priority]}`}>{r.priority}</span>
                        </div>
                        <p className="mt-1 text-sm text-[#17261F]/80">{r.explanation}</p>
                        <div className="mt-2 rounded-md bg-[#F6F9F4] px-2.5 py-2 text-xs">
                          <p className="font-semibold text-[#17261F]/70">Supporting figures · {r.period} vs {r.compared_with}</p>
                          {(r.supporting ?? []).map(sg => (
                            <p key={sg.id} className="mt-0.5 break-words text-[#17261F]/70"><b>{sg.title}:</b> {evidenceText(sg.evidence)}</p>
                          ))}
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              <div className="grid gap-4 md:grid-cols-2">
                {list('Risks to watch', c.risks)}
                {list('Data gaps', c.data_gaps)}
              </div>
              <p className="text-xs text-[#17261F]/55">
                Written by AI ({analysis.model || model}) from GROZIA&rsquo;s figures for {dateOnly(analysis.date_from)} – {dateOnly(analysis.date_to)} · {dateTime(analysis.created_at)}. Advice only.
              </p>
            </>
          )}
        </div>
      )}
    </Panel>
  );
}

function RevenuePanel({ f }: { f: Figures }) {
  const r = f.revenue;
  const per = r.group === 'day' ? 'day' : r.group === 'week' ? 'week' : 'month';
  return (
    <Panel title={<Titled title="Revenue analysis" f={f} />}>
      <div className="mb-4 grid grid-cols-3 gap-3 text-sm">
        <div><p className="text-xs text-[#17261F]/60">Average bill</p><p className="font-semibold tabular-nums">{r.average_bill !== null ? inr(r.average_bill) : '—'}</p></div>
        <div><p className="text-xs text-[#17261F]/60">Discounts given</p><p className="font-semibold tabular-nums">{pct(r.discount_rate)} <span className="font-normal text-[#17261F]/55">of list price</span></p></div>
        <div><p className="text-xs text-[#17261F]/60">Refunds</p><p className="font-semibold tabular-nums">{pct(r.refund_rate)} <span className="font-normal text-[#17261F]/55">of sales</span></p></div>
      </div>
      {r.series.length === 0 ? <p className="py-6 text-center text-sm text-[#17261F]/60">No sales in this period.</p> : (
        <BarChart ariaLabel={`Net revenue and gross profit per ${per}`}
          groups={r.series.map(s => ({ label: s.label, values: [s.net_revenue, s.gross_profit] }))}
          series={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }]}
          legend={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }]} format={inr} />
      )}
      <div className="mt-5 grid gap-6 md:grid-cols-2">
        <div>
          <h3 className="mb-3 text-sm font-semibold">Payment methods</h3>
          <ShareBars format={inr} rows={r.payment_mix.map(m => ({ label: m.method === 'upi' ? 'UPI' : m.method[0].toUpperCase() + m.method.slice(1), amount: m.amount, note: `${m.bills} bills` }))} />
        </div>
        <div>
          <h3 className="mb-2 text-sm font-semibold">By category</h3>
          {r.by_category.length === 0 ? <p className="text-sm text-[#17261F]/60">No product sales.</p> : (
            <table className="w-full text-left text-sm">
              <thead><tr className="text-xs text-[#17261F]/60"><th className="py-1.5 font-medium">Category</th><th className="py-1.5 text-right font-medium">Sales</th><th className="py-1.5 text-right font-medium">Gross profit</th></tr></thead>
              <tbody>
                {r.by_category.map(c => (
                  <tr key={c.category} className="border-t border-[#17261F]/8">
                    <td className="py-1.5">{c.category} <span className="text-xs text-[#17261F]/55">{pct(c.share_pct)}</span></td>
                    <td className="py-1.5 text-right tabular-nums">{inr(c.net_sales)}</td>
                    <td className={`py-1.5 text-right tabular-nums ${c.gross_profit !== null && c.gross_profit < 0 ? 'text-[#9E2414]' : ''}`}>{c.gross_profit === null ? <span className="text-xs text-[#17261F]/55">cost missing</span> : signed(c.gross_profit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </Panel>
  );
}

const COMPARE: [string, string, boolean?][] = [
  ['gross_sales', 'Gross sales'], ['discounts', 'Discounts', true], ['refunds', 'Refunds', true], ['gst_collected', 'GST collected'],
  ['net_revenue', 'Net revenue'], ['cogs', 'Cost of goods sold', true], ['gross_profit', 'Gross profit'],
  ['operating_expenses', 'Operating expenses', true], ['net_profit', 'Net profit'],
];

function ProductList({ title, rows, empty }: { title: string; rows: ProductFigure[]; empty: string }) {
  return (
    <div>
      <h3 className="mb-2 text-sm font-semibold">{title}</h3>
      {rows.length === 0 ? <p className="text-sm text-[#17261F]/60">{empty}</p> : (
        <ol className="space-y-1.5 text-sm">
          {rows.map(p => (
            <li key={`${p.product_id}-${p.name}`} className="flex justify-between gap-3">
              <span className="truncate">{p.name} <span className="text-xs text-[#17261F]/55">{p.units_sold} sold</span></span>
              <span className={`shrink-0 tabular-nums ${(p.gross_profit ?? 0) < 0 ? 'text-[#9E2414]' : ''}`}>{signed(p.gross_profit ?? 0)} <span className="text-xs text-[#17261F]/55">{pct(p.margin_pct)}</span></span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function ProfitPanel({ f }: { f: Figures }) {
  const { current: c, previous: p, change_pct: ch } = f.overview;
  return (
    <Panel title={<Titled title="Profit & loss comparison" f={f} />}>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm sm:min-w-[520px]">
          <thead><tr className="border-b border-[#17261F]/10 text-xs text-[#17261F]/60">
            <th className="py-2 font-medium">Figure</th><th className="py-2 text-right font-medium">{f.range.label}</th>
            <th className="py-2 text-right font-medium">{p.label}</th><th className="py-2 text-right font-medium">Change</th>
          </tr></thead>
          <tbody>
            {COMPARE.map(([k, label, invert]) => (
              <tr key={k} className={`border-b border-[#17261F]/8 last:border-b-0 ${k === 'net_profit' ? 'font-semibold' : ''}`}>
                <td className="py-2">{label}</td>
                <td className="py-2 text-right tabular-nums">{signed(c[k as keyof typeof c] as number)}</td>
                <td className="py-2 text-right tabular-nums text-[#17261F]/70">{signed(p[k as keyof typeof p] as number)}</td>
                <td className="py-2 text-right"><Change value={ch[k]} invert={invert} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function ProductsPanel({ f }: { f: Figures }) {
  const r = f.revenue;
  return (
    <Panel title={<Titled title="Product profitability" f={f} />}>
      <div className="grid gap-6 md:grid-cols-2">
        <div>
          <h3 className="mb-2 text-sm font-semibold">Best revenue-generating products</h3>
          {r.top_revenue_products.length === 0 ? <p className="text-sm text-[#17261F]/60">No product sales.</p> : (
            <ol className="space-y-1.5 text-sm">
              {r.top_revenue_products.map(p => (
                <li key={`${p.product_id}-${p.name}`} className="flex justify-between gap-3">
                  <span className="truncate">{p.name} <span className="text-xs text-[#17261F]/55">{p.units_sold} sold</span></span>
                  <span className="shrink-0 tabular-nums">{inr(p.net_sales)} <span className="text-xs text-[#17261F]/55">{p.margin_pct === null ? 'margin unknown' : pct(p.margin_pct)}</span></span>
                </li>
              ))}
            </ol>
          )}
        </div>
        <ProductList title="Most profitable products" rows={r.top_profit_products} empty="No sold product has a purchase cost yet." />
        <ProductList title={`Low profit margin (under ${r.low_margin_threshold_pct}%)`} rows={r.low_margin_products} empty="Every costed product earns a healthy margin." />
        <div>
          <h3 className="mb-2 text-sm font-semibold">Declining profitability</h3>
          {f.profit_changes.length === 0 ? <p className="text-sm text-[#17261F]/60">No product&rsquo;s gross profit fell by 25% or more.</p> : (
            <ol className="space-y-1.5 text-sm">
              {f.profit_changes.map(p => (
                <li key={`${p.product_id}-${p.name}`} className="flex justify-between gap-3">
                  <span className="truncate">{p.name} <span className="text-xs text-[#17261F]/55">{p.previous_units_sold} → {p.units_sold} sold</span></span>
                  <span className="shrink-0 tabular-nums">{signed(p.previous_gross_profit)} → {signed(p.gross_profit)}</span>
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>
      {r.products_without_cost.length > 0 && (
        <p className="mt-4 text-xs text-[#17261F]/60">No purchase cost recorded (profit unknown, never counted as zero cost): {r.products_without_cost.join(', ')}.</p>
      )}
    </Panel>
  );
}

function ExpensePanel({ f }: { f: Figures }) {
  const e = f.expenses;
  const label = (k: string) => EXPENSE_CATEGORIES[k] ?? k;
  return (
    <Panel title={<Titled title="Expense insights" f={f} />}>
      <div className="mb-4 flex flex-wrap items-baseline gap-x-4 gap-y-1 text-sm">
        <span className="font-display text-2xl font-extrabold tabular-nums">{inr(e.total)}</span>
        <Change value={e.change_pct} invert />
        <span className="text-[#17261F]/60">{e.entries} entries · {pct(e.expense_ratio)} of net revenue</span>
      </div>
      {e.by_category.filter(r => r.amount > 0).length === 0 ? <p className="text-sm text-[#17261F]/60">No expenses recorded in this period.</p> : (
        <ShareBars format={inr} rows={e.by_category.filter(r => r.amount > 0).map(r => ({
          label: label(r.category), amount: r.amount,
          note: r.change_pct === null ? 'new' : `${r.change_pct > 0 ? '+' : ''}${r.change_pct.toFixed(0)}% vs before`,
        }))} />
      )}
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        <div>
          <h3 className="mb-1.5 text-sm font-semibold">Increasing</h3>
          {e.increasing.length === 0 ? <p className="text-sm text-[#17261F]/60">No category grew against the previous period.</p> : (
            <ul className="space-y-1 text-sm">
              {e.increasing.map(r => (
                <li key={r.category} className="flex justify-between gap-2">
                  <span>{label(r.category)}</span>
                  <span className="tabular-nums text-[#9E2414]">+{inr(r.increase)} <span className="text-xs">({r.change_pct}%)</span></span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div>
          <h3 className="mb-1.5 text-sm font-semibold">Unusual changes</h3>
          {e.unusual.length === 0 ? <p className="text-sm text-[#17261F]/60">Nothing unusual against {e.baseline}.</p> : (
            <ul className="space-y-1 text-sm">
              {e.unusual.map(r => (
                <li key={r.category}><b>{label(r.category)}</b> {inr(r.amount)} <span className="text-xs text-[#17261F]/60">— {r.reason}</span></li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Panel>
  );
}

function CashPanel({ f }: { f: Figures }) {
  const c = f.cash;
  return (
    <Panel title={<span className="flex flex-col"><span>Cash verification</span><span className="text-xs font-normal text-[#17261F]/55">{f.range.label} · counted cash vs expected cash; separate from profit</span></span>}>
      <dl className="grid grid-cols-3 gap-3 text-sm">
        <div><dt className="text-xs text-[#17261F]/60">Matched</dt><dd className="font-display text-2xl font-extrabold">{c.matched}</dd></div>
        <div><dt className="text-xs text-[#17261F]/60">Short</dt><dd className={`font-display text-2xl font-extrabold ${c.shortage ? 'text-[#9E2414]' : ''}`}>{c.shortage}</dd></div>
        <div><dt className="text-xs text-[#17261F]/60">Excess</dt><dd className="font-display text-2xl font-extrabold">{c.excess}</dd></div>
      </dl>
      <p className="mt-3 text-sm text-[#17261F]/75">
        Net difference <b className="tabular-nums">{signed(c.net_difference)}</b> over {c.days_verified} verified day(s)
        {c.largest_shortage && <> · largest shortage {signed(c.largest_shortage.difference)} on {dateOnly(c.largest_shortage.date)}</>}.
      </p>
      {c.unverified_count > 0 && (
        <p className="mt-2 rounded-md bg-[#F2B705]/15 px-3 py-2 text-sm">
          {c.unverified_count} day(s) with cash sales not verified: {c.unverified_cash_days.slice(0, 5).map(d => dateOnly(d)).join(', ')}{c.unverified_count > 5 ? '…' : ''}
        </p>
      )}
    </Panel>
  );
}

function TrendPanel({ f }: { f: Figures }) {
  return (
    <Panel title={<span className="flex flex-col"><span>Revenue, profit and expense trends</span><span className="text-xs font-normal text-[#17261F]/55">Last six months, up to {dateOnly(f.range.date_to)}</span></span>}>
      <BarChart ariaLabel="Net revenue, gross profit and operating expenses per month"
        groups={f.trend.map(m => ({ label: m.month, values: [m.net_revenue, m.gross_profit, m.operating_expenses] }))}
        series={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }, { name: 'Operating expenses', color: SERIES[2] }]}
        legend={[{ name: 'Net revenue', color: SERIES[0] }, { name: 'Gross profit', color: SERIES[1] }, { name: 'Operating expenses', color: SERIES[2] }]}
        format={inr} />
      <div className="mt-4">
        <BarChart ariaLabel="Net profit per month" height={160} groups={f.trend.map(m => ({ label: m.month, values: [m.net_profit] }))}
          series={[{ name: 'Net profit', color: PROFIT }]} colorFor={v => (v < 0 ? LOSS : PROFIT)} format={inr} />
      </div>
      <div className="mt-4 overflow-x-auto">
        <table className="m-hide-3 m-hide-4 w-full text-left text-sm sm:min-w-[620px]">
          <thead><tr className="border-b border-[#17261F]/10 text-xs text-[#17261F]/60">
            {['Month', 'Net revenue', 'Gross profit', 'Expenses', 'Net profit', 'Margin'].map(h => <th key={h} className={`py-2 font-medium ${h === 'Month' ? '' : 'text-right'}`}>{h}</th>)}
          </tr></thead>
          <tbody>
            {f.trend.map(m => (
              <tr key={m.key} className="border-b border-[#17261F]/8 last:border-b-0">
                <td className="py-2">{m.month}</td>
                <td className="py-2 text-right tabular-nums">{inr(m.net_revenue)}</td>
                <td className="py-2 text-right tabular-nums">{signed(m.gross_profit)}</td>
                <td className="py-2 text-right tabular-nums">{inr(m.operating_expenses)}</td>
                <td className={`py-2 text-right font-semibold tabular-nums ${m.net_profit < 0 ? 'text-[#9E2414]' : ''}`}>{signed(m.net_profit)}</td>
                <td className="py-2 text-right tabular-nums">{pct(m.profit_margin)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}
