'use client';

import Link from 'next/link';
import { AlertTriangle, ChevronLeft, ChevronRight, Info } from 'lucide-react';
import { Pnl, addDays, todayIST } from '@/lib/accounts';
import { FOCUS, INPUT } from '@/components/billing';

export const CARD = 'rounded-xl border border-[#17261F]/12 bg-white shadow-[0_1px_2px_rgba(23,38,31,0.04)]';
export const SMALL_INPUT = 'rounded-md border border-[#17261F]/20 bg-white px-3 py-2 text-sm outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705]';

export function Stat({ label, value, hint, tone }: { label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: 'good' | 'bad' }) {
  return (
    <div className={`${CARD} px-4 py-3.5`}>
      <dt className="text-xs font-medium text-[#17261F]/60">{label}</dt>
      <dd className={`font-display mt-1 truncate text-xl font-extrabold tabular-nums sm:text-2xl ${tone === 'good' ? 'text-[#1F5A34]' : tone === 'bad' ? 'text-[#9E2414]' : ''}`}>{value}</dd>
      {hint && <dd className="mt-0.5 text-xs text-[#17261F]/55">{hint}</dd>}
    </div>
  );
}

export function StatGrid({ children }: { children: React.ReactNode }) {
  return <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">{children}</dl>;
}

export function Panel({ title, action, children, className = '' }: { title: React.ReactNode; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section className={`${CARD} ${className}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#17261F]/10 px-5 py-3.5">
        <h2 className="font-display text-lg font-semibold">{title}</h2>
        {action}
      </div>
      <div className="p-5">{children}</div>
    </section>
  );
}

/** Single date with previous/next day buttons (never after today, IST). */
export function DateStepper({ value, onChange, id = 'date' }: { value: string; onChange: (d: string) => void; id?: string }) {
  const today = todayIST();
  return (
    <div className="flex items-center gap-1">
      <button onClick={() => onChange(addDays(value, -1))} aria-label="Previous day" className={`rounded-md border border-[#17261F]/20 bg-white p-2 hover:bg-[#F6F9F4] ${FOCUS}`}>
        <ChevronLeft size={16} />
      </button>
      <label htmlFor={id} className="sr-only">Date</label>
      <input id={id} type="date" value={value} max={today} onChange={e => e.target.value && onChange(e.target.value)} className={SMALL_INPUT} />
      <button onClick={() => onChange(addDays(value, 1))} disabled={value >= today} aria-label="Next day" className={`rounded-md border border-[#17261F]/20 bg-white p-2 hover:bg-[#F6F9F4] disabled:opacity-40 ${FOCUS}`}>
        <ChevronRight size={16} />
      </button>
      {value !== today && (
        <button onClick={() => onChange(today)} className={`ml-1 rounded-md px-2 py-2 text-sm font-semibold hover:bg-[#EAEFE7] ${FOCUS}`}>Today</button>
      )}
    </div>
  );
}

export type Range = { preset: 'today' | 'yesterday' | 'last7' | 'last30' | 'month' | 'custom'; from: string; to: string };

/** Shop dates (IST). "Last 7 days" and "Last 30 days" include today. */
export function rangeFor(preset: Range['preset'], from?: string, to?: string): Range {
  const today = todayIST();
  if (preset === 'today') return { preset, from: today, to: today };
  if (preset === 'yesterday') { const y = addDays(today, -1); return { preset, from: y, to: y }; }
  if (preset === 'last7') return { preset, from: addDays(today, -6), to: today };
  if (preset === 'last30') return { preset, from: addDays(today, -29), to: today };
  if (preset === 'month') return { preset, from: `${today.slice(0, 8)}01`, to: today };
  return { preset, from: from ?? today, to: to ?? today };
}

export function RangePicker({ value, onChange }: { value: Range; onChange: (r: Range) => void }) {
  const presets: [Range['preset'], string][] = [
    ['today', 'Today'], ['yesterday', 'Yesterday'], ['last7', 'Last 7 days'], ['last30', 'Last 30 days'], ['month', 'This month'], ['custom', 'Custom'],
  ];
  const invalid = value.preset === 'custom' && value.to < value.from;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div role="group" aria-label="Period" className="inline-flex flex-wrap rounded-lg border border-[#17261F]/15 bg-white p-1">
        {presets.map(([p, label]) => (
          <button key={p} aria-pressed={value.preset === p} onClick={() => onChange(rangeFor(p, value.from, value.to))}
            className={`rounded-md px-3 py-1.5 text-sm font-semibold ${FOCUS} ${value.preset === p ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-[#F6F9F4]'}`}>
            {label}
          </button>
        ))}
      </div>
      {value.preset === 'custom' && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label className="flex items-center gap-1.5">From
            <input type="date" value={value.from} max={todayIST()} onChange={e => e.target.value && onChange({ ...value, from: e.target.value })} className={SMALL_INPUT} />
          </label>
          <label className="flex items-center gap-1.5">To
            <input type="date" value={value.to} max={todayIST()} onChange={e => e.target.value && onChange({ ...value, to: e.target.value })} className={SMALL_INPUT} aria-invalid={invalid || undefined} />
          </label>
          {invalid && <span role="alert" className="text-xs text-[#B42318]">The end date is before the start date.</span>}
        </div>
      )}
    </div>
  );
}

/** Honest notes about what the figures can and cannot include. */
export function DataNotes({ pnl, canFixCosts }: { pnl: Pnl; canFixCosts?: boolean }) {
  return (
    <div className="space-y-2">
      {!pnl.cogs_complete && (
        <p role="note" className="flex gap-2 rounded-lg border border-[#D9822B]/40 bg-[#D9822B]/10 px-3 py-2.5 text-sm text-[#6B3A0A]">
          <AlertTriangle size={18} className="mt-px shrink-0" />
          <span>
            <b>Cost of goods sold is incomplete.</b> {pnl.uncosted_lines} sold {pnl.uncosted_lines === 1 ? 'line' : 'lines'} worth ₹{pnl.uncosted_sales_value.toLocaleString('en-IN', { minimumFractionDigits: 2 })} had no purchase cost recorded, so gross and net profit are overstated by their cost.
            {canFixCosts ? <> Set purchase costs in <Link href="/products" className="font-semibold underline">Inventory</Link>; future sales will use them.</> : ' Ask the owner or manager to set purchase costs in Inventory.'}
          </span>
        </p>
      )}
      <p className="flex gap-2 text-xs text-[#17261F]/60">
        <Info size={14} className="mt-px shrink-0" />
        Refunds are approved returns, counted on the day the money is handed back. Revenue excludes the GST collected (prices include GST).
        {pnl.lines_without_gst_rate > 0 && ` ${pnl.lines_without_gst_rate} sold line(s) had no GST rate set.`}
      </p>
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
      <span>{message}</span>
      {onRetry && <button onClick={onRetry} className={`rounded-md border border-red-300 bg-white px-3 py-1.5 font-semibold ${FOCUS}`}>Try again</button>}
    </div>
  );
}

export function Skeleton({ rows = 3, h = 'h-20' }: { rows?: number; h?: string }) {
  return <div className="space-y-3" aria-busy="true">{Array.from({ length: rows }, (_, i) => <div key={i} className={`${h} animate-pulse rounded-xl bg-white/70`} />)}</div>;
}

export { INPUT };
