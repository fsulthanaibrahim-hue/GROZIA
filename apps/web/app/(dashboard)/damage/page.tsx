'use client';

import { useEffect, useState } from 'react';
import { Check, PackageX, Plus, Search, X } from 'lucide-react';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { DAMAGE_REASONS, Damage } from '@/lib/vendors';
import { qty } from '@/lib/units';
import { Pagination } from '@/components/pagination';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { EmptyState, PageHeader } from '@/components/ui';
import { Notice, useNotice } from '@/components/notice';
import { ProductThumb } from '@/components/product-image';

type Totals = { approved_loss_total: number; approved_loss_this_month: number; pending: number; approved: number; rejected: number };
const STATUS_STYLE = { pending: 'bg-[#FFF6DD] text-[#6B4E00]', approved: 'bg-[#E3F2E8] text-[#1F5A34]', rejected: 'bg-[#F1F1EF] text-[#17261F]/70' };

/** Internal damage: stock damaged after it was accepted. Manager / Owner report it; only the Owner's approval removes it from
 * stock (once) and writes its cost off in the ledger. The Accountant sees the losses. */
export default function DamagePage() {
  const [status, setStatus] = useState('');
  const [reporting, setReporting] = useState(false);
  const [deciding, setDeciding] = useState<{ d: Damage; approve: boolean } | null>(null);
  const { notice, show } = useNotice();
  const list = usePagedList<Damage, { totals: Totals; can_report: boolean; can_decide: boolean }>(status, (page, size) =>
    `/api/damage?page=${page}&page_size=${size}${status ? `&status=${status}` : ''}`);
  const t = list.data?.totals;
  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 pb-10 pt-6 text-[#17261F] sm:px-6 lg:px-8">
      <div className="mx-auto max-w-6xl space-y-4">
        <PageHeader icon={PackageX} title="Damage & Loss" description="Stock damaged after it was accepted into the shop. Nothing leaves stock until the Owner approves; approval writes the cost off."
          actions={list.data?.can_report ? <button onClick={() => setReporting(true)} className={PRIMARY_BTN}><Plus size={18} /> Report damage</button> : undefined} />
        <Notice notice={notice} />
        {t && (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {([['Waiting for approval', String(t.pending)], ['Approved reports', String(t.approved)], ['Loss this month', inr(t.approved_loss_this_month)], ['Total loss written off', inr(t.approved_loss_total)]] as const).map(([l, v]) => (
              <div key={l} className={`${CARD} p-4`}><p className="text-sm text-[#17261F]/65">{l}</p><p className="font-display mt-1 text-2xl font-extrabold tabular-nums">{v}</p></div>
            ))}
          </div>
        )}
        <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-2">
          {([['', 'All'], ['pending', 'Waiting for approval'], ['approved', 'Approved'], ['rejected', 'Rejected']] as const).map(([k, l]) => (
            <button key={k} aria-pressed={status === k} onClick={() => setStatus(k)}
              className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${status === k ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/15 bg-white text-[#17261F]/75'}`}>{l}</button>
          ))}
        </div>
        {list.error && <ErrorBox message={list.error} />}
        {list.items === null ? <Skeleton rows={3} h="h-16" /> : list.items.length === 0 ? (
          <div className={CARD}><EmptyState icon={PackageX} title="No damage reports" /></div>
        ) : (
          <ul className={`${CARD} divide-y divide-[#17261F]/8`}>{list.items.map(d => (
            <li key={d.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
              <ProductThumb src={d.product.image_url} name={d.product.name} size={40} />
              <div className="min-w-0 flex-1 text-sm">
                <p className="font-semibold">{d.ref} · {d.product.name} × {qty(d.quantity, d.product.unit)} <span className="font-normal text-[#17261F]/60">({d.location}{d.batch ? `, batch ${d.batch.batch_number}` : ''})</span></p>
                <p className="text-xs text-[#17261F]/60">{d.reason_label}{d.description ? `: ${d.description}` : ''} · reported by {d.reported_by} {dateTime(d.reported_at)}</p>
                {d.decided_by && <p className="text-xs text-[#17261F]/60">{d.status === 'approved' ? 'Approved' : 'Rejected'} by {d.decided_by}{d.decision_note ? `: ${d.decision_note}` : ''}</p>}
              </div>
              <span className="text-right text-sm tabular-nums">{d.loss_value != null ? inr(d.loss_value) : <span className="text-xs text-[#8A5A00]">cost unknown</span>}</span>
              <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${STATUS_STYLE[d.status]}`}>{d.status === 'pending' ? 'Waiting for approval' : d.status === 'approved' ? 'Approved' : 'Rejected'}</span>
              {list.data?.can_decide && d.status === 'pending' && (
                <span className="flex gap-1.5">
                  <button onClick={() => setDeciding({ d, approve: true })} className={`${PRIMARY_BTN} px-3 py-1.5 text-xs`}><Check size={14} /> Approve</button>
                  <button onClick={() => setDeciding({ d, approve: false })} className={`${SECONDARY_BTN} px-3 py-1.5 text-xs text-[#B42318]`}><X size={14} /> Reject</button>
                </span>
              )}
            </li>))}</ul>
        )}
        {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Reports" />}
      </div>
      {reporting && <ReportDamage onClose={() => setReporting(false)} onSaved={d => { setReporting(false); show('success', `✓ ${d.ref} reported: the Owner has been asked to approve it. Stock is unchanged until then.`); list.reload(); }} />}
      {deciding && <Decide {...deciding} onClose={() => setDeciding(null)} onSaved={(d) => { setDeciding(null); show('success', d.status === 'approved'
        ? `✓ ${d.ref} approved: ${qty(d.quantity, d.product.unit)} removed from the ${d.location}${d.loss_value != null ? ` and ${inr(d.loss_value)} written off` : ''}.` : `${d.ref} rejected; stock unchanged.`); list.reload(); }} />}
    </div>
  );
}

type Found = { id: number; name: string; unit: string; stock_quantity: number | null; godown_quantity?: number };
type BatchRow = { id: number; batch_number: string; remaining_quantity: number; expires_on: string | null; location?: string };

function ReportDamage({ onClose, onSaved }: { onClose: () => void; onSaved: (d: Damage) => void }) {
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [found, setFound] = useState<Found[]>([]);
  const [product, setProduct] = useState<Found | null>(null);
  const [location, setLocation] = useState<'store' | 'godown'>('store');
  const [batches, setBatches] = useState<BatchRow[]>([]);
  const [batchId, setBatchId] = useState('');
  const [quantity, setQuantity] = useState('');
  const [reason, setReason] = useState('accidental_breakage');
  const [description, setDescription] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (product || search.length < 2) return;
    const ctrl = new AbortController();
    getJSON<{ items: Found[] }>(`/api/products?search=${encodeURIComponent(search)}&page=1&page_size=10`, ctrl.signal).then(d => d && setFound(d.items)).catch(() => {});
    return () => ctrl.abort();
  }, [search, product]);
  useEffect(() => {
    if (!product) return;
    const ctrl = new AbortController();
    getJSON<{ items: BatchRow[] }>(`/api/inventory/batches?product_id=${product.id}&status=in_stock&location=${location}&page=1&page_size=100`, ctrl.signal)
      .then(d => d && setBatches(d.items)).catch(() => {});
    return () => ctrl.abort();
  }, [product, location]);
  const have = product ? (location === 'store' ? product.stock_quantity ?? 0 : product.godown_quantity ?? 0) : 0;
  const submit = async () => {
    setError('');
    if (!product) return setError('Choose the product.');
    if (!/^\d+$/.test(quantity) || Number(quantity) < 1) return setError('Enter the damaged quantity.');
    setBusy(true);
    const r = await send<Damage>('/api/damage', 'POST', { product_id: product.id, batch_id: batchId ? Number(batchId) : null, location, quantity: Number(quantity),
      reason, description: description.trim() || null });
    setBusy(false);
    if (!r.ok) return setError(`${r.error} Nothing was saved.`);
    onSaved(r.data);
  };
  return (
    <Modal title="Report damaged stock" size="lg" onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Sending…' : 'Send to the Owner'}</button></>}>
      <div className="space-y-4 px-6 py-5">
        {!product ? (
          <div>
            <label className="relative block text-sm font-semibold">Product
              <Search size={16} className="pointer-events-none absolute bottom-3 left-3 text-[#17261F]/45" />
              <input value={term} onChange={e => setTerm(e.target.value)} placeholder="Search by name" className={`${INPUT} mt-1 pl-9`} autoFocus />
            </label>
            <ul className="mt-2 divide-y divide-[#17261F]/8 rounded-lg border border-[#17261F]/12">{found.map(p => (
              <li key={p.id}><button onClick={() => setProduct(p)} className={`w-full px-3 py-2 text-left text-sm hover:bg-[#F6F9F4] ${FOCUS}`}>{p.name}
                <span className="ml-2 text-xs text-[#17261F]/60">Store {p.stock_quantity ?? 'not counted'} · Godown {p.godown_quantity ?? 0}</span></button></li>))}</ul>
          </div>
        ) : (
          <p className="flex items-center justify-between rounded-lg bg-[#F6F9F4] px-3 py-2 text-sm"><b>{product.name}</b>
            <button onClick={() => { setProduct(null); setBatchId(''); }} className="text-xs font-semibold underline">Change</button></p>
        )}
        {product && (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-sm font-semibold">Location<select value={location} onChange={e => { setLocation(e.target.value as 'store' | 'godown'); setBatchId(''); }} className={`${INPUT} mt-1`}>
                <option value="store">Store</option><option value="godown">Godown</option></select></label>
              <label className="text-sm font-semibold">Batch <span className="font-normal text-[#17261F]/55">(optional)</span><select value={batchId} onChange={e => setBatchId(e.target.value)} className={`${INPUT} mt-1`}>
                <option value="">Not in a batch / unknown</option>
                {batches.map(b => <option key={b.id} value={b.id}>{b.batch_number} · {b.remaining_quantity} left{b.expires_on ? ` · exp ${b.expires_on}` : ''}</option>)}</select></label>
              <label className="text-sm font-semibold">Damaged quantity <span className="font-normal text-[#17261F]/55">({have} in the {location === 'store' ? 'Store' : 'Godown'})</span>
                <input inputMode="numeric" value={quantity} onChange={e => setQuantity(e.target.value.replace(/\D/g, ''))} className={`${INPUT} mt-1`} /></label>
              <label className="text-sm font-semibold">Reason<select value={reason} onChange={e => setReason(e.target.value)} className={`${INPUT} mt-1`}>
                {DAMAGE_REASONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
            </div>
            <label className="block text-sm font-semibold">What happened <span className="font-normal text-[#17261F]/55">(optional)</span>
              <textarea rows={2} maxLength={500} value={description} onChange={e => setDescription(e.target.value)} className={`${INPUT} mt-1`} /></label>
          </>
        )}
        <p className="text-xs text-[#17261F]/60">Stock is not changed now: the Owner approves first. Damage from a supplier&rsquo;s delivery is a vendor claim (next phase), not internal damage.</p>
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      </div>
    </Modal>
  );
}

function Decide({ d, approve, onClose, onSaved }: { d: Damage; approve: boolean; onClose: () => void; onSaved: (d: Damage) => void }) {
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!approve && note.trim().length < 3) return setError('Give the reason for rejecting it.');
    setBusy(true);
    const r = await send<Damage>(`/api/damage/${d.id}/${approve ? 'approve' : 'reject'}`, 'POST', { note: note.trim() || null });
    setBusy(false);
    if (!r.ok) return setError(r.error);
    onSaved(r.data);
  };
  return (
    <Modal title={`${approve ? 'Approve' : 'Reject'} ${d.ref}`} onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : approve ? 'Approve write-off' : 'Reject report'}</button></>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p>{d.product.name} × {qty(d.quantity, d.product.unit)} in the {d.location}{d.batch ? ` (batch ${d.batch.batch_number})` : ''}: {d.reason_label}.</p>
        {approve && <p>{qty(d.quantity, d.product.unit)} will be removed from stock now{d.loss_value != null ? ` and ${inr(d.loss_value)} written off as a loss` : ' (no purchase cost is recorded, so no value is written off)'}. This cannot be undone.</p>}
        <label className="block font-semibold">{approve ? 'Note (optional)' : 'Reason'}<input value={note} maxLength={500} onChange={e => setNote(e.target.value)} className={`${INPUT} mt-1`} /></label>
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      </div>
    </Modal>
  );
}
