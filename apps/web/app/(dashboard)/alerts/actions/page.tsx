'use client';

import { useState } from 'react';
import Link from 'next/link';
import { dateTime } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { ACTION_LABEL, RETURN_STATUS, ReturnAction, ReturnStatus } from '@/lib/returns';
import { FOCUS } from '@/components/billing';
import { CARD, ErrorBox, SMALL_INPUT, Skeleton } from '@/components/accounts-ui';

type Row = Omit<ReturnAction, 'alert_id'> & { alert_id: number | null; return_request_id: number; return_number: string };

const statusLabel = (s: string | null) => (s ? RETURN_STATUS[s as ReturnStatus]?.label ?? s : '—');

export default function ActionHistoryPage() {
  const [type, setType] = useState('');
  const list = usePagedList<Row>(type, (page, size) =>
    `/api/returns/actions?page=${page}&page_size=${size}${type ? `&action_type=${type}` : ''}`);
  const rows = list.items;
  const error = list.error;

  return (
    <section className={CARD}>
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-[#17261F]/10 p-4">
        <p className="text-sm text-[#17261F]/65">Every decision and reply, newest first. History cannot be edited or deleted.</p>
        <label className="text-xs font-semibold text-[#17261F]/70">Action
          <select value={type} onChange={e => setType(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`}>
            <option value="">All actions</option>
            {Object.entries(ACTION_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
      </div>
      {error && <div className="p-4"><ErrorBox message={error} /></div>}
      {rows === null ? <div className="p-4"><Skeleton rows={4} h="h-10" /></div> : rows.length === 0 ? (
        <p className="px-5 py-14 text-center text-sm text-[#17261F]/60">No actions recorded yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="m-hide-4 m-hide-5 m-hide-6 m-hide-7 w-full text-left text-sm sm:min-w-[900px]">
            <thead><tr className="border-b border-[#17261F]/10 text-xs text-[#17261F]/60">
              {['When', 'Request', 'Action', 'By', 'Previous status', 'New status', 'Remarks'].map(h => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}
            </tr></thead>
            <tbody>
              {rows.map(a => (
                <tr key={a.id} className="border-b border-[#17261F]/8 align-top last:border-b-0">
                  <td className="whitespace-nowrap px-4 py-3 text-[#17261F]/75">{dateTime(a.at)}</td>
                  <td className="px-4 py-3 tabular-nums">
                    {a.alert_id ? <Link href={`/alerts/${a.alert_id}`} className={`inline-block py-1 font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{a.return_number}</Link> : a.return_number}
                  </td>
                  <td className="px-4 py-3 font-semibold">{ACTION_LABEL[a.action_type] ?? a.action_type}</td>
                  <td className="px-4 py-3">{a.by}<span className="block text-xs text-[#17261F]/55">{a.role}</span></td>
                  <td className="px-4 py-3">{statusLabel(a.previous_status)}</td>
                  <td className="px-4 py-3">{statusLabel(a.new_status)}</td>
                  <td className="max-w-[320px] px-4 py-3 text-[#17261F]/80">{a.remarks ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.data && (
        <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Actions" />
      )}
    </section>
  );
}
