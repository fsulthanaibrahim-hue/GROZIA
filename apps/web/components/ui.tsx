'use client';

import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';

/*
 * GROZIA design system: the shared pieces every page uses, so headings, cards, figures and empty screens look the same
 * everywhere. Colours come from the tokens in app/globals.css (ink, canvas, surface, status colours) and follow the Light/Dark theme; figures are always passed
 * in from real records - these components never make numbers up.
 */

export const FOCUS_RING = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink';

/** The page shell every module page uses: canvas background, one padding scale, ink text. */
export const PAGE = 'min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8';

/** The boxed page/section icon: a soft green tile with a hairline ring. */
const ICON_TILE = 'flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-mist text-ink shadow-[var(--shadow-card)] ring-1 ring-ink/8';

/** The GROZIA mark: a basket with a fresh leaf. Original artwork (no third-party logo). */
export function LogoMark({ size = 32, className = '' }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className={className}>
      <rect width="32" height="32" rx="9" style={{ fill: 'var(--color-primary)' }} />
      <path d="M7.5 13.5h17l-1.9 9.2a2.2 2.2 0 0 1-2.2 1.8h-8.8a2.2 2.2 0 0 1-2.2-1.8z" style={{ fill: 'var(--color-on-primary)' }} />
      <path d="M11 13.5l2.6-5M21 13.5l-2.6-5" style={{ stroke: 'var(--color-on-primary)' }} strokeWidth="2" strokeLinecap="round" fill="none" />
      <path d="M16.2 9.6c.3-3 2.6-4.6 5.6-4.4-.2 3-2.4 4.7-5.6 4.4z" style={{ fill: 'var(--color-highlight)' }} />
      <path d="M12.5 17.2v3.6M16 17.2v3.6M19.5 17.2v3.6" style={{ stroke: 'var(--color-primary)' }} strokeWidth="1.6" strokeLinecap="round" />
    </svg>
  );
}

/** Page title block: icon, title, one-line description and optional actions on the right. */
export function PageHeader({ icon: Icon, title, description, actions, className = '' }: {
  icon?: LucideIcon; title: string; description?: React.ReactNode; actions?: React.ReactNode; className?: string;
}) {
  return (
    <header className={`mb-6 flex flex-wrap items-end justify-between gap-4 ${className}`}>
      <div className="min-w-0">
        <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
          {Icon && (
            <span className={ICON_TILE}>
              <Icon size={22} strokeWidth={1.9} aria-hidden="true" />
            </span>
          )}
          <span className="min-w-0">{title}</span>
        </h1>
        {description && <p className={`mt-2 max-w-3xl text-[15px] leading-relaxed text-ink/62 ${Icon ? 'sm:pl-[3.65rem]' : ''}`}>{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

type Tone = 'neutral' | 'good' | 'bad' | 'warn';
const TONE: Record<Tone, { chip: string; value: string }> = {
  neutral: { chip: 'bg-ink/6 text-ink/75', value: '' },
  good: { chip: 'bg-success-soft text-success', value: 'text-success-strong' },
  bad: { chip: 'bg-danger/10 text-danger-strong', value: 'text-danger-strong' },
  warn: { chip: 'bg-accent/20 text-warn-strong', value: 'text-warn-strong' },
};

/** One business figure with its icon. `href` makes the whole card a link to the page that explains it. */
export function StatCard({ label, value, icon: Icon, hint, tone = 'neutral', href }: {
  label: string; value: React.ReactNode; icon?: LucideIcon; hint?: React.ReactNode; tone?: Tone; href?: string;
}) {
  const t = TONE[tone];
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <dt className="text-[13px] font-semibold text-ink/60">{label}</dt>
        {Icon && <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${t.chip}`}><Icon size={18} aria-hidden="true" /></span>}
      </div>
      <dd className={`font-display mt-1.5 truncate text-2xl font-extrabold tracking-tight tabular-nums sm:text-[1.75rem] ${t.value}`}>{value}</dd>
      {hint && <dd className="mt-1 text-xs leading-snug text-ink/55">{hint}</dd>}
    </>
  );
  const cls = 'block min-w-0 rounded-2xl border border-ink/8 bg-surface p-4 shadow-[var(--shadow-card)] sm:p-5';
  return href
    ? <Link href={href} className={`${cls} transition duration-200 hover:-translate-y-0.5 hover:border-ink/18 hover:shadow-[var(--shadow-raise)] ${FOCUS_RING}`}>{body}</Link>
    : <div className={cls}>{body}</div>;
}

/** A friendly "nothing here yet" panel with an icon, one sentence and an optional next step. */
export function EmptyState({ icon: Icon, title, text, action, compact = false }: {
  icon: LucideIcon; title: string; text?: React.ReactNode; action?: React.ReactNode; compact?: boolean;
}) {
  return (
    <div className={`flex flex-col items-center text-center ${compact ? 'px-4 py-8' : 'px-6 py-14'}`}>
      <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-b from-success-soft to-success-soft text-success ring-8 ring-success-soft/45">
        <Icon size={26} strokeWidth={1.8} aria-hidden="true" />
      </span>
      <p className="font-display mt-5 text-lg font-semibold">{title}</p>
      {text && <p className="mt-1 max-w-md text-sm leading-relaxed text-ink/60">{text}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

/** A white card section with an optional heading row. */
export function Card({ title, actions, children, className = '', padded = true }: {
  title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string; padded?: boolean;
}) {
  return (
    <section className={`rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)] ${className}`}>
      {(title || actions) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ink/8 px-5 py-3.5">
          {title && <h2 className="font-display text-[17px] font-semibold tracking-tight">{title}</h2>}
          {actions}
        </div>
      )}
      <div className={padded ? 'p-5' : ''}>{children}</div>
    </section>
  );
}

/** The boxed icon used in every page title (same look as PageHeader). */
export function HeadingIcon({ icon: Icon }: { icon: LucideIcon }) {
  return (
    <span className={ICON_TILE}>
      <Icon size={22} strokeWidth={1.9} aria-hidden="true" />
    </span>
  );
}

export type BadgeTone = 'neutral' | 'good' | 'warn' | 'bad' | 'info';
/** Status pill colours, shared by every list (Paid, Pending, Cancelled ...). */
export const BADGE: Record<BadgeTone, string> = {
  neutral: 'bg-ink/[0.06] text-ink/75 ring-ink/10',
  good: 'bg-success-soft text-success-strong ring-success/20',
  warn: 'bg-warn-soft text-warn-strong ring-accent/35',
  bad: 'bg-danger-soft text-danger-strong ring-danger/20',
  info: 'bg-info-soft text-info-strong ring-info-strong/15',
};

/** A small status pill with an optional leading dot. */
export function Badge({ tone = 'neutral', children, dot = false, className = '' }: {
  tone?: BadgeTone; children: React.ReactNode; dot?: boolean; className?: string;
}) {
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${BADGE[tone]} ${className}`}>
      {dot && <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current opacity-80" />}
      {children}
    </span>
  );
}

/** Segmented tabs (role="tablist"): the same control on every page that switches views. */
export const TABLIST = 'inline-flex max-w-full flex-wrap gap-0.5 rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]';
export const tabClass = (active: boolean) =>
  `rounded-lg px-3.5 py-1.5 text-sm font-semibold transition ${FOCUS_RING} ${active ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`;
