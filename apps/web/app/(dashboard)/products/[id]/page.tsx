'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams, useSearchParams } from 'next/navigation';
import { ArrowLeft, Barcode, ClipboardList, Eye, History, Package, Pencil, Plus, Printer, QrCode, RefreshCw, ScanLine } from 'lucide-react';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { qty as unitQty } from '@/lib/units';
import { ProductCode, ProductDetail, kindLabel } from '@/lib/codes';
import { ExpiryStatus, StockStatus, shortDate } from '@/lib/inventory';
import { usePagedList } from '@/lib/pagination';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { FOCUS, SECONDARY_BTN } from '@/components/billing';
import { EmptyState } from '@/components/ui';
import { ExpiryBadge, StockBadge, StockModal } from '@/components/inventory-ui';
import { ProductThumb } from '@/components/product-image';
import { CodeImage, PrintLabels } from '@/components/code-labels';
import { AddCodeModal, CodeViewModal, DownloadButtons, EditCodeModal } from '@/components/product-codes';
import { useCurrentUser } from '@/lib/user-context';
import { Pagination } from '@/components/pagination';
import { Notice, useNotice } from '@/components/notice';

type Movement = { id: number; type: string; label: string; change: number; quantity_after: number; reason: string | null;
                  reference: string | null; bill_id: number | null; by: string | null; created_at: string };
type Dialog = { kind: 'stock' } | { kind: 'add'; codeKind: 'qr' | 'barcode' } | { kind: 'add_batch'; batchId: number }
  | { kind: 'print' | 'edit' | 'regenerate'; code: ProductCode } | { kind: 'view'; codeId: number } | null;

