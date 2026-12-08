'use client';

import { useCallback, useEffect, useState } from 'react';
import { FileDown, Search } from 'lucide-react';
import { getJSON, inr } from '@/lib/billing';
import { todayIST } from '@/lib/customers';
import { download } from '@/lib/accounts';
import { FOCUS, INPUT, SECONDARY_BTN } from '@/components/billing';
import { CustomerProfileModal } from '@/components/customers';

type Bucket = { key: string; label: string };
type Row = { customer: { id: number; name: string; phone: string | null }; credit_limit: number; total: number } & Record<string, unknown>;
type Data = { as_of: string; buckets: Bucket[]; rows: Row[]; totals: Record<string, number> };

/** Who owes the shop money on account, aged by due date (from bills sold on credit and the receipts against them). */
export default function ReceivablesPage() {
  const [asOf, setAsOf] = useState(todayIST());
  const [search, setSearch] = useState('');
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState('');
  const [openId, setOpenId] = useState<number | null>(null);
  const q = `as_of=${asOf}&search=${encodeURIComponent(search.trim())}`;

  const load = useCallback(async () => {
    try {
      setError('');
      setData(await getJSON<Data>(`/api/receivables?${q}`));
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load receivables.'); }
  }, [q]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    load();
  }, [load]);

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-end gap-3 rounded-xl border border-ink/8 bg-surface p-4 shadow-[var(--shadow-card)]">
        <div><label htmlFor="rcv-asof" className="mb-1 block text-sm font-semibold">As of</label>
          <input id="rcv-asof" type="date" value={asOf} max={todayIST()} onChange={e => setAsOf(e.target.value)} className={`${INPUT} py-2`} /></div>
        <div className="min-w-56 flex-1"><label htmlFor="rcv-search" className="mb-1 block text-sm font-semibold">Customer</label>
          <div className="relative"><Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
            <input id="rcv-search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Name or mobile" className={`${INPUT} py-2 pl-9`} /></div></div>
        <button onClick={() => download(`/api/receivables?${q}&format=csv`, 'receivables.csv').catch(e => setError(e instanceof Error ? e.message : 'Could not create the file.'))}
          className={`${SECONDARY_BTN} px-3 py-2 text-sm`}><FileDown size={15} /> Export CSV</button>
      </div>
      {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      {!data && !error && <p className="py-8 text-center text-sm text-ink/60" aria-busy="true">Loading receivables…</p>}
      {data && (data.rows.length === 0 ? (
        <p className="rounded-xl border border-ink/10 bg-surface px-4 py-10 text-center text-sm text-ink/60">No customer owes anything on account{search.trim() ? ' for this search' : ''}.</p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-ink/8 bg-surface shadow-[var(--shadow-card)]">
          <table className="w-full min-w-[860px] text-left text-sm tabular-nums">
            <thead><tr className="border-b border-ink/15 text-xs text-ink/60">
              <th className="px-4 py-2.5 font-medium">Customer</th><th className="px-4 py-2.5 text-right font-medium">Credit limit</th>
              {data.buckets.map(b => <th key={b.key} className="px-4 py-2.5 text-right font-medium">{b.label}</th>)}
              <th className="px-4 py-2.5 text-right font-medium">Total owed</th>
            </tr></thead>
            <tbody>
              {data.rows.map(r => (
                <tr key={r.customer.id} className="border-b border-ink/10">
                  <td className="px-4 py-2.5"><button onClick={() => setOpenId(r.customer.id)} className={`font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{r.customer.name}</button>
                    {r.customer.phone && <span className="block text-xs text-ink/55">{r.customer.phone}</span>}</td>
                  <td className="px-4 py-2.5 text-right">{inr(r.credit_limit)}</td>
                  {data.buckets.map(b => <td key={b.key} className={`px-4 py-2.5 text-right ${b.key !== 'not_due' && Number(r[b.key]) > 0 ? 'font-semibold text-danger-strong' : ''}`}>{Number(r[b.key]) ? inr(Number(r[b.key])) : '–'}</td>)}
                  <td className="px-4 py-2.5 text-right font-extrabold">{inr(r.total)}</td>
                </tr>
              ))}
              <tr className="bg-mist font-semibold"><td className="px-4 py-2.5">Total</td><td />
                {data.buckets.map(b => <td key={b.key} className="px-4 py-2.5 text-right">{inr(data.totals[b.key] ?? 0)}</td>)}
                <td className="px-4 py-2.5 text-right font-extrabold">{inr(data.totals.total ?? 0)}</td></tr>
            </tbody>
          </table>
        </div>
      ))}
      {openId !== null && <CustomerProfileModal customerId={openId} initialTab="account" onClose={() => setOpenId(null)} onChanged={load} />}
    </section>
  );
}
