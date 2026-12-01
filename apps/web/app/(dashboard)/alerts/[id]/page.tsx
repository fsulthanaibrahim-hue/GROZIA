'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { ArrowLeft, CheckCircle2, MessageCircleQuestion, XCircle } from 'lucide-react';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { ALERT_STATUS, AlertRow, Priority, ReturnRequest } from '@/lib/returns';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { ActionTimeline, CancelReturn, CompleteBox, PriorityBadge, ReturnDetails, StatusBadge } from '@/components/returns';
import { CARD, ErrorBox, Panel, Skeleton } from '@/components/accounts-ui';

type AlertDetail = AlertRow & { rule: { id: number; name: string } | null; recipients: { email: string; role: string; read: boolean }[] };
type Decision = 'approve' | 'reject' | 'request-info';

const DECISION: Record<Decision, { title: string; verb: string; label: string; required: boolean; help: string }> = {
  approve: { title: 'Approve this return?', verb: 'Approve', label: 'Remarks (optional)', required: false,
             help: 'The refund is booked against this bill and the cashier is told to pay the customer.' },
  reject: { title: 'Reject this return?', verb: 'Reject', label: 'Reason for rejecting', required: true,
            help: 'The cashier sees your reason. No refund is given.' },
  'request-info': { title: 'Ask the cashier for more information', verb: 'Send request', label: 'What do you need to know?', required: true,
                    help: 'The request pauses until the cashier replies; you will be alerted again.' },
};

