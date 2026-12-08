'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { getJSON } from '@/lib/billing';

/** The envelope every paginated API returns (services/api/pagination.py), plus any extra fields. */
export type Paged<T> = { items: T[]; total: number; page: number; page_size: number; pages: number };

/** Sizes the API accepts (services/api/pagination.py). The UI uses a fixed size per list and shows no selector. */
export const PAGE_SIZES = [10, 20, 50, 100] as const;
export type PageSize = (typeof PAGE_SIZES)[number];
const DEFAULT_SIZE: PageSize = 10;

/** Page buttons to show: all pages when there are few, otherwise first, last and the current page's neighbours. */
export function pageRange(page: number, pages: number): (number | 'gap')[] {
  if (pages <= 7) return Array.from({ length: pages }, (_, i) => i + 1);
  if (page <= 3) return [1, 2, 3, 4, 'gap', pages];
  if (page >= pages - 2) return [1, 'gap', pages - 3, pages - 2, pages - 1, pages];
  return [1, 'gap', page - 1, page, page + 1, 'gap', pages];
}

/** Shorter run for phones: first, current and last page. */
export function pageRangeCompact(page: number, pages: number): (number | 'gap')[] {
  if (pages <= 4) return Array.from({ length: pages }, (_, i) => i + 1);
  const out: (number | 'gap')[] = [1];
  if (page > 2) out.push('gap');
  if (page !== 1 && page !== pages) out.push(page);
  if (page < pages - 1) out.push('gap');
  out.push(pages);
  return out;
}

/**
 * Server-side pagination for one table.
 *  - `path(page, pageSize)` builds the request (filters included); return null to skip loading (e.g. invalid range).
 *  - `filterKey` identifies the current filters/search: when it changes the table goes back to page 1.
 * Keeps the previous page on screen while the next one loads, and follows the server if it clamps the page.
 */
export function usePagedList<T, X extends object = object>(
  filterKey: string,
  path: (page: number, pageSize: number) => string | null,
  pageSize: PageSize = DEFAULT_SIZE,
) {
  const [pageState, setPageState] = useState({ key: filterKey, page: 1 });
  const page = pageState.key === filterKey ? pageState.page : 1;
  const [data, setData] = useState<(Paged<T> & X) | null>(null);
  // the request the data on screen answers: right after the filters change, `loading` is still false for one render while
  // `data` holds the previous filters' rows, so "are these rows for what is asked now?" is `current`, not `!loading`
  const [loadedUrl, setLoadedUrl] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const url = path(page, pageSize);
  // Stable so pages can use it in effects (e.g. a polling refresh) without re-running them every render.
  const reload = useCallback(() => setTick(t => t + 1), []);

  useEffect(() => {
    if (!url) return;
    const ctrl = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading state for an external fetch
    setLoading(true);
    getJSON<Paged<T> & X>(url, ctrl.signal)
      .then(d => {
        if (!d) return;
        setData(d);
        setLoadedUrl(url);
        setError('');
        if (d.page !== page) setPageState({ key: filterKey, page: d.page }); // server clamped a page past the end
      })
      .catch(e => { if (e.name !== 'AbortError') setError(e.message); })
      .finally(() => { if (!ctrl.signal.aborted) setLoading(false); });
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- url already encodes page, size and filters
  }, [url, tick]);

  return {
    data,
    items: data?.items ?? null,
    page,
    pageSize,
    loading,
    /** the rows shown were loaded for the current filters and page (no newer request pending) */
    current: !loading && url !== null && loadedUrl === url,
    error,
    setPage: (p: number) => setPageState({ key: filterKey, page: p }),
    reload,
  };
}

/** Pagination over rows already in memory (bounded report tables computed from the whole period). */
export function useClientPage<T>(rows: T[] | null | undefined, filterKey = '', pageSize: PageSize = DEFAULT_SIZE) {
  const [pageState, setPageState] = useState({ key: filterKey, page: 1 });
  const total = rows?.length ?? 0;
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const page = Math.min(pageState.key === filterKey ? pageState.page : 1, pages);
  const pageRows = useMemo(() => (rows ?? []).slice((page - 1) * pageSize, page * pageSize), [rows, page, pageSize]);
  return {
    pageRows, total, page, pages, pageSize,
    setPage: (p: number) => setPageState({ key: filterKey, page: p }),
  };
}

/** A value that follows `value` after the user pauses typing (for server-side search boxes). */
export function useDebounced<T>(value: T, ms = 300): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}
