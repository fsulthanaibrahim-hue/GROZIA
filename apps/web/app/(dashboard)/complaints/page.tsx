'use client';

import { useState } from 'react';
import { MessageSquare, AlertCircle, CheckCircle2, Plus, Search, Reply, RotateCcw, Trash2 } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { dateTime, errorMessage } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { Modal, FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';

type Status = 'open' | 'replied' | 'resolved';
type Complaint = { id: number; customer: string; issue: string; category: string; status: Status; created_at: string | null };

const CATEGORY_LABEL: Record<string, string> = {
  availability: 'Out of stock',
  quality: 'Quality',
  price: 'Price',
  service: 'Service',
  other: 'Other',
};
const STATUS_STYLE: Record<Status, { bar: string; badge: string; label: string }> = {
  open: { bar: 'border-l-[#C8321E]', badge: 'bg-[#C8321E]/10 text-[#9E2414]', label: 'Open' },
  replied: { bar: 'border-l-[#D9822B]', badge: 'bg-[#D9822B]/15 text-[#7A4510]', label: 'Replied' },
  resolved: { bar: 'border-l-[#3E8E5A]', badge: 'bg-[#3E8E5A]/12 text-[#25673D]', label: 'Resolved' },
};

export default function ComplaintsPage() {
  const user = useCurrentUser();
  const canManage = user?.role !== 'Cashier';
  const isOwner = user?.role === 'Owner';
  const { notice, show } = useNotice();

  const [filter, setFilter] = useState<'all' | Status>('all');
  const [query, setQuery] = useState('');
  const [logging, setLogging] = useState(false);
  const [deleting, setDeleting] = useState<Complaint | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  // Status filter, search and paging run on the server; the counts always cover every complaint.
  const term = useDebounced(query.trim());
  const list = usePagedList<Complaint, { counts: Record<'all' | Status, number> }>(`${filter}|${term}`, (page, size) => {
    const p = new URLSearchParams({ search: term, page: String(page), page_size: String(size) });
    if (filter !== 'all') p.set('status', filter);
    return `/api/complaints?${p}`;
  });
  const complaints = list.items;
  const visible = complaints ?? [];
  const counts = list.data?.counts ?? { all: 0, open: 0, replied: 0, resolved: 0 };
  const load = async () => list.reload();

  const setStatus = async (c: Complaint, status: Status) => {
    setBusyId(c.id);
    try {
      const res = await fetch(`/api/complaints/${c.id}`, {
        method: 'PATCH',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status }),
      });
      if (res.ok) {
        list.reload(); // the complaint may leave the current status filter, and the counts change
        show('success', `Complaint #${c.id} marked ${STATUS_STYLE[status].label.toLowerCase()}.`);
      } else show('error', await errorMessage(res, 'Could not update the complaint.'));
    } catch {
      show('error', 'Could not reach the server.');
    } finally {
      setBusyId(null);
    }
  };

  const remove = async () => {
    if (!deleting) return;
    setBusyId(deleting.id);
    try {
      const res = await fetch(`/api/complaints/${deleting.id}`, { method: 'DELETE', credentials: 'include' });
      if (res.ok) {
        list.reload();
        show('success', `Complaint #${deleting.id} was deleted.`);
      } else show('error', await errorMessage(res, 'Could not delete the complaint.'));
    } catch {
      show('error', 'Could not reach the server.');
    } finally {
      setBusyId(null);
      setDeleting(null);
    }
  };

  const actionBtn = `flex items-center gap-1.5 rounded-md border border-[#17261F]/20 px-2.5 py-1.5 text-xs font-semibold hover:bg-[#EAEFE7] disabled:opacity-50 ${FOCUS}`;

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-3xl">
        <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight sm:text-5xl">
              <MessageSquare className="h-9 w-9 text-[#17261F]/40" strokeWidth={1.75} />
              Complaints
            </h1>
            <p className="mt-2 text-[#17261F]/65">
              {complaints === null
                ? 'Loading…'
                : counts.all === 0
                  ? 'Customer issues you log will be listed here.'
                  : counts.open + counts.replied === 0
                    ? 'All complaints are resolved.'
                    : `${counts.open} open · ${counts.replied} replied · ${counts.resolved} resolved`}
            </p>
          </div>
          <button onClick={() => setLogging(true)} className={PRIMARY_BTN}>
            <Plus size={18} strokeWidth={2.5} /> Log complaint
          </button>
        </header>

        <Notice notice={notice} />

        <div className="mb-4 flex flex-wrap items-center gap-3">
          <div role="tablist" aria-label="Filter by status" className="inline-flex flex-wrap rounded-lg border border-[#17261F]/15 bg-white p-1">
            {(['all', 'open', 'replied', 'resolved'] as const).map(f => (
              <button
                key={f}
                role="tab"
                aria-selected={filter === f}
                onClick={() => setFilter(f)}
                className={`rounded-md px-3 py-1.5 text-sm font-semibold ${FOCUS} ${filter === f ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-[#F6F9F4]'}`}
              >
                {f === 'all' ? 'All' : STATUS_STYLE[f].label} <span className="tabular-nums opacity-70">{counts[f]}</span>
              </button>
            ))}
          </div>
          <label className="flex min-w-[200px] flex-1 items-center gap-2 rounded-lg border border-[#17261F]/15 bg-white px-3 py-2 focus-within:ring-2 focus-within:ring-[#F2B705]">
            <Search size={16} className="text-[#17261F]/45" />
            <span className="sr-only">Search complaints</span>
            <input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Search customer or issue" className="w-full bg-transparent py-1 text-sm outline-none" />
          </label>
        </div>

        {complaints === null ? (
          <div className="space-y-2" aria-busy="true">
            {[0, 1, 2].map(i => <div key={i} className="h-20 animate-pulse rounded-lg bg-white/70" />)}
          </div>
        ) : visible.length === 0 ? (
          <div className="rounded-lg border border-[#17261F]/15 bg-white px-4 py-14 text-center">
            <p className="font-display text-xl font-semibold">{counts.all === 0 ? 'No complaints logged' : 'No complaints match'}</p>
            <p className="mt-1 text-sm text-[#17261F]/60">
              {counts.all === 0 ? 'When a customer reports a problem, log it here to track it.' : 'Try another status or search.'}
            </p>
          </div>
        ) : (
          <ul className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
            {visible.map(c => {
              const st = STATUS_STYLE[c.status] ?? STATUS_STYLE.open;
              const busy = busyId === c.id;
              return (
                <li key={c.id} className={`flex items-start gap-4 border-b border-l-4 border-[#17261F]/10 py-5 pl-4 pr-5 last:border-b-0 sm:pl-5 ${st.bar}`}>
                  <div className="mt-0.5 shrink-0">
                    {c.status === 'resolved' ? <CheckCircle2 className="text-[#3E8E5A]" size={22} /> : <AlertCircle className={c.status === 'open' ? 'text-[#C8321E]' : 'text-[#D9822B]'} size={22} />}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1.5">
                      <h3 className="font-display text-lg font-semibold leading-snug">{c.issue}</h3>
                      <span className={`shrink-0 rounded px-2.5 py-1 text-xs font-semibold ${st.badge}`}>{st.label}</span>
                    </div>
                    <p className="mt-1 text-sm text-[#17261F]/65">
                      #{c.id} · {CATEGORY_LABEL[c.category] ?? c.category} · reported by <span className="font-semibold text-[#17261F]">{c.customer}</span>
                      {c.created_at && <> · {dateTime(c.created_at)}</>}
                    </p>
                    {(canManage || isOwner) && (
                      <div className="mt-3 flex flex-wrap gap-2">
                        {canManage && c.status === 'open' && (
                          <button disabled={busy} onClick={() => setStatus(c, 'replied')} className={actionBtn}><Reply size={14} /> Mark replied</button>
                        )}
                        {canManage && c.status !== 'resolved' && (
                          <button disabled={busy} onClick={() => setStatus(c, 'resolved')} className={actionBtn}><CheckCircle2 size={14} /> Resolve</button>
                        )}
                        {canManage && c.status === 'resolved' && (
                          <button disabled={busy} onClick={() => setStatus(c, 'open')} className={actionBtn}><RotateCcw size={14} /> Reopen</button>
                        )}
                        {isOwner && (
                          <button disabled={busy} onClick={() => setDeleting(c)} className={`${actionBtn} hover:bg-red-50 hover:text-[#C8321E]`}><Trash2 size={14} /> Delete</button>
                        )}
                      </div>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {list.error && <p role="alert" className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{list.error}</p>}
        {list.data && list.data.total > 0 && (
          <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Complaints" />
        )}
      </div>

      {logging && (
        <LogComplaintForm
          onClose={() => setLogging(false)}
          onSaved={async () => {
            setLogging(false);
            show('success', 'Complaint logged.');
            await load();
          }}
        />
      )}

      {deleting && (
        <Modal
          title="Delete complaint?"
          onClose={() => busyId === null && setDeleting(null)}
          footer={
            <>
              <button onClick={() => setDeleting(null)} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
              <button onClick={remove} disabled={busyId !== null} className={`flex-1 rounded-md bg-[#C8321E] px-4 py-2.5 font-semibold text-white hover:bg-[#A72816] disabled:opacity-50 ${FOCUS}`}>Delete</button>
            </>
          }
        >
          <p className="px-6 py-5 text-[#17261F]/80">
            Permanently delete complaint #{deleting.id} from <b>{deleting.customer}</b>? Consider resolving it instead to keep the record.
          </p>
        </Modal>
      )}
    </div>
  );
}

function LogComplaintForm({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const [customerName, setCustomerName] = useState('');
  const [issue, setIssue] = useState('');
  const [category, setCategory] = useState('quality');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setSaving(true);
    try {
      const res = await fetch('/api/complaints', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ customer_name: customerName.trim(), description: issue.trim(), category, product_id: null }),
      });
      if (res.ok) onSaved();
      else if (res.status === 403) setError('You do not have permission to log complaints.');
      else if (res.status === 422) setError('Please enter the customer name and what went wrong.');
      else setError(await errorMessage(res, 'Could not save the complaint. Try again.'));
    } catch {
      setError('Could not reach the server.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title="Log complaint" onClose={() => !saving && onClose()}>
      <form onSubmit={submit} className="space-y-4 p-6">
        <div>
          <label htmlFor="c-name" className="mb-1.5 block text-sm font-semibold">Customer name</label>
          <input id="c-name" required maxLength={200} value={customerName} onChange={e => setCustomerName(e.target.value)} className={INPUT} autoFocus />
        </div>
        <div>
          <label htmlFor="c-issue" className="mb-1.5 block text-sm font-semibold">What went wrong?</label>
          <textarea id="c-issue" required maxLength={1000} rows={3} value={issue} onChange={e => setIssue(e.target.value)} className={INPUT} />
        </div>
        <div>
          <label htmlFor="c-cat" className="mb-1.5 block text-sm font-semibold">Type of issue</label>
          <select id="c-cat" value={category} onChange={e => setCategory(e.target.value)} className={INPUT}>
            {Object.entries(CATEGORY_LABEL).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </div>
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Save complaint'}</button>
      </form>
    </Modal>
  );
}
