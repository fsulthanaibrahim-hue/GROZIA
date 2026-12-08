'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { Lock, LockOpen, Plus, RotateCcw, Search, Trash2 } from 'lucide-react';
import { getJSON, inr, dateTime } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { JournalEntry, LedgerAccount, SOURCE_LABEL, sourceLink } from '@/lib/ledger';
import { useCurrentUser } from '@/lib/user-context';
import { todayIST } from '@/lib/inventory';
import { Pagination } from '@/components/pagination';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, SMALL_INPUT, Skeleton } from '@/components/accounts-ui';
import { Notice, useNotice } from '@/components/notice';

type Tab = 'journal' | 'accounts' | 'periods' | 'history' | 'check';
const money = (n: number) => (n ? inr(n) : '');

/** Accounts > Ledger: the double-entry books. Every figure comes from posted journal entries (GET /api/ledger/...). */
export default function LedgerPage() {
  const [tab, setTab] = useState<Tab>('journal');
  const { notice, show } = useNotice();
  const tabs: [Tab, string][] = [['journal', 'Journal entries'], ['accounts', 'Chart of accounts'], ['periods', 'Periods'], ['history', 'Older records'], ['check', 'Books vs records']];
  return (
    <div className="space-y-4">
      <Notice notice={notice} />
      <div role="tablist" aria-label="Ledger" className="inline-flex max-w-full flex-wrap gap-0.5 rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]">
        {tabs.map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`rounded-lg px-3.5 py-1.5 text-sm font-semibold transition ${FOCUS} ${tab === k ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`}>{l}</button>
        ))}
      </div>
      {tab === 'journal' && <Journal show={show} />}
      {tab === 'accounts' && <Chart show={show} />}
      {tab === 'periods' && <Periods show={show} />}
      {tab === 'history' && <History show={show} />}
      {tab === 'check' && <Reconciliation />}
    </div>
  );
}

type Show = (kind: 'success' | 'error', text: string) => void;

