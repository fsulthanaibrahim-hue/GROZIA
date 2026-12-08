'use client';

import { EmptyState } from '@/components/ui';
import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { CheckCheck, Search, BellOff, RefreshCw } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { ALERT_STATUS, AlertRow, EXPIRY_LEVEL, ExpiryLevel, PRIORITY, Priority, RETURN_STATUS, daysText } from '@/lib/returns';
import { inr } from '@/lib/billing';
import { useCurrentUser } from '@/lib/user-context';
import { FOCUS, SECONDARY_BTN } from '@/components/billing';
import { PriorityBadge, StatusBadge } from '@/components/returns';
import { CARD, ErrorBox, SMALL_INPUT, Skeleton, Stat } from '@/components/accounts-ui';

type Summary = { total: number; unread: number; pending_action: number; approved: number; rejected: number; urgent_open: number;
  expiry: { total: number; by_level: Record<ExpiryLevel, number>; by_location: { store: number; godown: number } } };
type Run = { id: number; trigger: 'beat' | 'manual' | 'worker'; status: string; started_at: string; finished_at: string | null; error: string | null;
  result: { batches_checked: number; alerts_created: number; date: string } | null };
type ScanStatus = { timezone: string; daily_at: string; testing_interval_seconds: number | null; last_scheduled_run: Run | null; runs: Run[] };
type Filters = { search: string; alert_type: string; priority: string; status: string; unread: boolean; date_from: string; date_to: string; location: string; level: string };
const EMPTY: Filters = { search: '', alert_type: '', priority: '', status: '', unread: false, date_from: '', date_to: '', location: '', level: '' };

// expiry quick filters: [label, location, level]
const EXPIRY_CHIPS: [string, string, string][] = [['All expiry', '', ''], ['Godown', 'godown', ''], ['Store', 'store', ''],
  ['Expiring in 2 days', '', 'expiry_2_days'], ['Expiring tomorrow', '', 'expiry_1_day'], ['Expires today', '', 'expires_today'], ['Already expired', '', 'expired']];

const TYPE_LABEL: Record<string, string> = { return_request: 'Product return', expiry: 'Product expiry' };

