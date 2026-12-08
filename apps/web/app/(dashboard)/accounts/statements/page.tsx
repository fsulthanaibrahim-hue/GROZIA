'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { getJSON, inr } from '@/lib/billing';
import { Completeness, LedgerAccount } from '@/lib/ledger';
import { todayIST } from '@/lib/inventory';
import { FOCUS } from '@/components/billing';
import { CARD, ErrorBox, RangePicker, Range, SMALL_INPUT, Skeleton, rangeFor } from '@/components/accounts-ui';
import { Pagination } from '@/components/pagination';

type Tab = 'pnl' | 'bs' | 'tb' | 'gl';
type Row = { code: string; name: string; amount: number };
type Pnl = { date_from: string; date_to: string; basis: string; sales_revenue: number; sales_returns: number; net_revenue: number; cost_of_sales: number;
  cost_lines: Row[]; gross_profit: number; other_income: number; other_income_lines: Row[]; operating_expenses: number; expense_lines: Row[];
  net_profit: number; completeness: Completeness };
type Bs = { as_of: string; assets: Row[]; liabilities: Row[]; equity: Row[]; current_earnings: number; total_assets: number; total_liabilities: number;
  total_equity: number; balanced: boolean; warnings: string[]; completeness: Completeness };
type Tb = { as_of: string; rows: { account_id: number; code: string; name: string; debit: number; credit: number }[]; total_debit: number; total_credit: number; balanced: boolean };
type Gl = { account: { code: string; name: string }; opening_balance: number; closing_balance: number; page: number; pages: number;
  items: { date: string; ref: string; description: string; debit: number; credit: number; balance: number }[] };

function useGet<T>(url: string | null) {
  const [d, setD] = useState<{ url: string; data: T } | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!url) return;
    const ctrl = new AbortController();
    getJSON<T>(url, ctrl.signal).then(x => { if (x) { setD({ url, data: x }); setError(''); } }).catch(e => { if (!ctrl.signal.aborted) setError(e.message); });
    return () => ctrl.abort();
  }, [url]);
  return { data: d && d.url === url ? d.data : null, error };
}

/** Accounts > Statements: built only from posted journal entries (accrual basis). */
export default function StatementsPage() {
  const [tab, setTab] = useState<Tab>('pnl');
  const tabs: [Tab, string][] = [['pnl', 'Profit & loss'], ['bs', 'Balance sheet'], ['tb', 'Trial balance'], ['gl', 'General ledger']];
  return (
    <div className="space-y-4">
      <div role="tablist" aria-label="Statements" className="inline-flex max-w-full flex-wrap gap-0.5 rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]">
        {tabs.map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
            className={`rounded-lg px-3.5 py-1.5 text-sm font-semibold transition ${FOCUS} ${tab === k ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`}>{l}</button>
        ))}
      </div>
      {tab === 'pnl' && <ProfitLoss />}
      {tab === 'bs' && <BalanceSheet />}
      {tab === 'tb' && <TrialBalance />}
      {tab === 'gl' && <GeneralLedger />}
    </div>
  );
}

function CompletenessNote({ c }: { c: Completeness }) {
  const missing = Object.entries(c.unposted).filter(([, n]) => n > 0);
  return (
    <>
      {!c.complete && (
        <p role="alert" className="flex items-start gap-2 rounded-lg bg-warn-soft px-4 py-3 text-sm text-warn-strong">
          <AlertTriangle size={18} className="mt-0.5 shrink-0" />
          <span>Partial: {missing.map(([k, n]) => `${n} ${k.replace('_', ' ')}`).join(', ')} saved before the ledger existed are not posted yet, so they are left out.{' '}
            <Link href="/accounts/ledger" className="font-semibold underline">Review older records</Link></span>
        </p>
      )}
      {c.bill_lines_without_cost > 0 && <p className="text-xs text-warn-strong">{c.bill_lines_without_cost} sold line(s) have no purchase cost recorded, so their cost of goods is missing (never guessed).</p>}
    </>
  );
}

function Line({ label, amount, strong, indent, tone }: { label: string; amount: number; strong?: boolean; indent?: boolean; tone?: boolean }) {
  return (
    <tr className={strong ? 'border-t border-ink/20 font-semibold' : ''}>
      <td className={`py-1.5 ${indent ? 'pl-6 text-ink/75' : ''}`}>{label}</td>
      <td className={`py-1.5 text-right tabular-nums ${tone && amount < 0 ? 'text-danger-strong' : ''}`}>{inr(amount || 0)}</td>
    </tr>
  );
}

