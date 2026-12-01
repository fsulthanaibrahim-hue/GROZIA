'use client';

import { useState } from 'react';
import { Plus, Pencil, Ban } from 'lucide-react';
import { dateTime, inr } from '@/lib/billing';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { EXPENSE_CATEGORIES, Expense, PAYMENT_MODES, longDate, send, todayIST } from '@/lib/accounts';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { CARD, ErrorBox, Range, RangePicker, SMALL_INPUT, Skeleton, rangeFor } from '@/components/accounts-ui';

export default function ExpensesPage() {
  const { notice, show } = useNotice();
  const [range, setRange] = useState<Range>(rangeFor('month'));
  const [category, setCategory] = useState('');
  const [showVoid, setShowVoid] = useState(false);
  const [mode, setMode] = useState('');
  const [search, setSearch] = useState('');
  const term = useDebounced(search.trim(), 300);
  const [editing, setEditing] = useState<Expense | 'new' | null>(null);
  const [voiding, setVoiding] = useState<Expense | null>(null);

  // Period, category and "show voided" are applied by the server; the header totals cover the whole period.
  const list = usePagedList<Expense, { active_count: number; active_total: number }>(`${range.from}|${range.to}|${category}|${showVoid}|${mode}|${term}`, (page, size) => {
      if (range.to < range.from) return null;
      const p = new URLSearchParams({ date_from: range.from, date_to: range.to, include_void: String(showVoid), page: String(page), page_size: String(size) });
      if (category) p.set('category', category);
      if (mode) p.set('payment_mode', mode);
      if (term) p.set('search', term);
      return `/api/accounts/expenses?${p}`;
    });
  const rows = list.items;
  const error = list.error;
  const load = async () => list.reload();
  const activeCount = list.data?.active_count ?? 0;
  const total = list.data?.active_total ?? 0;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <RangePicker value={range} onChange={setRange} />
        <button onClick={() => setEditing('new')} className={PRIMARY_BTN}><Plus size={18} /> Add expense</button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">Category
          <select value={category} onChange={e => setCategory(e.target.value)} className={SMALL_INPUT}>
            <option value="">All categories</option>
            {Object.entries(EXPENSE_CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm">Paid by
          <select value={mode} onChange={e => setMode(e.target.value)} className={SMALL_INPUT}>
            <option value="">Any method</option>
            {Object.entries(PAYMENT_MODES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="flex items-center gap-2 text-sm"><span className="sr-only">Search expenses</span>
          <input type="search" value={search} maxLength={100} onChange={e => setSearch(e.target.value)} placeholder="Search description" className={`${SMALL_INPUT} w-48`} />
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={showVoid} onChange={e => setShowVoid(e.target.checked)} className="h-4 w-4 accent-[#17261F]" /> Show voided
        </label>
      </div>
      <Notice notice={notice} />
      {error && <ErrorBox message={error} onRetry={load} />}

      {rows === null ? <Skeleton rows={2} /> : (
        <section className={`${CARD} overflow-hidden`} aria-label="Expenses">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#17261F]/10 px-5 py-3.5">
            <h2 className="font-display text-lg font-semibold">Operating expenses</h2>
            <span className="text-sm">{activeCount} {activeCount === 1 ? 'entry' : 'entries'} · <b className="tabular-nums">{inr(total)}</b></span>
          </div>
          {rows.length === 0 ? (
            <div className="px-5 py-12 text-center">
              <p className="font-display text-lg font-semibold">No expenses in this period</p>
              <p className="mt-1 text-sm text-[#17261F]/60">Record rent, salaries, utilities and other running costs to calculate net profit.</p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="m-hide-2 m-hide-4 m-hide-6 w-full text-left text-sm sm:min-w-[760px]">
                <thead>
                  <tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                    <th className="px-4 py-2.5 font-medium">Date</th>
                    <th className="px-4 py-2.5 font-medium">Category</th>
                    <th className="px-4 py-2.5 font-medium">Description</th>
                    <th className="px-4 py-2.5 font-medium">Paid by</th>
                    <th className="px-4 py-2.5 text-right font-medium">Amount</th>
                    <th className="px-4 py-2.5 font-medium">Recorded</th>
                    <th className="px-4 py-2.5"><span className="sr-only">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(r => (
                    <tr key={r.id} className={`border-b border-[#17261F]/8 last:border-b-0 ${r.voided ? 'opacity-55' : 'hover:bg-[#F6F9F4]'}`}>
                      <td className="px-4 py-2.5 tabular-nums">{longDate(r.expense_date)}</td>
                      <td className="px-4 py-2.5">{EXPENSE_CATEGORIES[r.category] ?? r.category}</td>
                      <td className="px-4 py-2.5">
                        {r.description}
                        {r.voided && <span className="block text-xs text-[#9E2414]">Voided by {r.voided_by}: {r.void_reason}</span>}
                      </td>
                      <td className="px-4 py-2.5">{PAYMENT_MODES[r.payment_mode]}</td>
                      <td className={`px-4 py-2.5 text-right font-semibold tabular-nums ${r.voided ? 'line-through' : ''}`}>{inr(r.amount)}</td>
                      <td className="px-4 py-2.5 text-xs text-[#17261F]/60">{r.created_by}<br />{dateTime(r.created_at)}{r.updated_at && ' · edited'}</td>
                      <td className="px-4 py-2.5">
                        {!r.voided && (
                          <div className="flex justify-end gap-1">
                            <button onClick={() => setEditing(r)} aria-label={`Edit ${r.description}`} className={`rounded p-1.5 text-[#17261F]/55 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}><Pencil size={15} /></button>
                            <button onClick={() => setVoiding(r)} aria-label={`Void ${r.description}`} className={`rounded p-1.5 text-[#17261F]/55 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}><Ban size={15} /></button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {list.data && (
            <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Expenses" />
          )}
        </section>
      )}

      {editing && <ExpenseForm expense={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
        onSaved={async m => { setEditing(null); show('success', m); await load(); }} />}
      {voiding && <VoidForm expense={voiding} onClose={() => setVoiding(null)}
        onDone={async (ok, m) => { setVoiding(null); show(ok ? 'success' : 'error', m); if (ok) await load(); }} />}
    </div>
  );
}

function ExpenseForm({ expense, onClose, onSaved }: { expense: Expense | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const [date, setDate] = useState(expense?.expense_date ?? todayIST());
  const [category, setCategory] = useState(expense?.category ?? 'utilities');
  const [description, setDescription] = useState(expense?.description ?? '');
  const [amount, setAmount] = useState(expense ? String(expense.amount) : '');
  const [mode, setMode] = useState<Expense['payment_mode']>(expense?.payment_mode ?? 'bank');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!date || date > todayIST()) return setError('Choose a date that is not in the future.');
    if (!description.trim()) return setError('Describe the expense.');
    if (!/^\d+(\.\d{1,2})?$/.test(amount) || !(Number(amount) > 0)) return setError('Enter an amount above 0 with up to 2 decimals.');
    setSaving(true);
    const body = { expense_date: date, category, description: description.trim(), amount: Number(amount), payment_mode: mode };
    const r = expense ? await send(`/api/accounts/expenses/${expense.id}`, 'PUT', body) : await send('/api/accounts/expenses', 'POST', body);
    setSaving(false);
    if (r.ok) onSaved(expense ? 'Expense updated.' : 'Expense added.');
    else setError(r.error);
  };

  return (
    <Modal title={expense ? 'Edit expense' : 'Add expense'} onClose={() => !saving && onClose()}>
      <form onSubmit={submit} className="space-y-4 p-6">
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="ex-date" className="mb-1.5 block text-sm font-semibold">Date</label>
            <input id="ex-date" type="date" required max={todayIST()} value={date} onChange={e => setDate(e.target.value)} className={INPUT} />
          </div>
          <div>
            <label htmlFor="ex-amount" className="mb-1.5 block text-sm font-semibold">Amount (₹)</label>
            <input id="ex-amount" required inputMode="decimal" value={amount} onChange={e => setAmount(e.target.value.replace(/[^\d.]/g, ''))} className={`${INPUT} tabular-nums`} />
          </div>
          <div>
            <label htmlFor="ex-cat" className="mb-1.5 block text-sm font-semibold">Category</label>
            <select id="ex-cat" value={category} onChange={e => setCategory(e.target.value)} className={INPUT}>
              {Object.entries(EXPENSE_CATEGORIES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="ex-mode" className="mb-1.5 block text-sm font-semibold">Paid by</label>
            <select id="ex-mode" value={mode} onChange={e => setMode(e.target.value as Expense['payment_mode'])} className={INPUT}>
              {Object.entries(PAYMENT_MODES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
        </div>
        <div>
          <label htmlFor="ex-desc" className="mb-1.5 block text-sm font-semibold">Description</label>
          <input id="ex-desc" required maxLength={300} value={description} onChange={e => setDescription(e.target.value)} className={INPUT} placeholder="e.g. Electricity bill for October" />
        </div>
        {mode === 'cash' && <p className="text-xs text-[#17261F]/60">Cash expenses are deducted from the expected cash in the till for that day.</p>}
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Save expense'}</button>
      </form>
    </Modal>
  );
}

function VoidForm({ expense, onClose, onDone }: { expense: Expense; onClose: () => void; onDone: (ok: boolean, msg: string) => void }) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const go = async () => {
    if (reason.trim().length < 3) return setError('Give a reason (at least 3 characters).');
    setBusy(true);
    const r = await send(`/api/accounts/expenses/${expense.id}/void`, 'POST', { reason: reason.trim() });
    setBusy(false);
    onDone(r.ok, r.ok ? 'Expense voided. It stays on record.' : r.error);
  };
  return (
    <Modal title="Void expense?" onClose={() => !busy && onClose()}
      footer={<>
        <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button onClick={go} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Voiding…' : 'Void expense'}</button>
      </>}>
      <div className="space-y-3 px-6 py-5">
        <p className="text-sm">Void <b>{expense.description}</b> ({inr(expense.amount)})? It is removed from totals but kept in the records.</p>
        <label htmlFor="ex-void" className="block text-sm font-semibold">Reason</label>
        <input id="ex-void" maxLength={300} value={reason} onChange={e => setReason(e.target.value)} className={INPUT} autoFocus />
        {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
      </div>
    </Modal>
  );
}
