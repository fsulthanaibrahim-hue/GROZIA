'use client';

import { useState } from 'react';
import { Package, Search, Plus, Pencil, Trash2, ClipboardList, CalendarClock, ScanLine, History, Sparkles, SlidersHorizontal } from 'lucide-react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCurrentUser } from '@/lib/user-context';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { FOCUS, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { ExpiryBadge, InventoryTabs, StockBadge, StockModal } from '@/components/inventory-ui';
import { ExpiryStatus } from '@/lib/inventory';
import Link from 'next/link';
import { HeadingIcon } from '@/components/ui';
import { ProductThumb } from '@/components/product-image';
import { ArchiveProductModal, CATEGORY_STYLES, Product, ProductForm } from '@/components/product-form';

import { qty } from '@/lib/units';
// Product expiry filter: the status of each product's earliest-expiring batch that still has units.
const EXPIRY_EMPTY: Record<ExpiryStatus, string> = {
  expired: 'No products have expired stock', expiring_today: 'No products expire today',
  expiring_soon: 'No products expire in the next 7 days', valid: 'No products with a valid expiry date',
  no_expiry: 'No products without an expiry date', depleted: 'No products',
};

// The expiry dropdown (values are the server's expiry filter: batches.product_expiry_filter).
const EXPIRY_FILTERS: [ExpiryStatus | '', string][] = [
  ['', 'All Expiry'], ['expired', 'All Expired'], ['expiring_today', 'Expires Today'],
  ['expiring_soon', 'Expiring in 7 Days'], ['valid', 'Valid'], ['no_expiry', 'No Expiry Date'],
];

