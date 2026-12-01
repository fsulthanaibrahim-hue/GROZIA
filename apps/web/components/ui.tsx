'use client';

import Link from 'next/link';
import type { LucideIcon } from 'lucide-react';

/*
 * GROZIA design system: the shared pieces every page uses, so headings, cards, figures and empty screens look the same
 * everywhere. Colours come from the tokens in app/globals.css (ink, canvas, fresh, gold); figures are always passed
 * in from real records - these components never make numbers up.
 */

export const FOCUS_RING = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';

/** The GROZIA mark: a basket with a fresh leaf. Original artwork (no third-party logo). */
export function LogoMark({ size = 32, className = '' }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className={className}>
      <rect width="32" height="32" rx="9" fill="#F2B705" />
      <path d="M7.5 13.5h17l-1.9 9.2a2.2 2.2 0 0 1-2.2 1.8h-8.8a2.2 2.2 0 0 1-2.2-1.8z" fill="#17261F" />
      <path d="M11 13.5l2.6-5M21 13.5l-2.6-5" stroke="#17261F" strokeWidth="2" strokeLinecap="round" fill="none" />
      <path d="M16.2 9.6c.3-3 2.6-4.6 5.6-4.4-.2 3-2.4 4.7-5.6 4.4z" fill="#1F7A4D" />
      <path d="M12.5 17.2v3.6M16 17.2v3.6M19.5 17.2v3.6" stroke="#F2B705" strokeWidth="1.6" strokeLinecap="round" />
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
        <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
          {Icon && (
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-white text-[#1F7A4D] shadow-[var(--shadow-card)] ring-1 ring-[#17261F]/8">
              <Icon size={22} strokeWidth={1.9} aria-hidden="true" />
            </span>
          )}
          <span className="min-w-0">{title}</span>
        </h1>
        {description && <p className="mt-2 max-w-3xl text-[#17261F]/65">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </header>
  );
}

type Tone = 'neutral' | 'good' | 'bad' | 'warn';
const TONE: Record<Tone, { chip: string; value: string }> = {
  neutral: { chip: 'bg-[#17261F]/6 text-[#17261F]/75', value: '' },
  good: { chip: 'bg-[#E3F2E8] text-[#1F7A4D]', value: 'text-[#1F5A34]' },
  bad: { chip: 'bg-[#C8321E]/10 text-[#9E2414]', value: 'text-[#9E2414]' },
  warn: { chip: 'bg-[#F2B705]/20 text-[#6B4E00]', value: 'text-[#6B4E00]' },
};

/** One business figure with its icon. `href` makes the whole card a link to the page that explains it. */
export function StatCard({ label, value, icon: Icon, hint, tone = 'neutral', href }: {
  label: string; value: React.ReactNode; icon?: LucideIcon; hint?: React.ReactNode; tone?: Tone; href?: string;
}) {
  const t = TONE[tone];
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <dt className="text-sm font-medium text-[#17261F]/65">{label}</dt>
        {Icon && <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${t.chip}`}><Icon size={18} aria-hidden="true" /></span>}
      </div>
      <dd className={`font-display mt-1 text-2xl font-extrabold tabular-nums sm:text-3xl ${t.value}`}>{value}</dd>
      {hint && <dd className="mt-1 text-xs text-[#17261F]/55">{hint}</dd>}
    </>
  );
  const cls = 'block rounded-2xl border border-[#17261F]/10 bg-white p-4 shadow-[var(--shadow-card)] sm:p-5';
  return href
    ? <Link href={href} className={`${cls} transition hover:-translate-y-0.5 hover:border-[#17261F]/25 ${FOCUS_RING}`}>{body}</Link>
    : <div className={cls}>{body}</div>;
}

/** A friendly "nothing here yet" panel with an icon, one sentence and an optional next step. */
export function EmptyState({ icon: Icon, title, text, action, compact = false }: {
  icon: LucideIcon; title: string; text?: React.ReactNode; action?: React.ReactNode; compact?: boolean;
}) {
  return (
    <div className={`flex flex-col items-center text-center ${compact ? 'px-4 py-8' : 'px-6 py-14'}`}>
      <span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#E3F2E8] text-[#1F7A4D]">
        <Icon size={26} strokeWidth={1.8} aria-hidden="true" />
      </span>
      <p className="font-display mt-4 text-lg font-semibold">{title}</p>
      {text && <p className="mt-1 max-w-md text-sm text-[#17261F]/60">{text}</p>}
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

/** A white card section with an optional heading row. */
export function Card({ title, actions, children, className = '', padded = true }: {
  title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string; padded?: boolean;
}) {
  return (
    <section className={`rounded-2xl border border-[#17261F]/10 bg-white shadow-[var(--shadow-card)] ${className}`}>
      {(title || actions) && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#17261F]/8 px-5 py-3.5">
          {title && <h2 className="font-display text-lg font-semibold">{title}</h2>}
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
    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-white text-[#1F7A4D] shadow-[var(--shadow-card)] ring-1 ring-[#17261F]/8">
      <Icon size={22} strokeWidth={1.9} aria-hidden="true" />
    </span>
  );
}
