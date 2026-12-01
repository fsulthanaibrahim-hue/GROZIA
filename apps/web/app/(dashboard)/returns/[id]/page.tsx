'use client';

import { Suspense, useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams, useSearchParams } from 'next/navigation';
import { ArrowLeft, MessageCircleReply, CheckCircle2 } from 'lucide-react';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { ReturnRequest } from '@/lib/returns';
import { FOCUS, INPUT, PRIMARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { ActionTimeline, CancelReturn, CompleteBox, ReturnDetails, StatusBadge } from '@/components/returns';
import { CARD, ErrorBox, Panel, Skeleton } from '@/components/accounts-ui';
import { ReturnCustomerPanel } from '@/components/customers';

export default function ReturnDetailPage() {
  return <Suspense fallback={<Skeleton rows={3} />}><ReturnDetail /></Suspense>;
}

function ReturnDetail() {
  const { id } = useParams<{ id: string }>();
  const submitted = useSearchParams().get('submitted') === '1';
  const { notice, show } = useNotice();
  const [r, setR] = useState<ReturnRequest | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const d = await getJSON<ReturnRequest>(`/api/returns/${id}`);
      if (d) { setR(d); setError(''); }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load the request.');
    }
  }, [id]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    load();
  }, [load]);

  return (
    <div className="min-h-full bg-[#EAEFE7] text-[#17261F]" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-5xl space-y-5 px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <Link href="/returns" className={`inline-flex items-center gap-1.5 py-1 text-sm font-semibold text-[#17261F]/70 hover:text-[#17261F] ${FOCUS}`}><ArrowLeft size={16} /> My return requests</Link>
        {submitted && !notice && r?.status === 'pending_approval' && (
          <p role="status" className="flex items-center gap-2 rounded-lg border border-[#3E8E5A]/30 bg-[#3E8E5A]/10 px-4 py-2.5 text-sm text-[#1F5A34]">
            <CheckCircle2 size={18} /> Request submitted. The Manager and Owner have been alerted.
          </p>
        )}
        <Notice notice={notice} />
        {error && <ErrorBox message={error} onRetry={load} />}
        {!r ? <Skeleton rows={3} /> : (
          <>
            <header className="flex flex-wrap items-center justify-between gap-3">
              <h1 className="font-display text-3xl font-extrabold tracking-tight">{r.number}</h1>
              <div className="flex flex-wrap items-center gap-3">
                <StatusBadge status={r.status} />
                {r.can?.cancel && <CancelReturn r={r} onDone={async () => { show('success', 'Return cancelled. No refund was paid and stock did not change.'); await load(); }} />}
              </div>
            </header>
            {r.status === 'cancelled' && r.cancellation && (
              <p className="rounded-lg border border-[#17261F]/15 bg-white px-4 py-3 text-sm text-[#17261F]/80">
                <b>Cancelled by {r.cancellation.by}</b> on {dateTime(r.cancellation.at)}: {r.cancellation.reason}. No refund was paid and stock did not change.
              </p>
            )}
            {r.status === 'completed' && (
              <p className="text-xs text-[#17261F]/60">This return is complete: the refund was paid, so it cannot be cancelled.</p>
            )}
            {r.status === 'rejected' && r.decision && (
              <p className="rounded-lg border border-[#C8321E]/30 bg-[#C8321E]/8 px-4 py-3 text-sm text-[#7A1C10]"><b>Rejected by {r.decision.by}:</b> {r.decision.remarks}</p>
            )}
            {r.status === 'approved' && (
              <p className="rounded-lg border border-[#2a78d6]/30 bg-[#2a78d6]/8 px-4 py-3 text-sm text-[#1c4f8f]">
                <b>Approved by {r.decision?.by}.</b> Give the customer {inr(r.refund_amount)}, then record it below.{r.decision?.remarks && ` Note: ${r.decision.remarks}`}
              </p>
            )}
            {r.can?.respond && <RespondBox r={r} onDone={async () => { show('success', 'Reply sent. The request is back with the Manager and Owner.'); await load(); }} />}
            {r.can?.complete && <CompleteBox r={r} onDone={async () => { show('success', 'Refund recorded. The return is complete.'); await load(); }} />}
            <ReturnDetails r={r} customerPanel={r.can?.edit_customer ? (
              <ReturnCustomerPanel billId={r.bill.id} customer={r.customer} canEdit
                onChange={c => setR(prev => (prev ? { ...prev, customer: c } : prev))} />
            ) : undefined} />
            <Panel title="Response history"><ActionTimeline actions={r.actions ?? []} /></Panel>
          </>
        )}
      </div>
    </div>
  );
}

function RespondBox({ r, onDone }: { r: ReturnRequest; onDone: () => void }) {
  const [text, setText] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const question = [...(r.actions ?? [])].reverse().find(a => a.action_type === 'info_requested');
  const go = async () => {
    if (text.trim().length < 3) return setError('Write your reply (at least 3 characters).');
    setBusy(true);
    const res = await send(`/api/returns/${r.id}/respond`, 'POST', { text: text.trim() });
    setBusy(false);
    if (res.ok) onDone(); else setError(res.error);
  };
  return (
    <section className={`${CARD} border-l-4 border-l-[#D9822B] p-5`}>
      <h2 className="font-display flex items-center gap-2 text-lg font-semibold"><MessageCircleReply size={18} /> More information requested</h2>
      {question && <p className="mt-2 rounded-md bg-[#F6F9F4] px-3 py-2 text-sm"><b>{question.by}:</b> {question.remarks}</p>}
      <label htmlFor="reply" className="mb-1.5 mt-3 block text-sm font-semibold">Your reply</label>
      <textarea id="reply" rows={3} maxLength={1000} value={text} onChange={e => setText(e.target.value)} className={INPUT} />
      {error && <p role="alert" className="mt-2 text-sm text-red-800">{error}</p>}
      <button onClick={go} disabled={busy} className={`mt-3 ${PRIMARY_BTN}`}>{busy ? 'Sending…' : 'Send reply'}</button>
    </section>
  );
}
