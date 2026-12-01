'use client';

import { useRef } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { pageRange, pageRangeCompact } from '@/lib/pagination';

const RING = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';
const NUM = `inline-flex h-9 min-w-9 items-center justify-center rounded-lg px-2 text-sm font-semibold tabular-nums transition-colors duration-150 ${RING}`;
const STEP = `inline-flex h-9 items-center gap-1 rounded-lg border border-[#17261F]/15 bg-white px-2.5 text-sm font-semibold text-[#17261F] transition-colors duration-150 ${RING}
  hover:border-[#17261F]/30 hover:bg-[#F6F9F4] disabled:cursor-not-allowed disabled:border-[#17261F]/8 disabled:bg-transparent disabled:text-[#17261F]/30`;

/**
 * GROZIA pagination: one compact footer under every list.
 *
 *      [‹ Previous]   1   2  [3]  4   …   13   [Next ›]
 *
 * Previous / Next are disabled at the ends, the current page is a solid chip, long runs collapse with an ellipsis.
 * Renders nothing when everything fits on one page (no "Page 1 of 1", no rows-per-page selector). Phones, and narrow
 * places such as a chat sidebar (`compact`), get icon-only steps and a shorter run (first · current · last).
 */
export function Pagination({ page, pages, onPage, busy = false, label = 'Pages', compact = false }: {
  page: number;
  pages: number;
  onPage: (page: number) => void;
  busy?: boolean;
  /** What is being paged, for screen readers, e.g. "Products". */
  label?: string;
  /** Narrow container: always the short run with icon-only Previous / Next. */
  compact?: boolean;
}) {
  const root = useRef<HTMLElement>(null);
  if (pages <= 1) return null;

  const go = (p: number) => {
    if (p < 1 || p > pages || p === page) return;
    onPage(p);
    if (compact) return; // a sidebar list scrolls itself
    // When paging from the bottom of a long list, bring its top back into view: the card the bar sits in,
    // or, for bars under a free-standing list, the top of the page's scroll area.
    const list = root.current?.closest('section, [data-paginated]') as HTMLElement | null;
    if (list) {
      if (list.getBoundingClientRect().top < 0) list.scrollIntoView({ block: 'start', behavior: 'smooth' });
    } else {
      root.current?.closest('main')?.scrollTo({ top: 0, behavior: 'smooth' });
    }
  };

  const numbers = (range: (number | 'gap')[]) => range.map((n, i) => n === 'gap' ? (
    <li key={`gap-${i}`} aria-hidden="true" className="w-6 text-center text-sm text-[#17261F]/40">…</li>
  ) : (
    <li key={n}>
      <button onClick={() => go(n)} aria-label={`Page ${n}`} aria-current={n === page ? 'page' : undefined}
        className={`${NUM} ${n === page
          ? `bg-[#17261F] text-[#EAEFE7] ${busy ? 'animate-pulse' : ''}`
          : 'text-[#17261F]/65 hover:bg-[#17261F]/[0.06] hover:text-[#17261F]'}`}>
        {n}
      </button>
    </li>
  ));

  const word = compact ? 'sr-only' : 'sr-only sm:not-sr-only';
  return (
    <nav ref={root} aria-label={`${label} pagination`}
      className={`flex items-center justify-center gap-1.5 ${compact ? 'px-2 py-2' : 'px-4 pb-4 pt-3'}`}>
      <button onClick={() => go(page - 1)} disabled={page <= 1} aria-label="Previous page" className={STEP}>
        <ChevronLeft size={16} strokeWidth={2.25} aria-hidden="true" /><span className={`${word} sm:pr-0.5`}>Previous</span>
      </button>
      {!compact && <ul className="hidden items-center gap-1 sm:flex">{numbers(pageRange(page, pages))}</ul>}
      <ul className={`flex items-center gap-1 ${compact ? '' : 'sm:hidden'}`}>{numbers(pageRangeCompact(page, pages))}</ul>
      <button onClick={() => go(page + 1)} disabled={page >= pages} aria-label="Next page" className={STEP}>
        <span className={`${word} sm:pl-0.5`}>Next</span><ChevronRight size={16} strokeWidth={2.25} aria-hidden="true" />
      </button>
      <span className="sr-only" aria-live="polite">Page {page} of {pages}</span>
    </nav>
  );
}
