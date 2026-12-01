'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { AIStatusNotice } from '@/components/ai-status';
import {
  Sparkles, RefreshCw, TrendingUp, TrendingDown, Minus, Send, MessageSquarePlus, Lightbulb, AlertTriangle, Database, Loader2,
} from 'lucide-react';
import { dateTime, fetchShared, getJSON, inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { Analysis, ChatMessage, Figures, InsightsResponse, PERIODS, Period, ProductRow, askAI } from '@/lib/ai';
import { BarChart, SERIES } from '@/components/charts';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';

const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';
const signed = (n: number) => `${n < 0 ? '−' : ''}${inr(Math.abs(n))}`;
const shortDate = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' });

/**
 * AI Business Insights for the Dashboard (Owner, Store Manager, Accountant).
 * Every number here is calculated by GROZIA from the database (/api/ai/insights); Claude only writes the
 * analysis and answers questions from those figures. Profit figures appear only for users with Accounts access.
 */
export function AIInsights() {
  const [period, setPeriod] = useState<Period>('week');
  const [data, setData] = useState<InsightsResponse | null>(null);
  const [error, setError] = useState('');
  const [hidden, setHidden] = useState(false);
  // Which period an analysis is being written for (null = none). Results only ever land on that period.
  const [generatingFor, setGeneratingFor] = useState<Period | null>(null);
  const periodRef = useRef(period);
  useEffect(() => { periodRef.current = period; }, [period]);
  const [genError, setGenError] = useState('');
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    fetchShared(`/api/ai/insights?period=${period}`, ctrl.signal)
      .then(r => {
        if (r.status === 403) { setHidden(true); return; } // not available for this role: leave the dashboard as it was
        if (!r.ok) throw new Error(r.error || 'Could not load the business figures.');
        setData(r.data as InsightsResponse);
        setError('');
      })
      .catch(e => { if (e.name !== 'AbortError') setError(e.message); });
    return () => ctrl.abort();
  }, [period, tick]);

  const generate = async () => {
    const forPeriod = period;
    setGeneratingFor(forPeriod);
    setGenError('');
    const r = await send<{ analysis: Analysis; reused: boolean }>('/api/ai/insights/generate', 'POST', { period: forPeriod });
    setGeneratingFor(null);
    // If the user switched period meanwhile, don't show this analysis there; it is stored and appears on its own period.
    if (periodRef.current !== forPeriod) return;
    if (r.ok) setData(d => (d && d.figures.period.key === forPeriod ? { ...d, analysis: r.data.analysis } : d));
    else setGenError(r.error);
  };
  const generating = generatingFor === period;

  if (hidden) return null;
  const f = data?.figures;
  const showing = f?.period.key === period ? f : null;

  return (
    <section aria-labelledby="ai-insights-title" className={`${CARD} mt-8 overflow-hidden`}>
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#17261F]/10 bg-[#17261F] px-5 py-4 text-[#EAEFE7]">
        <div>
          <h2 id="ai-insights-title" className="font-display flex items-center gap-2 text-xl font-bold">
            <Sparkles size={20} className="text-[#F2B705]" /> AI Business Insights
          </h2>
          <p className="mt-0.5 text-xs text-[#EAEFE7]/70">
            {showing ? <>Analysing <b className="text-[#EAEFE7]">{showing.period.range_label}</b> against {showing.comparison.previous.label} · from your sales records</> : 'Loading figures…'}
          </p>
        </div>
        <div role="tablist" aria-label="Period" className="flex flex-wrap gap-1 rounded-lg bg-white/10 p-1">
          {PERIODS.map(([k, label]) => (
            <button key={k} role="tab" aria-selected={period === k} onClick={() => { setPeriod(k); setGenError(''); }}
              className={`rounded-md px-3 py-1.5 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-[#F2B705] ${period === k ? 'bg-[#F2B705] text-[#17261F]' : 'text-[#EAEFE7]/80 hover:bg-white/10'}`}>
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="space-y-6 p-5">
        {error && <ErrorBox message={error} onRetry={() => setTick(t => t + 1)} />}
        {!showing ? (!error && <Skeleton rows={3} />) : (
          <>
            <KeyCards f={showing} />
            <div className="grid gap-5 lg:grid-cols-5">
              <TrendPanel f={showing} />
              <ProductsPanel f={showing} />
            </div>
            <AnalysisPanel
              analysis={data!.analysis} configured={data!.ai.configured} model={data!.ai.model} profit={showing.scope.profit}
              generating={generating} error={genError} onGenerate={generate}
            />
            {!data!.analysis && <DataNotes notes={showing.data_notes} />}
          </>
        )}
        {/* No chat here: questions are asked on the AI Assistant page (sidebar), the one shared chat. */}
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ figures */

function Change({ pct, invert = false }: { pct: number | null | undefined; invert?: boolean }) {
  if (pct === null || pct === undefined) {
    return <span className="inline-flex items-center gap-1 text-xs text-[#17261F]/55"><Minus size={12} /> nothing to compare</span>;
  }
  const up = pct > 0;
  const good = invert ? !up : up;
  const Icon = pct === 0 ? Minus : up ? TrendingUp : TrendingDown;
  return (
    <span className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-semibold tabular-nums ${pct === 0 ? 'bg-[#17261F]/8 text-[#17261F]/70' : good ? 'bg-[#3E8E5A]/12 text-[#1F5A34]' : 'bg-[#C8321E]/10 text-[#9E2414]'}`}>
      <Icon size={12} /> {pct > 0 ? '+' : ''}{pct.toFixed(1)}%
    </span>
  );
}

function KeyCards({ f }: { f: Figures }) {
  const { current: c, previous: p, change_pct: ch } = f.comparison;
  const cards: { label: string; value: string; pct: number | null | undefined; prev: string; invert?: boolean }[] = [
    { label: 'Gross sales', value: inr(c.gross_sales), pct: ch.gross_sales, prev: inr(p.gross_sales) },
    { label: 'Bills', value: String(c.transactions), pct: ch.transactions, prev: String(p.transactions) },
    { label: 'Average bill', value: c.average_bill === null ? '—' : inr(c.average_bill), pct: ch.average_bill, prev: p.average_bill === null ? '—' : inr(p.average_bill) },
  ];
  if (f.scope.profit && c.net_profit !== undefined) {
    cards.push({ label: c.net_profit < 0 ? 'Net loss' : 'Net profit', value: signed(c.net_profit), pct: ch.net_profit, prev: signed(p.net_profit ?? 0) });
  } else {
    cards.push({ label: 'Refunds paid', value: inr(c.refunds), pct: ch.refunds, prev: inr(p.refunds), invert: true });
  }
  return (
    <dl className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {cards.map(k => (
        <div key={k.label} className="rounded-lg border border-[#17261F]/12 bg-[#F6F9F4] px-4 py-3">
          <dt className="text-xs font-semibold text-[#17261F]/60">{k.label}</dt>
          <dd className="font-display mt-1 text-2xl font-extrabold tabular-nums">{k.value}</dd>
          <dd className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[#17261F]/55">
            <Change pct={k.pct} invert={k.invert} /> <span>was {k.prev}</span>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function TrendPanel({ f }: { f: Figures }) {
  const pts = f.trend_30_days;
  const { peak_weekday: day, peak_hour: hour, best_day: best } = f.patterns;
  return (
    <div className="lg:col-span-3">
      <h3 className="font-display mb-2 text-base font-semibold">Sales, last 30 days</h3>
      <BarChart ariaLabel="Gross sales per day over the last 30 days" format={inr} height={200}
        series={[{ name: 'Gross sales', color: SERIES[0] }]}
        groups={pts.map(p => ({ label: shortDate(p.date), values: [p.gross_sales] }))} />
      <dl className="mt-3 grid gap-2 text-sm sm:grid-cols-3">
        <div><dt className="text-xs text-[#17261F]/55">Busiest weekday</dt><dd className="font-semibold">{day ? `${day.weekday} · ${inr(day.gross_sales)}` : '—'}</dd></div>
        <div><dt className="text-xs text-[#17261F]/55">Peak hour</dt><dd className="font-semibold">{hour ? `${hour.hour} · ${hour.bills} bills` : '—'}</dd></div>
        <div><dt className="text-xs text-[#17261F]/55">Best day</dt><dd className="font-semibold">{best ? `${shortDate(best.date)} · ${inr(best.gross_sales)}` : '—'}</dd></div>
      </dl>
      <p className="mt-1 text-xs text-[#17261F]/50">Peaks cover {shortDate(f.patterns.date_from)} – {shortDate(f.patterns.date_to)}.</p>
    </div>
  );
}

function ProductList({ title, rows, value, empty }: { title: string; rows: ProductRow[]; value: (p: ProductRow) => string; empty: string }) {
  return (
    <div>
      <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-[#17261F]/55">{title}</h4>
      {rows.length === 0 ? <p className="text-sm text-[#17261F]/50">{empty}</p> : (
        <ol className="space-y-1 text-sm">
          {rows.slice(0, 3).map((p, i) => (
            <li key={`${p.name}-${i}`} className="flex justify-between gap-3">
              <span className="min-w-0 truncate"><span className="mr-1.5 text-[#17261F]/40 tabular-nums">{i + 1}</span>{p.name}</span>
              <span className="shrink-0 font-semibold tabular-nums">{value(p)}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

function ProductsPanel({ f }: { f: Figures }) {
  const pr = f.products;
  const t = pr.trends;
  return (
    <div className="space-y-4 lg:col-span-2">
      <h3 className="font-display text-base font-semibold">Products · {f.period.label.toLowerCase()}</h3>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
        <ProductList title="Best sellers" rows={pr.best_sellers} value={p => `${p.units_sold} sold`} empty="No sales yet." />
        <ProductList title="Highest revenue" rows={pr.top_revenue} value={p => inr(p.net_sales)} empty="No sales yet." />
        {f.scope.profit && (
          <ProductList title="Most profit" rows={pr.top_profit} value={p => signed(p.gross_profit ?? 0)} empty="No sales with a known purchase cost." />
        )}
      </div>
      <div className="rounded-lg border border-[#17261F]/12 p-3 text-sm">
        <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-[#17261F]/55">Watch list · {t.current} vs {t.previous}</h4>
        <ul className="space-y-1">
          {t.declining.slice(0, 2).map(p => (
            <li key={`d-${p.name}`} className="flex items-center gap-1.5"><TrendingDown size={14} className="text-[#C8321E]" /> {p.name}: {p.units_before} → {p.units_now} units</li>
          ))}
          {t.rising.slice(0, 2).map(p => (
            <li key={`r-${p.name}`} className="flex items-center gap-1.5"><TrendingUp size={14} className="text-[#25673D]" /> {p.name}: {p.units_before} → {p.units_now} units</li>
          ))}
          {t.slow_movers_total > 0 && (
            <li className="text-[#17261F]/70">{t.slow_movers_total} slow mover{t.slow_movers_total === 1 ? '' : 's'} (0–1 sold), e.g. {t.slow_movers.slice(0, 2).map(s => s.name).join(', ')}</li>
          )}
          {!t.declining.length && !t.rising.length && !t.slow_movers_total && <li className="text-[#17261F]/50">Nothing unusual.</li>}
        </ul>
      </div>
    </div>
  );
}

function DataNotes({ notes }: { notes: string[] }) {
  if (!notes.length) return null;
  return (
    <ul className="space-y-1 rounded-lg bg-[#F6F9F4] px-4 py-3 text-xs text-[#17261F]/65">
      {notes.map(n => <li key={n} className="flex gap-2"><Database size={13} className="mt-0.5 shrink-0" /> {n}</li>)}
    </ul>
  );
}

/* ------------------------------------------------------------------ AI analysis */

const PRIORITY: Record<string, string> = {
  high: 'bg-[#C8321E]/10 text-[#9E2414]', medium: 'bg-[#F2B705]/25 text-[#5C4500]', low: 'bg-[#17261F]/8 text-[#17261F]/70',
};

function AnalysisPanel({ analysis, configured, model, profit, generating, error, onGenerate }: {
  analysis: Analysis | null; configured: boolean; model: string; profit: boolean; generating: boolean; error: string; onGenerate: () => void;
}) {
  const sections: [string, string[]][] = analysis
    ? [['Sales', analysis.content.sales_insights], ...(profit ? [['Revenue & profit', analysis.content.profit_insights] as [string, string[]]] : []),
       ['Products', analysis.content.product_insights]]
    : [];
  return (
    <div className="rounded-xl border border-[#F2B705]/50 bg-[#FFFBEA] p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h3 className="font-display flex items-center gap-2 text-lg font-bold"><Lightbulb size={18} className="text-[#B8860B]" /> AI analysis</h3>
        {configured && (
          <button onClick={onGenerate} disabled={generating}
            className={`inline-flex items-center gap-2 rounded-md bg-[#17261F] px-3 py-1.5 text-sm font-semibold text-[#EAEFE7] hover:bg-[#25392F] disabled:opacity-60 ${FOCUS}`}>
            {generating ? <Loader2 size={15} className="animate-spin" /> : analysis ? <RefreshCw size={15} /> : <Sparkles size={15} />}
            {generating ? 'Analysing…' : analysis ? (analysis.up_to_date ? 'Refresh' : 'Update analysis') : 'Generate AI analysis'}
          </button>
        )}
      </div>
      {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      {generating && <p className="mt-3 text-sm text-[#17261F]/65" role="status">Claude is reading this period&rsquo;s figures. This can take up to a minute.</p>}
      {!configured && <AIStatusNotice context="analysis" className="mt-3 bg-white/70" />}
      {configured && !analysis && !generating && (
        <p className="mt-2 text-sm text-[#17261F]/70">Generate a written analysis and recommendations from the figures above.</p>
      )}
      {analysis && (
        <div className="mt-3 space-y-4">
          {!analysis.up_to_date && (
            <p className="flex items-center gap-2 rounded-md bg-white/70 px-3 py-2 text-xs font-semibold text-[#6B3A0A]">
              <AlertTriangle size={14} /> New sales or changes since this analysis was written. Update it to include them.
            </p>
          )}
          <p className="font-display text-lg font-semibold leading-snug">{analysis.content.headline}</p>
          <div className="grid gap-4 md:grid-cols-3">
            {sections.filter(([, items]) => items.length).map(([title, items]) => (
              <div key={title}>
                <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-[#17261F]/55">{title}</h4>
                <ul className="list-disc space-y-1 pl-4 text-sm">{items.map((s, i) => <li key={i}>{s}</li>)}</ul>
              </div>
            ))}
          </div>
          {analysis.content.recommendations.length > 0 && (
            <div>
              <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-[#17261F]/55">Recommendations</h4>
              <ul className="grid gap-2 md:grid-cols-2">
                {analysis.content.recommendations.map((r, i) => (
                  <li key={i} className="rounded-lg border border-[#17261F]/10 bg-white px-3 py-2.5 text-sm">
                    <p className="flex items-start justify-between gap-2 font-semibold">
                      {r.title}
                      <span className={`shrink-0 rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${PRIORITY[r.priority]}`}>{r.priority}</span>
                    </p>
                    <p className="mt-0.5 text-[#17261F]/75">{r.detail}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {analysis.content.data_gaps.length > 0 && (
            <p className="text-xs text-[#17261F]/60"><b>Limits:</b> {analysis.content.data_gaps.join(' ')}</p>
          )}
          <p className="text-xs text-[#17261F]/50">
            Written by AI ({analysis.model || model}) from GROZIA&rsquo;s figures for {shortDate(analysis.date_from)} – {shortDate(analysis.date_to)} · {dateTime(analysis.created_at)}.
            Check important decisions against the Accounts pages.
          </p>
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ Ask AI */

const SUGGESTIONS = [
  "What were today's total sales?",
  'Which product generated the highest revenue this month?',
  'What is the current profit this month?',
  'Which products have declining sales?',
  "How are this month's sales compared with last month?",
  'What business improvements do you recommend?',
];

/** **bold**, "- " bullets and paragraphs - the only formatting the assistant is asked to use. Rendered as text (no HTML). */
export function Answer({ text }: { text: string }) {
  // A small, safe subset of Markdown: paragraphs, "- " bullets, **bold**, "### " headings and | tables |.
  // Everything is rendered as text (no HTML), so nothing in an answer can run as code.
  const inline = (s: string) => s.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : <span key={i}>{part}</span>);
  const cells = (row: string) => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  const blocks: React.ReactNode[] = [];
  let list: string[] = [];
  let rows: string[] = [];
  const flushList = () => {
    if (list.length) blocks.push(<ul key={`u${blocks.length}`} className="list-disc space-y-0.5 pl-5">{list.map((l, i) => <li key={i}>{inline(l)}</li>)}</ul>);
    list = [];
  };
  const flushTable = () => {
    if (rows.length) {
      const body = rows.filter(r => !/^\s*\|?\s*:?-{2,}/.test(r));  // drop the |---| separator line
      const [head, ...rest] = body.map(cells);
      blocks.push(
        <div key={`t${blocks.length}`} className="overflow-x-auto rounded-md border border-[#17261F]/12 bg-white">
          <table className="w-full text-left text-[13px]">
            {head && <thead className="bg-[#EAEFE7]/70"><tr>{head.map((h, i) => <th key={i} scope="col" className="px-2.5 py-1.5 font-semibold">{inline(h)}</th>)}</tr></thead>}
            <tbody>{rest.map((r, i) => (
              <tr key={i} className="border-t border-[#17261F]/8">{r.map((c, j) => <td key={j} className="px-2.5 py-1.5 align-top tabular-nums">{inline(c)}</td>)}</tr>
            ))}</tbody>
          </table>
        </div>,
      );
    }
    rows = [];
  };
  for (const line of text.split('\n')) {
    if (/^\s*\|.*\|\s*$/.test(line)) { flushList(); rows.push(line); continue; }
    flushTable();
    if (/^\s*[-•*]\s+/.test(line)) list.push(line.replace(/^\s*[-•*]\s+/, ''));
    else {
      flushList();
      const h = /^\s*#{1,4}\s+(.*)$/.exec(line);
      if (h) blocks.push(<p key={`h${blocks.length}`} className="font-display pt-1 text-[15px] font-semibold">{inline(h[1])}</p>);
      else if (line.trim()) blocks.push(<p key={`p${blocks.length}`}>{inline(line)}</p>);
    }
  }
  flushList();
  flushTable();
  return <div className="space-y-2">{blocks}</div>;
}

type AskOptions = {
  base?: string; // API prefix: /api/ai (business) or /api/ai/inventory
  title?: string;
  intro?: string;
  suggestions?: string[];
  placeholder?: string;
  fill?: boolean; // fill the parent's height (a side panel) instead of a fixed-height box
};

/** The question-and-answer panel, shared by the dashboard's business assistant and the AI Inventory Assistant. */
export function AskAI({ configured, profit, base = '/api/ai', title = 'Ask AI about your business', intro, suggestions, placeholder, fill = false }:
  { configured: boolean; profit: boolean } & AskOptions) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const listRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Continue the most recent conversation, if there is one.
  useEffect(() => {
    (async () => {
      try {
        const list = await getJSON<{ id: number }[]>(`${base}/conversations`);
        if (!list?.length) return;
        const conv = await getJSON<{ id: number; messages: ChatMessage[] }>(`${base}/conversations/${list[0].id}`);
        if (conv) { setConversationId(conv.id); setMessages(conv.messages.slice(-12)); }
      } catch { /* history is a convenience */ }
    })();
    return () => abortRef.current?.abort();
  }, [base]);

  // Keep the newest message in view by scrolling the chat box only (scrollIntoView would also scroll the page).
  useEffect(() => { const el = listRef.current; if (el) el.scrollTop = el.scrollHeight; }, [messages, status]);

  // Questions can always be typed and sent; without an API key the server answers 503 with the reason, shown in the chat.
  const busyRef = useRef(false);
  const ask = useCallback(async (q: string) => {
    const text = q.trim();
    if (!text || busyRef.current) return;
    if (text.length > 500) { setError('Please keep questions under 500 characters.'); return; }
    busyRef.current = true;
    setError('');
    setQuestion('');
    setBusy(true);
    setStatus('Thinking…');
    const used: string[] = [];
    setMessages(m => [...m, { role: 'user', content: text }, { role: 'assistant', content: '' }]);
    const update = (fn: (a: ChatMessage) => ChatMessage) => setMessages(m => [...m.slice(0, -1), fn(m[m.length - 1])]);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      await askAI(text, conversationId, {
        conversation: d => setConversationId(d.id),
        status: d => { used.push(d.text); setStatus(`${d.text}…`); update(a => ({ ...a, data_used: [...used] })); },
        text: d => { setStatus(''); update(a => ({ ...a, content: a.content + d.delta })); },
        reset: () => update(a => ({ ...a, content: '' })),
        done: d => update(a => ({ ...a, id: d.message_id, status: d.status, data_used: d.data_used, builtin: d.builtin })),
        error: d => update(a => ({ ...a, content: d.message, status: 'error' })),
      }, ctrl.signal, base);
    } catch (e) {
      if ((e as Error).name !== 'AbortError') {
        const message = (e as Error).message || 'The assistant could not answer right now. Please try again.';
        update(a => (a.content ? a : { ...a, content: message, status: 'error' }));
        setQuestion(cur => cur || text);
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
      setStatus('');
    }
  }, [conversationId, base]);

  return (
    <div className={fill ? 'flex h-full min-h-0 flex-col' : 'rounded-xl border border-[#17261F]/12'}>
      <div className={`flex flex-wrap items-center justify-between gap-2 border-b border-[#17261F]/10 px-4 py-3 ${fill ? 'pr-12' : ''}`}>
        <h3 className="font-display flex items-center gap-2 text-base font-semibold"><Sparkles size={16} className="text-[#B8860B]" /> {title}</h3>
        {messages.length > 0 && (
          <button onClick={() => { setMessages([]); setConversationId(null); setError(''); }} disabled={busy}
            className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-sm font-semibold text-[#17261F]/70 hover:bg-[#F6F9F4] disabled:opacity-50 ${FOCUS}`}>
            <MessageSquarePlus size={15} /> New conversation
          </button>
        )}
      </div>
      {!configured && <AIStatusNotice context="chat" className="mx-4 mt-3" />}
      <>
          <div ref={listRef} className={`${fill ? 'min-h-0 flex-1' : 'max-h-[420px]'} space-y-3 overflow-y-auto px-4 py-4`} aria-live="polite">
            {messages.length === 0 && (
              <div>
                <p className="mb-2 text-sm text-[#17261F]/65">
                  {intro ?? `Answers come from GROZIA’s own records${profit ? '' : ' (sales and products; profit figures need Accounts access)'}.`} Try:
                </p>
                <div className="flex flex-wrap gap-2">
                  {(suggestions ?? SUGGESTIONS).filter(s => profit || !/profit/i.test(s)).map(s => (
                    <button key={s} onClick={() => ask(s)} className={`rounded-full border border-[#17261F]/15 bg-white px-3 py-1.5 text-left text-sm hover:border-[#17261F]/40 ${FOCUS}`}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {messages.map((m, i) => m.role === 'user' ? (
              <div key={i} className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-[#17261F] px-3.5 py-2 text-sm text-[#EAEFE7]">{m.content}</div>
            ) : (
              <div key={i} className={`max-w-[95%] rounded-2xl rounded-bl-sm px-3.5 py-2.5 text-sm ${m.status === 'error' ? 'bg-[#C8321E]/8 text-[#7A1C10]' : 'bg-[#F6F9F4]'}`}>
                {m.content ? <Answer text={m.content} /> : <span className="inline-flex items-center gap-2 text-[#17261F]/60"><Loader2 size={14} className="animate-spin" /> {status || 'Thinking…'}</span>}
                {m.content && busy && i === messages.length - 1 && status && <p className="mt-1 text-xs text-[#17261F]/55">{status}</p>}
                {m.builtin && m.content && (
                  <p className="mt-2 text-[11px] font-semibold text-[#6B4E00]">Built-in answer calculated from your records (not AI)</p>
                )}
                {!!m.data_used?.length && (
                  <p className="mt-2 flex flex-wrap items-center gap-1 text-[11px] text-[#17261F]/55">
                    <Database size={11} /> {m.data_used.join(' · ')}
                  </p>
                )}
              </div>
            ))}
          </div>
          {error && <div className="px-4 pb-2"><ErrorBox message={error} /></div>}
          <form onSubmit={e => { e.preventDefault(); ask(question); }} className="flex items-end gap-2 border-t border-[#17261F]/10 p-3">
            <label htmlFor="ask-ai" className="sr-only">{title}</label>
            <textarea id="ask-ai" rows={1} maxLength={500} value={question}
              onChange={e => setQuestion(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); ask(question); } }}
              placeholder={placeholder ?? 'e.g. Which products sold best this week?'}
              className="max-h-32 min-h-[42px] flex-1 resize-y rounded-md border border-[#17261F]/20 bg-white px-3 py-2.5 text-sm outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705] disabled:opacity-60" />
            <button type="submit" disabled={busy || !question.trim()} aria-label="Ask"
              className={`inline-flex h-[42px] items-center gap-2 rounded-md bg-[#17261F] px-4 font-semibold text-[#EAEFE7] hover:bg-[#25392F] disabled:opacity-50 ${FOCUS}`}>
              {busy ? <Loader2 size={16} className="animate-spin" /> : <Send size={16} />} <span className="hidden sm:inline">Ask</span>
            </button>
          </form>
      </>
    </div>
  );
}
