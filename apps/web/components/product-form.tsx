'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { Plus, ScanLine } from 'lucide-react';
import { BarcodeScanner } from '@/components/barcode-scanner';
import { CodeCheck, barcodeHint, checkCode as checkCode_ } from '@/lib/codes';
import { CodeClashNotice } from '@/components/product-codes';
import { errorMessage, getJSON } from '@/lib/billing';
import { Modal, FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { DATE_ORDER_ERROR, ProductExpiry, StockStatus, batchDateError, dateOrderError, expiryMin, manufacturedMax, todayIST } from '@/lib/inventory';
import { BatchManager } from '@/components/batch-manager';
import { InlinePanel } from '@/components/inline-panel';
import { hardRedirect } from '@/lib/navigation';
import { ImageUrlField, imageUrlError } from '@/components/product-image';
import { DEFAULT_UNIT, UNITS, qty, unitWord } from '@/lib/units';

/*
 * The product form (add / edit) and the archive dialog, shared by every Inventory view (all products, Godown, Store).
 * Saving goes through /api/products; stock only changes through stock entries and transfers, never here.
 */

export type Product = {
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

export const CATEGORIES = ['Dairy', 'Bakery', 'Beverages', 'Snacks', 'Produce', 'Grocery'];
// Removed categories: never offered again; a product still in one must be given a new category when edited.
const REMOVED_CATEGORIES = ['personal care', 'household'];
const isRemovedCategory = (c: string) => REMOVED_CATEGORIES.includes(c.trim().replace(/\s+/g, ' ').toLowerCase());
// Categories share one quiet black & white chip (the theme has no decorative colours); the name tells them apart.
const CATEGORY_CHIP = 'bg-ink/6 text-ink/80 ring-1 ring-inset ring-ink/10';
export const CATEGORY_STYLES: Record<string, string> = {
  Dairy: CATEGORY_CHIP, Bakery: CATEGORY_CHIP, Beverages: CATEGORY_CHIP, Snacks: CATEGORY_CHIP, Produce: CATEGORY_CHIP,
};

export async function send(path: string, method: string, body?: unknown): Promise<{ ok: true; data: unknown } | { ok: false; error: string }> {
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

export function ProductForm({ product, onClose, onSaved, onBatchChanged, inline = false }: {
  product: Product | null;
  onClose: () => void;
  onSaved: (message: string, createdId?: number) => void;
  onBatchChanged: (message: string) => void;
  /** show the form in the page (a section at its natural height) instead of a pop-up */
  inline?: boolean;
}) {
  const Shell = inline ? InlinePanel : Modal;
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
  // where the opening stock is received: the Godown (default: stored, not for sale until moved) or the Store floor
  const [openingLocation, setOpeningLocation] = useState<'godown' | 'store'>('godown');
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
      if (parsedCost === null) return setError('Opening stock: enter the purchase cost per unit (what the shop paid). The stock is valued at this cost.');
      opening = { quantity: qty, batch_number: batchNo.trim() || null, manufactured_on: mfg || null, expires_on: expiry || null, location: openingLocation };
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
      : made.batch ? `${body.name} was added with ${qty(Number(openingQty), unit)} received into the ${openingLocation === 'godown' ? 'Godown' : 'Store'} (batch ${made.batch.batch_number}).` : `${body.name} was added.`,
      product ? undefined : made.id);
  };

  const label = 'mb-1.5 block text-sm font-semibold';
  const optional = <span className="font-normal text-ink/55">optional</span>;
  const heading = 'mb-3 text-sm font-bold uppercase tracking-wide text-ink/60';

  return (
    <>
    {scanFor && <BarcodeScanner onClose={() => setScanFor(null)} onCode={c => { (scanFor === 'barcode' ? setBarcode : setQrCode)(c.trim()); setScanFor(null); checkCode(c, scanFor); }} />}
    <Shell title={product ? `Edit product · ${product.name}` : 'Add product'} onClose={() => !saving && onClose()} size="lg">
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
                <p className="mt-1 text-xs text-warn-strong">&ldquo;{product.category}&rdquo; is no longer a category. Choose a new one.</p>
              )}
            </div>
            <div>
              <label htmlFor="p-unit" className={label}>Unit of measurement</label>
              <select id="p-unit" value={unit} onChange={e => setUnit(e.target.value)} className={INPUT}>
                {Object.entries(UNITS).map(([k, u]) => <option key={k} value={k}>{u.label}</option>)}
              </select>
              {unitChanged ? (
                <p className="mt-1 text-xs text-warn-strong">
                  Quantities are not converted: {product.name}&rsquo;s {qty(product.stock_quantity ?? 0, product.unit)} will read {qty(product.stock_quantity ?? 0, unit)}.
                </p>
              ) : <p className="mt-1 text-xs text-ink/55">Stock, reorder level and deliveries are all counted in {unitWord(unit)}.</p>}
            </div>
            {product && (
              <div>
                <label htmlFor="p-barcode" className={label}>Primary barcode / SKU {optional}</label>
                <input id="p-barcode" maxLength={32} value={barcode} onChange={e => { setBarcode(e.target.value.replace(/\s/g, '')); setTaken(null); }}
                  onBlur={() => barcode !== (product.barcode ?? '') && checkCode(barcode)} placeholder="e.g. 8901030865275" className={`${INPUT} tabular-nums`} />
                <Link href={`/products/${product.id}?section=codes`} title="Add or manage this product's barcodes and QR codes"
                  className={`mt-1.5 inline-flex items-center gap-1 rounded-lg border border-ink/18 px-2 py-1 text-xs font-semibold text-ink/75 hover:border-ink/40 hover:bg-mist hover:text-ink ${FOCUS}`}>
                  <Plus size={13} aria-hidden /> More Barcodes
                </Link>
              </div>
            )}
          </div>
        </section>

        {!product && (
          <section aria-labelledby="pf-code">
            <h3 id="pf-code" className={heading}>QR code &amp; barcode</h3>
            <p className="mb-3 rounded-md bg-mist px-3 py-2 text-sm text-ink/80">
              GROZIA creates <b>one QR code and one barcode</b> for this product when you save it. Both scan to this product, in billing and in inventory. No batch is needed.
            </p>
            <div className="grid gap-3 sm:grid-cols-2">
              {([['barcode', 'Barcode', 'Generated: EAN-13 starting 200'], ['qr', 'QR code', 'Generated: GRZ-QR-…']] as const).map(([k, t, h]) => {
                const own = k === 'barcode' ? ownBarcode : ownQr;
                const value = k === 'barcode' ? barcode : qrCode;
                return (
                  <div key={k} className={`rounded-lg border p-3 ${own ? 'border-ink bg-mist' : 'border-ink/20'}`}>
                    <p className="text-sm"><span className="block font-semibold">{t}</span><span className="text-xs text-ink/60">{own ? 'Using the code on the pack' : h}</span></p>
                    <label className="mt-2 flex items-center gap-2 text-sm">
                      <input type="checkbox" checked={own} onChange={e => { (k === 'barcode' ? setOwnBarcode : setOwnQr)(e.target.checked); setTaken(null); }} className="h-4 w-4 accent-ink" />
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
                        {k === 'barcode' && barcodeHint(barcode) && <p role="alert" className="text-xs font-medium text-danger-strong">{barcodeHint(barcode)}</p>}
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
            <p className="mt-2 text-xs text-ink/55">The product gets its own Product ID. {inline
              ? 'After saving, you go straight on to adding its stock; its codes are on its product page (View product).'
              : 'After saving, its page opens with both codes to view, download, print, or add more.'}</p>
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
              <label htmlFor="p-cost" className={label}>Purchase cost / unit (₹) {!product && withStock ? <span className="font-normal text-ink/55">(required with opening stock)</span> : optional}</label>
              <input id="p-cost" type="number" min="0" step="0.01" inputMode="decimal" value={costPrice} onChange={e => setCostPrice(e.target.value)} placeholder="Not recorded" className={`${INPUT} tabular-nums`} />
            </div>
          </div>
          {costPrice.trim() !== '' && Number(price) > 0 && Number(costPrice) >= 0 && (
            <p className="mt-1 text-xs text-ink/60">Margin before GST and expenses: ₹{(Number(price) - Number(costPrice)).toFixed(2)} per unit</p>
          )}
        </section>

        <section aria-labelledby="pf-inv">
          <h3 id="pf-inv" className={heading}>Inventory settings</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="p-reorder" className={label}>Reorder level <span className="font-normal text-ink/55">({unitWord(unit)})</span></label>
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
              <input type="checkbox" checked={withStock} onChange={e => setWithStock(e.target.checked)} className="h-4 w-4 accent-ink" />
              Add the opening stock now (as its first batch)
            </label>
            {withStock ? (
              <div className="mt-3 grid gap-4 sm:grid-cols-2">
                <fieldset className="sm:col-span-2">
                  <legend className={label}>Receive into</legend>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {([['godown', 'Godown', 'Stored. Not for sale until moved to the Store.'], ['store', 'Store', 'On the shelf: available for billing now.']] as const).map(([k, t, h]) => (
                      <label key={k} className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-sm ${openingLocation === k ? 'border-ink bg-mist' : 'border-ink/15'}`}>
                        <input type="radio" name="opening-location" value={k} checked={openingLocation === k} onChange={() => setOpeningLocation(k)} className="mt-0.5 h-4 w-4 accent-ink" />
                        <span><span className="block font-semibold">{t}</span><span className="text-xs text-ink/60">{h}</span></span>
                      </label>
                    ))}
                  </div>
                </fieldset>
                <div>
                  <label htmlFor="p-batch" className={label}>Batch number {optional}</label>
                  <input id="p-batch" maxLength={40} value={batchNo} onChange={e => setBatchNo(e.target.value)} placeholder="Generated if blank" className={INPUT} />
                </div>
                <div>
                  <label htmlFor="p-qty" className={label}>Received quantity <span className="font-normal text-ink/55">({unitWord(unit)})</span></label>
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
                  {dateOrderError(mfg, expiry) && <p role="alert" className="mt-1 text-xs font-semibold text-danger-ink">{DATE_ORDER_ERROR}</p>}
                  <p className="mt-1 text-xs text-ink/55">Leave empty for products that do not expire.</p>
                </div>
              </div>
            ) : (
              <p className="mt-1 text-xs text-ink/60">You can add batches and expiry dates later from Edit or Record stock.</p>
            )}
          </section>
        )}

        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
        <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : product ? 'Save product details' : 'Save product'}</button>
      </form>
      {product && (
        <div className="border-t border-ink/10 p-6">
          <BatchManager productId={product.id} canEdit onChanged={onBatchChanged} />
        </div>
      )}
    </Shell>
    </>
  );
}

/** Archive (soft delete) with confirmation. The server refuses while units are on hand in the Store or the Godown, or
 * while the product is on an open transfer; past bills, invoices, batches and the stock ledger always keep it. */
export function ArchiveProductModal({ product, onClose, onArchived }: {
  product: { id: number; name: string }; onClose: () => void; onArchived: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const archive = async () => {
    setBusy(true);
    setError('');
    const r = await send(`/api/products/${product.id}`, 'DELETE');
    setBusy(false);
    if (r.ok) onArchived(`${product.name} was archived. Past bills, purchases and stock history still show it.`);
    else setError(r.error);
  };
  return (
    <Modal title="Archive product?" onClose={() => !busy && onClose()}
      footer={<>
        <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Keep it</button>
        <button onClick={archive} disabled={busy} className={`flex-1 rounded-lg bg-danger-fill px-4 py-2.5 font-semibold text-white hover:bg-danger-hover disabled:opacity-50 ${FOCUS}`}>
          {busy ? 'Archiving…' : 'Archive product'}
        </button>
      </>}>
      <div className="space-y-3 px-6 py-5 text-ink/80">
        <p><b>{product.name}</b> will no longer appear in billing or the product lists. Bills, purchase invoices, batches and the stock history that include it stay unchanged, and you can restore it later.</p>
        <p className="text-sm text-ink/60">A product with units still in the Store or the Godown cannot be archived: write them off in Damage &amp; Loss (or count them to 0) first.</p>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}
