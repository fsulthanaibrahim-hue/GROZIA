'use client';

import { useState } from 'react';
import { CheckCircle2, XCircle, MessageCircleQuestion, MessageCircleReply, Send, Wallet } from 'lucide-react';
import { PAYMENT_LABEL, dateTime, formatPhone, inr } from '@/lib/billing';
import { ACTION_LABEL, PRIORITY, Priority, RETURN_STATUS, ReturnAction, ReturnRequest, ReturnStatus } from '@/lib/returns';
import { CARD } from '@/components/accounts-ui';
import { INPUT, PRIMARY_BTN } from '@/components/billing';
import { send } from '@/lib/accounts';

export function StatusBadge({ status }: { status: ReturnStatus }) {
  const s = RETURN_STATUS[status];
  return <span className={`inline-block whitespace-nowrap rounded px-2 py-0.5 text-xs font-semibold ${s.cls}`}>{s.label}</span>;
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  const p = PRIORITY[priority];
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded px-2 py-0.5 text-xs font-semibold ${p.cls}`}>
      {priority === 'urgent' || priority === 'high' ? <span aria-hidden="true">●</span> : null}
      {p.label}
    </span>
  );
}

function Section({ title, rows }: { title: string; rows: [string, React.ReactNode][] }) {
  return (
    <section className={`${CARD} p-5`}>
      <h3 className="font-display mb-3 text-base font-semibold">{title}</h3>
      <dl className="space-y-1.5 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-4">
            <dt className="shrink-0 text-[#17261F]/60">{k}</dt>
            <dd className="text-right font-medium tabular-nums">{v ?? '—'}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const REFUND_STATUS: Record<ReturnStatus, string> = {
  pending_approval: 'Waiting for approval',
  awaiting_information: 'Waiting for approval',
  approved: 'Due to customer',
  rejected: 'No refund (rejected)',
  completed: 'Paid',
};

/** Everything a reviewer needs to decide (Return, Cashier, Customer, Bill, Product, Refund). */
export function ReturnDetails({ r }: { r: ReturnRequest }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Section title="Return request" rows={[
        ['Request ID', r.number],
        ['Requested', dateTime(r.created_at)],
        ['Status', <StatusBadge key="s" status={r.status} />],
        ['Reason', r.reason_label],
        ['Description', r.description || '—'],
        ['Item condition', r.item_condition === 'resellable' ? 'Resellable (unopened)' : 'Damaged / not resellable'],
      ]} />
      <Section title="Product" rows={[
        ['Product', r.product.name],
        ['Product ID', r.product.id ? `#${String(r.product.id).padStart(3, '0')}` : '—'],
        ['Purchased quantity', r.product.purchased_quantity],
        ['Previously returned', r.product.previously_returned],
        ['Requested return', <b key="q">{r.product.requested_quantity}</b>],
        ['Original price', inr(r.product.unit_price)],
        ['Refund requested', <b key="r" className="text-base">{inr(r.refund_amount)}</b>],
      ]} />
      <div className="grid gap-4">
        <Section title="Billing" rows={[
          ['Original bill', r.bill.number],
          ['Bill date', dateTime(r.bill.created_at)],
          ['Payment method', PAYMENT_LABEL[r.bill.payment_method]],
          ['Bill amount', inr(r.bill.total)],
        ]} />
        <Section title="Refund" rows={[
          ['Refund status', REFUND_STATUS[r.status]],
          ['Refund amount', inr(r.refund_amount)],
          ...(r.refund ? [
            ['Refunded by', PAYMENT_LABEL[r.refund.method as keyof typeof PAYMENT_LABEL] ?? r.refund.method],
            ...(r.refund.reference ? [['Reference', r.refund.reference]] : []),
            ['Paid by', r.refund.by ?? '—'],
            ['Paid on', dateTime(r.refund.at)],
          ] : []) as [string, React.ReactNode][],
        ]} />
      </div>
      <div className="grid gap-4">
        <Section title="Cashier" rows={[
          ['Cashier', r.cashier.email],
          ['Cashier ID', `#${r.cashier.id}`],
          ['Submitted', dateTime(r.created_at)],
        ]} />
        <Section title="Customer" rows={[
          ['Name', r.customer?.name ?? 'Not recorded'],
          ['Contact', r.customer?.phone ? formatPhone(r.customer.phone) : 'Not recorded'],
        ]} />
      </div>
    </div>
  );
}

const ACTION_ICON = {
  submitted: Send,
  approved: CheckCircle2,
  rejected: XCircle,
  info_requested: MessageCircleQuestion,
  info_provided: MessageCircleReply,
  resolved: Wallet,
} as const;

export function ActionTimeline({ actions }: { actions: ReturnAction[] }) {
  if (actions.length === 0) return <p className="text-sm text-[#17261F]/60">No actions yet.</p>;
  return (
    <ol className="space-y-4">
      {actions.map(a => {
        const Icon = ACTION_ICON[a.action_type];
        return (
          <li key={a.id} className="flex gap-3">
            <span className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${
              a.action_type === 'rejected' ? 'bg-[#C8321E]/10 text-[#9E2414]' : a.action_type === 'approved' || a.action_type === 'resolved' ? 'bg-[#3E8E5A]/12 text-[#1F5A34]' : 'bg-[#17261F]/8 text-[#17261F]/70'
            }`}><Icon size={15} /></span>
            <div className="min-w-0 text-sm">
              <p className="font-semibold">{ACTION_LABEL[a.action_type]}</p>
              <p className="text-xs text-[#17261F]/60">{a.by} ({a.role}) · {dateTime(a.at)}</p>
              {a.previous_status && <p className="text-xs text-[#17261F]/55">{a.previous_status.replace(/_/g, ' ')} → {a.new_status.replace(/_/g, ' ')}</p>}
              {a.remarks && <p className="mt-1 whitespace-pre-wrap rounded-md bg-[#F6F9F4] px-3 py-2 text-[#17261F]/85">{a.remarks}</p>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** Record that the approved refund was handed to the customer (counts in the accounts on that day). */
export function CompleteBox({ r, onDone }: { r: ReturnRequest; onDone: () => void }) {
  const [method, setMethod] = useState<string>(r.bill.payment_method);
  const [ref, setRef] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    const res = await send(`/api/returns/${r.id}/complete`, 'POST', { refund_method: method, refund_reference: ref.trim() || null });
    setBusy(false);
    if (res.ok) onDone(); else setError(res.error);
  };
  return (
    <section className={`${CARD} border-l-4 border-l-[#2a78d6] p-5`}>
      <h2 className="font-display flex items-center gap-2 text-lg font-semibold"><Wallet size={18} /> Record the refund</h2>
      <p className="mt-1 text-sm text-[#17261F]/65">After handing {inr(r.refund_amount)} to the customer. It is counted in the accounts today; cash refunds reduce the cash expected in the till.</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-sm font-semibold">Refunded by
          <select value={method} onChange={e => setMethod(e.target.value)} className={`mt-1.5 ${INPUT}`}>
            <option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option>
          </select>
        </label>
        {method !== 'cash' && (
          <label className="text-sm font-semibold">Reference <span className="font-normal text-[#17261F]/55">(optional)</span>
            <input value={ref} maxLength={60} onChange={e => setRef(e.target.value)} className={`mt-1.5 ${INPUT}`} />
          </label>
        )}
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-red-800">{error}</p>}
      <button onClick={go} disabled={busy} className={`mt-3 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : `Refund paid · ${inr(r.refund_amount)}`}</button>
    </section>
  );
}
