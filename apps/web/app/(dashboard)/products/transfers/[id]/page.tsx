'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams, useSearchParams } from 'next/navigation';
import { ArrowLeft, ArrowRight, Ban, Check, CheckCircle2, PackageCheck, Truck, X } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { ACTION_LABEL, STATUS_STYLE, Transfer } from '@/lib/transfers';
import { shortDate } from '@/lib/inventory';
import { qty } from '@/lib/units';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { Notice, useNotice } from '@/components/notice';
import { ProductThumb } from '@/components/product-image';
import { InventoryTabs } from '@/components/inventory-ui';
import { useCurrentUser } from '@/lib/user-context';

type Action = 'approve' | 'reject' | 'dispatch' | 'receive' | 'cancel' | null;

export default function TransferPage() {
  const me = useCurrentUser();
  const { id } = useParams<{ id: string }>();
  const created = useSearchParams().get('created') === '1';
  const [t, setT] = useState<Transfer | null>(null);
  const [error, setError] = useState('');
  const [action, setAction] = useState<Action>(null);
  const { notice, show } = useNotice();
  const load = useCallback(() => {
    getJSON<Transfer>(`/api/transfers/${id}`).then(d => { if (d) { setT(d); setError(''); } }).catch(e => setError(e.message));
  }, [id]);
  useEffect(() => { load(); }, [load]);

  if (error) return <div className="p-6"><ErrorBox message={`This transfer could not be loaded: ${error}`} onRetry={() => { setError(''); load(); }} /></div>;
  if (!t) return <div className="p-6"><Skeleton rows={5} h="h-14" /></div>;
  const unit = (n: number | null, u: string) => (n === null ? '—' : qty(n, u));
  const done = (message: string, next: Transfer) => { setAction(null); setT({ ...next, can: undefined }); show('success', message); load(); };
  const steps: [string, string | null, string | null, string | null][] = [
    ['Requested', t.requested_by, t.requested_at, t.reason],
    [t.status === 'rejected' ? 'Rejected by the Owner' : 'Approved by the Owner', t.decided_by, t.decided_at, t.decision_note],
    ['Dispatched', t.dispatched_by, t.dispatched_at, t.dispatch_note],
    [t.has_discrepancy ? 'Received with a discrepancy' : 'Received', t.received_by, t.received_at, t.receive_note],
  ];

  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-5xl space-y-5">
        <InventoryTabs showAssistant={me?.role !== 'Cashier'} role={me?.role} />
        <Link href="/products/transfers" className={`inline-flex items-center gap-1.5 text-sm font-semibold text-ink/70 hover:text-ink ${FOCUS}`}><ArrowLeft size={16} /> Transfer History</Link>
        <Notice notice={notice} />
        {created && !notice && t.status === 'pending_approval' && (
          <p role="status" className="flex items-center gap-2 rounded-lg bg-success-soft px-4 py-3 text-sm font-semibold text-success-strong">
            <CheckCircle2 size={18} /> Transfer {t.ref} saved and sent to the Owner for approval.
          </p>
        )}

        <section className={`${CARD} p-5`}>
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-ink/55">{t.ref}</p>
              <h1 className="font-display flex items-center gap-2 text-2xl font-extrabold">{t.from.name} <ArrowRight size={20} aria-label="to" /> {t.to.name}</h1>
              <p className="mt-1 text-sm text-ink/70">Reason: {t.reason}{t.notes ? ` · ${t.notes}` : ''}</p>
            </div>
            <span className={`rounded-full px-3 py-1.5 text-sm font-semibold ${STATUS_STYLE[t.status]}`}>{t.status_label}</span>
          </div>
          {t.can && (t.can.approve || t.can.dispatch || t.can.receive || t.can.cancel) && (
            <div className="mt-4 flex flex-wrap gap-2 border-t border-ink/10 pt-4">
              {t.can.approve && <button onClick={() => setAction('approve')} className={PRIMARY_BTN}><Check size={17} /> Approve</button>}
              {t.can.approve && <button onClick={() => setAction('reject')} className={`${SECONDARY_BTN} text-danger-strong`}><X size={17} /> Reject</button>}
              {t.can.dispatch && <button onClick={() => setAction('dispatch')} className={PRIMARY_BTN}><Truck size={17} /> Dispatch</button>}
              {t.can.receive && <button onClick={() => setAction('receive')} className={PRIMARY_BTN}><PackageCheck size={17} /> Receive at the {t.to.name}</button>}
              {t.can.cancel && <button onClick={() => setAction('cancel')} className={`${SECONDARY_BTN} text-danger-strong`}><Ban size={17} /> Cancel transfer</button>}
            </div>
          )}
          {t.status === 'pending_approval' && !t.can?.approve && <p className="mt-3 text-sm text-warn-strong">Waiting for the Owner&rsquo;s approval. Nothing has moved yet.</p>}
          {t.status === 'in_transit' && <p className="mt-3 text-sm text-info-strong">The units have left the {t.from.name}. They are added to the {t.to.name} when they are received.</p>}
        </section>

        <section className={`${CARD} overflow-x-auto`} aria-labelledby="lines-h">
          <h2 id="lines-h" className="font-display border-b border-ink/10 px-5 py-3.5 text-lg font-semibold">Products</h2>
          <table className="w-full min-w-[760px] text-sm">
            <thead className="bg-mist text-left text-xs uppercase tracking-wide text-ink/60">
              <tr><th className="px-5 py-2">Product</th><th className="px-3 py-2 text-right">Requested</th><th className="px-3 py-2 text-right">Approved</th>
                <th className="px-3 py-2 text-right">Dispatched</th><th className="px-3 py-2 text-right">Received</th><th className="px-3 py-2 text-right">Damaged</th>
                <th className="px-3 py-2 text-right">Missing</th></tr>
            </thead>
            <tbody className="divide-y divide-ink/8">
              {t.items.map(i => (
                <tr key={i.id} className="align-top">
                  <td className="px-5 py-3">
                    <div className="flex items-center gap-3">
                      <ProductThumb src={i.image_url} name={i.name} size={36} />
                      <div>
                        <Link href={`/products/${i.product_id}`} className="font-semibold hover:underline">{i.name}</Link>
                        {i.available_at_source !== undefined && t.status !== 'received' && t.status !== 'partially_received' && (
                          <p className="text-xs text-ink/60">Now in the {t.from.name}: {unit(i.available_at_source ?? null, i.unit)}</p>
                        )}
                        {i.batches && i.batches.length > 0 && (
                          <p className="text-xs text-ink/60">
                            {i.batches.map(b => `${b.batch_number ?? 'no batch'}${b.expires_on ? ` (exp ${shortDate(b.expires_on)})` : ''} × ${b.quantity}`).join(' · ')}
                          </p>
                        )}
                        {i.requested_batch && <p className="text-xs text-ink/60">Requested batch: <b>{i.requested_batch.batch_number}</b>{i.requested_batch.expires_on ? ` (exp ${shortDate(i.requested_batch.expires_on)})` : ''}</p>}
                        {i.stock_moves && i.stock_moves.length > 0 && (
                          <ul className="mt-1 space-y-0.5 text-xs">
                            {i.stock_moves.map((m, k) => (
                              <li key={k} className="tabular-nums text-ink/70">
                                {m.location}: {qty(m.before, i.unit)} → <b>{qty(m.after, i.unit)}</b>
                                <span className={m.change < 0 ? 'text-danger-strong' : 'text-success-strong'}> ({m.change > 0 ? '+' : '−'}{Math.abs(m.change)})</span>
                              </li>
                            ))}
                          </ul>
                        )}
                        {i.note && <p className="text-xs text-ink/60">Note: {i.note}</p>}
                      </div>
                    </div>
                  </td>
                  {(['requested', 'approved', 'dispatched', 'received', 'damaged', 'missing'] as const).map(k => (
                    <td key={k} className={`px-3 py-3 text-right tabular-nums ${(k === 'damaged' || k === 'missing') && (i[k] ?? 0) > 0 ? 'font-semibold text-danger-strong' : ''}`}>{unit(i[k], i.unit)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className={`${CARD} p-5`} aria-labelledby="track-h">
          <h2 id="track-h" className="font-display mb-3 text-lg font-semibold">Tracking</h2>
          <ol className="space-y-3">
            {steps.map(([label, by, at, note]) => (
              <li key={label} className="flex gap-3">
                <span className={`mt-1 h-3 w-3 shrink-0 rounded-full ${at ? 'bg-success' : 'border-2 border-ink/25'}`} aria-hidden />
                <div className="text-sm">
                  <p className={at ? 'font-semibold' : 'text-ink/50'}>{label}</p>
                  {at && <p className="text-xs text-ink/60">{dateTime(at)}{by ? ` · ${by}` : ''}{note ? ` · ${note}` : ''}</p>}
                </div>
              </li>
            ))}
            {t.status === 'cancelled' && (
              <li className="flex gap-3"><span className="mt-1 h-3 w-3 shrink-0 rounded-full bg-danger-hover" aria-hidden />
                <div className="text-sm"><p className="font-semibold text-danger-strong">Cancelled</p>
                  <p className="text-xs text-ink/60">{t.cancelled_at ? dateTime(t.cancelled_at) : ''} · {t.cancelled_by} · {t.cancel_reason}</p></div></li>
            )}
          </ol>
          {t.history && t.history.length > 0 && (
            <details className="mt-4 text-sm">
              <summary className={`cursor-pointer font-semibold text-ink/70 ${FOCUS}`}>Audit history ({t.history.length})</summary>
              <ul className="mt-2 space-y-1 text-xs text-ink/70">
                {t.history.map((h, k) => <li key={k}>{h.at ? dateTime(h.at) : ''} · {ACTION_LABEL[h.action] ?? h.action} · {h.by}{h.reason ? ` · ${h.reason}` : ''}</li>)}
              </ul>
            </details>
          )}
        </section>
      </div>
      {action && <ActionModal t={t} action={action} onClose={() => setAction(null)} onDone={done} />}
    </div>
  );
}

function ActionModal({ t, action, onClose, onDone }: { t: Transfer; action: Exclude<Action, null>; onClose: () => void; onDone: (m: string, t: Transfer) => void }) {
  const base = (i: Transfer['items'][number]) => (action === 'approve' ? i.requested : action === 'dispatch' ? i.approved ?? 0 : i.dispatched ?? 0);
  const [q, setQ] = useState<Record<number, { a: string; damaged: string; missing: string }>>(
    () => Object.fromEntries(t.items.map(i => [i.product_id, { a: String(base(i)), damaged: '0', missing: '0' }])));
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const lines = action === 'receive' ? t.items.filter(i => (i.dispatched ?? 0) > 0) : action === 'dispatch' ? t.items.filter(i => (i.approved ?? 0) > 0) : t.items;
  const num = (s: string) => (/^\d+$/.test(s) ? Number(s) : NaN);
  const title = { approve: `Approve ${t.ref}`, reject: `Reject ${t.ref}`, dispatch: `Dispatch ${t.ref}`, receive: `Receive ${t.ref} at the ${t.to.name}`, cancel: `Cancel ${t.ref}` }[action];

  const submit = async () => {
    setError('');
    const needsReason = action === 'reject' || action === 'cancel';
    if (needsReason && note.trim().length < 3) return setError('Give the reason (at least 3 characters).');
    let body: unknown;
    if (action === 'approve' || action === 'dispatch') {
      const items = [];
      for (const i of lines) {
        const n = num(q[i.product_id].a);
        if (Number.isNaN(n) || n > base(i)) return setError(`${i.name}: enter 0 to ${base(i)}.`);
        items.push({ product_id: i.product_id, quantity: n });
      }
      body = { items, note: note.trim() || null };
    } else if (action === 'receive') {
      const items = [];
      for (const i of lines) {
        const r = { received: num(q[i.product_id].a), damaged: num(q[i.product_id].damaged), missing: num(q[i.product_id].missing) };
        if ([r.received, r.damaged, r.missing].some(Number.isNaN)) return setError(`${i.name}: enter whole numbers.`);
        if (r.received + r.damaged + r.missing !== i.dispatched) return setError(`${i.name}: received + damaged + missing must equal the ${i.dispatched} dispatched.`);
        items.push({ product_id: i.product_id, ...r });
      }
      body = { items, note: note.trim() || null };
    } else {
      body = { reason: note.trim() };
    }
    setBusy(true);
    const r = await send<Transfer>(`/api/transfers/${t.id}/${action}`, 'POST', body);
    setBusy(false);
    if (!r.ok) return setError(`${r.error} Nothing was changed.`);
    const msg = { approve: `✓ ${t.ref} approved. The Manager can dispatch it now.`, reject: `${t.ref} rejected. The requester has been told why.`,
      dispatch: `✓ ${t.ref} dispatched: ${r.data.totals.dispatched} unit(s) left the ${t.from.name}.`,
      receive: r.data.has_discrepancy ? `✓ ${t.ref} received: ${r.data.totals.received} unit(s) added to the ${t.to.name}. The discrepancy was reported to the Owner.`
        : `✓ ${t.ref} received: ${r.data.totals.received} unit(s) added to the ${t.to.name}.`,
      cancel: `${t.ref} cancelled.` }[action];
    onDone(msg, r.data);
  };

  const confirmLabel = { approve: 'Approve transfer', reject: 'Reject transfer', dispatch: 'Confirm dispatch', receive: 'Confirm receipt', cancel: 'Cancel transfer' }[action];
  return (
    <Modal title={title} size={action === 'receive' ? 'xl' : 'lg'} onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${action === 'reject' || action === 'cancel' ? 'rounded-md bg-danger-fill px-4 py-2.5 font-semibold text-white hover:bg-danger-hover disabled:opacity-50' : PRIMARY_BTN}`}>
        {busy ? 'Saving…' : confirmLabel}</button></>}>
      <div className="space-y-4 px-6 py-5">
        {(action === 'approve' || action === 'dispatch' || action === 'receive') && (
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-ink/60">
              <tr><th className="py-1.5">Product</th>
                <th className="py-1.5 text-right">{action === 'approve' ? 'Requested' : action === 'dispatch' ? 'Approved' : 'Dispatched'}</th>
                <th className="py-1.5 text-right">{action === 'approve' ? 'Approve' : action === 'dispatch' ? 'Sending now' : 'Received'}</th>
                {action === 'receive' && <><th className="py-1.5 text-right">Damaged</th><th className="py-1.5 text-right">Missing</th></>}</tr>
            </thead>
            <tbody className="divide-y divide-ink/8">
              {lines.map(i => (
                <tr key={i.id}>
                  <td className="py-2 pr-2"><p className="font-semibold">{i.name}</p>
                    {action === 'dispatch' && i.available_at_source != null && <p className="text-xs text-ink/60">In the {t.from.name}: {qty(i.available_at_source, i.unit)}</p>}</td>
                  <td className="py-2 text-right tabular-nums">{qty(base(i), i.unit)}</td>
                  {(['a', ...(action === 'receive' ? ['damaged', 'missing'] as const : [])] as const).map(k => (
                    <td key={k} className="py-2 pl-2 text-right">
                      <input aria-label={`${k === 'a' ? (action === 'receive' ? 'Received' : action === 'approve' ? 'Approved' : 'Dispatched') : k === 'damaged' ? 'Damaged' : 'Missing'} units of ${i.name}`}
                        inputMode="numeric" value={q[i.product_id][k]} onChange={e => setQ(s => ({ ...s, [i.product_id]: { ...s[i.product_id], [k]: e.target.value.replace(/[^\d]/g, '') } }))}
                        className={`${INPUT} ml-auto w-20 py-1.5 text-center tabular-nums`} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {action === 'dispatch' && <p className="text-xs text-ink/65">The units leave the {t.from.name} now (the requested batch, otherwise earliest expiry first; expired batches are never sent). This cannot be undone.</p>}
        {action === 'receive' && <p className="text-xs text-ink/65">Only the received units are added to the {t.to.name}. Damaged and missing units are recorded and reported to the Owner.</p>}
        {action === 'approve' && <p className="text-xs text-ink/65">You can approve fewer units than requested (or 0 for a product). Nothing moves until it is dispatched.</p>}
        <div>
          <label htmlFor="a-note" className="mb-1 block text-sm font-semibold">
            {action === 'reject' || action === 'cancel' ? 'Reason' : <>Note <span className="font-normal text-ink/55">(optional)</span></>}
          </label>
          <textarea id="a-note" rows={2} maxLength={500} value={note} onChange={e => setNote(e.target.value)} className={INPUT}
            placeholder={action === 'receive' ? 'For example: 2 bags torn in the van' : action === 'reject' ? 'Why it is not approved' : ''} />
        </div>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}