function Journal({ show }: { show: Show }) {
  const me = useCurrentUser();
  const canWrite = me?.role === 'Owner' || me?.role === 'Accountant';
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [source, setSource] = useState('');
  const [open, setOpen] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const [reversing, setReversing] = useState<JournalEntry | null>(null);
  const list = usePagedList<JournalEntry>(`${search}|${source}`, (page, size) =>
    `/api/ledger/journals?${new URLSearchParams({ page: String(page), page_size: String(size), search, ...(source ? { source_type: source } : {}) })}`);

  return (
    <section className={CARD} aria-label="Journal entries">
      <div className="flex flex-wrap items-center gap-2 border-b border-ink/10 px-4 py-3">
        <label className="relative min-w-[220px] flex-1">
          <span className="sr-only">Search entries</span>
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
          <input value={term} onChange={e => setTerm(e.target.value)} placeholder="JE-000012 or description" className={`${SMALL_INPUT} w-full pl-9`} />
        </label>
        <label className="sr-only" htmlFor="je-source">Source</label>
        <select id="je-source" value={source} onChange={e => setSource(e.target.value)} className={SMALL_INPUT}>
          <option value="">All sources</option>
          {Object.entries(SOURCE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {canWrite && <button onClick={() => setCreating(true)} className={`${PRIMARY_BTN} py-2 text-sm`}><Plus size={16} /> Manual entry</button>}
      </div>
      {list.error && <ErrorBox message={list.error} />}
      {list.items === null ? <div className="p-4"><Skeleton rows={4} h="h-10" /></div> : list.items.length === 0 ? (
        <p className="px-4 py-10 text-center text-sm text-ink/60">No journal entries{search || source ? ' match' : ' yet'}. Sales, refunds, expenses and cash entries are posted automatically.</p>
      ) : (
        <ul className="divide-y divide-ink/8">
          {list.items.map(e => (
            <li key={e.id}>
              <button onClick={() => setOpen(open === e.id ? null : e.id)} aria-expanded={open === e.id}
                className={`flex w-full flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-left hover:bg-mist ${FOCUS}`}>
                <span className="w-24 font-mono text-xs font-semibold">{e.ref}</span>
                <span className="w-24 text-sm tabular-nums text-ink/70">{e.date}</span>
                <span className="min-w-0 flex-1 text-sm">{e.description}
                  {e.is_historical && <span className="ml-2 rounded bg-mist px-1.5 py-0.5 text-[11px] font-semibold text-ink/60">older record</span>}
                  {e.reverses && <span className="ml-2 rounded bg-danger-soft px-1.5 py-0.5 text-[11px] font-semibold text-danger-strong">reverses {e.reverses}</span>}
                  {e.reversed_by && <span className="ml-2 rounded bg-danger-soft px-1.5 py-0.5 text-[11px] font-semibold text-danger-strong">reversed by {e.reversed_by}</span>}
                </span>
                <span className="text-xs text-ink/60">{SOURCE_LABEL[e.source_type] ?? e.source_type}</span>
                <span className="w-28 text-right font-semibold tabular-nums">{inr(e.total)}</span>
              </button>
              {open === e.id && (
                <div className="bg-mist px-4 pb-4">
                  <table className="w-full text-sm">
                    <thead className="text-left text-xs uppercase tracking-wide text-ink/55">
                      <tr><th className="py-1.5">Account</th><th className="py-1.5">Note</th><th className="py-1.5 text-right">Debit</th><th className="py-1.5 text-right">Credit</th></tr>
                    </thead>
                    <tbody>
                      {e.lines.map((l, i) => (
                        <tr key={i} className="border-t border-ink/8">
                          <td className={`py-1.5 ${l.credit ? 'pl-6' : ''}`}><span className="font-mono text-xs text-ink/55">{l.code}</span> {l.account}</td>
                          <td className="py-1.5 text-xs text-ink/60">{l.description}</td>
                          <td className="py-1.5 text-right tabular-nums">{money(l.debit)}</td>
                          <td className="py-1.5 text-right tabular-nums">{money(l.credit)}</td>
                        </tr>
                      ))}
                      <tr className="border-t-2 border-ink/20 font-semibold"><td className="py-1.5" colSpan={2}>Total</td>
                        <td className="py-1.5 text-right tabular-nums">{inr(e.total)}</td><td className="py-1.5 text-right tabular-nums">{inr(e.total)}</td></tr>
                    </tbody>
                  </table>
                  <div className="mt-2 flex flex-wrap items-center gap-3 text-xs text-ink/60">
                    {e.posted_at && <span>Posted {dateTime(e.posted_at)}</span>}
                    {sourceLink(e) && <Link href={sourceLink(e)!} className="font-semibold underline">Open the {SOURCE_LABEL[e.source_type]?.toLowerCase()} records</Link>}
                    {canWrite && e.source_type === 'manual' && !e.reverses && !e.reversed_by && (
                      <button onClick={() => setReversing(e)} className={`${SECONDARY_BTN} ml-auto px-2.5 py-1 text-xs`}><RotateCcw size={13} /> Reverse</button>
                    )}
                    {e.source_type !== 'manual' && <span className="ml-auto">Automatic entry: it follows its record (cancel / void the record to reverse it).</span>}
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Entries" />}
      {creating && <ManualEntry onClose={() => setCreating(false)} onSaved={e => { setCreating(false); show('success', `✓ ${e.ref} posted: ${inr(e.total)} debit = ${inr(e.total)} credit.`); list.reload(); }} />}
      {reversing && <ReverseModal e={reversing} onClose={() => setReversing(null)} onSaved={r => { setReversing(null); show('success', `${reversing.ref} reversed by ${r.ref}.`); list.reload(); }} />}
    </section>
  );
}

type DraftLine = { account_id: string; debit: string; credit: string; description: string };

function ManualEntry({ onClose, onSaved }: { onClose: () => void; onSaved: (e: JournalEntry) => void }) {
  const [accounts, setAccounts] = useState<LedgerAccount[]>([]);
  const [date, setDate] = useState(todayIST());
  const [description, setDescription] = useState('');
  const [lines, setLines] = useState<DraftLine[]>([{ account_id: '', debit: '', credit: '', description: '' }, { account_id: '', debit: '', credit: '', description: '' }]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => { getJSON<LedgerAccount[]>('/api/ledger/accounts').then(a => a && setAccounts(a.filter(x => !x.is_group && x.is_active))).catch(() => {}); }, []);
  const cents = (s: string) => (/^\d+(\.\d{1,2})?$/.test(s.trim()) ? Math.round(Number(s) * 100) : s.trim() ? NaN : 0);
  const dr = lines.reduce((t, l) => t + (cents(l.debit) || 0), 0);
  const cr = lines.reduce((t, l) => t + (cents(l.credit) || 0), 0);
  const set = (i: number, k: keyof DraftLine, v: string) => setLines(ls => ls.map((l, j) => j === i ? { ...l, [k]: v, ...(k === 'debit' && v ? { credit: '' } : k === 'credit' && v ? { debit: '' } : {}) } : l));

  const submit = async () => {
    setError('');
    if (description.trim().length < 3) return setError('Describe the entry.');
    const used = lines.filter(l => l.account_id || l.debit || l.credit);
    if (used.length < 2) return setError('An entry needs at least two lines.');
    for (const l of used) {
      if (!l.account_id) return setError('Choose an account on every line.');
      const d = cents(l.debit), c = cents(l.credit);
      if (Number.isNaN(d) || Number.isNaN(c)) return setError('Amounts are positive numbers with up to 2 decimals.');
      if ((d > 0) === (c > 0)) return setError('Each line is either a debit or a credit.');
    }
    if (dr !== cr) return setError(`Debits (${inr(dr / 100)}) must equal credits (${inr(cr / 100)}).`);
    setBusy(true);
    const r = await send<JournalEntry>('/api/ledger/journals', 'POST', {
      entry_date: date, description: description.trim(),
      lines: used.map(l => ({ account_id: Number(l.account_id), debit: l.debit || '0', credit: l.credit || '0', description: l.description.trim() || null })),
    });
    setBusy(false);
    if (!r.ok) return setError(`${r.error} Nothing was posted.`);
    onSaved(r.data);
  };

  return (
    <Modal title="Manual journal entry" size="xl" onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy || dr === 0 || dr !== cr} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Posting…' : 'Post entry'}</button></>}>
      <div className="space-y-4 px-6 py-5">
        <div className="grid gap-3 sm:grid-cols-[160px_1fr]">
          <label className="text-sm font-semibold">Date<input type="date" max={todayIST()} value={date} onChange={e => setDate(e.target.value)} className={`${INPUT} mt-1`} /></label>
          <label className="text-sm font-semibold">Description<input value={description} maxLength={300} onChange={e => setDescription(e.target.value)} placeholder="For example: opening stock value" className={`${INPUT} mt-1`} /></label>
        </div>
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="py-1">Account</th><th className="py-1">Note</th><th className="py-1 text-right">Debit ₹</th><th className="py-1 text-right">Credit ₹</th><th /></tr></thead>
          <tbody>
            {lines.map((l, i) => (
              <tr key={i}>
                <td className="py-1 pr-2"><select aria-label={`Account, line ${i + 1}`} value={l.account_id} onChange={e => set(i, 'account_id', e.target.value)} className={`${SMALL_INPUT} w-full`}>
                  <option value="">Choose…</option>
                  {accounts.map(a => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}</select></td>
                <td className="py-1 pr-2"><input aria-label={`Note, line ${i + 1}`} value={l.description} maxLength={300} onChange={e => set(i, 'description', e.target.value)} className={`${SMALL_INPUT} w-full`} /></td>
                <td className="py-1 pr-2"><input aria-label={`Debit, line ${i + 1}`} inputMode="decimal" value={l.debit} onChange={e => set(i, 'debit', e.target.value)} className={`${SMALL_INPUT} w-28 text-right tabular-nums`} /></td>
                <td className="py-1 pr-2"><input aria-label={`Credit, line ${i + 1}`} inputMode="decimal" value={l.credit} onChange={e => set(i, 'credit', e.target.value)} className={`${SMALL_INPUT} w-28 text-right tabular-nums`} /></td>
                <td className="py-1">{lines.length > 2 && <button aria-label={`Remove line ${i + 1}`} onClick={() => setLines(ls => ls.filter((_, j) => j !== i))} className={`rounded p-1.5 text-danger-strong hover:bg-danger-soft ${FOCUS}`}><Trash2 size={14} /></button>}</td>
              </tr>
            ))}
            <tr className="border-t border-ink/15 font-semibold">
              <td className="py-2"><button onClick={() => setLines(ls => [...ls, { account_id: '', debit: '', credit: '', description: '' }])} className={`${SECONDARY_BTN} px-2.5 py-1 text-xs`}><Plus size={13} /> Line</button></td>
              <td className="py-2 text-right text-xs">Totals</td>
              <td className="py-2 pr-2 text-right tabular-nums">{inr(dr / 100)}</td><td className="py-2 pr-2 text-right tabular-nums">{inr(cr / 100)}</td><td />
            </tr>
          </tbody>
        </table>
        <p className={`text-sm font-semibold ${dr === cr && dr > 0 ? 'text-success-strong' : 'text-danger-strong'}`} role="status">
          {dr === cr && dr > 0 ? 'Balanced: debits equal credits.' : `Difference: ${inr(Math.abs(dr - cr) / 100)}. An entry is posted only when it balances.`}
        </p>
        <p className="text-xs text-ink/60">A posted entry is never edited: if it is wrong, reverse it and post a corrected one.</p>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}

function ReverseModal({ e, onClose, onSaved }: { e: JournalEntry; onClose: () => void; onSaved: (r: JournalEntry) => void }) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (reason.trim().length < 3) return setError('Give the reason.');
    setBusy(true);
    const r = await send<JournalEntry>(`/api/ledger/journals/${e.id}/reverse`, 'POST', { reason: reason.trim() });
    setBusy(false);
    if (!r.ok) return setError(r.error);
    onSaved(r.data);
  };
  return (
    <Modal title={`Reverse ${e.ref}`} onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Posting…' : 'Post reversal'}</button></>}>
      <div className="space-y-3 px-6 py-5">
        <p className="text-sm">A mirror entry dated today cancels {e.ref} ({inr(e.total)}). Both stay in the books.</p>
        <label className="block text-sm font-semibold">Reason<input value={reason} maxLength={300} onChange={x => setReason(x.target.value)} className={`${INPUT} mt-1`} /></label>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}

function Chart({ show }: { show: Show }) {
  const me = useCurrentUser();
  const canWrite = me?.role === 'Owner' || me?.role === 'Accountant';
  const [rows, setRows] = useState<LedgerAccount[] | null>(null);
  const [error, setError] = useState('');
  const [adding, setAdding] = useState(false);
  const load = useCallback(() => { getJSON<LedgerAccount[]>('/api/ledger/accounts').then(r => r && setRows(r)).catch(e => setError(e.message)); }, []);
  useEffect(() => { load(); }, [load]);
  if (error) return <ErrorBox message={error} />;
  if (!rows) return <Skeleton rows={6} h="h-8" />;
  return (
    <section className={CARD} aria-label="Chart of accounts">
      <div className="flex items-center justify-between border-b border-ink/10 px-4 py-3">
        <p className="text-sm text-ink/65">Balances are in each account&rsquo;s normal direction, from posted entries up to today.</p>
        {canWrite && <button onClick={() => setAdding(true)} className={`${SECONDARY_BTN} py-2 text-sm`}><Plus size={16} /> Add account</button>}
      </div>
      <table className="w-full text-sm">
        <thead className="bg-mist text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="px-4 py-2">Code</th><th className="px-4 py-2">Account</th><th className="px-4 py-2">Type</th><th className="px-4 py-2 text-right">Balance</th></tr></thead>
        <tbody className="divide-y divide-ink/8">
          {rows.map(a => (
            <tr key={a.id} className={a.is_group ? 'bg-mist font-semibold' : ''}>
              <td className="px-4 py-2 font-mono text-xs">{a.code}</td>
              <td className={`px-4 py-2 ${a.is_group ? '' : 'pl-8'}`}>{a.name}{!a.is_active && <span className="ml-2 text-xs text-danger-strong">inactive</span>}
                {a.system && !a.is_group && <span className="ml-2 text-[11px] text-ink/45">automatic</span>}</td>
              <td className="px-4 py-2 text-ink/65">{a.type_label}</td>
              <td className={`px-4 py-2 text-right tabular-nums ${a.balance && a.balance < 0 ? 'text-danger-strong' : ''}`}>{a.balance === null ? '' : inr(a.balance)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {adding && <AddAccount groups={rows.filter(r => r.is_group)} onClose={() => setAdding(false)} onSaved={m => { setAdding(false); show('success', m); load(); }} />}
    </section>
  );
}

function AddAccount({ groups, onClose, onSaved }: { groups: LedgerAccount[]; onClose: () => void; onSaved: (m: string) => void }) {
  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [parent, setParent] = useState(groups[0]?.code ?? '');
  const [error, setError] = useState('');
  const submit = async () => {
    const r = await send<{ code: string; name: string }>('/api/ledger/accounts', 'POST', { code: code.trim(), name: name.trim(), parent_code: parent });
    if (!r.ok) return setError(r.error);
    onSaved(`Account ${r.data.code} ${r.data.name} added.`);
  };
  return (
    <Modal title="Add ledger account" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button><button onClick={submit} className={`flex-1 ${PRIMARY_BTN}`}>Add account</button></>}>
      <div className="space-y-3 px-6 py-5">
        <label className="block text-sm font-semibold">Under<select value={parent} onChange={e => setParent(e.target.value)} className={`${INPUT} mt-1`}>
          {groups.map(g => <option key={g.code} value={g.code}>{g.code} {g.name}</option>)}</select></label>
        <label className="block text-sm font-semibold">Code (4–6 digits)<input value={code} onChange={e => setCode(e.target.value.replace(/\D/g, ''))} maxLength={6} className={`${INPUT} mt-1`} /></label>
        <label className="block text-sm font-semibold">Name<input value={name} maxLength={80} onChange={e => setName(e.target.value)} className={`${INPUT} mt-1`} /></label>
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}

function Periods({ show }: { show: Show }) {
  const me = useCurrentUser();
  const [rows, setRows] = useState<{ period: string; status: string; entries: number; current: boolean }[] | null>(null);
  const load = useCallback(() => { getJSON<typeof rows>('/api/ledger/periods').then(r => r && setRows(r)).catch(() => setRows([])); }, []);
  useEffect(() => { load(); }, [load]);
  const act = async (period: string, action: 'close' | 'reopen') => {
    const r = await send(`/api/ledger/periods/${period}/${action}`, 'POST', {});
    show(r.ok ? 'success' : 'error', r.ok ? `${period} ${action === 'close' ? 'closed' : 'reopened'}.` : r.error);
    load();
  };
  if (!rows) return <Skeleton rows={4} h="h-8" />;
  return (
    <section className={CARD} aria-label="Accounting periods">
      <p className="border-b border-ink/10 px-4 py-3 text-sm text-ink/65">A closed month accepts no new entries (sales are always posted on today&rsquo;s date). Only the Owner closes or reopens a month, and only after it has ended.</p>
      <ul className="divide-y divide-ink/8">
        {rows.map(p => (
          <li key={p.period} className="flex items-center gap-4 px-4 py-2.5 text-sm">
            <span className="w-20 font-semibold tabular-nums">{p.period}</span>
            <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 ${p.status === 'closed' ? 'bg-mist text-ink/70' : 'bg-success-soft text-success-strong'}`}>{p.status === 'closed' ? 'Closed' : p.current ? 'Open (current)' : 'Open'}</span>
            <span className="flex-1 text-xs text-ink/60">{p.entries} entries</span>
            {me?.role === 'Owner' && !p.current && (p.status === 'closed'
              ? <button onClick={() => act(p.period, 'reopen')} className={`${SECONDARY_BTN} px-2.5 py-1 text-xs`}><LockOpen size={13} /> Reopen</button>
              : <button onClick={() => act(p.period, 'close')} className={`${SECONDARY_BTN} px-2.5 py-1 text-xs`}><Lock size={13} /> Close</button>)}
          </li>
        ))}
      </ul>
    </section>
  );
}

type Preview = { stats: Record<string, { records: number; entries: number }>; entries: number; problems: string[]; bill_lines_without_cost: number;
  trial_balance_after: { total_debit: number; total_credit: number; balanced: boolean }; can_post: boolean };

function History({ show }: { show: Show }) {
  const [p, setP] = useState<Preview | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const load = useCallback(() => { getJSON<Preview>('/api/ledger/history').then(r => r && setP(r)).catch(e => setError(e.message)); }, []);
  useEffect(() => { load(); }, [load]);
  const post = async () => {
    setBusy(true);
    const r = await send<{ entries: number }>('/api/ledger/history', 'POST', {});
    setBusy(false);
    setConfirm(false);
    show(r.ok ? 'success' : 'error', r.ok ? `✓ ${r.data.entries} journal entries posted from the older records.` : r.error);
    load();
  };
  if (error) return <ErrorBox message={error} />;
  if (!p) return <Skeleton rows={3} h="h-10" />;
  const labels: Record<string, string> = { bills: 'Sales (bills)', cancellations: 'Bill cancellations', refunds: 'Refunds paid', expenses: 'Expenses',
    expense_voids: 'Expense voids', cash_movements: 'Cash entries', cash_voids: 'Cash entry voids', goods_received: 'Goods received with a cost' };
  return (
    <section className={`${CARD} space-y-4 p-5`} aria-label="Older records">
      <p className="text-sm text-ink/75">Records saved before the ledger existed have no journal entries yet, so the statements leave them out. Each would be posted from its own record (dated on its own date and marked &ldquo;older record&rdquo;); nothing is estimated. This is a preview: nothing has been saved.</p>
      {p.entries === 0 ? <p className="rounded-lg bg-success-soft px-4 py-3 text-sm font-semibold text-success-strong">Every record is in the ledger.</p> : (
        <table className="w-full max-w-lg text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="py-1">Records</th><th className="py-1 text-right">Count</th><th className="py-1 text-right">Entries</th></tr></thead>
          <tbody>{Object.entries(p.stats).filter(([, v]) => v.records).map(([k, v]) => (
            <tr key={k} className="border-t border-ink/8"><td className="py-1.5">{labels[k] ?? k}</td><td className="py-1.5 text-right tabular-nums">{v.records}</td><td className="py-1.5 text-right tabular-nums">{v.entries}</td></tr>))}
          </tbody>
        </table>
      )}
      <p className="text-sm">Trial balance after posting: debit {inr(p.trial_balance_after.total_debit)} · credit {inr(p.trial_balance_after.total_credit)} ·{' '}
        <b className={p.trial_balance_after.balanced ? 'text-success-strong' : 'text-danger-strong'}>{p.trial_balance_after.balanced ? 'balanced' : 'NOT balanced'}</b></p>
      {p.bill_lines_without_cost > 0 && <p className="text-sm text-warn-strong">{p.bill_lines_without_cost} sold line(s) have no purchase cost recorded: their cost of goods is not posted (never guessed).</p>}
      {p.problems.length > 0 && <ul className="list-disc pl-5 text-sm text-danger-strong">{p.problems.map(x => <li key={x}>{x}</li>)}</ul>}
      {p.entries > 0 && (p.can_post
        ? <button onClick={() => setConfirm(true)} className={PRIMARY_BTN}>Post {p.entries} entries</button>
        : <p className="text-sm text-ink/65">Only the Owner can post these entries.</p>)}
      {confirm && (
        <Modal title="Post the older records?" onClose={() => !busy && setConfirm(false)} footer={<>
          <button onClick={() => setConfirm(false)} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
          <button onClick={post} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Posting…' : `Post ${p.entries} entries`}</button></>}>
          <p className="px-6 py-5 text-sm">{p.entries} journal entries will be posted from their records. Posted entries are permanent (corrected only by reversal). Each record is posted once: running this again adds nothing.</p>
        </Modal>
      )}
    </section>
  );
}

type RecSection = { key: string; title: string; records: number; ledger: number; difference: number; matches: boolean; unexplained: number; note: string;
  explained: { label: string; amount: number; action: string }[] };
type Rec = { sections: RecSection[]; stock: { checked: number; problems: string[] }; all_match: boolean; cash_in_hand_ledger: number; cash_note: string };

/** Each ledger balance next to the same figure from the business records (GET /api/ledger/reconciliation), with what
 *  explains any difference. Read only: nothing is adjusted to make the figures agree. */
function Reconciliation() {
  const [r, setR] = useState<Rec | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { getJSON<Rec>('/api/ledger/reconciliation').then(x => x && setR(x)).catch(e => setError(e.message)); }, []);
  if (error) return <ErrorBox message={error} />;
  if (!r) return <Skeleton rows={4} h="h-10" />;
  const action: Record<string, string> = { post_history: 'Post them on the “Older records” tab (Owner).', record_costs: 'Record the batch costs in Inventory > Batches.' };
  return (
    <section className={`${CARD} space-y-4 p-5`} aria-label="Books vs records">
      <p className="text-sm text-ink/75">Each figure the pages show, worked out from the business records, next to the same balance in the ledger. A difference is never adjusted away: the reason is listed from the records themselves.</p>
      <div className="overflow-x-auto"><table className="w-full text-sm">
        <thead className="text-left text-xs uppercase tracking-wide text-ink/55"><tr>
          <th className="py-1.5">Figure</th><th className="py-1.5 text-right">From the records</th><th className="py-1.5 text-right">In the ledger</th><th className="py-1.5 text-right">Difference</th><th className="py-1.5 pl-4">Why</th></tr></thead>
        <tbody>{r.sections.map(s => (
          <tr key={s.key} className="border-t border-ink/8 align-top" data-testid={`rec-${s.key}`}>
            <td className="py-2 font-semibold">{s.title}</td>
            <td className="py-2 text-right tabular-nums">{inr(s.records)}</td>
            <td className="py-2 text-right tabular-nums">{inr(s.ledger)}</td>
            <td className={`py-2 text-right font-semibold tabular-nums ${s.matches ? 'text-success-strong' : s.unexplained ? 'text-danger-strong' : 'text-warn-strong'}`}>{s.matches ? 'Matches' : inr(s.difference)}</td>
            <td className="py-2 pl-4 text-xs text-ink/75">
              {s.explained.map(x => <p key={x.label}>{inr(x.amount)}: {x.label} {action[x.action] ?? ''}</p>)}
              {!s.matches && s.unexplained !== 0 && <p className="font-semibold text-danger-strong">{inr(s.unexplained)} not explained by the records: please report this.</p>}
              {s.note && <p className="text-warn-strong">{s.note}</p>}
            </td>
          </tr>))}</tbody>
      </table></div>
      <p className="text-sm">Stock quantities: {r.stock.checked} product locations checked against their movement history:{' '}
        {r.stock.problems.length === 0 ? <b className="text-success-strong">all agree</b> : <b className="text-danger-strong">{r.stock.problems.length} problem(s)</b>}</p>
      {r.stock.problems.length > 0 && <ul className="list-disc pl-5 text-sm text-danger-strong">{r.stock.problems.map(x => <li key={x}>{x}</li>)}</ul>}
      {r.cash_note && <p className="text-sm text-warn-strong">Cash in hand in the ledger: {inr(r.cash_in_hand_ledger)}. {r.cash_note}</p>}
    </section>
  );
}