/** Product details: Product ID, every barcode / QR code, every batch with its own codes, expiry and the stock ledger. */
export default function ProductDetailPage() {
  const { id } = useParams<{ id: string }>();
  const params = useSearchParams();
  const highlight = Number(params.get('batch') ?? 0);  // opened by scanning a batch code
  const scanned = Number(params.get('code') ?? 0);     // opened by scanning: show that code's details
  const me = useCurrentUser();
  const [d, setD] = useState<ProductDetail | null>(null);
  const [error, setError] = useState('');
  const addParam = params.get('add');                  // ?add=qr|barcode: opened to add a code (e.g. from the Add product form)
  const [dialog, setDialog] = useState<Dialog>(scanned ? { kind: 'view', codeId: scanned }
    : addParam === 'qr' || addParam === 'barcode' ? { kind: 'add', codeKind: addParam } : null);
  const [showInactive, setShowInactive] = useState<Record<string, boolean>>({});
  const { notice, show } = useNotice();
  // only a product number is a product page: anything else under /products/ (a mistyped or removed address) is "not found"
  const validId = /^\d+$/.test(id ?? '');
  const load = useCallback(() => {
    if (!validId) return;
    getJSON<ProductDetail>(`/api/products/${id}/detail`).then(x => { if (x) { setD(x); setError(''); } }).catch(e => setError(e.message));
  }, [id, validId]);
  useEffect(() => { load(); }, [load]);
  // ?section=codes (the product form's "+ More Barcodes"): scroll to the barcode and QR code sections once they are shown
  const toCodes = params.get('section') === 'codes';
  const loaded = !!d;
  useEffect(() => {
    if (toCodes && loaded) document.getElementById('qr-codes')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [toCodes, loaded]);
  const added = params.get('added') === '1';  // just created: the server saved it with these codes
  const history = usePagedList<Movement>(`${id}`, (page, size) => validId ? `/api/inventory/products/${id}/stock?page=${page}&page_size=${size}` : null, 10);
  const done = (m: string) => { setDialog(null); show('success', m); load(); history.reload(); };

  if (!validId || /not found/i.test(error)) {
    return (
      <div className="p-8">
        <div className={CARD}>
          <EmptyState icon={Package} title={validId ? 'Product not found' : 'Page not found'}
            text={validId ? 'No product has this number. It may have been typed wrongly.' : 'This page does not exist in GROZIA.'}
            action={<Link href="/products" className={SECONDARY_BTN}><ArrowLeft size={16} /> Back to Inventory</Link>} />
        </div>
      </div>
    );
  }
  if (error) return <div className="p-8"><ErrorBox message={error} onRetry={load} /></div>;
  if (!d) return <div className="p-8"><Skeleton rows={3} h="h-28" /></div>;
  const p = d.product;
  // every code of the product (product-level and batch codes), shown in its QR code or barcode section
  const allCodes = [...d.codes, ...d.batches.flatMap(b => b.codes ?? [])];
  const batchName = (id: number | null) => (id ? d.batches.find(b => b.id === id)?.batch_number ?? `#${id}` : null);
  const batchOf = (dialog && dialog.kind === 'add_batch') ? d.batches.find(b => b.id === dialog.batchId) : null;

  const codeRow = (c: ProductCode) => (
    <li key={c.id} className={`flex flex-wrap items-center gap-4 px-4 py-3 ${c.is_active ? '' : 'bg-mist'} ${c.id === scanned ? 'bg-warn-soft' : ''}`}>
      {c.is_active ? <CodeImage code={c} height={36} /> : <span className={`shrink-0 ${c.kind === 'qr' ? 'w-20' : 'w-44'}`} />}
      <div className="min-w-0 flex-1 text-sm">
        <p className="flex flex-wrap items-center gap-2 font-semibold tabular-nums">{c.code}
          <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ring-inset ring-current/15 ${c.is_active ? 'bg-success-soft text-success-strong' : 'bg-danger-soft text-danger-strong'}`}>{c.is_active ? 'Active' : 'Inactive'}</span>
          {c.label && <span className="rounded-full bg-ink/6 px-2 py-0.5 text-[11px] font-semibold">{c.label}</span>}
        </p>
        <p className="text-xs text-ink/60">{c.symbology_label}{c.is_primary ? ' · primary barcode' : ''}{c.batch_id ? ` · batch ${batchName(c.batch_id)}` : ' · no batch'}{c.generated ? ' · generated by GROZIA' : ''} · added {dateTime(c.created_at)}{c.created_by ? ` by ${c.created_by}` : ''}</p>
        {!c.is_active && <p className="text-xs text-danger-strong">Deactivated {c.disabled_at ? dateTime(c.disabled_at) : ''}{c.disabled_by ? ` by ${c.disabled_by}` : ''}{c.disable_reason ? `: ${c.disable_reason}` : ''}</p>}
      </div>
      <div className="flex flex-wrap gap-1.5">
        <button onClick={() => setDialog({ kind: 'view', codeId: c.id })} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><Eye size={13} /> View</button>
        {c.is_active && d.can_manage && <button onClick={() => setDialog({ kind: 'edit', code: c })} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><Pencil size={13} /> Edit</button>}
        {c.is_active && d.can_manage && <button onClick={() => setDialog({ kind: 'regenerate', code: c })} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><RefreshCw size={13} /> Regenerate</button>}
        {c.is_active && <DownloadButtons code={c} small />}
        {c.is_active && <button onClick={() => setDialog({ kind: 'print', code: c })} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><Printer size={13} /> Print</button>}
      </div>
    </li>
  );

  const codeSection = (kind: 'qr' | 'barcode') => {
    const list = allCodes.filter(c => c.kind === kind);
    const active = list.filter(c => c.is_active);
    const inactive = list.filter(c => !c.is_active);
    const Icon = kind === 'qr' ? QrCode : Barcode;
    const plural = kind === 'qr' ? 'QR codes' : 'Barcodes';
    return (
      <section id={`${kind}-codes`} className={`${CARD} scroll-mt-24`} aria-labelledby={`${kind}-h`}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-ink/10 px-5 py-3.5">
          <h2 id={`${kind}-h`} className="font-display flex items-center gap-2 text-lg font-semibold"><Icon size={18} /> {plural} ({active.length})</h2>
          {d.can_manage && (
            <button onClick={() => setDialog({ kind: 'add', codeKind: kind })} className={`${SECONDARY_BTN} py-2 text-sm`}><Plus size={16} /> Add {kind === 'qr' ? 'QR code' : 'barcode'}</button>
          )}
        </div>
        {active.length === 0 ? <EmptyState compact icon={Icon} title={`No ${kind === 'qr' ? plural : plural.toLowerCase()} yet`} text={d.can_manage ? `Add one: a batch is optional.` : undefined} />
          : <ul className="divide-y divide-ink/8">{active.map(codeRow)}</ul>}
        {inactive.length > 0 && (
          <div className="border-t border-ink/10 px-5 py-2">
            <button onClick={() => setShowInactive(s => ({ ...s, [kind]: !s[kind] }))} aria-expanded={!!showInactive[kind]}
              className={`text-sm font-semibold text-ink/70 underline-offset-2 hover:underline ${FOCUS}`}>
              {showInactive[kind] ? 'Hide' : 'Show'} inactive {kind === 'qr' ? plural : plural.toLowerCase()} ({inactive.length})
            </button>
            {showInactive[kind] && <ul className="mt-2 divide-y divide-ink/8">{inactive.map(codeRow)}</ul>}
          </div>
        )}
      </section>
    );
  };

  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-6xl space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Link href="/products" className={`inline-flex items-center gap-1.5 text-sm font-semibold text-ink/70 hover:text-ink ${FOCUS}`}><ArrowLeft size={16} /> Inventory</Link>
          <Link href="/products/scan" className={`${SECONDARY_BTN} py-2 text-sm`}><ScanLine size={16} /> Scan another code</Link>
        </div>
        <Notice notice={notice} />
        {added && !notice && (
          <p role="status" className="rounded-lg bg-success-soft px-4 py-3 text-sm font-semibold text-success-strong">
            ✓ Product added successfully{allCodes.length ? `. Saved: ${allCodes.map(c => `${kindLabel(c.kind)} ${c.code}`).join(' and ')}` : ''}. View, download or print them below.
          </p>
        )}

        <section className={`${CARD} flex flex-wrap items-start gap-5 p-5`}>
          <ProductThumb src={p.image_url} name={p.name} size={88} />
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold uppercase tracking-wide text-ink/55">{p.category} · {p.product_ref}{p.is_active ? '' : ' · not on sale'}</p>
            <h1 className="font-display text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">{p.name}</h1>
            <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-4">
              <div><dt className="text-ink/55">Selling price</dt><dd className="font-semibold tabular-nums">{inr(p.price)}{p.gst_rate != null ? ` · ${p.gst_rate}% GST` : ''}</dd></div>
              {p.cost_price != null && <div><dt className="text-ink/55">Cost price</dt><dd className="font-semibold tabular-nums">{inr(p.cost_price)}</dd></div>}
              <div><dt className="text-ink/55">Stock (Store)</dt><dd><StockBadge status={p.stock_status as StockStatus} quantity={p.stock_quantity} unit={p.unit} /></dd></div>
              <div><dt className="text-ink/55">Stock (Godown)</dt><dd className="font-semibold tabular-nums">{unitQty(d.stock?.godown ?? 0, p.unit)}</dd></div>
              <div><dt className="text-ink/55">Next expiry</dt><dd><ExpiryBadge status={d.expiry.expiry_status as ExpiryStatus} date={d.expiry.next_expiry} /></dd></div>
            </dl>
            {d.expiry.units_expired > 0 && <p className="mt-2 text-sm font-semibold text-danger-strong">{unitQty(d.expiry.units_expired, p.unit)} expired: not sold at the till.</p>}
          </div>
          {d.can_manage && (
            <div className="flex flex-wrap gap-2">
              <button onClick={() => setDialog({ kind: 'stock' })} className={`${SECONDARY_BTN} py-2 text-sm`}><ClipboardList size={16} /> Record stock</button>
              <button onClick={() => setDialog({ kind: 'add', codeKind: 'qr' })} className={`${SECONDARY_BTN} py-2 text-sm`}><QrCode size={16} /> Add QR code</button>
              <button onClick={() => setDialog({ kind: 'add', codeKind: 'barcode' })} className={`${SECONDARY_BTN} py-2 text-sm`}><Barcode size={16} /> Add barcode</button>
            </div>
          )}
        </section>

        {codeSection('qr')}
        {codeSection('barcode')}

        <section className={CARD} aria-labelledby="batches-h">
          <div className="border-b border-ink/10 px-5 py-3.5">
            <h2 id="batches-h" className="font-display flex items-center gap-2 text-lg font-semibold"><Package size={18} /> Batches ({d.batches.length})</h2>
            {d.unbatched_units > 0 && <p className="text-xs text-ink/60">{unitQty(d.unbatched_units, p.unit)} in the Store belong to no batch (counted before batches were recorded).</p>}
            {(d.stock?.godown_unbatched ?? 0) > 0 && <p className="text-xs text-ink/60">{unitQty(d.stock!.godown_unbatched, p.unit)} in the Godown belong to no batch.</p>}
          </div>
          {d.batches.length === 0 ? <EmptyState compact icon={Package} title="No batches yet" text="Goods received are recorded as batches with their expiry dates." /> : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[900px] text-left text-sm">
                <thead className="bg-mist text-xs uppercase tracking-wide text-ink/55">
                  <tr><th className="px-4 py-2.5 font-semibold">Batch</th><th className="px-4 py-2.5 font-semibold">Location</th><th className="px-4 py-2.5 font-semibold">Manufactured</th><th className="px-4 py-2.5 font-semibold">Expiry</th>
                    <th className="px-4 py-2.5 text-right font-semibold">Received</th><th className="px-4 py-2.5 text-right font-semibold">Left</th>
                    <th className="px-4 py-2.5 font-semibold">Cost · supplier</th><th className="px-4 py-2.5 font-semibold">Batch codes</th></tr>
                </thead>
                <tbody>
                  {d.batches.map(b => (
                    <tr key={b.id} className={`border-t border-ink/8 align-top ${b.id === highlight ? 'bg-warn-soft' : ''}`} aria-current={b.id === highlight || undefined}>
                      <td className="px-4 py-3"><p className="font-semibold">{b.batch_number}</p><p className="text-xs text-ink/55">{b.batch_ref} · received {shortDate(b.received_on)}</p></td>
                      <td className="px-4 py-3"><span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 ${b.location === 'Godown' ? 'bg-info-soft text-info-strong' : 'bg-success-soft text-success-strong'}`}>{b.location ?? 'Store'}</span></td>
                      <td className="px-4 py-3">{b.manufactured_on ? shortDate(b.manufactured_on) : '—'}</td>
                      <td className="px-4 py-3"><ExpiryBadge status={b.status as ExpiryStatus} date={b.expires_on} /></td>
                      <td className="px-4 py-3 text-right tabular-nums">{b.received_quantity}</td>
                      <td className="px-4 py-3 text-right font-semibold tabular-nums">{b.remaining_quantity}</td>
                      <td className="px-4 py-3 text-xs">{b.unit_cost != null ? inr(b.unit_cost) : '—'}{b.supplier_reference ? ` · ${b.supplier_reference}` : ''}</td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {(b.codes ?? []).filter(c => c.is_active).map(c => (
                            <button key={c.id} onClick={() => setDialog({ kind: 'print', code: c })} title="Print label" className={`inline-flex items-center gap-1 rounded-lg border border-ink/18 px-2 py-1 text-xs hover:bg-mist ${FOCUS}`}>
                              <Printer size={12} /> {c.code}
                            </button>
                          ))}
                          {d.can_manage && b.remaining_quantity > 0 && (
                            <button onClick={() => setDialog({ kind: 'add_batch', batchId: b.id })} className={`text-xs font-semibold text-success underline-offset-2 hover:underline ${FOCUS}`}>+ Add code</button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className={CARD} aria-labelledby="hist-h">
          <div className="border-b border-ink/10 px-5 py-3.5"><h2 id="hist-h" className="font-display flex items-center gap-2 text-lg font-semibold"><History size={18} /> Stock history</h2></div>
          {history.items === null ? <div className="p-4"><Skeleton rows={3} h="h-8" /></div> : history.items.length === 0 ? <EmptyState compact icon={History} title="No stock movements yet" /> : (
            <ul className="divide-y divide-ink/8 text-sm">
              {history.items.map(m => (
                <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-2.5">
                  <span><b>{m.label}</b> <span className="text-ink/60">· {dateTime(m.created_at)}{m.by ? ` · ${m.by}` : ''}{m.reason ? ` · ${m.reason}` : ''}{m.bill_id ? ` · bill GZ-${String(m.bill_id).padStart(6, '0')}` : ''}</span></span>
                  <span className="tabular-nums"><b className={m.change < 0 ? 'text-danger-strong' : 'text-success'}>{m.change > 0 ? '+' : ''}{m.change}</b> → {m.quantity_after}</span>
                </li>
              ))}
            </ul>
          )}
          {history.data && <Pagination page={history.page} pages={history.data.pages} onPage={history.setPage} busy={history.loading} label="Movements" />}
        </section>
      </div>

      {dialog?.kind === 'add' && <AddCodeModal productId={p.id} productName={p.name} price={p.price} kind={dialog.codeKind} batches={d.batches}
        stockKnown={p.stock_quantity !== null} onClose={() => setDialog(null)} onSaved={done} />}
      {dialog?.kind === 'add_batch' && batchOf && <AddCodeModal productId={p.id} productName={p.name} price={p.price} batch={batchOf} batches={d.batches} onClose={() => setDialog(null)} onSaved={done} />}
      {dialog?.kind === 'regenerate' && <EditCodeModal regenerate code={dialog.code} productId={p.id} batches={d.batches} canMove={false} onClose={() => setDialog(null)} onSaved={done} />}
      {dialog?.kind === 'edit' && <EditCodeModal code={dialog.code} productId={p.id} batches={d.batches} canMove={me?.role === 'Owner'} onClose={() => setDialog(null)} onSaved={done} />}
      {dialog?.kind === 'view' && <CodeViewModal codeId={dialog.codeId} onClose={() => setDialog(null)} onChanged={done}
        onEdit={c => setDialog({ kind: 'edit', code: c })} />}
      {dialog?.kind === 'print' && (
        <PrintLabels code={dialog.code} title={p.name} price={p.price} onClose={() => setDialog(null)}
          subtitle={dialog.code.batch_id ? (() => { const b = d.batches.find(x => x.id === dialog.code.batch_id); return b ? `Batch ${b.batch_number}${b.expires_on ? ` · exp ${shortDate(b.expires_on)}` : ''}` : undefined; })() : p.product_ref} />
      )}
      {dialog?.kind === 'stock' && (
        <StockModal product={{ id: p.id, name: p.name, stock_quantity: p.stock_quantity, reorder_level: p.reorder_level, unit: p.unit, godown_quantity: d.stock?.godown ?? 0 }} canEdit
          onClose={() => setDialog(null)} onSaved={done} />
      )}
    </div>
  );
}