export default function AlertsPage() {
  const router = useRouter();
  const [summary, setSummary] = useState<Summary | null>(null);
  const params = useSearchParams();
  // ?alert_type=&status= (e.g. the dashboard's Pending Returns card) opens the list already filtered
  const [f, setF] = useState<Filters>(() => ({ ...EMPTY, alert_type: params.get('alert_type') ?? '', status: params.get('status') ?? '',
    location: params.get('location') ?? '', level: params.get('level') ?? '' }));
  const me = useCurrentUser();
  const canScan = me?.role === 'Owner' || me?.role === 'Store Manager';
  const [term, setTerm] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const t = setTimeout(() => setF(p => (p.search === term.trim() ? p : { ...p, search: term.trim() })), 300);
    return () => clearTimeout(t);
  }, [term]);

  // Search, type, priority, status, date and unread filters are applied by the server before paging.
  const filterKey = JSON.stringify(f);
  const list = usePagedList<AlertRow>(filterKey, (page, size) => {
    const q = new URLSearchParams({ page: String(page), page_size: String(size) });
    Object.entries(f).forEach(([k, v]) => { if (v) q.set(k, String(v)); });
    return `/api/alerts?${q}`;
  });
  const rows = list.items;
  const { reload } = list;

  const loadSummary = useCallback(async (signal?: AbortSignal) => {
    try {
      const s = await getJSON<Summary>('/api/alerts/summary', signal);
      if (s) setSummary(s);
      setError('');
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setError((e as Error).message);
    }
  }, []);
  const load = useCallback(() => { loadSummary(); reload(); }, [loadSummary, reload]);

  useEffect(() => {
    const ctrl = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    loadSummary(ctrl.signal);
    // No timer of its own: refresh when the user acts here, or when the header bell sees the unread count change
    // (a new alert arrived). Keeps the current page and filters.
    const refresh = () => load();
    window.addEventListener('grozia:notifications', refresh);
    window.addEventListener('grozia:notifications-changed', refresh);
    return () => {
      ctrl.abort();
      window.removeEventListener('grozia:notifications', refresh);
      window.removeEventListener('grozia:notifications-changed', refresh);
    };
  }, [load, loadSummary]);

  const markAll = async () => {
    await fetch('/api/alerts/read-all', { method: 'POST', credentials: 'include' });
    window.dispatchEvent(new Event('grozia:notifications'));
  };

  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => setF(p => ({ ...p, [k]: v }));
  const filtered = JSON.stringify({ ...f, search: '' }) !== JSON.stringify({ ...EMPTY }) || term.trim() !== '';

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        {summary ? (<>
          <Stat label="Total alerts" value={summary.total} />
          <Stat label="Unread" value={summary.unread} hint={summary.unread ? 'Not yet opened by you' : 'All caught up'} />
          <Stat label="Pending actions" value={summary.pending_action} hint={summary.urgent_open ? `${summary.urgent_open} high or urgent` : undefined} tone={summary.urgent_open ? 'bad' : undefined} />
          <Stat label="Approved" value={summary.approved} />
          <Stat label="Rejected" value={summary.rejected} />
        </>) : <div className="col-span-full"><Skeleton rows={1} h="h-24" /></div>}
      </div>

      {summary && <ExpiryBar s={summary.expiry} f={f} onPick={(location, level) => setF(p => ({ ...p, alert_type: 'expiry', location, level }))}
        canScan={canScan} onScanned={load} />}

      <section className={CARD}>
        <div className="flex flex-wrap items-end gap-3 border-b border-ink/10 p-4">
          <label className="flex min-w-[220px] flex-1 items-center gap-2 rounded-lg border border-ink/18 px-3 py-2 focus-within:ring-2 focus-within:ring-accent">
            <Search size={16} className="text-ink/45" />
            <span className="sr-only">Search alerts</span>
            <input type="search" value={term} onChange={e => setTerm(e.target.value)} placeholder="Alert ID, bill no., cashier, title" className="w-full bg-transparent py-1 text-sm outline-none" />
          </label>
          <Select label="Type" value={f.alert_type} onChange={v => set('alert_type', v)} options={Object.entries(TYPE_LABEL)} />
          <Select label="Priority" value={f.priority} onChange={v => set('priority', v)} options={Object.entries(PRIORITY).map(([k, p]) => [k, p.label])} />
          <Select label="Status" value={f.status} onChange={v => set('status', v)} options={Object.entries(ALERT_STATUS)} />
          <label className="text-xs font-semibold text-ink/70">From<input type="date" value={f.date_from} onChange={e => set('date_from', e.target.value)} className={`mt-1 block ${SMALL_INPUT}`} /></label>
          <label className="text-xs font-semibold text-ink/70">To<input type="date" value={f.date_to} onChange={e => set('date_to', e.target.value)} className={`mt-1 block ${SMALL_INPUT}`} /></label>
          <label className="flex items-center gap-2 pb-2 text-sm font-semibold">
            <input type="checkbox" checked={f.unread} onChange={e => set('unread', e.target.checked)} className="h-4 w-4 accent-ink" /> Unread only
          </label>
          {filtered && <button onClick={() => { setTerm(''); setF(EMPTY); }} className={`pb-2 text-sm font-semibold text-ink/70 underline ${FOCUS}`}>Clear</button>}
          <button onClick={markAll} disabled={!summary?.unread} className={`ml-auto ${SECONDARY_BTN} px-3 py-2 text-sm`}><CheckCheck size={16} /> Mark all read</button>
        </div>

        {(error || list.error) && <div className="p-4"><ErrorBox message={error || list.error} onRetry={() => load()} /></div>}
        {rows === null ? <div className="p-4"><Skeleton rows={4} h="h-10" /></div> : rows.length === 0 ? (
          <EmptyState icon={BellOff} title={filtered ? 'No alerts match these filters' : 'No alerts yet'}
            text={filtered ? 'Try another status or priority.' : 'Return requests from cashiers and product expiry alerts will appear here.'} />
        ) : f.alert_type === 'expiry' ? <ExpiryTable rows={rows} onOpen={id => router.push(`/alerts/${id}`)} /> : (
          <div className="overflow-x-auto">
            <table className="m-hide-1 m-hide-3 m-hide-4 m-hide-5 m-hide-7 m-hide-9 w-full text-left text-sm sm:min-w-[960px]">
              <thead><tr className="border-b border-ink/10 text-xs text-ink/60">
                {['Alert ID', 'Title', 'Type', 'Cashier', 'Bill no.', 'Priority', 'Created', 'Status', 'Action'].map(h => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}
              </tr></thead>
              <tbody>
                {rows.map(a => (
                  <tr key={a.id} onClick={() => router.push(`/alerts/${a.id}`)}
                    className={`cursor-pointer border-b border-ink/8 last:border-b-0 hover:bg-mist ${a.read ? '' : 'bg-accent/[0.07]'}`}>
                    <td className="px-4 py-3 tabular-nums">
                      <span className="flex items-center gap-2">
                        {!a.read && <span className="h-2 w-2 shrink-0 rounded-full bg-danger" aria-label="Unread" role="img" />}
                        #{a.id}
                      </span>
                    </td>
                    <td className={`max-w-[280px] px-4 py-3 ${a.read ? '' : 'font-semibold'}`}><Link href={`/alerts/${a.id}`} onClick={e => e.stopPropagation()} className={`line-clamp-2 underline-offset-2 hover:underline ${FOCUS}`}>{a.title}</Link>
                      {a.details && <p className="text-xs font-normal text-ink/60">{a.details.quantity} {a.details.unit}(s) · exp {a.details.expires_on}</p>}</td>
                    <td className="px-4 py-3">{TYPE_LABEL[a.alert_type] ?? a.alert_type}</td>
                    <td className="px-4 py-3">{a.cashier ?? a.location ?? '—'}</td>
                    <td className="whitespace-nowrap px-4 py-3 tabular-nums">{a.bill_number ?? '—'}</td>
                    <td className="px-4 py-3"><PriorityBadge priority={a.priority as Priority} /></td>
                    <td className="whitespace-nowrap px-4 py-3 text-ink/75">{dateTime(a.created_at)}</td>
                    <td className="px-4 py-3">
                      {a.request_status && RETURN_STATUS[a.request_status] ? <StatusBadge status={a.request_status} />
                        : a.alert_level ? <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${EXPIRY_LEVEL[a.alert_level].cls}`}>{EXPIRY_LEVEL[a.alert_level].label}</span> : ALERT_STATUS[a.status]}
                    </td>
                    <td className="px-4 py-3">
                      <Link href={`/alerts/${a.id}`} onClick={e => e.stopPropagation()} className={`inline-block py-1 font-semibold text-ink underline-offset-2 hover:underline ${FOCUS}`}>
                        {a.status === 'resolved' ? 'View' : 'Review'}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {list.data && (
          <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Alerts" />
        )}
      </section>
    </div>
  );
}

function Select({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <label className="text-xs font-semibold text-ink/70">{label}
      <select value={value} onChange={e => onChange(e.target.value)} className={`mt-1 block ${SMALL_INPUT}`}>
        <option value="">All</option>
        {options.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
    </label>
  );
}

function ExpiryBar({ s, f, onPick, canScan, onScanned }: {
  s: Summary['expiry']; f: Filters; onPick: (location: string, level: string) => void; canScan: boolean; onScanned: () => void;
}) {
  const [status, setStatus] = useState<ScanStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const loadStatus = useCallback(async () => { if (canScan) setStatus(await getJSON<ScanStatus>('/api/alerts/expiry-scan').catch(() => null)); }, [canScan]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    loadStatus();
  }, [loadStatus]);
  const scan = async () => {
    setBusy(true);
    setMsg('');
    const r = await fetch('/api/alerts/expiry-scan', { method: 'POST', credentials: 'include' });
    const d = await r.json().catch(() => null);
    setBusy(false);
    setMsg(r.ok && d ? `Checked ${d.batches_checked} batch(es) close to expiry: ${d.alerts_created} new alert(s).` : (d?.detail ?? 'The scan failed.'));
    loadStatus();
    onScanned();
    window.dispatchEvent(new Event('grozia:notifications'));
  };
  const count = (location: string, level: string) => (level ? s.by_level[level as ExpiryLevel] : location ? s.by_location[location as 'store' | 'godown'] : s.total);
  const last = status?.last_scheduled_run;
  return (
    <section className={`${CARD} space-y-3 p-4`} aria-label="Product expiry">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-sm font-bold">Product expiry <span className="font-normal text-ink/60">({s.total} open)</span></h2>
        {EXPIRY_CHIPS.map(([label, location, level]) => {
          const on = f.alert_type === 'expiry' && f.location === location && f.level === level;
          return (
            <button key={label} aria-pressed={on} onClick={() => onPick(location, level)}
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${FOCUS} ${on ? 'border-primary bg-primary text-on-primary' : 'border-ink/15 bg-surface text-ink/75'}`}>
              {label} <span className="tabular-nums opacity-70">{count(location, level)}</span></button>
          );
        })}
      </div>
      {canScan && (
        <div className="flex flex-wrap items-center gap-3 text-xs text-ink/65">
          <span>Checked automatically every day at {status?.daily_at ?? '…'} ({status?.timezone ?? 'Asia/Kolkata'}){status?.testing_interval_seconds ? ` — TEST MODE: every ${status.testing_interval_seconds} s` : ''}.
            {' '}Last scheduled run: {last ? `${dateTime(last.started_at)}, ${last.status}${last.result ? `, ${last.result.alerts_created} new` : ''}` : 'none yet (is the Celery worker and beat running?)'}</span>
          <button onClick={scan} disabled={busy} className={`${SECONDARY_BTN} ml-auto px-3 py-1.5 text-xs`}><RefreshCw size={14} className={busy ? 'animate-spin' : ''} /> {busy ? 'Checking…' : 'Check expiry now'}</button>
          {msg && <span role="status" className="w-full text-success-strong">{msg}</span>}
        </div>
      )}
    </section>
  );
}