function ProfitLoss() {
  const [range, setRange] = useState<Range>(rangeFor('month'));
  const { data: p, error } = useGet<Pnl>(range.to >= range.from ? `/api/ledger/pnl?date_from=${range.from}&date_to=${range.to}` : null);
  return (
    <section className={`${CARD} space-y-4 p-5`} aria-label="Profit and loss">
      <RangePicker value={range} onChange={setRange} />
      {error && <ErrorBox message={error} />}
      {!p ? <Skeleton rows={4} h="h-8" /> : (
        <>
          <CompletenessNote c={p.completeness} />
          <table className="w-full max-w-xl text-sm">
            <tbody>
              <Line label="Sales revenue (net of discounts, excl. GST)" amount={p.sales_revenue} />
              <Line label="Less: sales returns" amount={-p.sales_returns} indent />
              <Line label="Net revenue" amount={p.net_revenue} strong />
              {p.cost_lines.map(r => <Line key={r.code} label={`Less: ${r.name}`} amount={-r.amount} indent />)}
              <Line label="Gross profit" amount={p.gross_profit} strong tone />
              {p.other_income_lines.map(r => <Line key={r.code} label={r.name} amount={r.amount} indent />)}
              {p.expense_lines.map(r => <Line key={r.code} label={`Less: ${r.name}`} amount={-r.amount} indent />)}
              <Line label="Operating expenses" amount={-p.operating_expenses} strong />
              <Line label={p.net_profit >= 0 ? 'Net profit' : 'Net loss'} amount={p.net_profit} strong tone />
            </tbody>
          </table>
          <p className="text-xs text-ink/60">{p.date_from} to {p.date_to} · {p.basis}. GST collected is a liability (owed to the government), never income.</p>
        </>
      )}
    </section>
  );
}

