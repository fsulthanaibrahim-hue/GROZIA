'use client';

import { useEffect, useMemo, useRef, useState } from 'react';

/*
 * Small, dependency-free SVG charts (approved approach: no chart library).
 * Colours: validated categorical slots 1-3 (blue, orange, aqua) and the blue<->red diverging pair.
 * Aqua is below 3:1 on white, so every chart here sits above a data table with the same values.
 */
/** Series colours come from the theme tokens (app/globals.css), so charts follow Light and Dark. */
export const SERIES = ['var(--color-chart-1)', 'var(--color-chart-2)', 'var(--color-chart-3)'] as const;
export const PROFIT = 'var(--color-chart-1)';
export const LOSS = 'var(--color-danger)';
const INK = 'var(--color-ink)';

type Group = { label: string; values: number[] };
type Series = { name: string; color: string };

function niceTicks(min: number, max: number, count = 4): number[] {
  if (min === max) max = min + 1;
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw) ?? 10 * mag;
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const out: number[] = [];
  for (let v = lo; v <= hi + step / 2; v += step) out.push(Math.round(v * 100) / 100);
  return out;
}

const compact = (n: number) =>
  Math.abs(n) >= 1e7 ? `${(n / 1e7).toFixed(1)}Cr` : Math.abs(n) >= 1e5 ? `${(n / 1e5).toFixed(1)}L` : Math.abs(n) >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : `${Math.round(n)}`;