function ExpiryTable({ rows, onOpen }: { rows: AlertRow[]; onOpen: (id: number) => void }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm sm:min-w-[960px]">
        <thead><tr className="border-b border-ink/10 text-xs text-ink/60">
          {['Product', 'Batch', 'Location', 'Quantity', 'Expiry date', 'Alert', 'Value at cost', 'Status'].map(h => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}
        </tr></thead>
        <tbody>{rows.map(a => {
          const d = a.details;
          return (
            <tr key={a.id} onClick={() => onOpen(a.id)} className={`cursor-pointer border-b border-ink/8 last:border-b-0 hover:bg-mist ${a.read ? '' : 'bg-accent/[0.07]'}`}>
              <td className={`px-4 py-3 ${a.read ? '' : 'font-semibold'}`}>
                <span className="flex items-center gap-2">{!a.read && <span className="h-2 w-2 shrink-0 rounded-full bg-danger" aria-label="Unread" role="img" />}
                  {d && a.link ? <Link href={a.link} onClick={e => e.stopPropagation()} className={`underline-offset-2 hover:underline ${FOCUS}`}>{d.product_name}</Link> : a.title}</span></td>
              <td className="px-4 py-3">{d?.batch_number ?? '—'}</td>
              <td className="px-4 py-3">{a.location ?? '—'}</td>
              <td className="px-4 py-3 tabular-nums">{d ? `${d.quantity} ${d.unit}(s)` : '—'}</td>
              <td className="whitespace-nowrap px-4 py-3">{d ? <>{d.expires_on} <span className="text-xs text-ink/55">({daysText(d.days_remaining)})</span></> : '—'}</td>
              <td className="px-4 py-3">{a.alert_level && <span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${EXPIRY_LEVEL[a.alert_level].cls}`}>{EXPIRY_LEVEL[a.alert_level].label}</span>}</td>
              <td className="px-4 py-3 tabular-nums">{d?.stock_value != null ? inr(d.stock_value) : <span className="text-xs font-semibold text-warn-strong">Missing cost</span>}</td>
              <td className="px-4 py-3 text-xs">{a.status === 'resolved' ? (a.resolution === 'superseded' ? 'Replaced by a newer alert' : a.resolution === 'stock_cleared' ? 'Stock gone' : 'Closed') : a.read ? 'Open · read' : 'Open · unread'}</td>
            </tr>
          );
        })}</tbody>
      </table>
    </div>
  );
}