function AsOf({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return <label className="flex items-center gap-2 text-sm font-semibold">As of<input type="date" max={todayIST()} value={value} onChange={e => e.target.value && onChange(e.target.value)} className={SMALL_INPUT} /></label>;
}

function BalanceSheet() {
  const [asOf, setAsOf] = useState(todayIST());
  const { data: b, error } = useGet<Bs>(`/api/ledger/balance-sheet?as_of=${asOf}`);
  const block = (title: string, rows: Row[], total: number, extra?: React.ReactNode) => (
    <table className="w-full text-sm"><tbody>
      <tr><td className="pb-1 pt-2 font-display text-base font-bold" colSpan={2}>{title}</td></tr>
      {rows.map(r => <Line key={r.code} label={`${r.code} ${r.name}`} amount={r.amount} indent tone />)}
      {extra}
      <Line label={`Total ${title.toLowerCase()}`} amount={total} strong />
    </tbody></table>
  );
  return (
    <section className={`${CARD} space-y-4 p-5`} aria-label="Balance sheet">
      <AsOf value={asOf} onChange={setAsOf} />
      {error && <ErrorBox message={error} />}
      {!b ? <Skeleton rows={4} h="h-8" /> : (
        <>
          <CompletenessNote c={b.completeness} />
          {b.warnings.map(w => <p key={w} className="flex items-start gap-2 rounded-lg bg-danger-soft px-4 py-3 text-sm text-danger-ink"><AlertTriangle size={18} className="mt-0.5 shrink-0" />{w}</p>)}
          <div className="grid gap-6 lg:grid-cols-2">
            {block('Assets', b.assets, b.total_assets)}
            <div>
              {block('Liabilities', b.liabilities, b.total_liabilities)}
              {block('Equity', b.equity, b.total_equity, <Line label="Current earnings (profit to date)" amount={b.current_earnings} indent tone />)}
              <table className="w-full text-sm"><tbody><Line label="Liabilities + equity" amount={b.total_liabilities + b.total_equity} strong /></tbody></table>
            </div>
          </div>
          <p className={`flex items-center gap-2 text-sm font-semibold ${b.balanced ? 'text-success-strong' : 'text-danger-strong'}`}>
            {b.balanced ? <CheckCircle2 size={17} /> : <AlertTriangle size={17} />} Assets {b.balanced ? '=' : '≠'} Liabilities + Equity
          </p>
        </>
      )}
    </section>
  );
}

function TrialBalance() {
  const [asOf, setAsOf] = useState(todayIST());
  const { data: t, error } = useGet<Tb>(`/api/ledger/trial-balance?as_of=${asOf}`);
  return (
    <section className={`${CARD} space-y-4 p-5`} aria-label="Trial balance">
      <AsOf value={asOf} onChange={setAsOf} />
      {error && <ErrorBox message={error} />}
      {!t ? <Skeleton rows={4} h="h-8" /> : t.rows.length === 0 ? <p className="text-sm text-ink/60">No posted entries up to this date.</p> : (
        <table className="w-full max-w-3xl text-sm">
          <thead className="text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="py-1">Code</th><th className="py-1">Account</th><th className="py-1 text-right">Debit</th><th className="py-1 text-right">Credit</th></tr></thead>
          <tbody>
            {t.rows.map(r => (
              <tr key={r.code} className="border-t border-ink/8"><td className="py-1.5 font-mono text-xs">{r.code}</td><td className="py-1.5">{r.name}</td>
                <td className="py-1.5 text-right tabular-nums">{r.debit ? inr(r.debit) : ''}</td><td className="py-1.5 text-right tabular-nums">{r.credit ? inr(r.credit) : ''}</td></tr>
            ))}
            <tr className="border-t-2 border-ink/25 font-semibold"><td colSpan={2} className="py-2">Totals {t.balanced ? '(balanced)' : '(NOT balanced)'}</td>
              <td className="py-2 text-right tabular-nums">{inr(t.total_debit)}</td><td className="py-2 text-right tabular-nums">{inr(t.total_credit)}</td></tr>
          </tbody>
        </table>
      )}
    </section>
  );
}

function GeneralLedger() {
  const [accounts, setAccounts] = useState<LedgerAccount[]>([]);
  const [accountId, setAccountId] = useState('');
  const [range, setRange] = useState<Range>(rangeFor('month'));
  const [page, setPage] = useState(1);
  useEffect(() => {
    getJSON<LedgerAccount[]>('/api/ledger/accounts').then(a => {
      if (!a) return;
      const posting = a.filter(x => !x.is_group);
      setAccounts(posting);
      setAccountId(id => id || String(posting.find(x => x.code === '1010')?.id ?? posting[0]?.id ?? ''));
    }).catch(() => {});
  }, []);
  const url = accountId && range.to >= range.from ? `/api/ledger/general-ledger?account_id=${accountId}&date_from=${range.from}&date_to=${range.to}&page=${page}&page_size=50` : null;
  const { data: g, error } = useGet<Gl>(url);
  return (
    <section className={`${CARD} space-y-4 p-5`} aria-label="General ledger">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm font-semibold">Account
          <select value={accountId} onChange={e => { setAccountId(e.target.value); setPage(1); }} className={SMALL_INPUT}>
            {accounts.map(a => <option key={a.id} value={a.id}>{a.code} {a.name}</option>)}
          </select>
        </label>
        <RangePicker value={range} onChange={r => { setRange(r); setPage(1); }} />
      </div>
      {error && <ErrorBox message={error} />}
      {!g ? <Skeleton rows={4} h="h-8" /> : (
        <>
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="py-1">Date</th><th className="py-1">Entry</th><th className="py-1">Description</th>
              <th className="py-1 text-right">Debit</th><th className="py-1 text-right">Credit</th><th className="py-1 text-right">Balance</th></tr></thead>
            <tbody>
              <tr className="border-t border-ink/8 text-ink/70"><td colSpan={5} className="py-1.5">Opening balance</td><td className="py-1.5 text-right tabular-nums">{inr(g.opening_balance)}</td></tr>
              {g.items.map((r, i) => (
                <tr key={i} className="border-t border-ink/8"><td className="py-1.5 tabular-nums">{r.date}</td><td className="py-1.5 font-mono text-xs">{r.ref}</td><td className="py-1.5">{r.description}</td>
                  <td className="py-1.5 text-right tabular-nums">{r.debit ? inr(r.debit) : ''}</td><td className="py-1.5 text-right tabular-nums">{r.credit ? inr(r.credit) : ''}</td>
                  <td className="py-1.5 text-right tabular-nums">{inr(r.balance)}</td></tr>
              ))}
              <tr className="border-t-2 border-ink/25 font-semibold"><td colSpan={5} className="py-2">Closing balance</td><td className="py-2 text-right tabular-nums">{inr(g.closing_balance)}</td></tr>
            </tbody>
          </table>
          {g.pages > 1 && <Pagination page={g.page} pages={g.pages} onPage={setPage} label="Ledger lines" />}
        </>
      )}
    </section>
  );
}
