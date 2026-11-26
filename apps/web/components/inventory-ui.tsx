'use client';

import { useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Boxes, Sparkles } from 'lucide-react';
import { dateTime, errorMessage, uuid4 } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { Modal, FOCUS, INPUT, PRIMARY_BTN } from '@/components/billing';
import { MOVEMENT_TONE, Movement, STOCK_STATUS, StockStatus } from '@/lib/inventory';

/** Products | AI Inventory Assistant. The assistant tab is only shown to users who may use it (not Cashiers). */
export function InventoryTabs({ showAssistant }: { showAssistant: boolean }) {
  const path = usePathname();
  if (!showAssistant) return null;
  const tab = (href: string, label: string, Icon: typeof Boxes) => {
    const active = path === href;
    return (
      <Link href={href} aria-current={active ? 'page' : undefined}
        className={`inline-flex min-h-[40px] items-center gap-2 rounded-full px-4 text-sm font-semibold ${FOCUS} ${active ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-white'}`}>
        <Icon size={16} /> {label}
      </Link>
    );
  };
  return (
    <nav aria-label="Inventory sections" className="mb-6 inline-flex flex-wrap gap-1 rounded-full border border-[#17261F]/12 bg-[#F6F9F4] p-1">
      {tab('/products', 'Products', Boxes)}
      {tab('/products/assistant', 'AI Inventory Assistant', Sparkles)}
    </nav>
  );
}

export function StockBadge({ status, quantity }: { status: StockStatus; quantity: number | null }) {
  const s = STOCK_STATUS[status];
  return (
    <span className="inline-flex items-center gap-1.5">
      {quantity !== null && <span className="font-semibold tabular-nums">{quantity.toLocaleString('en-IN')}</span>}
      <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${s.className}`}>{s.label}</span>
    </span>
  );
}

type StockProduct = { id: number; name: string; stock_quantity: number | null; reorder_level: number | null };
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
export function StockModal({ product, canEdit, onClose, onSaved }: {
  product: StockProduct; canEdit: boolean; onClose: () => void; onSaved: (message: string) => void;
}) {
  const [kind, setKind] = useState<Kind>(product.stock_quantity !== null ? 'received' : 'count');
  const [qty, setQty] = useState('');
  const [direction, setDirection] = useState<'remove' | 'add'>('remove');
  const [reason, setReason] = useState('');
  const [reference, setReference] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [requestId, setRequestId] = useState(uuid4);
  const [current, setCurrent] = useState(product.stock_quantity);
  const history = usePagedList<Movement, { product: { stock_quantity: number | null } }>(
    String(product.id), (page, size) => `/api/inventory/products/${product.id}/stock?page=${page}&page_size=${size}`);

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
    setSaving(true);
    try {
      const res = await fetch(`/api/inventory/products/${product.id}/stock`, {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ kind, quantity: kind === 'adjustment' && direction === 'remove' ? -n : n,
                               reason: reason.trim() || null, reference: reference.trim() || null, client_request_id: requestId }),
      });
      if (!res.ok) throw new Error(await errorMessage(res, 'Could not save the stock entry.'));
      const d: { stock_quantity: number } = await res.json();
      setCurrent(d.stock_quantity);
      setQty(''); setReason(''); setReference(''); setRequestId(uuid4());
      if (kind === 'count') setKind('received');
      history.reload();
      onSaved(`${product.name}: ${d.stock_quantity.toLocaleString('en-IN')} in stock.`);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title={`Stock · ${product.name}`} onClose={() => !saving && onClose()} size="lg">
      <div className="grid gap-0 md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <div className="border-b border-[#17261F]/10 p-5 md:border-b-0 md:border-r">
          <p className="text-sm text-[#17261F]/60">On hand</p>
          <p className="font-display text-3xl font-extrabold tabular-nums">{current === null ? 'Not counted yet' : current.toLocaleString('en-IN')}</p>
          {product.reorder_level ? <p className="mt-0.5 text-xs text-[#17261F]/60">Reorder level {product.reorder_level}</p> : null}
          {current !== null && current < 0 && (
            <p className="mt-2 rounded-md bg-[#C8321E]/8 px-3 py-2 text-xs text-[#7A1C10]">More was sold than was counted. Record a stock count.</p>
          )}
          {canEdit ? (
            <form onSubmit={submit} className="mt-4 space-y-3">
              {current !== null ? (
                <div role="radiogroup" aria-label="Type of entry" className="grid grid-cols-3 gap-1 rounded-md bg-[#EAEFE7] p-1">
                  {KINDS.map(k => (
                    <button key={k.key} type="button" role="radio" aria-checked={kind === k.key} onClick={() => { setKind(k.key); setError(''); }}
                      className={`rounded px-2 py-2 text-xs font-semibold sm:text-sm ${FOCUS} ${kind === k.key ? 'bg-white shadow-sm' : 'text-[#17261F]/65'}`}>
                      {k.label}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="rounded-md bg-[#F2B705]/15 px-3 py-2 text-sm">Count this product once to start tracking its stock. Sales will then reduce it automatically.</p>
              )}
              <p className="text-xs text-[#17261F]/60">{KINDS.find(k => k.key === kind)?.help}</p>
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
                <input maxLength={60} value={reference} onChange={e => setReference(e.target.value)} placeholder="Invoice / delivery note no. (optional)" className={INPUT} aria-label="Reference" />
              )}
              <input maxLength={300} value={reason} onChange={e => setReason(e.target.value)} aria-label="Reason"
                placeholder={kind === 'adjustment' ? 'Reason (required): damaged, expired…' : 'Note (optional)'} className={INPUT} />
              {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
              <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Save'}</button>
            </form>
          ) : (
            <p className="mt-4 text-sm text-[#17261F]/60">Stock is recorded by the Owner or Store Manager.</p>
          )}
        </div>
        <div className="p-5">
          <h3 className="mb-2 text-sm font-semibold">Stock history</h3>
          {history.error && <p role="alert" className="text-sm text-red-800">{history.error}</p>}
          {history.items === null ? (
            <div className="space-y-2">{[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-[#EAEFE7]" />)}</div>
          ) : history.items.length === 0 ? (
            <p className="py-6 text-center text-sm text-[#17261F]/55">No stock entries yet.</p>
          ) : (
            <ul className="divide-y divide-[#17261F]/8">
              {history.items.map(m => (
                <li key={m.id} className="flex items-start justify-between gap-3 py-2 text-sm">
                  <div className="min-w-0">
                    <p className="font-semibold">{m.label}{m.reference ? <span className="font-normal text-[#17261F]/60"> · {m.reference}</span> : null}</p>
                    <p className="text-xs text-[#17261F]/55">{dateTime(m.created_at)}{m.by ? ` · ${m.by}` : ''}</p>
                    {m.reason && <p className="mt-0.5 break-words text-xs text-[#17261F]/70">{m.reason}</p>}
                  </div>
                  <div className="shrink-0 text-right tabular-nums">
                    <p className={`font-semibold ${MOVEMENT_TONE(m.change)}`}>{m.change > 0 ? '+' : m.change < 0 ? '−' : '±'}{Math.abs(m.change)}</p>
                    <p className="text-xs text-[#17261F]/55">→ {m.quantity_after}</p>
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