export default function ProductsPage() {
  const user = useCurrentUser();
  const canEdit = user?.role !== 'Cashier';
  const { notice, show } = useNotice();

  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-7xl">
        <Notice notice={notice} />
        <InventoryTabs showAssistant={canEdit} role={user?.role} />

        <ProductsTab canEdit={canEdit} show={show} />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ products */

function ProductsTab({ canEdit, show }: {
  canEdit: boolean;
  show: (kind: 'success' | 'error', text: string) => void;
}) {
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('');  // '' = All Categories
  // ?stock= / ?expiry= / ?in_godown=1 (e.g. from a dashboard card) open the list already filtered
  const params = useSearchParams();
  const [expiry, setExpiry] = useState<ExpiryStatus | ''>(() => (params.get('expiry') as ExpiryStatus | null) ?? '');
  const [stockLevel, setStockLevel] = useState(() => params.get('stock') ?? '');
  const [inGodown, setInGodown] = useState(() => params.get('in_godown') === '1');
  const [editing, setEditing] = useState<Product | 'new' | null>(null);
  const [removing, setRemoving] = useState<Product | null>(null);
  const [stockFor, setStockFor] = useState<Product | null>(null);

  // Search, category, expiry and paging all run on the server (products on sale only); any filter change returns to page 1.
  const term = useDebounced(query.trim());
  const list = usePagedList<Product, { active_count: number; categories: { name: string; count: number }[] }>(`${term}|${category}|${expiry}|${stockLevel}|${inGodown}`, (page, size) =>
    `/api/products?${new URLSearchParams({
      search: term, page: String(page), page_size: String(size), ...(category ? { category } : {}), ...(expiry ? { expiry } : {}),
      ...(stockLevel ? { stock: stockLevel } : {}), ...(inGodown ? { in_godown: 'true' } : {}),
    })}`);
  // The dropdown lists the categories products on sale actually use (from the same response: no extra request).
  // Keep the chosen one listed even if its last product was just removed, so the selection never vanishes silently.
  const [knownCategories, setKnownCategories] = useState<{ name: string; count: number }[]>([]);
  const fresh = list.data?.categories;
  if (fresh && fresh !== knownCategories && JSON.stringify(fresh) !== JSON.stringify(knownCategories)) setKnownCategories(fresh);
  const categoryOptions = category && !knownCategories.some(c => c.name === category) ? [...knownCategories, { name: category, count: 0 }] : knownCategories;
  const products = list.items;
  const visible = products ?? [];
  const activeCount = list.data?.active_count ?? 0;
  const reload = async () => list.reload();

  return (
    <>
      <header id="catalogue" className="mb-8 flex scroll-mt-4 flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
            <HeadingIcon icon={Package} />
            Inventory
          </h1>
          <p className="mt-2 text-ink/65">
            {products === null
              ? 'Loading products…'
              : activeCount === 0
                ? 'Products you add will be listed here.'
                : `${activeCount} ${activeCount === 1 ? 'product' : 'products'} on sale`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {canEdit && <Link href="/products/movements" className={SECONDARY_BTN}><History size={18} /> Stock history</Link>}
          {canEdit && <Link href="/products/adjustments" className={SECONDARY_BTN}><SlidersHorizontal size={18} /> Stock adjustments</Link>}
          {canEdit && <Link href="/products/assistant" className={SECONDARY_BTN}><Sparkles size={18} /> AI Inventory Assistant</Link>}
          <Link href="/products/scan" className={SECONDARY_BTN}><ScanLine size={18} /> Scan a code</Link>
          {canEdit && (
            <button onClick={() => setEditing('new')} className={PRIMARY_BTN}>
              <Plus size={18} strokeWidth={2.5} /> Add product
            </button>
          )}
        </div>
      </header>

      <div className="overflow-hidden rounded-lg border border-ink/15 bg-surface">
        <div className="flex flex-wrap items-center gap-3 border-b border-ink/15 px-4 py-3 focus-within:bg-mist">
          <Search size={18} className="shrink-0 text-ink/45" />
          <label className="sr-only" htmlFor="product-search">Search products</label>
          <input
            id="product-search"
            type="search"
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search by name, category, barcode or ID"
            className="min-w-0 flex-1 bg-transparent py-1 text-sm outline-none placeholder:text-ink/45"
          />
          <label htmlFor="product-category" className="sr-only">Category</label>
          <select id="product-category" value={category} onChange={e => setCategory(e.target.value)}
            className={`rounded-lg border border-ink/18 bg-surface px-3 py-1.5 text-sm font-medium ${FOCUS}`}>
            <option value="">All Categories</option>
            {categoryOptions.map(c => <option key={c.name} value={c.name}>{c.name} ({c.count})</option>)}
          </select>
          <label htmlFor="product-expiry" className="sr-only">Expiry</label>
          <select id="product-expiry" value={expiry} onChange={e => setExpiry(e.target.value as ExpiryStatus | '')}
            className={`rounded-lg border border-ink/18 bg-surface px-3 py-1.5 text-sm font-medium ${FOCUS}`}>
            {EXPIRY_FILTERS.map(([key, label]) => <option key={key || 'all'} value={key}>{label}</option>)}
          </select>
          <label htmlFor="product-stock" className="sr-only">Store stock level</label>
          <select id="product-stock" value={stockLevel} onChange={e => setStockLevel(e.target.value)}
            className={`rounded-lg border border-ink/18 bg-surface px-3 py-1.5 text-sm font-medium ${FOCUS}`}>
            <option value="">All Store stock</option><option value="low">Low stock</option><option value="out">Out of stock</option>
            <option value="ok">In stock</option><option value="not_recorded">Never counted</option>
          </select>
          <label className="flex items-center gap-1.5 text-sm font-medium">
            <input type="checkbox" checked={inGodown} onChange={e => setInGodown(e.target.checked)} className="h-4 w-4 accent-ink" /> In the Godown
          </label>
        </div>

        {(term || category || stockLevel || inGodown || expiry) && list.data && (
          <div className="border-b border-ink/10 px-4 py-2 text-xs text-ink/60">
            {list.data.total} {list.data.total === 1 ? 'product' : 'products'}
            {term && <> matching &ldquo;{term}&rdquo;</>}{category && <> in {category}</>}
          </div>
        )}
        {list.error && <p role="alert" className="border-b border-danger/20 bg-danger-soft px-4 py-2 text-sm text-danger-ink">{list.error}</p>}

        {products === null ? (
          <div className="space-y-2 p-4" aria-busy="true">
            {[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-canvas" />)}
          </div>
        ) : visible.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="m-hide-3 m-hide-7 w-full text-left sm:min-w-[900px]">
              <thead>
                <tr className="border-b border-ink/15 text-sm text-ink/60">
                  <th className="hidden w-20 px-4 py-3 font-medium sm:table-cell">ID</th>
                  <th className="px-4 py-3 font-medium">Product</th>
                  <th className="px-4 py-3 font-medium">Category</th>
                  <th className="px-4 py-3 font-medium">Store stock</th>
                  <th className="px-4 py-3 font-medium">Godown</th>
                  <th className="px-4 py-3 font-medium">Next expiry</th>
                  <th className="px-4 py-3 text-right font-medium">GST</th>
                  <th className="px-4 py-3 text-right font-medium">Price</th>
                  {canEdit && <th className="px-4 py-3 text-right font-medium">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {visible.map(p => (
                  <tr key={p.id} className="border-b border-ink/10 last:border-b-0 hover:bg-mist">
                    <td className="hidden px-4 py-3.5 text-sm tabular-nums text-ink/45 sm:table-cell">#{p.id.toString().padStart(3, '0')}</td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-3">
                        <ProductThumb src={p.image_url} name={p.name} size={44} />
                        <div className="min-w-0">
                          <Link href={`/products/${p.id}`} className={`font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{p.name}</Link>
                          {p.barcode && <div className="text-xs tabular-nums text-ink/50">{p.barcode}</div>}
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <span className={`rounded px-2.5 py-1 text-xs font-semibold ${CATEGORY_STYLES[p.category] ?? 'bg-mist text-ink'}`}>{p.category}</span>
                    </td>
                    <td className="px-4 py-3.5 text-sm">
                      <button onClick={() => setStockFor(p)} aria-label={`Stock of ${p.name}`}
                        className={`-mx-1.5 rounded px-1.5 py-1 text-left hover:bg-canvas ${FOCUS}`}>
                        <StockBadge status={p.stock_status} quantity={p.stock_quantity} unit={p.unit} />
                      </button>
                    </td>
                    <td className="whitespace-nowrap px-4 py-3.5 text-sm tabular-nums">
                      {p.godown_quantity ? qty(p.godown_quantity, p.unit) : <span className="text-ink/40">—</span>}
                    </td>
                    <td className="px-4 py-3.5 text-sm">
                      <ProductExpiryCell p={p} />
                    </td>
                    <td className="px-4 py-3.5 text-right text-sm tabular-nums">
                      {p.gst_rate === null ? <span className="text-ink/45">Not set</span> : `${p.gst_rate}%`}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <span className="font-display inline-block bg-ink/8 py-1 pl-4 pr-3 text-base font-extrabold tabular-nums [clip-path:polygon(10px_0,100%_0,100%_100%,10px_100%,0_50%)]">
                        ₹{p.price.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      </span>
                    </td>
                    {canEdit && (
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                            <button onClick={() => setStockFor(p)} aria-label={`Record stock for ${p.name}`} title="Record stock" className={`rounded p-2 text-ink/60 hover:bg-canvas hover:text-ink ${FOCUS}`}>
                              <ClipboardList size={16} />
                            </button>
                            <Link href={`/products/batches?product_id=${p.id}`} aria-label={`Batches and expiry of ${p.name}`} title="Batches & expiry"
                              className={`rounded p-2 text-ink/60 hover:bg-canvas hover:text-ink ${FOCUS}`}>
                              <CalendarClock size={16} />
                            </Link>
                            <button onClick={() => setEditing(p)} aria-label={`Edit ${p.name}`} className={`rounded p-2 text-ink/60 hover:bg-canvas hover:text-ink ${FOCUS}`}>
                              <Pencil size={16} />
                            </button>
                            <button onClick={() => setRemoving(p)} aria-label={`Remove ${p.name}`} className={`rounded p-2 text-ink/60 hover:bg-danger-soft hover:text-danger ${FOCUS}`}>
                              <Trash2 size={16} />
                            </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="px-4 py-14 text-center">
            {expiry ? (
              <>
                <p className="font-display text-xl font-semibold">{EXPIRY_EMPTY[expiry]}</p>
                <button onClick={() => setExpiry('')} className={`mt-5 ${SECONDARY_BTN} mx-auto text-sm`}>Show all products</button>
              </>
            ) : category && !term ? (
              <>
                <p className="font-display text-xl font-semibold">No products in {category}</p>
                <button onClick={() => setCategory('')} className={`mt-5 ${SECONDARY_BTN} mx-auto text-sm`}>Show all categories</button>
              </>
            ) : !term ? (
              <>
                <p className="font-display text-xl font-semibold">No products yet</p>
                <p className="mt-1 text-sm text-ink/60">Add your first product to start your inventory.</p>
              </>
            ) : (
              <>
                <p className="font-display text-xl font-semibold">Nothing matches &ldquo;{term}&rdquo;</p>
                <button onClick={() => setQuery('')} className={`mt-5 ${SECONDARY_BTN} mx-auto text-sm`}>Clear search</button>
              </>
            )}
          </div>
        )}
        {list.data && (
          <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Products" />
        )}
      </div>

      {editing && (
        <ProductForm
          product={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={async (message, createdId) => {
            setEditing(null);
            if (createdId) { router.push(`/products/${createdId}?added=1`); return; }  // a new product: its page, to print labels
            show('success', message);
            await reload();
          }}
          onBatchChanged={message => { show('success', message); reload(); }}
        />
      )}

      {stockFor && (
        <StockModal
          product={stockFor}
          canEdit={canEdit && stockFor.is_active}
          onClose={() => { setStockFor(null); reload(); }}
          onSaved={message => show('success', message)}
        />
      )}

      {removing && (
        <ArchiveProductModal product={removing} onClose={() => setRemoving(null)}
          onArchived={async message => { setRemoving(null); show('success', message); await reload(); }} />
      )}
    </>
  );
}

/** Next expiry: the nearest date that has not passed among batches with units left (or Expired / No expiry date /
 * No batches recorded), with expired and soon-to-expire units, linking to the product's batches. */
function ProductExpiryCell({ p }: { p: Product }) {
  const e = p.expiry;
  if (!e || e.batches_recorded === 0) return <span className="text-xs text-ink/45">No batches recorded</span>;
  return (
    <Link href={`/products/batches?product_id=${p.id}`} className={`-mx-1.5 block rounded px-1.5 py-1 hover:bg-canvas ${FOCUS}`}
      aria-label={`Batches and expiry dates of ${p.name}`}>
      {e.batches_in_stock === 0 ? <span className="text-xs text-ink/55">All batches used up</span>
        : e.next_expiry ? <ExpiryBadge status={e.expiry_status} date={e.next_expiry} />
        : <ExpiryBadge status="no_expiry" />}
      {(e.units_expired > 0 && e.expiry_status !== 'expired') || e.units_expiring_7_days > 0 ? (
        <span className="mt-0.5 block text-[11px] text-danger-strong">
          {[e.units_expired && e.expiry_status !== 'expired' ? `${e.units_expired} expired` : '',
            e.units_expiring_7_days ? `${e.units_expiring_7_days} within 7 days` : ''].filter(Boolean).join(' · ')}
        </span>
      ) : e.expiry_status === 'expired' ? <span className="mt-0.5 block text-[11px] text-danger-strong">{e.units_expired} unit(s) expired</span> : null}
    </Link>
  );
}
