'use client';

import { useEffect, useRef, useState } from 'react';
import { Package, Search, Plus, Pencil, Trash2, ClipboardList, CalendarClock, ScanLine } from 'lucide-react';
import { useRouter, useSearchParams } from 'next/navigation';
import { BarcodeScanner } from '@/components/barcode-scanner';
import { CodeCheck, barcodeHint, checkCode as checkCode_ } from '@/lib/codes';
import { CodeClashNotice } from '@/components/product-codes';
import { useCurrentUser } from '@/lib/user-context';
import { errorMessage, getJSON } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { Modal, FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { ExpiryBadge, InventoryTabs, StockBadge, StockModal } from '@/components/inventory-ui';
import { DATE_ORDER_ERROR, ExpiryStatus, ProductExpiry, StockStatus, batchDateError, dateOrderError, expiryMin, manufacturedMax, todayIST } from '@/lib/inventory';
import { BatchManager } from '@/components/batch-manager';
import Link from 'next/link';
import { hardRedirect } from '@/lib/navigation';
import { HeadingIcon } from '@/components/ui';
import { ImageUrlField, ProductThumb, imageUrlError } from '@/components/product-image';

import { DEFAULT_UNIT, UNITS, qty, unitWord } from '@/lib/units';
type Product = {
  id: number;
  name: string;
  category: string;
  price: number;
  gst_rate: number | null;
  reorder_level: number | null;
  cost_price: number | null;
  is_active: boolean;
  stock_quantity: number | null;
  lead_time_days: number | null;
  stock_status: StockStatus;
  barcode: string | null;
  image_url: string | null;
  unit: string;
  expiry?: ProductExpiry;
  godown_quantity?: number;  // units in the Godown (stock_quantity is the Store shelf)
};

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

const CATEGORIES = ['Dairy', 'Bakery', 'Beverages', 'Snacks', 'Produce', 'Grocery'];
// Removed categories: never offered again; a product still in one must be given a new category when edited.
const REMOVED_CATEGORIES = ['personal care', 'household'];
const isRemovedCategory = (c: string) => REMOVED_CATEGORIES.includes(c.trim().replace(/\s+/g, ' ').toLowerCase());
const CATEGORY_STYLES: Record<string, string> = {
  Dairy: 'bg-sky-100 text-sky-900',
  Bakery: 'bg-orange-100 text-orange-900',
  Beverages: 'bg-teal-100 text-teal-900',
  Snacks: 'bg-rose-100 text-rose-900',
  Produce: 'bg-lime-100 text-lime-900',
};

async function send(path: string, method: string, body?: unknown): Promise<{ ok: true; data: unknown } | { ok: false; error: string }> {
  try {
    const res = await fetch(path, {
      method,
      credentials: 'include',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 401) {
      hardRedirect('/login');
      return { ok: false, error: 'Session expired' };
    }
    if (!res.ok) {
      const fallback = res.status === 403 ? 'You do not have permission to do this.' : 'Something went wrong. Try again.';
      return { ok: false, error: await errorMessage(res, fallback) };
    }
    return { ok: true, data: await res.json() };
  } catch {
    return { ok: false, error: 'Could not reach the server.' };
  }
}

export default function ProductsPage() {
  const user = useCurrentUser();
  const canEdit = user?.role !== 'Cashier';
  const { notice, show } = useNotice();

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-5xl">
        <Notice notice={notice} />
        <InventoryTabs showAssistant={canEdit} />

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
  const [busy, setBusy] = useState(false);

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

  const remove = async () => {
    if (!removing) return;
    setBusy(true);
    const r = await send(`/api/products/${removing.id}`, 'DELETE');
    setBusy(false);
    if (r.ok) {
      show('success', `${removing.name} was removed from sale. Past bills still show it.`);
      setRemoving(null);
      await reload();
    } else show('error', r.error);
  };

  return (
    <>
      <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
            <HeadingIcon icon={Package} />
            Inventory
          </h1>
          <p className="mt-2 text-[#17261F]/65">
            {products === null
              ? 'Loading products…'
              : activeCount === 0
                ? 'Products you add will be listed here.'
                : `${activeCount} ${activeCount === 1 ? 'product' : 'products'} on sale`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href="/products/scan" className={SECONDARY_BTN}><ScanLine size={18} /> Scan a code</Link>
          {canEdit && (
            <button onClick={() => setEditing('new')} className={PRIMARY_BTN}>
              <Plus size={18} strokeWidth={2.5} /> Add product
            </button>
          )}
        </div>
      </header>

      <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
        <div className="flex flex-wrap items-center gap-3 border-b border-[#17261F]/15 px-4 py-3 focus-within:bg-[#F6F9F4]">
          <Search size={18} className="shrink-0 text-[#17261F]/45" />
          <label className="sr-only" htmlFor="product-search">Search products</label>
          <input
            id="product-search"
            type="search"
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search by name, category, barcode or ID"
            className="min-w-0 flex-1 bg-transparent py-1 text-sm outline-none placeholder:text-[#17261F]/45"
          />
          <label htmlFor="product-category" className="sr-only">Category</label>
          <select id="product-category" value={category} onChange={e => setCategory(e.target.value)}
            className={`rounded-md border border-[#17261F]/20 bg-white px-3 py-1.5 text-sm font-medium ${FOCUS}`}>
            <option value="">All Categories</option>
            {categoryOptions.map(c => <option key={c.name} value={c.name}>{c.name} ({c.count})</option>)}
          </select>
          <label htmlFor="product-expiry" className="sr-only">Expiry</label>
          <select id="product-expiry" value={expiry} onChange={e => setExpiry(e.target.value as ExpiryStatus | '')}
            className={`rounded-md border border-[#17261F]/20 bg-white px-3 py-1.5 text-sm font-medium ${FOCUS}`}>
            {EXPIRY_FILTERS.map(([key, label]) => <option key={key || 'all'} value={key}>{label}</option>)}
          </select>
          <label htmlFor="product-stock" className="sr-only">Store stock level</label>
          <select id="product-stock" value={stockLevel} onChange={e => setStockLevel(e.target.value)}
            className={`rounded-md border border-[#17261F]/20 bg-white px-3 py-1.5 text-sm font-medium ${FOCUS}`}>
            <option value="">All Store stock</option><option value="low">Low stock</option><option value="out">Out of stock</option>
            <option value="ok">In stock</option><option value="not_recorded">Never counted</option>
          </select>
          <label className="flex items-center gap-1.5 text-sm font-medium">
            <input type="checkbox" checked={inGodown} onChange={e => setInGodown(e.target.checked)} className="h-4 w-4 accent-[#17261F]" /> In the Godown
          </label>
        </div>

        {(term || category || stockLevel || inGodown || expiry) && list.data && (
          <div className="border-b border-[#17261F]/10 px-4 py-2 text-xs text-[#17261F]/60">
            {list.data.total} {list.data.total === 1 ? 'product' : 'products'}
            {term && <> matching &ldquo;{term}&rdquo;</>}{category && <> in {category}</>}
          </div>
        )}
        {list.error && <p role="alert" className="border-b border-red-200 bg-red-50 px-4 py-2 text-sm text-red-800">{list.error}</p>}

        {products === null ? (
          <div className="space-y-2 p-4" aria-busy="true">
            {[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-[#EAEFE7]" />)}
          </div>
        ) : visible.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="m-hide-3 m-hide-7 w-full text-left sm:min-w-[900px]">
              <thead>
                <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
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
                  <tr key={p.id} className="border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]">
                    <td className="hidden px-4 py-3.5 text-sm tabular-nums text-[#17261F]/45 sm:table-cell">#{p.id.toString().padStart(3, '0')}</td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-3">
                        <ProductThumb src={p.image_url} name={p.name} size={44} />
                        <div className="min-w-0">
                          <Link href={`/products/${p.id}`} className={`font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{p.name}</Link>
                          {p.barcode && <div className="text-xs tabular-nums text-[#17261F]/50">{p.barcode}</div>}
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5">
                      <span className={`rounded px-2.5 py-1 text-xs font-semibold ${CATEGORY_STYLES[p.category] ?? 'bg-slate-100 text-slate-800'}`}>{p.category}</span>
                    </td>
                    <td className="px-4 py-3.5 text-sm">
                      <button onClick={() => setStockFor(p)} aria-label={`Stock of ${p.name}`}
                        className={`-mx-1.5 rounded px-1.5 py-1 text-left hover:bg-[#EAEFE7] ${FOCUS}`}>
                        <StockBadge status={p.stock_status} quantity={p.stock_quantity} unit={p.unit} />
                      </button>
                    </td>
                    <td className="px-4 py-3.5 text-sm tabular-nums">
                      {p.godown_quantity ? qty(p.godown_quantity, p.unit) : <span className="text-[#17261F]/40">—</span>}
                    </td>
                    <td className="px-4 py-3.5 text-sm">
                      <ProductExpiryCell p={p} />
                    </td>
                    <td className="px-4 py-3.5 text-right text-sm tabular-nums">
                      {p.gst_rate === null ? <span className="text-[#17261F]/45">Not set</span> : `${p.gst_rate}%`}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <span className="font-display inline-block bg-[#F2B705] py-1 pl-4 pr-3 text-base font-extrabold tabular-nums [clip-path:polygon(10px_0,100%_0,100%_100%,10px_100%,0_50%)]">
                        ₹{p.price.toLocaleString('en-IN', { minimumFractionDigits: 2 })}
                      </span>
                    </td>
                    {canEdit && (
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                            <button onClick={() => setStockFor(p)} aria-label={`Record stock for ${p.name}`} title="Record stock" className={`rounded p-2 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
                              <ClipboardList size={16} />
                            </button>
                            <Link href={`/products/batches?product_id=${p.id}`} aria-label={`Batches and expiry of ${p.name}`} title="Batches & expiry"
                              className={`rounded p-2 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
                              <CalendarClock size={16} />
                            </Link>
                            <button onClick={() => setEditing(p)} aria-label={`Edit ${p.name}`} className={`rounded p-2 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
                              <Pencil size={16} />
                            </button>
                            <button onClick={() => setRemoving(p)} aria-label={`Remove ${p.name}`} className={`rounded p-2 text-[#17261F]/60 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}>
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
                <p className="mt-1 text-sm text-[#17261F]/60">Add your first product to start your inventory.</p>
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
        <Modal
          title="Remove product?"
          onClose={() => !busy && setRemoving(null)}
          footer={
            <>
              <button onClick={() => setRemoving(null)} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Keep it</button>
              <button onClick={remove} disabled={busy} className={`flex-1 rounded-md bg-[#C8321E] px-4 py-2.5 font-semibold text-white hover:bg-[#A72816] disabled:opacity-50 ${FOCUS}`}>
                {busy ? 'Removing…' : 'Remove from sale'}
              </button>
            </>
          }
        >
          <p className="px-6 py-5 text-[#17261F]/80">
            <b>{removing.name}</b> will no longer appear in billing or the product list. Bills that already include it stay unchanged, and you can restore it later.
          </p>
        </Modal>
      )}
    </>
  );
}

function ProductForm({ product, onClose, onSaved, onBatchChanged }: {
  product: Product | null;
  onClose: () => void;
  onSaved: (message: string, createdId?: number) => void;
  onBatchChanged: (message: string) => void;
}) {
  const [name, setName] = useState(product?.name ?? '');
  // Photo: a web address saved with the product (edit starts with the current one; empty = no photo)
  const [imageUrl, setImageUrl] = useState(product?.image_url ?? '');
  const [category, setCategory] = useState(product ? (isRemovedCategory(product.category) ? '' : product.category) : 'Dairy');
  const [price, setPrice] = useState(product ? String(product.price) : '');
  const [gstRate, setGstRate] = useState(product?.gst_rate != null ? String(product.gst_rate) : '');
  // a new product starts with the GST slab suggested in Settings > Tax (if the Owner set one); it can be changed here
  const gstTouched = useRef(false);
  useEffect(() => {
    if (product) return;
    getJSON<{ default_gst_rate: number | null }>('/api/settings/product-defaults')
      .then(d => { if (d?.default_gst_rate != null && !gstTouched.current) setGstRate(String(d.default_gst_rate)); })
      .catch(() => {});
  }, [product]);
  const [reorderLevel, setReorderLevel] = useState(String(product?.reorder_level ?? 10));
  const [costPrice, setCostPrice] = useState(product?.cost_price != null ? String(product.cost_price) : '');
  const [leadTime, setLeadTime] = useState(product?.lead_time_days != null ? String(product.lead_time_days) : '');
  const [barcode, setBarcode] = useState(product?.barcode ?? '');
  // A new product always gets one barcode and one QR code (the server saves them with the product). By default GROZIA
  // generates both; either can instead be the code printed on the pack. More codes are added on the product page.
  const [ownBarcode, setOwnBarcode] = useState(false);
  const [ownQr, setOwnQr] = useState(false);
  const [qrCode, setQrCode] = useState('');
  const [scanFor, setScanFor] = useState<'barcode' | 'qr' | null>(null);
  const [taken, setTaken] = useState<{ code: string; kind: 'barcode' | 'qr'; check: CodeCheck } | null>(null);
  // Is a scanned / typed code already registered? Asked with the exact rule the save applies (the API refuses it anyway;
  // this explains it before saving, and links to the product that has it).
  const checkCode = async (c: string, kind: 'barcode' | 'qr' = 'barcode') => {
    setTaken(null);
    const d = await checkCode_(c, kind, product?.id);
    if (d && !d.free && !d.same_product) setTaken({ code: c.trim(), kind, check: d });
  };
  const [unit, setUnit] = useState<string>(product?.unit ?? DEFAULT_UNIT);
  const unitChanged = !!product && unit !== product.unit && product.stock_quantity !== null;
  // New products only: the opening stock as the first batch (optional; expiry only where it applies)
  const [withStock, setWithStock] = useState(false);
  const [batchNo, setBatchNo] = useState('');
  const [mfg, setMfg] = useState('');
  const [expiry, setExpiry] = useState('');
  const [openingQty, setOpeningQty] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  // keep a product's own (still valid) category in the list even if it is not one of the standard ones
  const categories = !category || CATEGORIES.includes(category) ? CATEGORIES : [...CATEGORIES, category];

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    const parsedPrice = Number(price);
    if (!Number.isFinite(parsedPrice) || parsedPrice <= 0) return setError('Price must be a positive number.');
    const parsedGst = gstRate.trim() === '' ? null : Number(gstRate);
    if (parsedGst !== null && (!Number.isFinite(parsedGst) || parsedGst < 0 || parsedGst > 100)) {
      return setError('GST rate must be between 0 and 100, or left blank.');
    }
    const reorder = Number(reorderLevel);
    if (!Number.isInteger(reorder) || reorder < 0) return setError('Reorder level must be a whole number, 0 or more.');
    const parsedCost = costPrice.trim() === '' ? null : Number(costPrice);
    if (parsedCost !== null && (!/^\d+(\.\d{1,2})?$/.test(costPrice.trim()) || parsedCost < 0)) {
      return setError('Purchase cost must be 0 or more, with up to 2 decimals, or left blank.');
    }
    const lead = leadTime.trim() === '' ? null : Number(leadTime);
    if (lead !== null && (!Number.isInteger(lead) || lead < 0 || lead > 365)) {
      return setError('Lead time must be a whole number of days from 0 to 365, or left blank.');
    }
    const urlProblem = imageUrlError(imageUrl);
    if (urlProblem) return setError(`Product image URL: ${urlProblem}.`);
    const code = product || ownBarcode ? barcode.trim() : '';
    if (code && !/^[A-Za-z0-9][A-Za-z0-9-]{0,31}$/.test(code)) {
      return setError('Barcode / SKU: up to 32 letters, digits or dashes, no spaces.');
    }
    if (code && barcodeHint(code)) return setError(`Barcode: ${barcodeHint(code)}`);
    if (!product && ownBarcode && !barcode.trim()) return setError('Scan or type the barcode on the pack, or let GROZIA generate one.');
    if (!product && ownQr && !qrCode.trim()) return setError('Scan the QR code on the pack, or let GROZIA generate one.');
    if (taken) return setError(`The code ${taken.code} is already registered to ${taken.check.owner?.name}. Nothing was saved.`);
    let opening: Record<string, unknown> | undefined;
    if (!product && withStock) {
      const qty = Number(openingQty);
      if (!/^\d+$/.test(openingQty) || qty < 1) return setError('Opening stock: enter the received quantity (at least 1 unit).');
      const dateError = batchDateError(mfg, expiry, false);
      if (dateError) return setError(`Opening stock: ${dateError}`);
      opening = { quantity: qty, batch_number: batchNo.trim() || null, manufactured_on: mfg || null, expires_on: expiry || null };
    }

    setSaving(true);
    const body = {
      barcode: code || null,
      lead_time_days: lead,
      name: name.trim(),
      category,
      price: parsedPrice,
      gst_rate: parsedGst,
      reorder_level: reorder,
      cost_price: parsedCost,
      image_url: imageUrl.trim() || null,
      unit,
      ...(opening ? { opening_stock: opening } : {}),
      ...(!product ? { qr_code: ownQr ? qrCode.trim() : null } : {}),
    };
    const r = product ? await send(`/api/products/${product.id}`, 'PUT', body) : await send('/api/products', 'POST', body);
    setSaving(false);
    if (!r.ok) return setError(r.error);
    const made = r.data as { id?: number; batch?: { batch_number: string } | null; stock_quantity?: number | null; codes?: { kind: string }[] };
    // the product page confirms the codes only when the server's reply contains both saved records
    if (!product && !(made.codes?.some(c => c.kind === 'qr') && made.codes?.some(c => c.kind === 'barcode'))) {
      return setError('The product was saved, but its QR code and barcode were not both returned. Open the product to check its codes.');
    }
    onSaved(product ? `${body.name} was updated.`
      : made.batch ? `${body.name} was added with ${qty(made.stock_quantity ?? 0, unit)} in stock (batch ${made.batch.batch_number}).` : `${body.name} was added.`,
      product ? undefined : made.id);
  };

  const label = 'mb-1.5 block text-sm font-semibold';
  const optional = <span className="font-normal text-[#17261F]/55">optional</span>;
  const heading = 'mb-3 text-sm font-bold uppercase tracking-wide text-[#17261F]/60';

  return (
    <>
    {scanFor && <BarcodeScanner onClose={() => setScanFor(null)} onCode={c => { (scanFor === 'barcode' ? setBarcode : setQrCode)(c.trim()); setScanFor(null); checkCode(c, scanFor); }} />}
    <Modal title={product ? `Edit product · ${product.name}` : 'Add product'} onClose={() => !saving && onClose()} size="lg">
      <form onSubmit={submit} className="space-y-6 p-6">
        <section aria-labelledby="pf-photo">
          <h3 id="pf-photo" className={heading}>Product photo</h3>
          <ImageUrlField value={imageUrl} onChange={v => { setImageUrl(v); setError(''); }} disabled={saving} />
        </section>

        <section aria-labelledby="pf-info">
          <h3 id="pf-info" className={heading}>Product information</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label htmlFor="p-name" className={label}>Product name</label>
              <input id="p-name" required maxLength={200} value={name} onChange={e => setName(e.target.value)} className={INPUT} autoFocus />
            </div>
            <div>
              <label htmlFor="p-cat" className={label}>Category</label>
              <select id="p-cat" required value={category} onChange={e => setCategory(e.target.value)} className={INPUT}>
                {!category && <option value="" disabled>Choose a category</option>}
                {categories.map(c => <option key={c}>{c}</option>)}
              </select>
              {product && isRemovedCategory(product.category) && (
                <p className="mt-1 text-xs text-[#8A5A00]">&ldquo;{product.category}&rdquo; is no longer a category. Choose a new one.</p>
              )}
            </div>
            <div>
              <label htmlFor="p-unit" className={label}>Unit of measurement</label>
              <select id="p-unit" value={unit} onChange={e => setUnit(e.target.value)} className={INPUT}>
                {Object.entries(UNITS).map(([k, u]) => <option key={k} value={k}>{u.label}</option>)}
              </select>
              {unitChanged ? (
                <p className="mt-1 text-xs text-[#8A5A00]">
                  Quantities are not converted: {product.name}&rsquo;s {qty(product.stock_quantity ?? 0, product.unit)} will read {qty(product.stock_quantity ?? 0, unit)}.
                </p>
              ) : <p className="mt-1 text-xs text-[#17261F]/55">Stock, reorder level and deliveries are all counted in {unitWord(unit)}.</p>}
            </div>
            {product && (
              <div>
                <label htmlFor="p-barcode" className={label}>Primary barcode / SKU {optional}</label>
                <input id="p-barcode" maxLength={32} value={barcode} onChange={e => { setBarcode(e.target.value.replace(/\s/g, '')); setTaken(null); }}
                  onBlur={() => barcode !== (product.barcode ?? '') && checkCode(barcode)} placeholder="e.g. 8901030865275" className={`${INPUT} tabular-nums`} />
                <Link href={`/products/${product.id}?section=codes`} title="Add or manage this product's barcodes and QR codes"
                  className={`mt-1.5 inline-flex items-center gap-1 rounded-md border border-[#17261F]/20 px-2 py-1 text-xs font-semibold text-[#17261F]/75 hover:border-[#17261F]/40 hover:bg-[#F6F9F4] hover:text-[#17261F] ${FOCUS}`}>
                  <Plus size={13} aria-hidden /> More Barcodes
                </Link>
              </div>
            )}
          </div>
        </section>

        {!product && (
          <section aria-labelledby="pf-code">
            <h3 id="pf-code" className={heading}>QR code &amp; barcode</h3>
            <p className="mb-3 rounded-md bg-[#F6F9F4] px-3 py-2 text-sm text-[#17261F]/80">
              GROZIA creates <b>one QR code and one barcode</b> for this product when you save it. Both scan to this product, in billing and in inventory. No batch is needed.
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              {([['barcode', 'Barcode', 'Generated: EAN-13 starting 200'], ['qr', 'QR code', 'Generated: GRZ-QR-…']] as const).map(([k, t, h]) => {
                const own = k === 'barcode' ? ownBarcode : ownQr;
                const value = k === 'barcode' ? barcode : qrCode;
                return (
                  <div key={k} className={`rounded-lg border p-3 ${own ? 'border-[#17261F] bg-[#F6F9F4]' : 'border-[#17261F]/20'}`}>
                    <p className="text-sm"><span className="block font-semibold">{t}</span><span className="text-xs text-[#17261F]/60">{own ? 'Using the code on the pack' : h}</span></p>
                    <label className="mt-2 flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={own} onChange={e => { (k === 'barcode' ? setOwnBarcode : setOwnQr)(e.target.checked); setTaken(null); }} className="h-4 w-4 accent-[#17261F]" />
                      Use the {k === 'barcode' ? 'barcode' : 'QR code'} printed on the pack instead
                    </label>
                    {own && (
                      <div className="mt-2 space-y-2">
                        <div className="flex gap-2">
                          <label htmlFor={`p-${k}-code`} className="sr-only">{k === 'barcode' ? 'Barcode' : 'QR code text'}</label>
                          <input id={`p-${k}-code`} value={value} maxLength={k === 'barcode' ? 32 : 200}
                            onChange={e => { (k === 'barcode' ? setBarcode : setQrCode)(k === 'barcode' ? e.target.value.replace(/\s/g, '') : e.target.value); setTaken(null); }}
                            onBlur={e => checkCode(e.target.value, k)} placeholder={k === 'barcode' ? 'Scan or type, e.g. 8901030865275' : 'Scan the QR code on the pack'}
                            className={`${INPUT} py-2 text-sm tabular-nums`} />
                          <button type="button" onClick={() => setScanFor(k)} aria-label={`Scan the ${k === 'qr' ? 'QR code' : 'barcode'} with the camera`} className={`${SECONDARY_BTN} px-3`}><ScanLine size={17} /></button>
                        </div>
                        {k === 'barcode' && barcodeHint(barcode) && <p role="alert" className="text-xs font-medium text-[#9E2414]">{barcodeHint(barcode)}</p>}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
            {taken && (
              <div className="mt-2 space-y-2">
                <CodeClashNotice clash={taken?.check ?? null} code={taken?.code ?? ''} kind={taken?.kind ?? 'qr'}
                  addHref={taken?.check.owner ? `/products/${taken.check.owner.id}?add=${taken.kind}` : undefined} />
              </div>
            )}
            <p className="mt-2 text-xs text-[#17261F]/55">The product gets its own Product ID. After saving, its page opens with both codes to view, download, print, or add more.</p>
          </section>
        )}

        <section aria-labelledby="pf-price">
          <h3 id="pf-price" className={heading}>Pricing &amp; tax</h3>
          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="p-price" className={label}>Price (₹, incl. GST)</label>
              <input id="p-price" required type="number" min="0.01" step="0.01" inputMode="decimal" value={price} onChange={e => setPrice(e.target.value)} className={`${INPUT} tabular-nums`} />
            </div>
            <div>
              <label htmlFor="p-gst" className={label}>GST rate (%) {optional}</label>
              <input id="p-gst" type="number" min="0" max="100" step="0.01" list="gst-rates" value={gstRate} onChange={e => { gstTouched.current = true; setGstRate(e.target.value); }} className={`${INPUT} tabular-nums`} />
              <datalist id="gst-rates"><option value="0" /><option value="5" /><option value="18" /><option value="40" /></datalist>
            </div>
            <div>
              <label htmlFor="p-cost" className={label}>Purchase cost / unit (₹) {optional}</label>
              <input id="p-cost" type="number" min="0" step="0.01" inputMode="decimal" value={costPrice} onChange={e => setCostPrice(e.target.value)} placeholder="Not recorded" className={`${INPUT} tabular-nums`} />
            </div>
          </div>
          {costPrice.trim() !== '' && Number(price) > 0 && Number(costPrice) >= 0 && (
            <p className="mt-1 text-xs text-[#17261F]/60">Margin before GST and expenses: ₹{(Number(price) - Number(costPrice)).toFixed(2)} per unit</p>
          )}
        </section>

        <section aria-labelledby="pf-inv">
          <h3 id="pf-inv" className={heading}>Inventory settings</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="p-reorder" className={label}>Reorder level <span className="font-normal text-[#17261F]/55">({unitWord(unit)})</span></label>
              <input id="p-reorder" required type="number" min="0" step="1" value={reorderLevel} onChange={e => setReorderLevel(e.target.value)} className={`${INPUT} tabular-nums`} />
            </div>
            <div>
              <label htmlFor="p-lead" className={label}>Supplier lead time (days) {optional}</label>
              <input id="p-lead" type="number" min="0" max="365" step="1" inputMode="numeric" value={leadTime} onChange={e => setLeadTime(e.target.value)} placeholder="Not recorded (7 days assumed)" className={`${INPUT} tabular-nums`} />
            </div>
          </div>
        </section>

        {!product && (
          <section aria-labelledby="pf-batch">
            <h3 id="pf-batch" className={heading}>Batch &amp; expiry details</h3>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={withStock} onChange={e => setWithStock(e.target.checked)} className="h-4 w-4 accent-[#17261F]" />
              Add the opening stock now (as its first batch)
            </label>
            {withStock ? (
              <div className="mt-3 grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="p-batch" className={label}>Batch number {optional}</label>
                  <input id="p-batch" maxLength={40} value={batchNo} onChange={e => setBatchNo(e.target.value)} placeholder="Generated if blank" className={INPUT} />
                </div>
                <div>
                  <label htmlFor="p-qty" className={label}>Received quantity <span className="font-normal text-[#17261F]/55">({unitWord(unit)})</span></label>
                  <input id="p-qty" inputMode="numeric" value={openingQty} onChange={e => setOpeningQty(e.target.value.replace(/[^\d]/g, ''))} placeholder="Units" className={`${INPUT} tabular-nums`} />
                </div>
                <div>
                  <label htmlFor="p-mfg" className={label}>Manufacturing date {optional}</label>
                  <input id="p-mfg" type="date" max={manufacturedMax(expiry)} value={mfg} onChange={e => setMfg(e.target.value)} className={INPUT} />
                </div>
                <div>
                  <label htmlFor="p-exp" className={label}>Expiry date {optional}</label>
                  <input id="p-exp" type="date" min={expiryMin(mfg, todayIST())} value={expiry} onChange={e => setExpiry(e.target.value)} className={INPUT}
                    aria-invalid={!!dateOrderError(mfg, expiry) || undefined} />
                  {dateOrderError(mfg, expiry) && <p role="alert" className="mt-1 text-xs font-semibold text-red-800">{DATE_ORDER_ERROR}</p>}
                  <p className="mt-1 text-xs text-[#17261F]/55">Leave empty for products that do not expire.</p>
                </div>
              </div>
            ) : (
              <p className="mt-1 text-xs text-[#17261F]/60">You can add batches and expiry dates later from Edit or Record stock.</p>
            )}
          </section>
        )}

        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : product ? 'Save product details' : 'Save product'}</button>
      </form>
      {product && (
        <div className="border-t border-[#17261F]/10 p-6">
          <BatchManager productId={product.id} canEdit onChanged={onBatchChanged} />
        </div>
      )}
    </Modal>
    </>
  );
}

/** Next expiry: the nearest date that has not passed among batches with units left (or Expired / No expiry date /
 * No batches recorded), with expired and soon-to-expire units, linking to the product's batches. */
function ProductExpiryCell({ p }: { p: Product }) {
  const e = p.expiry;
  if (!e || e.batches_recorded === 0) return <span className="text-xs text-[#17261F]/45">No batches recorded</span>;
  return (
    <Link href={`/products/batches?product_id=${p.id}`} className={`-mx-1.5 block rounded px-1.5 py-1 hover:bg-[#EAEFE7] ${FOCUS}`}
      aria-label={`Batches and expiry dates of ${p.name}`}>
      {e.batches_in_stock === 0 ? <span className="text-xs text-[#17261F]/55">All batches used up</span>
        : e.next_expiry ? <ExpiryBadge status={e.expiry_status} date={e.next_expiry} />
        : <ExpiryBadge status="no_expiry" />}
      {(e.units_expired > 0 && e.expiry_status !== 'expired') || e.units_expiring_7_days > 0 ? (
        <span className="mt-0.5 block text-[11px] text-[#9E2414]">
          {[e.units_expired && e.expiry_status !== 'expired' ? `${e.units_expired} expired` : '',
            e.units_expiring_7_days ? `${e.units_expiring_7_days} within 7 days` : ''].filter(Boolean).join(' · ')}
        </span>
      ) : e.expiry_status === 'expired' ? <span className="mt-0.5 block text-[11px] text-[#9E2414]">{e.units_expired} unit(s) expired</span> : null}
    </Link>
  );
}
