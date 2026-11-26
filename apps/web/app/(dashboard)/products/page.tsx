'use client';

import { useState } from 'react';
import { Package, Search, Plus, Pencil, Trash2, RotateCcw, ClipboardList } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { errorMessage } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { Modal, FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { InventoryTabs, StockBadge, StockModal } from '@/components/inventory-ui';
import { StockStatus } from '@/lib/inventory';
import { hardRedirect } from '@/lib/navigation';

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
};

const CATEGORIES = ['Dairy', 'Bakery', 'Beverages', 'Snacks', 'Produce', 'Grocery', 'Personal care', 'Household'];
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

  const [showRemoved, setShowRemoved] = useState(false);

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-5xl">
        <Notice notice={notice} />
        <InventoryTabs showAssistant={canEdit} />

        <ProductsTab
          canEdit={canEdit}
          showRemoved={showRemoved}
          setShowRemoved={setShowRemoved}
          show={show}
        />
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ products */

function ProductsTab({ canEdit, showRemoved, setShowRemoved, show }: {
  canEdit: boolean;
  showRemoved: boolean;
  setShowRemoved: (v: boolean) => void;
  show: (kind: 'success' | 'error', text: string) => void;
}) {
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<Product | 'new' | null>(null);
  const [removing, setRemoving] = useState<Product | null>(null);
  const [stockFor, setStockFor] = useState<Product | null>(null);
  const [busy, setBusy] = useState(false);

  // Search, "show removed" and paging all run on the server; any change of filter returns to page 1.
  const term = useDebounced(query.trim());
  const list = usePagedList<Product, { active_count: number }>(`${term}|${showRemoved}`, (page, size) =>
    `/api/products?${new URLSearchParams({ include_inactive: String(showRemoved), search: term, page: String(page), page_size: String(size) })}`);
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

  const restore = async (p: Product) => {
    const r = await send(`/api/products/${p.id}/restore`, 'POST');
    if (r.ok) {
      show('success', `${p.name} is back on sale.`);
      await reload();
    } else show('error', r.error);
  };

  return (
    <>
      <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight sm:text-5xl">
            <Package className="h-9 w-9 text-[#17261F]/40" strokeWidth={1.75} />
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
        {canEdit && (
          <button onClick={() => setEditing('new')} className={PRIMARY_BTN}>
            <Plus size={18} strokeWidth={2.5} /> Add product
          </button>
        )}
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
            placeholder="Search by name, category or ID"
            className="min-w-0 flex-1 bg-transparent py-1 text-sm outline-none placeholder:text-[#17261F]/45"
          />
          {canEdit && (
            <label className="flex items-center gap-2 text-sm text-[#17261F]/70">
              <input type="checkbox" checked={showRemoved} onChange={e => setShowRemoved(e.target.checked)} className="h-4 w-4 accent-[#17261F]" />
              Show removed
            </label>
          )}
        </div>

        {term && list.data && (
          <div className="border-b border-[#17261F]/10 px-4 py-2 text-xs text-[#17261F]/60">
            {list.data.total} {list.data.total === 1 ? 'result' : 'results'} for &ldquo;{term}&rdquo;
          </div>
        )}
        {list.error && <p role="alert" className="border-b border-red-200 bg-red-50 px-4 py-2 text-sm text-red-800">{list.error}</p>}

        {products === null ? (
          <div className="space-y-2 p-4" aria-busy="true">
            {[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-[#EAEFE7]" />)}
          </div>
        ) : visible.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="m-hide-3 m-hide-5 w-full text-left sm:min-w-[720px]">
              <thead>
                <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                  <th className="hidden w-20 px-4 py-3 font-medium sm:table-cell">ID</th>
                  <th className="px-4 py-3 font-medium">Product</th>
                  <th className="px-4 py-3 font-medium">Category</th>
                  <th className="px-4 py-3 font-medium">Stock</th>
                  <th className="px-4 py-3 text-right font-medium">GST</th>
                  <th className="px-4 py-3 text-right font-medium">Price</th>
                  {canEdit && <th className="px-4 py-3 text-right font-medium">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {visible.map(p => (
                  <tr key={p.id} className={`border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4] ${p.is_active ? '' : 'opacity-60'}`}>
                    <td className="hidden px-4 py-3.5 text-sm tabular-nums text-[#17261F]/45 sm:table-cell">#{p.id.toString().padStart(3, '0')}</td>
                    <td className="px-4 py-3.5">
                      <div className="font-semibold">{p.name}</div>
                      {!p.is_active && (
                        <span className="mt-0.5 inline-block rounded bg-[#C8321E]/10 px-1.5 py-0.5 text-xs font-semibold text-[#9E2414]">Removed from sale</span>
                      )}
                    </td>
                    <td className="px-4 py-3.5">
                      <span className={`rounded px-2.5 py-1 text-xs font-semibold ${CATEGORY_STYLES[p.category] ?? 'bg-slate-100 text-slate-800'}`}>{p.category}</span>
                    </td>
                    <td className="px-4 py-3.5 text-sm">
                      <button onClick={() => setStockFor(p)} aria-label={`Stock of ${p.name}`}
                        className={`-mx-1.5 rounded px-1.5 py-1 text-left hover:bg-[#EAEFE7] ${FOCUS}`}>
                        <StockBadge status={p.stock_status} quantity={p.stock_quantity} />
                      </button>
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
                          {p.is_active ? (
                            <>
                              <button onClick={() => setStockFor(p)} aria-label={`Record stock for ${p.name}`} title="Record stock" className={`rounded p-2 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
                                <ClipboardList size={16} />
                              </button>
                              <button onClick={() => setEditing(p)} aria-label={`Edit ${p.name}`} className={`rounded p-2 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
                                <Pencil size={16} />
                              </button>
                              <button onClick={() => setRemoving(p)} aria-label={`Remove ${p.name}`} className={`rounded p-2 text-[#17261F]/60 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}>
                                <Trash2 size={16} />
                              </button>
                            </>
                          ) : (
                            <button onClick={() => restore(p)} className={`flex items-center gap-1.5 rounded px-2 py-1.5 text-sm font-semibold hover:bg-[#EAEFE7] ${FOCUS}`}>
                              <RotateCcw size={15} /> Restore
                            </button>
                          )}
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
            {!term ? (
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
          onSaved={async message => {
            setEditing(null);
            show('success', message);
            await reload();
          }}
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

function ProductForm({ product, onClose, onSaved }: {
  product: Product | null;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const [name, setName] = useState(product?.name ?? '');
  const [category, setCategory] = useState(product?.category ?? 'Dairy');
  const [price, setPrice] = useState(product ? String(product.price) : '');
  const [gstRate, setGstRate] = useState(product?.gst_rate != null ? String(product.gst_rate) : '');
  const [reorderLevel, setReorderLevel] = useState(String(product?.reorder_level ?? 10));
  const [costPrice, setCostPrice] = useState(product?.cost_price != null ? String(product.cost_price) : '');
  const [leadTime, setLeadTime] = useState(product?.lead_time_days != null ? String(product.lead_time_days) : '');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const categories = CATEGORIES.includes(category) ? CATEGORIES : [...CATEGORIES, category];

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

    setSaving(true);
    const body = {
      lead_time_days: lead,
      name: name.trim(),
      category,
      price: parsedPrice,
      gst_rate: parsedGst,
      reorder_level: reorder,
      cost_price: parsedCost,
    };
    const r = product ? await send(`/api/products/${product.id}`, 'PUT', body) : await send('/api/products', 'POST', body);
    setSaving(false);
    if (r.ok) onSaved(product ? `${body.name} was updated.` : `${body.name} was added.`);
    else setError(r.error);
  };

  return (
    <Modal title={product ? 'Edit product' : 'Add product'} onClose={() => !saving && onClose()}>
      <form onSubmit={submit} className="space-y-4 p-6">
        <div>
          <label htmlFor="p-name" className="mb-1.5 block text-sm font-semibold">Product name</label>
          <input id="p-name" required maxLength={200} value={name} onChange={e => setName(e.target.value)} className={INPUT} autoFocus />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="p-cat" className="mb-1.5 block text-sm font-semibold">Category</label>
            <select id="p-cat" value={category} onChange={e => setCategory(e.target.value)} className={INPUT}>
              {categories.map(c => <option key={c}>{c}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="p-price" className="mb-1.5 block text-sm font-semibold">Price (₹, incl. GST)</label>
            <input id="p-price" required type="number" min="0.01" step="0.01" inputMode="decimal" value={price} onChange={e => setPrice(e.target.value)} className={`${INPUT} tabular-nums`} />
          </div>
          <div>
            <label htmlFor="p-gst" className="mb-1.5 block text-sm font-semibold">GST rate (%) <span className="font-normal text-[#17261F]/55">optional</span></label>
            <input id="p-gst" type="number" min="0" max="100" step="0.01" list="gst-rates" value={gstRate} onChange={e => setGstRate(e.target.value)} className={`${INPUT} tabular-nums`} />
            <datalist id="gst-rates"><option value="0" /><option value="5" /><option value="18" /><option value="40" /></datalist>
          </div>
          <div>
            <label htmlFor="p-reorder" className="mb-1.5 block text-sm font-semibold">Reorder level</label>
            <input id="p-reorder" required type="number" min="0" step="1" value={reorderLevel} onChange={e => setReorderLevel(e.target.value)} className={`${INPUT} tabular-nums`} />
          </div>
        </div>
        <div>
          <label htmlFor="p-cost" className="mb-1.5 block text-sm font-semibold">
            Purchase cost per unit (₹) <span className="font-normal text-[#17261F]/55">— what you pay the supplier; used for profit</span>
          </label>
          <input id="p-cost" type="number" min="0" step="0.01" inputMode="decimal" value={costPrice} onChange={e => setCostPrice(e.target.value)} placeholder="Not recorded" className={`${INPUT} tabular-nums`} />
          {costPrice.trim() !== '' && Number(price) > 0 && Number(costPrice) >= 0 && (
            <p className="mt-1 text-xs text-[#17261F]/60">Margin before GST and expenses: ₹{(Number(price) - Number(costPrice)).toFixed(2)} per unit</p>
          )}
        </div>
        <div>
          <label htmlFor="p-lead" className="mb-1.5 block text-sm font-semibold">
            Supplier lead time (days) <span className="font-normal text-[#17261F]/55">— optional; makes reorder suggestions exact</span>
          </label>
          <input id="p-lead" type="number" min="0" max="365" step="1" inputMode="numeric" value={leadTime} onChange={e => setLeadTime(e.target.value)} placeholder="Not recorded (7 days assumed)" className={`${INPUT} tabular-nums`} />
        </div>
        {!product && <p className="text-xs text-[#17261F]/60">After saving, use <b>Record stock</b> to enter the quantity on hand.</p>}
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : product ? 'Save changes' : 'Save product'}</button>
      </form>
    </Modal>
  );
}
