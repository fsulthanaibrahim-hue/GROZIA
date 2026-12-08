'use client';

import { useEffect, useState } from 'react';
import { PackagePlus, Plus } from 'lucide-react';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { ProductForm, Product } from '@/components/product-form';
import { InlinePanel } from '@/components/inline-panel';
import { errorMessage, getJSON, uuid4 } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';
import { DATE_ORDER_ERROR, batchDateError, dateOrderError, expiryMin, manufacturedMax, todayIST } from '@/lib/inventory';
import { useDebounced } from '@/lib/pagination';
import { qty, unitWord } from '@/lib/units';
import { LOC_NAME, Loc } from '@/lib/inventory-views';

/**
 * Add Stock: goods received into a location (the Godown by default) for an existing product, or for a new one made
 * with the ordinary product form. Saved as one "Goods received" stock entry (POST /api/inventory/products/{id}/stock):
 * the location's quantity goes up, a new batch is created (a number this product already has there is refused), and the
 * ledger, the stock valuation and the vendor's GRN list see it. One request id per form, so a double
 * click cannot add the stock twice.
 */
export function AddStockModal({ location = 'godown', product: preset, onClose, onDone, inline = false }: {
  location?: Loc;
  product?: { id: number; name: string; category: string; unit: string } | null;
  onClose: () => void;
  onDone: (message: string) => void;
  /** show the form in the page (a section at its natural height) instead of a pop-up */
  inline?: boolean;
}) {
  const Shell = inline ? InlinePanel : Modal;
  const [product, setProduct] = useState<{ id: number; name: string; category: string; unit: string } | null>(preset ?? null);
  const [search, setSearch] = useState('');
  const term = useDebounced(search.trim());
  const [found, setFound] = useState<Product[] | null>(null);
  const [creating, setCreating] = useState(false);
  const [batch, setBatch] = useState('');
  const [amount, setAmount] = useState('');
  const [mfg, setMfg] = useState('');
  const [exp, setExp] = useState('');
  const [cost, setCost] = useState('');
  const [vendorId, setVendorId] = useState('');
  const [vendors, setVendors] = useState<{ id: number; company_name: string }[]>([]);
  const [reference, setReference] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [requestId, setRequestId] = useState(uuid4);
  const today = todayIST();

  useEffect(() => {
    if (product) return;
    const ctrl = new AbortController();
    getJSON<Product[]>(`/api/products?search=${encodeURIComponent(term)}&limit=20`, ctrl.signal)
      .then(d => d && setFound(d.slice(0, 20))).catch(() => { if (!ctrl.signal.aborted) setFound([]); });
    return () => ctrl.abort();
  }, [term, product]);
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<{ items: { id: number; company_name: string }[] }>('/api/vendors?status=active&page=1&page_size=100', ctrl.signal)
      .then(d => d && setVendors(d.items)).catch(() => {});
    return () => ctrl.abort();
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (!product) return setError('Choose the product (or add a new one).');
    const n = Number(amount);
    if (!/^\d+$/.test(amount) || n < 1) return setError('Quantity to add: a whole number, at least 1.');
    const dateError = batchDateError(mfg, exp, false);
    if (dateError) return setError(dateError);
    if (!cost.trim()) return setError('Enter the purchase cost per unit: what the shop paid for these goods.');
    if (!/^\d+(\.\d{1,2})?$/.test(cost.trim())) return setError('Purchase cost: an amount like 42 or 42.50.');
    setBusy(true);
    try {
      const res = await fetch(`/api/inventory/products/${product.id}/stock`, {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          kind: 'received', location, quantity: n, client_request_id: requestId,
          batch_number: batch.trim() || null, manufactured_on: mfg || null, expires_on: exp || null,
          unit_cost: Number(cost), vendor_id: vendorId ? Number(vendorId) : null,
          supplier_reference: reference.trim() || null, reason: notes.trim() || null,
        }),
      });
      if (res.status === 401) { hardRedirect('/login'); return; }
      if (!res.ok) throw new Error(await errorMessage(res, 'The stock was not added.'));
      const d: { stock_quantity: number; batch: { batch_number: string } | null; replayed?: boolean } = await res.json();
      onDone(`Added ${qty(n, product.unit)} of ${product.name} to the ${LOC_NAME[location]}`
        + (d.batch ? ` (batch ${d.batch.batch_number})` : '') + `: ${qty(d.stock_quantity, product.unit)} there now.`);
    } catch (err) {
      setError((err as Error).message);
      setRequestId(uuid4());   // a refused entry saved nothing: a corrected one is a new request
      setBusy(false);
    }
  };

  const label = 'block text-sm font-semibold';
  const optional = <span className="font-normal text-ink/55">optional</span>;
  return (
    <>
      {creating && (
        <ProductForm product={null} inline={inline} onClose={() => setCreating(false)}
          onSaved={async (_m, createdId) => {
            setCreating(false);
            if (!createdId) return;
            const list = await getJSON<Product[]>(`/api/products?search=${createdId}`).catch(() => null);
            const p = list?.find(x => x.id === createdId);
            if (p) setProduct({ id: p.id, name: p.name, category: p.category, unit: p.unit });
          }}
          onBatchChanged={() => {}} />
      )}
      {/* hidden while the product form is open, so that form is on top and usable; the entries above are kept */}
      {!creating && <Shell title={`Add stock to the ${LOC_NAME[location]}`} size="lg" onClose={() => !busy && onClose()} footer={<>
        <button type="button" onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button type="submit" form="add-stock" disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}><PackagePlus size={17} /> {busy ? 'Saving…' : 'Add stock'}</button>
      </>}>
        <form id="add-stock" onSubmit={submit} className="space-y-5 p-6">
          <section>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <span className={label}>Product</span>
              <button type="button" onClick={() => setCreating(true)} className={`inline-flex items-center gap-1 rounded-lg px-2 py-1 text-xs font-semibold text-success hover:bg-mist ${FOCUS}`}>
                <Plus size={13} aria-hidden="true" /> New product
              </button>
            </div>
            {product ? (
              <div className="flex flex-wrap items-center gap-3 rounded-xl bg-mist px-4 py-3 ring-1 ring-ink/8">
                <span className="min-w-0 flex-1"><span className="block font-semibold">{product.name}</span>
                  <span className="text-xs text-ink/60">Category: {product.category} · counted in {unitWord(product.unit)}</span></span>
                {!preset && <button type="button" onClick={() => setProduct(null)} className={`${SECONDARY_BTN} px-3 py-1.5 text-xs`}>Change</button>}
              </div>
            ) : (
              <>
                <label className="sr-only" htmlFor="as-search">Search products</label>
                <input id="as-search" type="search" value={search} onChange={e => setSearch(e.target.value)} autoFocus
                  placeholder="Search an existing product by name, barcode or ID" className={INPUT} />
                <ul className="mt-2 max-h-48 divide-y divide-ink/8 overflow-y-auto rounded-xl ring-1 ring-ink/10" aria-label="Products">
                  {found === null ? <li className="px-3 py-2 text-sm text-ink/60">Loading…</li>
                    : found.length === 0 ? <li className="px-3 py-2 text-sm text-ink/60">No product matches. Use “New product” to add it.</li>
                    : found.map(p => (
                      <li key={p.id}>
                        <button type="button" onClick={() => setProduct({ id: p.id, name: p.name, category: p.category, unit: p.unit })}
                          className={`flex w-full items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-mist ${FOCUS}`}>
                          <span><b>{p.name}</b> <span className="text-ink/55">· {p.category}</span></span>
                          <span className="text-xs tabular-nums text-ink/55">Godown {qty(p.godown_quantity ?? 0, p.unit)}</span>
                        </button>
                      </li>
                    ))}
                </ul>
              </>
            )}
          </section>

          <div className="grid gap-4 sm:grid-cols-2">
            <label className={label}>Quantity to add {product && <span className="font-normal text-ink/55">({unitWord(product.unit)})</span>}
              <input inputMode="numeric" value={amount} onChange={e => setAmount(e.target.value.replace(/[^\d]/g, ''))} className={`${INPUT} mt-1.5 font-normal tabular-nums`} />
            </label>
            <label className={label}>Batch number {optional}
              <input maxLength={40} value={batch} onChange={e => setBatch(e.target.value)} placeholder="Generated if blank" className={`${INPUT} mt-1.5 font-normal`} />
            </label>
            <label className={label}>Manufacturing date {optional}
              <input type="date" max={manufacturedMax(exp)} value={mfg} onChange={e => setMfg(e.target.value)} className={`${INPUT} mt-1.5 font-normal`} />
            </label>
            <label className={label}>Expiry date {optional}
              <input type="date" min={expiryMin(mfg, today)} value={exp} onChange={e => setExp(e.target.value)} aria-invalid={!!dateOrderError(mfg, exp) || undefined}
                className={`${INPUT} mt-1.5 font-normal`} />
              {dateOrderError(mfg, exp) && <span role="alert" className="mt-1 block text-xs font-semibold text-danger-ink">{DATE_ORDER_ERROR}</span>}
            </label>
            <label className={label}>Purchase cost per unit (₹)
              <input inputMode="decimal" aria-required="true" value={cost} onChange={e => setCost(e.target.value.replace(/[^\d.]/g, ''))} className={`${INPUT} mt-1.5 font-normal tabular-nums`} />
            </label>
            <label className={label}>Supplier {optional}
              <select value={vendorId} onChange={e => setVendorId(e.target.value)} className={`${INPUT} mt-1.5 font-normal`}>
                <option value="">Not recorded</option>
                {vendors.map(v => <option key={v.id} value={v.id}>{v.company_name}</option>)}
              </select>
            </label>
            <label className={label}>Supplier invoice / delivery note {optional}
              <input maxLength={80} value={reference} onChange={e => setReference(e.target.value)} className={`${INPUT} mt-1.5 font-normal`} />
            </label>
            <label className={label}>Notes {optional}
              <input maxLength={300} value={notes} onChange={e => setNotes(e.target.value)} className={`${INPUT} mt-1.5 font-normal`} />
            </label>
          </div>
          <p className="text-xs text-ink/60">The stock is received into the {LOC_NAME[location]}{location === 'godown' ? ': it is not for sale until it is moved to the Store' : ''}. Each delivery is its own batch: a batch number this product already has here is refused (leave it blank to generate one).</p>
          {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
        </form>
      </Shell>}
    </>
  );
}