/** Bar with a 4px rounded data end; the baseline end stays square. */
function barPath(x: number, w: number, y0: number, y1: number) {
  const up = y1 < y0;
  const h = Math.abs(y1 - y0);
  const r = Math.min(4, w / 2, h);
  if (h < 0.5) return '';
  if (up) return `M${x},${y0} V${y1 + r} Q${x},${y1} ${x + r},${y1} H${x + w - r} Q${x + w},${y1} ${x + w},${y1 + r} V${y0} Z`;
  return `M${x},${y0} V${y1 - r} Q${x},${y1} ${x + r},${y1} H${x + w - r} Q${x + w},${y1} ${x + w},${y1 - r} V${y0} Z`;
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.floor(entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

/**
 * Grouped (or single-series) vertical bars with a shared zero baseline and hover/focus tooltips.
 * `colorFor` overrides the colour per value (used for profit/loss polarity).
 */
export function BarChart({
  groups, series, format, height = 240, colorFor, legend, ariaLabel,
}: {
  groups: Group[];
  series: Series[];
  format: (n: number) => string;
  height?: number;
  colorFor?: (value: number, seriesIndex: number) => string;
  legend?: { name: string; color: string }[];
  ariaLabel: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const pad = { top: 12, right: 8, bottom: 28, left: 48 };
  const plotW = Math.max(0, width - pad.left - pad.right);
  const plotH = height - pad.top - pad.bottom;

  const { ticks, y } = useMemo(() => {
    const all = groups.flatMap(g => g.values);
    const t = niceTicks(Math.min(0, ...all), Math.max(0, ...all));
    const lo = t[0], hi = t[t.length - 1];
    return { ticks: t, y: (v: number) => pad.top + ((hi - v) / (hi - lo || 1)) * plotH };
  }, [groups, plotH, pad.top]);

  const slot = groups.length ? plotW / groups.length : 0;
  const barW = Math.max(3, Math.min(22, (slot * 0.7 - (series.length - 1) * 2) / series.length));
  const groupW = barW * series.length + (series.length - 1) * 2;
  const labelEvery = Math.max(1, Math.ceil(groups.length / Math.max(1, Math.floor(plotW / 64))));
  const keyItems = legend ?? (series.length > 1 ? series : []);

  return (
    <figure className="m-0">
      {keyItems.length > 0 && (
        <figcaption className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink/75">
          {keyItems.map(s => (
            <span key={s.name} className="flex items-center gap-1.5">
              <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} aria-hidden="true" />
              {s.name}
            </span>
          ))}
        </figcaption>
      )}
      <div ref={ref} className="relative w-full" style={{ height }}>
        {width > 0 && (
          <svg width={width} height={height} role="img" aria-label={ariaLabel} className="block overflow-visible">
            {ticks.map(t => (
              <g key={t}>
                <line x1={pad.left} x2={width - pad.right} y1={y(t)} y2={y(t)} style={{ stroke: INK }} strokeOpacity={t === 0 ? 0.45 : 0.1} />
                <text x={pad.left - 6} y={y(t)} dy="0.32em" textAnchor="end" fontSize="11" style={{ fill: INK }} fillOpacity={0.6}>{compact(t)}</text>
              </g>
            ))}
            {groups.map((g, gi) => {
              const x0 = pad.left + gi * slot + (slot - groupW) / 2;
              return (
                <g key={gi}>
                  {g.values.map((v, si) => (
                    <path key={si} d={barPath(x0 + si * (barW + 2), barW, y(0), y(v))}
                      style={{ fill: colorFor ? colorFor(v, si) : series[si].color }}
                      opacity={active === null || active === gi ? 1 : 0.45} />
                  ))}
                  {gi % labelEvery === 0 && (
                    <text x={pad.left + gi * slot + slot / 2} y={height - 8} textAnchor="middle" fontSize="11" style={{ fill: INK }} fillOpacity={0.65}>
                      {g.label.length > 12 ? g.label.slice(0, 11) + '…' : g.label}
                    </text>
                  )}
                  {/* Hit target: the whole column, bigger than the bars. */}
                  <rect x={pad.left + gi * slot} y={pad.top} width={slot} height={plotH} fill="transparent" tabIndex={0}
                    aria-label={`${g.label}: ${g.values.map((v, i) => `${series[i].name} ${format(v)}`).join(', ')}`}
                    onMouseEnter={() => setActive(gi)} onMouseLeave={() => setActive(null)}
                    onFocus={() => setActive(gi)} onBlur={() => setActive(null)} className="outline-none focus:stroke-accent" />
                </g>
              );
            })}
          </svg>
        )}
        {active !== null && groups[active] && (
          <div
            role="tooltip"
            className="pointer-events-none absolute top-0 z-10 min-w-[150px] rounded-lg border border-ink/18 bg-surface px-3 py-2 text-xs shadow-lg"
            style={{ left: Math.min(Math.max(0, pad.left + active * slot + slot / 2 - 75), Math.max(0, width - 170)) }}
          >
            <p className="mb-1 font-semibold text-ink">{groups[active].label}</p>
            {groups[active].values.map((v, i) => (
              <p key={i} className="flex items-center justify-between gap-3 tabular-nums text-ink/80">
                <span className="flex items-center gap-1.5">
                  <span className="inline-block h-2 w-2 rounded-sm" style={{ background: colorFor ? colorFor(v, i) : series[i].color }} />
                  {series[i].name}
                </span>
                <span className="font-semibold text-ink">{format(v)}</span>
              </p>
            ))}
          </div>
        )}
      </div>
    </figure>
  );
}

/** Part-of-whole as horizontal bars with the value and share written out (no legend needed). */
export function ShareBars({ rows, format }: { rows: { label: string; amount: number; note?: string }[]; format: (n: number) => string }) {
  const total = rows.reduce((s, r) => s + r.amount, 0);
  return (
    <ul className="space-y-3">
      {rows.map(r => {
        const share = total ? (r.amount / total) * 100 : 0;
        return (
          <li key={r.label}>
            <div className="mb-1 flex items-baseline justify-between gap-3 text-sm">
              <span className="font-medium">{r.label}{r.note && <span className="ml-1.5 text-xs text-ink/55">{r.note}</span>}</span>
              <span className="tabular-nums"><b>{format(r.amount)}</b> <span className="text-ink/55">· {share.toFixed(1)}%</span></span>
            </div>
            <div className="h-2.5 overflow-hidden rounded-full bg-canvas">
              <div className="h-full rounded-full" style={{ width: `${share}%`, background: SERIES[0] }} />
            </div>
          </li>
        );
      })}
    </ul>
  );
}
