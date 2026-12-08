'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Boxes, CalendarClock, History, Store as StoreIcon, Warehouse } from 'lucide-react';
import { dateTime, errorMessage, getJSON, uuid4 } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { Modal, FOCUS, INPUT, PRIMARY_BTN } from '@/components/billing';
import { qty as unitQty } from '@/lib/units';
import {
  Batch, COST_FORMAT, COST_REQUIRED, DATE_ORDER_ERROR, EXPIRY, ExpiryStatus, MOVEMENT_TONE, Movement, STOCK_STATUS, StockStatus, batchDateError, dateOrderError, expiryMin, manufacturedMax,
  shortDate, todayIST,
} from '@/lib/inventory';

/** The Inventory navigation: one horizontal tab row at the top of the Inventory pages, exactly five items in this order:
 * Overview, Godown Inventory, Store Inventory, Batches & Expiry, Transfer History (/products/transfers: every transfer,
 * its details and workflow). Each tab shows only to roles that may open it (the pages and the API check the same):
 * Owner / Store Manager all five; Accountant (read-only) Godown, Store and Transfer History; Cashier Overview, Store and
 * Batches & Expiry. On a narrow screen the row scrolls sideways and the current tab is scrolled into view. */
export function InventoryTabs({ showAssistant, role }: { showAssistant: boolean; role?: string }) {
  const path = usePathname() ?? '';
  const accountant = role === 'Accountant';
  const staff = role === 'Owner' || role === 'Store Manager';
  const navRef = useRef<HTMLElement>(null);
  const tabs: { href: string; base: string; label: string; icon: typeof Boxes; show: boolean }[] = [
    { href: '/products', base: '/products', label: 'Overview', icon: Boxes, show: !accountant },
    { href: '/products/godown', base: '/products/godown', label: 'Godown Inventory', icon: Warehouse, show: showAssistant },
    { href: '/products/store', base: '/products/store', label: 'Store Inventory', icon: StoreIcon, show: true },
    { href: '/products/batches', base: '/products/batches', label: 'Batches & Expiry', icon: CalendarClock, show: !accountant },
    { href: '/products/transfers', base: '/products/transfers', label: 'Transfer History', icon: History, show: staff || accountant },
  ];
  // the tab for this page: a product's own page (/products/12, /products/scan) belongs to the Overview; pages that are
  // not one of the five (Stock History, Stock Adjustments, the AI Inventory Assistant) highlight none
  const OTHER = ['/products/movements', '/products/assistant', '/products/adjustments'];
  const activeHref = tabs.filter(t => t.show)
    .filter(t => path === t.base || (t.base !== '/products' && path.startsWith(t.base + '/')))
    .sort((x, y) => y.base.length - x.base.length)[0]?.href
    ?? (path.startsWith('/products/') && !OTHER.some(o => path === o || path.startsWith(o + '/')) ? '/products' : '');
  useEffect(() => {
    navRef.current?.querySelector<HTMLElement>('[aria-current="page"]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  }, [activeHref]);
  return (
    <nav ref={navRef} aria-label="Inventory sections" className="mb-6 flex w-fit max-w-full gap-0.5 overflow-x-auto rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]">
      {tabs.filter(t => t.show).map(({ href, label, icon: Icon }) => {
        const active = href === activeHref;
        return (
          <Link key={href} href={href} aria-current={active ? 'page' : undefined}
            className={`inline-flex min-h-[38px] shrink-0 items-center gap-2 whitespace-nowrap rounded-lg px-3.5 text-sm font-semibold transition ${FOCUS} ${active ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`}>
            <Icon size={16} aria-hidden="true" /> {label}
          </Link>
        );
      })}
    </nav>
  );
}

export function StockBadge({ status, quantity, unit }: { status: StockStatus; quantity: number | null; unit?: string | null }) {
  const s = STOCK_STATUS[status];
  return (
    <span className="inline-flex items-center gap-1.5">
      {quantity !== null && <span className="whitespace-nowrap font-semibold tabular-nums">{unitQty(quantity, unit)}</span>}
      <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ring-current/15 ${s.className}`}>{s.label}</span>
    </span>
  );
}

export function ExpiryBadge({ status, date }: { status: ExpiryStatus; date?: string | null }) {
  const s = EXPIRY[status];
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      {date && <span className="whitespace-nowrap tabular-nums">{shortDate(date)}</span>}
      <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ring-current/15 ${s.className}`}>{s.label}</span>
    </span>
  );
}

type StockProduct = { id: number; name: string; stock_quantity: number | null; reorder_level: number | null; unit?: string | null; godown_quantity?: number };
type Kind = 'count' | 'received' | 'adjustment';

const KINDS: { key: Kind; label: string; help: string }[] = [
  { key: 'count', label: 'Stock count', help: 'Set the quantity you counted on the shelf and in the store room.' },
  { key: 'received', label: 'Goods received', help: 'Add units delivered to the shop.' },
  { key: 'adjustment', label: 'Adjustment', help: 'Remove (or add) units for damage, expiry, theft or a correction.' },
];

/**
 * A product's stock: the authorised way to record a count, goods received or an adjustment (Owner / Store Manager),
 * and its ledger. Cashiers see the ledger only. AI suggestions never write here; people do.
 */
export function StockModal({ product, canEdit, onClose, onSaved, initialLocation }: {
  product: StockProduct; canEdit: boolean; onClose: () => void; onSaved: (message: string) => void;
  /** where entries go first: deliveries are received into the Godown unless the Store is chosen */
  initialLocation?: 'store' | 'godown';
}) {
  const [kind, setKind] = useState<Kind>(product.stock_quantity !== null ? 'received' : 'count');
  const [qty, setQty] = useState('');
  const [direction, setDirection] = useState<'remove' | 'add'>('remove');
  const [reason, setReason] = useState('');
  const [reference, setReference] = useState('');
  const [batchNumber, setBatchNumber] = useState('');
  const [manufactured, setManufactured] = useState('');
  const [expires, setExpires] = useState('');
  const [batchId, setBatchId] = useState('');
  // Goods received: purchase cost, supplier reference and an optional code for this exact batch
  const [unitCost, setUnitCost] = useState('');
  const [supplierRef, setSupplierRef] = useState('');
  // the vendor who delivered (links this batch to its purchase invoice); the list is loaded for those who record stock
  const [vendorId, setVendorId] = useState('');
  const [vendors, setVendors] = useState<{ id: number; company_name: string }[]>([]);
  useEffect(() => {
    if (!canEdit) return;
    const ctrl = new AbortController();
    getJSON<{ items: { id: number; company_name: string }[] }>('/api/vendors?status=active&page=1&page_size=100', ctrl.signal)
      .then(d => d && setVendors(d.items)).catch(() => {});
    return () => ctrl.abort();
  }, [canEdit]);
  const [batchCode, setBatchCode] = useState<'none' | 'barcode' | 'qr'>('none');
  const [batchCodeValue, setBatchCodeValue] = useState('');
  const [inStock, setInStock] = useState<Batch[] | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [requestId, setRequestId] = useState(uuid4);
  // where the entry is recorded: the Store floor (what billing sells) or the Godown. Each has its own count and batches.
  // a product never counted on the Store floor starts there (its first count); otherwise deliveries go to the Godown
  const [location, setLocation] = useState<'store' | 'godown'>(initialLocation ?? (product.stock_quantity === null ? 'store' : 'godown'));
  const [onHand, setOnHand] = useState<{ store: number | null; godown: number }>({ store: product.stock_quantity, godown: product.godown_quantity ?? 0 });
  const current = onHand[location];
  const setCurrent = (v: number) => setOnHand(h => ({ ...h, [location]: v }));
  const history = usePagedList<Movement, { product: { stock_quantity: number | null } }>(
    String(product.id), (page, size) => `/api/inventory/products/${product.id}/stock?page=${page}&page_size=${size}`);
  const today = todayIST();

  // The product's batches with units left (for the list and for choosing a batch in an adjustment).
  const loadBatches = useCallback(() => {
    getJSON<{ items: Batch[] }>(`/api/inventory/batches?product_id=${product.id}&status=in_stock&location=${location}&page=1&page_size=100`)
      .then(d => setInStock(d?.items ?? []))
      .catch(() => setInStock([]));
  }, [product.id, location]);
  useEffect(() => { loadBatches(); }, [loadBatches]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    const n = Number(qty);
    if (!/^\d+$/.test(qty.trim())) return setError('Enter a whole number of units.');
    if (kind !== 'count' && n < 1) return setError('Enter at least 1 unit.');
    if (kind === 'adjustment' && reason.trim().length < 3) return setError('Give a reason for the adjustment.');
    if (kind === 'count' && current !== null && n !== current && reason.trim().length < 1) {
      return setError(`The count differs from the recorded ${current}: say why (for example, a recount after damage).`);
    }
    if (kind === 'received') {
      const dateError = batchDateError(manufactured, expires, false);
      if (dateError) return setError(dateError);
      // required, as the API requires it: every batch is valued at what the shop paid for it (never guessed, never zero by default)
      if (!unitCost.trim()) return setError(COST_REQUIRED);
      if (!/^\d+(\.\d{1,2})?$/.test(unitCost.trim())) return setError(COST_FORMAT);
    }
    const chosen = kind === 'adjustment' && batchId ? inStock?.find(b => String(b.id) === batchId) : undefined;
    if (chosen && direction === 'remove' && n > chosen.remaining_quantity) {
      return setError(`Batch ${chosen.batch_number} has only ${unitQty(chosen.remaining_quantity, product.unit)} left.`);
    }
    setSaving(true);
    try {
      const res = await fetch(`/api/inventory/products/${product.id}/stock`, {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          kind, location, quantity: kind === 'adjustment' && direction === 'remove' ? -n : n,
          reason: reason.trim() || null, reference: reference.trim() || null, client_request_id: requestId,
          ...(kind === 'received' ? {
            batch_number: batchNumber.trim() || null, manufactured_on: manufactured || null, expires_on: expires || null,
            unit_cost: unitCost.trim() ? Number(unitCost) : null, supplier_reference: supplierRef.trim() || null, vendor_id: vendorId ? Number(vendorId) : null,
            ...(batchCode !== 'none' ? { batch_code_kind: batchCode, batch_code: batchCodeValue.trim() || null, generate_batch_code: !batchCodeValue.trim() } : {}),
          } : {}),
          ...(kind === 'adjustment' && batchId ? { batch_id: Number(batchId) } : {}),
        }),
      });
      if (!res.ok) throw new Error(await errorMessage(res, 'Could not save the stock entry.'));
      const d: { stock_quantity: number; batch: { batch_number: string } | null } = await res.json();
      setCurrent(d.stock_quantity);
      setQty(''); setReason(''); setReference(''); setBatchNumber(''); setManufactured(''); setExpires(''); setBatchId('');
      setUnitCost(''); setSupplierRef(''); setVendorId(''); setBatchCode('none'); setBatchCodeValue('');
      setRequestId(uuid4());
      if (kind === 'count') setKind('received');
      history.reload();
      loadBatches();
      onSaved(`${product.name}: ${unitQty(d.stock_quantity, product.unit)} in the ${location === 'store' ? 'Store' : 'Godown'}`
        + (kind === 'received' && d.batch ? ` (batch ${d.batch.batch_number}).` : '.'));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title={`Stock · ${product.name}`} onClose={() => !saving && onClose()} size="lg">
      <div className="grid gap-0 md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <div className="border-b border-ink/10 p-5 md:border-b-0 md:border-r">
          {canEdit && (
            <div role="radiogroup" aria-label="Location" className="mb-3 grid grid-cols-2 gap-1 rounded-md bg-canvas p-1">
              {(['store', 'godown'] as const).map(l => (
                <button key={l} type="button" role="radio" aria-checked={location === l}
                  onClick={() => { setLocation(l); setError(''); setBatchId(''); if (l === 'godown' && kind === 'count' && onHand.godown > 0) setKind('received'); }}
                  className={`rounded px-2 py-1.5 text-sm font-semibold ${FOCUS} ${location === l ? 'bg-surface shadow-sm' : 'text-ink/65'}`}>
                  {l === 'store' ? 'Store' : 'Godown'}
                </button>
              ))}
            </div>
          )}
          <p className="text-sm text-ink/60">On hand in the {location === 'store' ? 'Store' : 'Godown'}</p>
          <p className="font-display text-3xl font-extrabold tabular-nums">{current === null ? 'Not counted yet' : current.toLocaleString('en-IN')}</p>
          <p className="text-xs text-ink/60">{location === 'store'
            ? `Godown: ${unitQty(onHand.godown, product.unit)}`
            : `Store: ${onHand.store === null ? 'not counted' : unitQty(onHand.store, product.unit)}`}</p>
          {product.reorder_level ? <p className="mt-0.5 text-xs text-ink/60">Reorder level {product.reorder_level}</p> : null}
          {current !== null && current < 0 && (
            <p className="mt-2 rounded-md bg-danger/8 px-3 py-2 text-xs text-danger-ink">More was sold than was counted. Record a stock count.</p>
          )}
          {!!inStock?.length && (
            <div className="mt-3">
              <p className="text-xs font-semibold text-ink/60">Batches in stock (first to expire first)</p>
              <ul className="mt-1 space-y-1">
                {inStock.map(b => (
                  <li key={b.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 text-xs">
                    <span className="font-semibold">{b.batch_number} <span className="font-normal tabular-nums text-ink/60">· {unitQty(b.remaining_quantity, product.unit)} left</span></span>
                    <ExpiryBadge status={b.status} date={b.expires_on} />
                  </li>
                ))}
              </ul>
              {current !== null && current > inStock.reduce((t, b) => t + b.remaining_quantity, 0) && (
                <p className="mt-1 text-[11px] text-ink/55">
                  {unitQty(current - inStock.reduce((t, b) => t + b.remaining_quantity, 0), product.unit)} {current - inStock.reduce((t, b) => t + b.remaining_quantity, 0) === 1 ? 'is' : 'are'} not in a batch (counted before batches were recorded), so the expiry date is unknown.
                </p>
              )}
            </div>
          )}
          {canEdit ? (
            <form onSubmit={submit} className="mt-4 space-y-3">
              {current !== null ? (
                <div role="radiogroup" aria-label="Type of entry" className="grid grid-cols-3 gap-1 rounded-md bg-canvas p-1">
                  {KINDS.map(k => (
                    <button key={k.key} type="button" role="radio" aria-checked={kind === k.key} onClick={() => { setKind(k.key); setError(''); }}
                      className={`rounded px-2 py-2 text-xs font-semibold sm:text-sm ${FOCUS} ${kind === k.key ? 'bg-surface shadow-sm' : 'text-ink/65'}`}>
                      {k.label}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="rounded-md bg-accent/15 px-3 py-2 text-sm">Count this product once to start tracking its stock. Sales will then reduce it automatically.</p>
              )}
              <p className="text-xs text-ink/60">{KINDS.find(k => k.key === kind)?.help}</p>
              <div className="flex gap-2">
                {kind === 'adjustment' && (
                  <select aria-label="Remove or add" value={direction} onChange={e => setDirection(e.target.value as 'remove' | 'add')} className={`${INPUT} w-auto`}>
                    <option value="remove">Remove</option>
                    <option value="add">Add</option>
                  </select>
                )}
                <label className="flex-1">
                  <span className="sr-only">Units</span>
                  <input required inputMode="numeric" pattern="[0-9]*" value={qty} onChange={e => setQty(e.target.value.replace(/[^\d]/g, ''))}
                    placeholder={kind === 'count' ? 'Units counted' : 'Units'} className={`${INPUT} tabular-nums`} autoFocus />
                </label>
              </div>
              {kind === 'received' && (
                <>
                  <input maxLength={60} value={reference} onChange={e => setReference(e.target.value)} placeholder="Invoice / delivery note no. (optional)" className={INPUT} aria-label="Reference" />
                  <input maxLength={40} value={batchNumber} onChange={e => setBatchNumber(e.target.value)} className={INPUT}
                    placeholder="Batch / lot number (optional: generated if blank)" aria-label="Batch number" />
                  <div className="grid grid-cols-2 gap-2">
                    <label className="text-xs font-semibold text-ink/70">Manufactured <span className="font-normal">(optional)</span>
                      <input type="date" max={manufacturedMax(expires)} value={manufactured} onChange={e => setManufactured(e.target.value)} className={`${INPUT} mt-1 font-normal`} />
                    </label>
                    <label className="text-xs font-semibold text-ink/70">Expiry date <span className="font-normal">(optional)</span>
                      <input type="date" min={expiryMin(manufactured, today)} value={expires}
                        onChange={e => setExpires(e.target.value)} className={`${INPUT} mt-1 font-normal`} aria-invalid={!!dateOrderError(manufactured, expires) || undefined} />
                      {dateOrderError(manufactured, expires) && <p role="alert" className="mt-1 text-xs font-semibold text-danger-ink">{DATE_ORDER_ERROR}</p>}
                    </label>
                  </div>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="text-xs font-semibold text-ink/70">Purchase cost per unit ₹ <span className="text-danger-strong">(required)</span>
                      <input inputMode="decimal" value={unitCost} aria-required="true" aria-describedby="stock-cost-help"
                        aria-invalid={error === COST_REQUIRED || error === COST_FORMAT || undefined}
                        onChange={e => { setUnitCost(e.target.value.replace(/[^\d.]/g, '')); if (error === COST_REQUIRED || error === COST_FORMAT) setError(''); }}
                        placeholder="For example 42.50" className={`${INPUT} mt-1 font-normal tabular-nums`} />
                    </label>
                    <label className="text-xs font-semibold text-ink/70">Supplier reference <span className="font-normal">(optional)</span>
                      <input maxLength={80} value={supplierRef} onChange={e => setSupplierRef(e.target.value)} className={`${INPUT} mt-1 font-normal`}
                        placeholder="Supplier invoice / delivery note" />
                    </label>
                  </div>
                  <p id="stock-cost-help" className="text-[11px] text-ink/55">What the shop paid per unit for this delivery. Stock is valued batch by batch at this cost.</p>
                  {vendors.length > 0 && (
                    <select value={vendorId} onChange={e => setVendorId(e.target.value)} aria-label="Vendor" className={INPUT}>
                      <option value="">Vendor (optional)</option>
                      {vendors.map(v => <option key={v.id} value={v.id}>{v.company_name}</option>)}
                    </select>
                  )}
                  <label className="block text-xs font-semibold text-ink/70">Batch code
                    <select value={batchCode} onChange={e => setBatchCode(e.target.value as typeof batchCode)} className={`${INPUT} mt-1 font-normal`}>
                      <option value="none">None: the product&rsquo;s own barcode identifies it</option>
                      <option value="barcode">A barcode for this batch</option>
                      <option value="qr">A QR code for this batch</option>
                    </select>
                  </label>
                  {batchCode !== 'none' && (
                    <input maxLength={200} value={batchCodeValue} onChange={e => setBatchCodeValue(e.target.value)} className={INPUT}
                      placeholder="Scan or type the batch's code (leave blank to generate one)" aria-label="Batch code" />
                  )}
                </>
              )}
              {kind === 'adjustment' && !!inStock?.length && (
                <label className="block text-xs font-semibold text-ink/70">Batch <span className="font-normal">(for example, writing off an expired batch)</span>
                  <select value={batchId} onChange={e => setBatchId(e.target.value)} className={`${INPUT} mt-1 font-normal`}>
                    <option value="">No particular batch</option>
                    {inStock.map(b => (
                      <option key={b.id} value={b.id}>
                        {b.batch_number} · {unitQty(b.remaining_quantity, product.unit)} left · {b.expires_on ? `expires ${shortDate(b.expires_on)}` : 'no expiry date'}
                        {b.status === 'expired' ? ' (expired)' : ''}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <input maxLength={300} value={reason} onChange={e => setReason(e.target.value)} aria-label="Reason"
                placeholder={kind === 'adjustment' ? 'Reason (required): damaged, expired…' : 'Note (optional)'} className={INPUT} />
              {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
              <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Save'}</button>
            </form>
          ) : (
            <p className="mt-4 text-sm text-ink/60">Stock is recorded by the Owner or Store Manager.</p>
          )}
        </div>
        <div className="p-5">
          <h3 className="mb-2 text-sm font-semibold">Stock history</h3>
          {history.error && <p role="alert" className="text-sm text-danger-ink">{history.error}</p>}
          {history.items === null ? (
            <div className="space-y-2">{[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-canvas" />)}</div>
          ) : history.items.length === 0 ? (
            <p className="py-6 text-center text-sm text-ink/55">No stock entries yet.</p>
          ) : (
            <ul className="divide-y divide-ink/8">
              {history.items.map(m => (
                <li key={m.id} className="flex items-start justify-between gap-3 py-2 text-sm">
                  <div className="min-w-0">
                    <p className="font-semibold">{m.label}{m.location ? <span className="font-normal text-ink/60"> · {m.location}</span> : null}{m.reference ? <span className="font-normal text-ink/60"> · {m.reference}</span> : null}</p>
                    <p className="text-xs text-ink/55">{dateTime(m.created_at)}{m.by ? ` · ${m.by}` : ''}</p>
                    {m.reason && <p className="mt-0.5 break-words text-xs text-ink/70">{m.reason}</p>}
                  </div>
                  <div className="shrink-0 text-right tabular-nums">
                    <p className={`font-semibold ${MOVEMENT_TONE(m.change)}`}>{m.change > 0 ? '+' : m.change < 0 ? '−' : '±'}{Math.abs(m.change)}</p>
                    <p className="text-xs text-ink/55">→ {m.quantity_after}</p>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {history.data && <Pagination page={history.page} pages={history.data.pages} onPage={history.setPage} busy={history.loading} label="Stock history" />}
        </div>
      </div>
    </Modal>
  );
}
