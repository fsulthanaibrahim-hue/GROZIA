'use client';

import { useRef } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { pageRange, pageRangeCompact } from '@/lib/pagination';

const RING = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';
const ITEM = `inline-flex h-8 min-w-8 items-center justify-center rounded-full px-2 text-sm font-semibold tabular-nums transition-colors duration-150 sm:h-9 sm:min-w-9 ${RING}`;
const ARROW = `inline-flex h-8 w-8 items-center justify-center rounded-full border border-[#17261F]/12 text-[#17261F] transition-colors duration-150 sm:h-9 sm:w-9 ${RING}
  hover:border-[#17261F]/25 hover:bg-[#17261F]/[0.06] disabled:cursor-not-allowed disabled:border-transparent disabled:text-[#17261F]/25 disabled:hover:bg-transparent`;

/**
 * GROZIA pagination: a small floating pill centred under the list.
 *
 *      ( ‹ )   1   2  [3]  4   …   13   ( › )
 *
 * Circular arrow buttons, transparent page numbers, the current page as a solid ink chip with an accent dot.
 * Renders nothing when everything fits on one page. Phones get a shorter run (first · current · last).
 */
export function Pagination({ page, pages, onPage, busy = false, label = 'Pages' }: {
  page: number;
  pages: number;
  onPage: (page: number) => void;
  busy?: boolean;
  /** What is being paged, for screen readers, e.g. "Products". */
  label?: string;
}) {
  const root = useRef<HTMLElement>(null);
  if (pages <= 1) return null;

  const go = (p: number) => {
    if (p < 1 || p > pages || p === page) return;
    onPage(p);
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
    <li key={`gap-${i}`} aria-hidden="true" className="w-5 text-center text-sm tracking-widest text-[#17261F]/35">…</li>
  ) : (
    <li key={n}>
      <button onClick={() => go(n)} aria-label={`Page ${n}`} aria-current={n === page ? 'page' : undefined}
        className={`${ITEM} relative ${n === page
          ? `bg-[#17261F] text-[#EAEFE7] shadow-[0_2px_6px_-2px_rgba(23,38,31,0.45)] ${busy ? 'animate-pulse' : ''}`
          : 'text-[#17261F]/60 hover:bg-[#17261F]/[0.06] hover:text-[#17261F]'}`}>
        {n}
        {n === page && <span aria-hidden="true" className="absolute -bottom-0.5 h-1 w-1 rounded-full bg-[#F2B705]" />}
      </button>
    </li>
  ));

  return (
    <div className="flex justify-center px-4 pb-4 pt-3">
      <nav ref={root} aria-label={`${label} pagination`}
        className="inline-flex items-center gap-1 rounded-full border border-[#17261F]/10 bg-white p-1 shadow-[0_1px_2px_rgba(23,38,31,0.05),0_6px_16px_-8px_rgba(23,38,31,0.25)]">
        <button onClick={() => go(page - 1)} disabled={page <= 1} aria-label="Previous page" className={ARROW}>
          <ChevronLeft size={16} strokeWidth={2.25} />
        </button>
        <ul className="hidden items-center gap-0.5 px-1 sm:flex">{numbers(pageRange(page, pages))}</ul>
        <ul className="flex items-center gap-0.5 px-1 sm:hidden">{numbers(pageRangeCompact(page, pages))}</ul>
        <button onClick={() => go(page + 1)} disabled={page >= pages} aria-label="Next page" className={ARROW}>
          <ChevronRight size={16} strokeWidth={2.25} />
        </button>
        <span className="sr-only" aria-live="polite">Page {page} of {pages}</span>
      </nav>
    </div>
  );
}
