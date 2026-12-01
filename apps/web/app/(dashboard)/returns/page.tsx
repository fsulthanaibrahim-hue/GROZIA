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
    <div className="min-h-full bg-[#EAEFE7] text-[#17261F]" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-5xl px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
              <HeadingIcon icon={Undo2} /> My return requests
            </h1>
            <p className="mt-1 text-sm text-[#17261F]/65">Returns are approved by the Manager or Owner. While a request waits for their decision, open it to cancel it if the customer changes their mind.</p>
          </div>
          <Link href="/returns/new" className={PRIMARY_BTN}><Plus size={18} /> New return request</Link>
        </header>

        <div role="group" aria-label="Filter by status" className="mb-4 flex flex-wrap gap-2">
          {([['', 'All'], ...Object.entries(RETURN_STATUS).map(([k, v]) => [k, v.label])] as [string, string][]).map(([k, label]) => (
            <button key={k} aria-pressed={status === k} onClick={() => setStatus(k as ReturnStatus | '')}
              className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${status === k ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/15 bg-white text-[#17261F]/75 hover:border-[#17261F]/35'}`}>
              {label}
            </button>
          ))}
        </div>

        {submitted > 0 && (
          <p role="status" className="mb-4 flex items-center gap-2 rounded-lg bg-[#E3F2E8] px-4 py-3 text-sm font-semibold text-[#1F5A34]">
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
          <ul className={`${CARD} divide-y divide-[#17261F]/8 overflow-hidden`}>
            {rows.map(r => (
              <li key={r.id}>
                <Link href={`/returns/${r.id}`} className={`flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3.5 hover:bg-[#F6F9F4] ${FOCUS}`}>
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold">{r.number} · {r.product.requested_quantity} × {r.product.name}</p>
                    <p className="text-xs text-[#17261F]/60">Bill {r.bill.number} · {r.customer?.name ? `${r.customer.name} · ` : ''}{dateTime(r.created_at)} · {r.reason_label} · {conditionLabel(r.item_condition)}</p>
                    {r.status === 'awaiting_information' && <p className="mt-0.5 text-xs font-semibold text-[#6B3A0A]">The manager needs more information — open to reply</p>}
                    {r.status === 'rejected' && r.decision?.remarks && <p className="mt-0.5 text-xs text-[#9E2414]">Rejected: {r.decision.remarks}</p>}
                    {r.status === 'approved' && <p className="mt-0.5 text-xs font-semibold text-[#1c4f8f]">Approved{r.decision?.by ? ` by ${r.decision.by}` : ''}: pay the refund to the customer</p>}
                    {r.status === 'completed' && r.refund && <p className="mt-0.5 text-xs text-[#1F5A34]">Refunded by {r.refund.method}{r.refund.at ? ` on ${dateTime(r.refund.at)}` : ''}</p>}
                    {r.status === 'cancelled' && r.cancellation?.reason && <p className="mt-0.5 text-xs text-[#17261F]/60">Cancelled: {r.cancellation.reason}</p>}
                  </div>
                  <span className="font-display tabular-nums">{inr(r.refund_amount)}</span>
                  <StatusBadge status={r.status} />
                  <ChevronRight size={16} className="text-[#17261F]/40" />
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