export default function AlertDetailPage() {
  const { id } = useParams<{ id: string }>();
  const { notice, show } = useNotice();
  const [alert, setAlert] = useState<AlertDetail | null>(null);
  const [req, setReq] = useState<ReturnRequest | null>(null);
  const [error, setError] = useState('');
  const [decision, setDecision] = useState<Decision | null>(null);
  const markedRead = useRef<string | null>(null);

  const load = useCallback(async () => {
    try {
      const a = await getJSON<AlertDetail>(`/api/alerts/${id}`);
      if (!a) return;
      setAlert(a);
      if (a.entity_type === 'return_request') setReq(await getJSON<ReturnRequest>(`/api/returns/${a.entity_id}`));
      setError('');
      // Mark it read once per alert: React starts the page twice in development and both loads see "unread".
      if (!a.read && markedRead.current !== id) {
        markedRead.current = id;
        await fetch(`/api/alerts/${id}/read`, { method: 'POST', credentials: 'include' });
        window.dispatchEvent(new Event('grozia:notifications'));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the alert.');
    }
  }, [id]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    load();
  }, [load]);

  const done = async (msg: string) => {
    setDecision(null);
    show('success', msg);
    await load();
    window.dispatchEvent(new Event('grozia:notifications'));
  };

  return (
    <div className="space-y-5">
      <Link href="/alerts" className={`inline-flex items-center gap-1.5 py-1 text-sm font-semibold text-[#17261F]/70 hover:text-[#17261F] ${FOCUS}`}><ArrowLeft size={16} /> All alerts</Link>
      <Notice notice={notice} />
      {error && <ErrorBox message={error} onRetry={load} />}
      {!alert ? <Skeleton rows={3} /> : (
        <>
          <section className={`${CARD} p-5`}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-xs font-semibold uppercase tracking-wider text-[#17261F]/50">Alert #{alert.id}{alert.rule && ` · rule “${alert.rule.name}”`}</p>
                <h2 className="font-display mt-1 text-2xl font-bold">{alert.title}</h2>
                {alert.message && <p className="mt-1 text-sm text-[#17261F]/70">{alert.message}</p>}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <PriorityBadge priority={alert.priority as Priority} />
                {req ? <StatusBadge status={req.status} /> : <span className="text-sm">{ALERT_STATUS[alert.status]}</span>}
              </div>
            </div>
            <p className="mt-3 text-xs text-[#17261F]/55">
              Raised {dateTime(alert.created_at)}{alert.resolved_at && ` · resolved ${dateTime(alert.resolved_at)}`} · Sent to{' '}
              {alert.recipients.map(r => `${r.email} (${r.role}${r.read ? ', read' : ''})`).join(', ')}
            </p>

            {req?.can && (req.can.decide || req.can.request_info) && (
              <div className="mt-4 flex flex-wrap gap-2 border-t border-[#17261F]/10 pt-4">
                {req.can.decide && <button onClick={() => setDecision('approve')} className={`${PRIMARY_BTN} bg-[#25673D] text-white hover:bg-[#1F5A34]`}><CheckCircle2 size={18} /> Approve · refund {inr(req.refund_amount)}</button>}
                {req.can.decide && <button onClick={() => setDecision('reject')} className={`${SECONDARY_BTN} border-[#C8321E]/40 text-[#9E2414] hover:bg-[#C8321E]/5`}><XCircle size={18} /> Reject</button>}
                {req.can.request_info && <button onClick={() => setDecision('request-info')} className={SECONDARY_BTN}><MessageCircleQuestion size={18} /> Request more information</button>}
              </div>
            )}
            {req && !req.can?.decide && req.status === 'pending_approval' && (
              <p className="mt-4 border-t border-[#17261F]/10 pt-4 text-sm text-[#17261F]/65">You submitted this request, so someone else must approve it.</p>
            )}
            {req?.status === 'awaiting_information' && (
              <p className="mt-4 border-t border-[#17261F]/10 pt-4 text-sm text-[#6B3A0A]">Waiting for the cashier to reply. You can still approve or reject now.</p>
            )}
            {req?.status === 'cancelled' && req.cancellation && (
              <p className="mt-4 border-t border-[#17261F]/10 pt-4 text-sm text-[#17261F]/75">
                Cancelled by {req.cancellation.by}: {req.cancellation.reason}. No refund was paid and stock did not change.
              </p>
            )}
            {req?.can?.cancel && (
              <div className="mt-3"><CancelReturn r={req} onDone={() => done('Return cancelled. No refund was paid and stock did not change.')} /></div>
            )}
          </section>

          {req?.can?.complete && <CompleteBox r={req} onDone={() => done('Refund recorded. The return is complete and counted in the accounts.')} />}
          {req && <ReturnDetails r={req} />}
          {req && <Panel title="Action history"><ActionTimeline actions={req.actions ?? []} /></Panel>}
        </>
      )}

      {decision && req && <DecisionModal kind={decision} req={req} onClose={() => setDecision(null)} onDone={done} onConflict={async (m) => { setDecision(null); show('error', m); await load(); }} />}
    </div>
  );
}

function DecisionModal({ kind, req, onClose, onDone, onConflict }: {
  kind: Decision; req: ReturnRequest; onClose: () => void; onDone: (msg: string) => void; onConflict: (msg: string) => void;
}) {
  const d = DECISION[kind];
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const go = async () => {
    const t = text.trim();
    if (d.required && t.length < 3) return setError('Please write at least 3 characters.');
    setBusy(true);
    const res = await send(`/api/returns/${req.id}/${kind}`, 'POST', kind === 'approve' ? { remarks: t || null } : { text: t });
    setBusy(false);
    if (res.ok) {
      onDone(kind === 'approve' ? `Approved. ${inr(req.refund_amount)} refund is due to the customer; the cashier has been notified.`
           : kind === 'reject' ? 'Rejected. The cashier has been notified.' : 'Question sent to the cashier.');
    } else if (/already|no longer|not pending/i.test(res.error)) {
      onConflict(res.error);
    } else {
      setError(res.error);
    }
  };

  return (
    <Modal title={d.title} onClose={() => !busy && onClose()}
      footer={<>
        <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button onClick={go} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : d.verb}</button>
      </>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p><b>{req.number}</b>: {req.product.requested_quantity} × {req.product.name}, refund <b className="tabular-nums">{inr(req.refund_amount)}</b>, bill {req.bill.number}.</p>
        <p className="text-[#17261F]/65">{d.help}</p>
        <label htmlFor="decision-text" className="block font-semibold">{d.label}</label>
        <textarea id="decision-text" autoFocus rows={3} maxLength={kind === 'approve' ? 500 : 1000} value={text} onChange={e => setText(e.target.value)} className={INPUT} />
        {error && <p role="alert" className="text-red-800">{error}</p>}
      </div>
    </Modal>
  );
}
