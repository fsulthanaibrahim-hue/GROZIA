'use client';

import Link from 'next/link';

import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Ban, CheckCircle2, XCircle, Mail, MessageCircleQuestion, MessageCircleReply, RotateCw, Send, Wallet } from 'lucide-react';
import { PAYMENT_LABEL, dateTime, formatPhone, getJSON, inr } from '@/lib/billing';
import { ACTION_LABEL, PRIORITY, Priority, RETURN_STATUS, ReturnAction, ReturnEmail, ReturnRequest, ReturnStatus, conditionLabel } from '@/lib/returns';
import { CARD } from '@/components/accounts-ui';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { send } from '@/lib/accounts';
import { EMAIL_RE, fullAddress } from '@/lib/customers';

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
            <dt className="shrink-0 text-ink/60">{k}</dt>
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
  cancelled: 'No refund (cancelled)',
};

/** Everything a reviewer needs to decide (Return, Cashier, Customer, Bill, Product, Refund). */
/** customerPanel: shown instead of the read-only customer rows (the detail page passes an editable panel). */
export function ReturnDetails({ r, customerPanel }: { r: ReturnRequest; customerPanel?: React.ReactNode }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Section title="Return request" rows={[
        ['Request ID', r.number],
        ['Requested', dateTime(r.created_at)],
        ['Status', <StatusBadge key="s" status={r.status} />],
        ['Reason', r.reason_label],
        ['Description', r.description || '—'],
        ['Item condition', `${conditionLabel(r.item_condition)}${r.restock === false ? ' (not put back in stock)' : r.restock ? ' (back in stock once refunded)' : ''}`],
        ...(r.requested_refund_method ? [['Proposed refund method', PAYMENT_LABEL[r.requested_refund_method]] as [string, string]] : []),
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
        {customerPanel ? (
          <section className={`${CARD} p-5`}>
            <h3 className="font-display mb-3 text-base font-semibold">Customer</h3>
            {customerPanel}
          </section>
        ) : (
          <Section title="Customer" rows={[
            ['Name', r.customer?.name ?? 'Not recorded'],
            ['Contact', r.customer?.phone ? formatPhone(r.customer.phone) : 'Not recorded'],
            ['Email', r.customer?.email ?? 'Not recorded'],
            ['Address', (r.customer && fullAddress(r.customer)) ?? 'Not recorded'],
          ]} />
        )}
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
  cancelled: Ban,
} as const;

export function ActionTimeline({ actions }: { actions: ReturnAction[] }) {
  if (actions.length === 0) return <p className="text-sm text-ink/60">No actions yet.</p>;
  return (
    <ol className="space-y-4">
      {actions.map(a => {
        const Icon = ACTION_ICON[a.action_type];
        return (
          <li key={a.id} className="flex gap-3">
            <span className={`mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${
              a.action_type === 'rejected' ? 'bg-danger/10 text-danger-strong' : a.action_type === 'approved' || a.action_type === 'resolved' ? 'bg-success/12 text-success-strong' : 'bg-ink/8 text-ink/70'
            }`}><Icon size={15} /></span>
            <div className="min-w-0 text-sm">
              <p className="font-semibold">{ACTION_LABEL[a.action_type]}</p>
              <p className="text-xs text-ink/60">{a.by} ({a.role}) · {dateTime(a.at)}</p>
              {a.previous_status && <p className="text-xs text-ink/55">{a.previous_status.replace(/_/g, ' ')} → {a.new_status.replace(/_/g, ' ')}</p>}
              {a.remarks && <p className="mt-1 whitespace-pre-wrap rounded-md bg-mist px-3 py-2 text-ink/85">{a.remarks}</p>}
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
    <section className={`${CARD} border-l-4 border-l-info p-5`}>
      <h2 className="font-display flex items-center gap-2 text-lg font-semibold"><Wallet size={18} /> Record the refund</h2>
      <p className="mt-1 text-sm text-ink/65">After handing {inr(r.refund_amount)} to the customer. It is counted in the accounts today; cash refunds reduce the cash expected in the till.</p>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="text-sm font-semibold">Refunded by
          <select value={method} onChange={e => setMethod(e.target.value)} className={`mt-1.5 ${INPUT}`}>
            <option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option>
          </select>
        </label>
        {method !== 'cash' && (
          <label className="text-sm font-semibold">Reference <span className="font-normal text-ink/55">(optional)</span>
            <input value={ref} maxLength={60} onChange={e => setRef(e.target.value)} className={`mt-1.5 ${INPUT}`} />
          </label>
        )}
      </div>
      {error && <p role="alert" className="mt-2 text-sm text-danger-ink">{error}</p>}
      <button onClick={go} disabled={busy} className={`mt-3 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : `Refund paid · ${inr(r.refund_amount)}`}</button>
    </section>
  );
}

/**
 * Cancel a return whose refund has not been paid (the customer changed their mind). Asks for a reason and confirms;
 * the server refuses a completed return. No refund is recorded and stock does not change; the bill is kept.
 */
export function CancelReturn({ r, onDone }: { r: ReturnRequest; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);   // a double click sends one request, even before the button re-renders as disabled
  const close = () => { if (!busy) { setOpen(false); setError(''); } };
  const go = async () => {
    if (inFlight.current) return;
    if (reason.trim().length < 3) return setError('Enter the reason for cancelling (at least 3 characters).');
    inFlight.current = true;
    setBusy(true);
    const res = await send(`/api/returns/${r.id}/cancel`, 'POST', { reason: reason.trim() });
    inFlight.current = false;
    setBusy(false);
    if (res.ok) { setOpen(false); setReason(''); onDone(); } else setError(res.error);
  };
  return (
    <>
      <button onClick={() => setOpen(true)}
        className={`inline-flex min-h-[40px] items-center gap-2 rounded-md border border-danger/40 bg-surface px-4 text-sm font-semibold text-danger-strong hover:bg-danger/8 ${FOCUS}`}>
        <Ban size={16} /> Cancel return
      </button>
      {open && (
        <Modal title="Cancel this return?" onClose={close} dismissible={!busy}
          footer={
            <div className="flex gap-2">
              <button onClick={close} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Keep return</button>
              <button onClick={go} disabled={busy}
                className={`flex-1 inline-flex min-h-[44px] items-center justify-center rounded-md bg-danger-fill px-4 font-semibold text-white hover:bg-danger-hover disabled:opacity-60 ${FOCUS}`}>
                {busy ? 'Cancelling…' : 'Cancel return'}
              </button>
            </div>
          }>
          <p className="text-sm text-ink/80">
            {r.number}: {r.product.requested_quantity} × {r.product.name} on bill {r.bill.number}.
          </p>
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-ink/75">
            <li>No refund will be paid.</li>
            <li>Stock does not change.</li>
            <li>The bill and this request&rsquo;s history are kept.</li>
            {r.customer_email && <li>The customer is emailed that the return was cancelled ({r.customer_email}).</li>}
          </ul>
          <label htmlFor="cancel-reason" className="mb-1.5 mt-4 block text-sm font-semibold">Reason for cancelling <span className="text-danger-strong">*</span></label>
          <textarea id="cancel-reason" rows={3} maxLength={500} value={reason} autoFocus disabled={busy}
            onChange={e => { setReason(e.target.value); setError(''); }}
            placeholder="For example: Customer changed their mind and kept the item" className={INPUT} />
          {error && <p role="alert" className="mt-2 text-sm text-danger-ink">{error}</p>}
        </Modal>
      )}
    </>
  );
}

const EMAIL_TONE: Record<ReturnEmail['status'], string> = {
  sent: 'bg-success-soft text-success-strong', failed: 'bg-danger-soft text-danger-ink', skipped: 'bg-warn-soft text-warn-strong',
  pending: 'bg-info-soft text-ink', sending: 'bg-info-soft text-ink',
};

/**
 * The customer's emails about this return: which were sent (accepted by the mail server), when and to whom; which
 * failed and why; which were not sent for lack of an address. Staff who handle returns can add or correct the address
 * and retry a failed or unsent one. Emails are sent just after each step is saved, so a fresh one may show "Waiting to
 * send" for a moment: the list checks again on its own until each email has a final status.
 */
export function ReturnEmails({ r }: { r: ReturnRequest }) {
  const [emails, setEmails] = useState<ReturnEmail[]>(r.emails ?? []);
  const [setup, setSetup] = useState(r.email_setup);
  const [fixing, setFixing] = useState<number | null>(null);
  const [address, setAddress] = useState('');
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [polls, setPolls] = useState(0);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- the parent reloaded the return
  useEffect(() => { setEmails(r.emails ?? []); setSetup(r.email_setup); setPolls(0); }, [r]);

  const waiting = emails.some(e => e.status === 'pending' || e.status === 'sending');
  useEffect(() => {
    if (!waiting || polls >= 15) return;
    const t = setTimeout(async () => {
      try {
        const d = await getJSON<ReturnRequest>(`/api/returns/${r.id}`);
        if (d) { setEmails(d.emails ?? []); setSetup(d.email_setup); }
      } catch { /* the next look (or a reload) shows it */ }
      setPolls(n => n + 1);
    }, 2000);
    return () => clearTimeout(t);
  }, [waiting, polls, r.id]);

  const retry = async (e: ReturnEmail, withAddress: boolean) => {
    setError('');
    const email = address.trim().toLowerCase();
    if (withAddress && !EMAIL_RE.test(email)) return setError('Enter a valid email address, like name@example.com');
    setBusy(e.id);
    const res = await send<ReturnRequest>(`/api/returns/${r.id}/emails/${e.id}/retry`, 'POST', withAddress ? { email } : {});
    setBusy(null);
    if (!res.ok) {
      setError(res.error);
      // e.g. mail not set up: a corrected address may still have been saved, so show the list as it is now
      getJSON<ReturnRequest>(`/api/returns/${r.id}`).then(d => { if (d) { setEmails(d.emails ?? []); setSetup(d.email_setup); } }).catch(() => {});
      return;
    }
    setEmails(res.data.emails ?? []);
    setSetup(res.data.email_setup);
    setFixing(null);
    setAddress('');
  };

  return (
    <section className={`${CARD} p-5`} aria-labelledby="return-emails-h">
      <h2 id="return-emails-h" className="font-display flex items-center gap-2 text-lg font-semibold"><Mail size={18} aria-hidden="true" /> Customer emails</h2>
      <p className="mt-1 text-sm text-ink/65">
        {r.customer_email ? <>Updates about this return go to <b>{r.customer_email}</b>.</> : 'The customer has no email address, so no update can be emailed until one is added.'}
      </p>
      {setup && !setup.configured && (
        <p role="alert" className="mt-3 flex items-start gap-2 rounded-lg bg-warn-soft px-3.5 py-2.5 text-sm text-warn-strong ring-1 ring-accent/30">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>Email is not set up on the server ({setup.missing.join(', ')} missing), so emails cannot be sent yet and are kept as Failed
            until it is. The Owner adds the mail server settings to the API environment and can test them in{' '}
            <Link href="/settings?tab=email" className="font-semibold underline">Settings &gt; Email</Link>.</span>
        </p>
      )}
      {emails.length === 0 ? <p className="mt-3 text-sm text-ink/60">No customer email has been due yet.</p> : (
        <ul className="mt-3 divide-y divide-ink/8 rounded-xl ring-1 ring-ink/8">
          {emails.map(e => (
            <li key={e.id} className="px-4 py-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">{e.label}</span>
                <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${EMAIL_TONE[e.status]}`}>{e.status_label}</span>
              </div>
              <p className="mt-1 text-ink/70">
                {e.recipient ? <>To {e.recipient}{e.customer_name ? ` (${e.customer_name})` : ''}</> : 'No address'}
                {e.sent_at && <> · sent {dateTime(e.sent_at)}</>}
                {!e.sent_at && e.last_attempt_at && <> · last tried {dateTime(e.last_attempt_at)}</>}
                {e.attempts > 0 && <> · {e.attempts} attempt{e.attempts === 1 ? '' : 's'}</>}
                {e.retry_count > 0 && <> · {e.retry_count} retr{e.retry_count === 1 ? 'y' : 'ies'}</>}
              </p>
              {e.error && e.status !== 'sent' && <p className="mt-1 text-danger-ink">{e.error}</p>}
              {e.can_retry && (
                <div className="mt-2.5">
                  {fixing === e.id ? (
                    <div className="flex flex-wrap items-end gap-2">
                      <label className="min-w-[220px] flex-1">
                        <span className="mb-1 block text-xs font-semibold">Customer email</span>
                        <input type="email" value={address} onChange={ev => setAddress(ev.target.value)} placeholder="name@example.com" className={INPUT}
                          aria-label={`Customer email for: ${e.label}`} autoFocus />
                      </label>
                      <button onClick={() => retry(e, true)} disabled={busy !== null} className={PRIMARY_BTN}>{busy === e.id ? 'Sending…' : 'Save and send'}</button>
                      <button onClick={() => { setFixing(null); setError(''); }} disabled={busy !== null} className={SECONDARY_BTN}>Cancel</button>
                    </div>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {e.recipient && <button onClick={() => retry(e, false)} disabled={busy !== null} className={SECONDARY_BTN}>
                        <RotateCw size={15} aria-hidden="true" /> {busy === e.id ? 'Sending…' : 'Retry email'}</button>}
                      <button onClick={() => { setFixing(e.id); setAddress(e.recipient ?? r.customer_email ?? ''); setError(''); }} disabled={busy !== null}
                        className={SECONDARY_BTN}>{e.recipient ? 'Change address' : 'Add email address'}</button>
                    </div>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="mt-3 text-sm text-danger-ink">{error}</p>}
    </section>
  );
}
