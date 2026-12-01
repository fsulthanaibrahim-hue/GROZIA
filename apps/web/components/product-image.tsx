'use client';

import { useEffect, useState } from 'react';
import { Link2, Package, X } from 'lucide-react';

/*
 * Product photos are web addresses (products.image_url). The browser loads them directly; GROZIA's server never
 * downloads them. No Referer is sent to the photo's site, and a photo that cannot be loaded shows the placeholder.
 */

/** Same rules as the server (schemas.check_image_url): http(s), a host, no login details, no spaces. '' = valid. */
export function imageUrlError(value: string): string {
  const v = value.trim();
  if (!v) return '';
  const bad = 'Enter a web address starting with http:// or https://';
  if (v.length > 2048 || /[\s<>"\\\u0000-\u001f\u007f]/.test(v)) return bad;
  try {
    const u = new URL(v);
    if (!['http:', 'https:'].includes(u.protocol) || !u.hostname || u.username || u.password) return bad;
  } catch {
    return bad;
  }
  return '';
}

/**
 * Image-search result links are web pages, not images. When one is pasted, use the image address it carries:
 * Google  https://www.google.com/imgres?imgurl=<image>&...   and   https://www.google.com/url?...&url=<image>
 * Bing    https://www.bing.com/images/search?...&mediaurl=<image>
 * Returns the image address, or null when the link is not one of these.
 */
export function unwrapImageLink(value: string): { url: string; source: string } | null {
  let u: URL;
  try { u = new URL(value.trim()); } catch { return null; }
  const host = u.hostname.toLowerCase();
  const pick = (...keys: string[]) => {
    for (const k of keys) {
      const v = u.searchParams.get(k);
      if (v && /^https?:\/\//i.test(v)) return v;
    }
    return null;
  };
  let inner: string | null = null;
  let source = '';
  if (/(^|\.)google\.[a-z.]+$/.test(host) && (u.pathname === '/imgres' || u.pathname === '/url')) {
    inner = pick('imgurl', 'url', 'q');
    source = 'Google';
  } else if (/(^|\.)bing\.com$/.test(host) && u.pathname.startsWith('/images')) {
    inner = pick('mediaurl');
    source = 'Bing';
  }
  return inner && !imageUrlError(inner) ? { url: inner, source } : null;
}

/** Square product photo, or a placeholder when there is none (or it cannot be loaded). */
export function ProductThumb({ src, name, size = 40, className = '', onStatus, eager = false }: {
  src?: string | null; name: string; size?: number; className?: string; onStatus?: (ok: boolean) => void; eager?: boolean;
}) {
  const [broken, setBroken] = useState<string | null>(null);  // the src that failed (a new src gets a new try)
  const show = src && broken !== src;
  return (
    <span style={{ width: size, height: size }}
      className={`relative inline-flex shrink-0 items-center justify-center overflow-hidden rounded-lg bg-[#EAEFE7] ring-1 ring-[#17261F]/8 ${className}`}>
      {show ? (
        // eslint-disable-next-line @next/next/no-img-element -- third-party address chosen by the shop; shown as-is
        <img src={src} alt={name} width={size} height={size} loading={eager ? 'eager' : 'lazy'} decoding="async" referrerPolicy="no-referrer"
          onLoad={() => onStatus?.(true)} onError={() => { setBroken(src); onStatus?.(false); }} className="h-full w-full object-cover" />
      ) : (
        <Package size={Math.round(size * 0.45)} className="text-[#17261F]/30" aria-label={`${name}: no photo`} role="img" />
      )}
    </span>
  );
}

const GENERAL = 'This image could not be loaded. Check that the address opens the image itself.';

/** The "Product image URL" field: paste an address, see a preview, clear or replace it. No file selection. */
export function ImageUrlField({ value, onChange, disabled }: { value: string; onChange: (v: string) => void; disabled?: boolean }) {
  const [loaded, setLoaded] = useState<{ url: string; ok: boolean } | null>(null);
  const [unwrapped, setUnwrapped] = useState<{ from: string; url: string; source: string } | null>(null);
  const [reason, setReason] = useState<{ url: string; result: string | null; message: string } | null>(null);
  const error = imageUrlError(value);
  const url = value.trim();
  const preview = url && !error ? url : null;
  const status = preview && loaded?.url === preview ? (loaded.ok ? 'ok' : 'failed') : preview ? 'loading' : 'none';

  const change = (v: string) => {
    const inner = unwrapImageLink(v);  // a pasted Google/Bing result link -> the image address it points to
    if (inner) { setUnwrapped({ from: v.trim(), url: inner.url, source: inner.source }); onChange(inner.url); }
    else { setUnwrapped(null); onChange(v); }
  };

  // Ask the server (safely, once per address) why an image does not show, so the message is specific. Asked when the
  // browser gives up, or after 2.5 s of loading: some pages (e.g. a search page) take the browser 10 s+ to reject.
  const [slow, setSlow] = useState<string | null>(null);
  useEffect(() => {
    if (status !== 'loading' || !preview) return;
    const t = setTimeout(() => setSlow(preview), 2500);
    return () => clearTimeout(t);
  }, [status, preview]);
  const askNow = !!preview && (status === 'failed' || (status === 'loading' && slow === preview));
  useEffect(() => {
    if (!askNow || !preview || reason?.url === preview) return;
    const ctrl = new AbortController();
    const done = (result: string | null, message: string) => setReason({ url: preview, result, message });
    fetch('/api/products/image-url/check', { method: 'POST', credentials: 'include', signal: ctrl.signal,
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: preview }) })
      .then(r => (r.ok ? r.json() : null))
      .then(d => done(d?.result ?? null, d?.message ?? GENERAL))
      .catch(e => { if ((e as Error).name !== 'AbortError') done(null, GENERAL); });
    return () => ctrl.abort();
  }, [askNow, preview, reason?.url]);
  const known = reason?.url === preview ? reason : null;
  // A definite "not an image" answer is shown even while the browser is still trying.
  const notAnImage = status === 'loading' && known && known.result && known.result !== 'image';
  const failedMessage = known ? known.message : 'This image could not be loaded. Checking why…';
  return (
    <div className="flex flex-wrap items-start gap-4">
      <ProductThumb key={preview ?? 'none'} src={preview} name="Product photo preview" size={96} className="rounded-xl" eager
        onStatus={ok => preview && setLoaded({ url: preview, ok })} />
      <div className="min-w-0 flex-1">
        <label htmlFor="p-image-url" className="mb-1.5 block text-sm font-semibold">
          Product image URL <span className="font-normal text-[#17261F]/55">optional</span>
        </label>
        <div className="relative">
          <Link2 size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-[#17261F]/40" aria-hidden="true" />
          <input id="p-image-url" type="url" inputMode="url" maxLength={2048} value={value} disabled={disabled}
            onChange={e => change(e.target.value)} placeholder="https://example.com/product.jpg" autoComplete="off" spellCheck={false}
            aria-invalid={!!error || undefined} aria-describedby="p-image-url-help"
            className={`w-full rounded-md border bg-white py-2.5 pl-9 pr-10 text-sm outline-none focus:ring-2 focus:ring-[#F2B705] ${error ? 'border-red-400' : 'border-[#17261F]/20 focus:border-[#17261F]'}`} />
          {value && (
            <button type="button" onClick={() => change('')} disabled={disabled} aria-label="Clear image URL"
              className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-1.5 text-[#17261F]/50 hover:bg-[#EAEFE7] hover:text-[#17261F] focus-visible:outline-2 focus-visible:outline-[#17261F]">
              <X size={16} />
            </button>
          )}
        </div>
        <p id="p-image-url-help" role={error || status === 'failed' || notAnImage ? 'alert' : undefined}
          className={`mt-1.5 text-xs ${error || status === 'failed' || notAnImage ? 'text-red-800' : 'text-[#17261F]/55'}`}>
          {error ? error
            : status === 'failed' || notAnImage ? failedMessage
            : status === 'loading' ? 'Loading preview…'
            : status === 'ok' ? 'Preview loaded.'
            : 'Paste the address of the image itself (right-click a photo, then "Copy image address").'}
        </p>
        {unwrapped && unwrapped.url === url && (
          <p className="mt-1 text-xs text-[#1F7A4D]">Using the image address from the {unwrapped.source} link you pasted.</p>
        )}
      </div>
    </div>
  );
}
