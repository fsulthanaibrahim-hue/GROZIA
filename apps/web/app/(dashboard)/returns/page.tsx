'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Plus, Undo2, ChevronRight, CheckCircle2 } from 'lucide-react';
import { dateTime, inr } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { RETURN_STATUS, ReturnRequest, ReturnStatus, conditionLabel } from '@/lib/returns';
import { FOCUS, PRIMARY_BTN } from '@/components/billing';
import { StatusBadge } from '@/components/returns';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { HeadingIcon, EmptyState } from '@/components/ui';

export default function MyReturnsPage() {
  const [status, setStatus] = useState<ReturnStatus | ''>('');
  const submitted = Number(useSearchParams().get('submitted') ?? 0); // after a multi-product request
  const list = usePagedList<ReturnRequest>(status, (page, size) =>
    `/api/returns?scope=mine&page=${page}&page_size=${size}${status ? `&status=${status}` : ''}`);
  const rows = list.items;
  const error = list.error;

  return (
    <div className="min-h-full bg-canvas text-ink" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-5xl px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
              <HeadingIcon icon={Undo2} /> My return requests
            </h1>
            <p className="mt-1 text-sm text-ink/65">Returns are approved by the Manager or Owner. While a request waits for their decision, open it to cancel it if the customer changes their mind.</p>
          </div>
          <Link href="/returns/new" className={PRIMARY_BTN}><Plus size={18} /> New return request</Link>
        </header>

        <div role="group" aria-label="Filter by status" className="mb-4 flex flex-wrap gap-2">
          {([['', 'All'], ...Object.entries(RETURN_STATUS).map(([k, v]) => [k, v.label])] as [string, string][]).map(([k, label]) => (
            <button key={k} aria-pressed={status === k} onClick={() => setStatus(k as ReturnStatus | '')}
              className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${status === k ? 'border-primary bg-primary text-on-primary' : 'border-ink/15 bg-surface text-ink/75 hover:border-ink/35'}`}>
              {label}
            </button>
          ))}
        </div>

        {submitted > 0 && (
          <p role="status" className="mb-4 flex items-center gap-2 rounded-lg bg-success-soft px-4 py-3 text-sm font-semibold text-success-strong">
            <CheckCircle2 size={18} /> {submitted} return requests submitted, one per product. The Manager and Owner have been alerted.
          </p>
        )}
        {error && <ErrorBox message={error} />}
        {rows === null ? <Skeleton rows={3} h="h-16" /> : rows.length === 0 ? (
          <div className={CARD}>
            <EmptyState icon={Undo2} title={status ? 'No requests with this status' : 'No return requests yet'}
              text="When a customer brings something back, start a request from their bill." />
          </div>
        ) : (
          <ul className={`${CARD} divide-y divide-ink/8 overflow-hidden`}>
            {rows.map(r => (
              <li key={r.id}>
                <Link href={`/returns/${r.id}`} className={`flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3.5 hover:bg-mist ${FOCUS}`}>
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold">{r.number} · {r.product.requested_quantity} × {r.product.name}</p>
                    <p className="text-xs text-ink/60">Bill {r.bill.number} · {r.customer?.name ? `${r.customer.name} · ` : ''}{dateTime(r.created_at)} · {r.reason_label} · {conditionLabel(r.item_condition)}</p>
                    {r.status === 'awaiting_information' && <p className="mt-0.5 text-xs font-semibold text-warn-strong">The manager needs more information — open to reply</p>}
                    {r.status === 'rejected' && r.decision?.remarks && <p className="mt-0.5 text-xs text-danger-strong">Rejected: {r.decision.remarks}</p>}
                    {r.status === 'approved' && <p className="mt-0.5 text-xs font-semibold text-info-strong">Approved{r.decision?.by ? ` by ${r.decision.by}` : ''}: pay the refund to the customer</p>}
                    {r.status === 'completed' && r.refund && <p className="mt-0.5 text-xs text-success-strong">Refunded by {r.refund.method}{r.refund.at ? ` on ${dateTime(r.refund.at)}` : ''}</p>}
                    {r.status === 'cancelled' && r.cancellation?.reason && <p className="mt-0.5 text-xs text-ink/60">Cancelled: {r.cancellation.reason}</p>}
                  </div>
                  <span className="font-display tabular-nums">{inr(r.refund_amount)}</span>
                  <StatusBadge status={r.status} />
                  <ChevronRight size={16} className="text-ink/40" />
                </Link>
              </li>
            ))}
          </ul>
        )}
        {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Requests" />}
      </div>
    </div>
  );
}
