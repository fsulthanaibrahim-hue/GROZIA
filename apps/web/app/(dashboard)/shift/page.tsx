'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import {
  AlertTriangle, Banknote, CalendarClock, CheckCircle2, Clock, CreditCard, History, LogIn, LogOut, PauseCircle, ReceiptText,
  Smartphone, Undo2, Wallet,
} from 'lucide-react';
import { Bill, dateTime, getJSON, inr, paymentSummary } from '@/lib/billing';
import { send } from '@/lib/accounts';
import {
  CurrentShift, HeldInShift, RESULT_LABEL, Shift, ShiftBill, ShiftDetail, ShiftSummary, duration, istDay, liveMinutes,
} from '@/lib/shifts';
import { usePagedList } from '@/lib/pagination';
import { useCurrentUser } from '@/lib/user-context';
import { BillModal, FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { Card, EmptyState, PageHeader, StatCard } from '@/components/ui';
import { Pagination } from '@/components/pagination';

/** Rupees typed by a person: digits with up to 2 decimals, never negative. null = not a valid amount. */
const amount = (raw: string) => {
  const v = raw.trim();
  return /^\d+(\.\d{1,2})?$/.test(v) ? Math.round(Number(v) * 100) / 100 : null;
};
const round2 = (n: number) => Math.round(n * 100) / 100;
const time = (iso: string | null) =>
  iso ? new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }) : '—';
const day = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Asia/Kolkata' }) : '—';
type Result = ShiftSummary['result'];
const resultOf = (diff: number): Result => (diff === 0 ? 'matched' : diff < 0 ? 'short' : 'excess');
const RESULT_TONE: Record<Result, string> = {
  matched: 'bg-success-soft text-success-strong', short: 'bg-danger-soft text-danger-strong', excess: 'bg-warn-soft text-warn-strong',
};

/**
 * My Shift (Cashier) / Shifts (Owner, Store Manager, Accountant). Every figure comes from the API, which reads the
 * shift's own bills, refunds and account receipts; the page only previews the difference while the count is typed
 * (the API recomputes it, and refuses the close if the figures moved since).
 */
export default function ShiftPage() {
  const user = useCurrentUser();
  const canTill = !!user?.pages.includes('billing');            // clock in / out happens at the till
  const seesAll = user?.role === 'Owner' || user?.role === 'Store Manager' || !!user?.pages.includes('accounts');
  const [data, setData] = useState<CurrentShift | null>(null);
  const [readAt, setReadAt] = useState(0);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick(t => t + 1), []);
  const [bill, setBill] = useState<Bill | null>(null);
  const [billError, setBillError] = useState('');
  const [detail, setDetail] = useState<number | null>(null);

  useEffect(() => {
    if (!user || !canTill) return;
    const ctrl = new AbortController();
    getJSON<CurrentShift>('/api/shifts/current', ctrl.signal)
      .then(d => { if (d) { setData(d); setReadAt(Date.now()); setError(''); } })
      .catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [tick, user, canTill]);

  // an open shift's figures move with every bill: refresh on return to this tab and every minute
  useEffect(() => {
    if (!data?.shift) return;
    const t = setInterval(reload, 60_000);
    window.addEventListener('focus', reload);
    return () => { clearInterval(t); window.removeEventListener('focus', reload); };
  }, [data?.shift, reload]);

  const [scopeChoice, setScope] = useState<'mine' | 'all' | null>(null);
  const scope = scopeChoice ?? (canTill ? 'mine' : 'all');
  const history = usePagedList<Shift>(scope, (page, size) => `/api/shifts?scope=${scope}&status=closed&page=${page}&page_size=${size}`, 10);
  const reloadHistory = history.reload;
  const reloadHistoryRef = useRef(reloadHistory);
  useEffect(() => { reloadHistoryRef.current = reloadHistory; }, [reloadHistory]);

  const openBill = useCallback((id: number) => {
    setBillError('');
    getJSON<Bill>(`/api/bills/${id}`).then(b => b && setBill(b)).catch(e => setBillError(e.message));
  }, []);

  if (!user) return null;
  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-6xl">
        <PageHeader icon={Clock} title={user.role === 'Cashier' ? 'My Shift' : 'Shifts'}
          description={canTill
            ? 'Clock in with the cash in the drawer, bill during your shift, and clock out with a cash count. UPI and card payments are recorded separately and never counted as drawer cash.'
            : 'Every cashier shift with its cash count, read-only. Shifts are opened and closed at the till.'} />

        {billError && <div className="mb-4"><ErrorBox message={billError} onRetry={() => setBillError('')} /></div>}

        {canTill && (error ? <ErrorBox message={error} onRetry={reload} />
          : !data ? <Skeleton rows={2} h="h-32" />
          : data.shift ? <OpenShift key={data.shift.id} data={data} readAt={readAt} onChanged={reload} onOpenBill={openBill}
              onClosed={() => reloadHistoryRef.current()} />
          : data.can_sell === false
            ? <p role="note" className="rounded-xl bg-mist px-4 py-3 text-sm text-ink/70">Your role does not sell at the till, so it has no shift to open.</p>
          : <ClockIn last={data.last_closed} required={data.required} onOpened={reload} />)}

        <section aria-labelledby="past-h" className={canTill ? 'mt-8' : ''}>
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2 id="past-h" className="font-display flex items-center gap-2 text-xl font-semibold"><History size={19} aria-hidden="true" /> Past shifts</h2>
            {seesAll && canTill && (
              <div role="group" aria-label="Whose shifts" className="flex rounded-lg border border-ink/15 bg-surface p-0.5 text-sm font-semibold">
                {(['mine', 'all'] as const).map(s => (
                  <button key={s} onClick={() => setScope(s)} aria-pressed={scope === s}
                    className={`rounded-md px-3 py-1.5 ${scope === s ? 'bg-primary text-on-primary' : 'text-ink/70 hover:bg-mist'} ${FOCUS}`}>
                    {s === 'mine' ? 'Mine' : 'All cashiers'}
                  </button>
                ))}
              </div>
            )}
          </div>
          <div className={`${CARD} overflow-hidden`}>
            {history.error ? <div className="p-4"><ErrorBox message={history.error} onRetry={history.reload} /></div>
              : history.items === null ? <div className="p-4"><Skeleton rows={3} h="h-10" /></div>
              : history.items.length === 0 ? <EmptyState compact icon={CalendarClock} title="No closed shifts yet" text="Each shift appears here with its cash count once it is closed." />
              : <PastShifts items={history.items} showCashier={scope === 'all'} onOpen={setDetail} />}
            {history.data && <Pagination page={history.page} pages={history.data.pages} onPage={history.setPage} busy={history.loading} label="Shifts" />}
          </div>
        </section>
      </div>

      {detail !== null && <ShiftDetailModal id={detail} onClose={() => setDetail(null)} onOpenBill={openBill} />}
      {bill && <BillModal bill={bill} reprint onClose={() => setBill(null)} />}
    </div>
  );
}

function DiffBadge({ diff, result }: { diff: number; result: Result }) {
  return (
    <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 tabular-nums ${RESULT_TONE[result]}`}>
      {result === 'matched' ? RESULT_LABEL.matched : `${RESULT_LABEL[result]} ${inr(Math.abs(diff))}`}
    </span>
  );
}

const Row = ({ k, v, strong = false }: { k: React.ReactNode; v: React.ReactNode; strong?: boolean }) => (
  <div className="flex justify-between gap-3">
    <dt className={strong ? 'font-semibold' : 'text-ink/60'}>{k}</dt>
    <dd className={`text-right tabular-nums ${strong ? 'text-base font-bold' : 'font-semibold'}`}>{v}</dd>
  </div>
);

/** Opening + cash sales + cash on accounts − cash refunds = expected; then counted and the difference, when known. */
function Reconciliation({ opening, cashSales, cashReceipts, cashRefunds, expected, counted }: {
  opening: number; cashSales: number; cashReceipts: number | null; cashRefunds: number; expected: number; counted?: number | null;
}) {
  const diff = counted == null ? null : round2(counted - expected);
  return (
    <dl className="space-y-2 text-sm" aria-label="Cash reconciliation">
      <Row k="Opening cash" v={inr(opening)} />
      <Row k="+ Cash sales" v={inr(cashSales)} />
      {!!cashReceipts && <Row k="+ Cash paid on customer accounts" v={inr(cashReceipts)} />}
      <Row k="− Cash refunds paid" v={cashRefunds ? `−${inr(cashRefunds)}` : inr(0)} />
      <div className="border-t border-ink/12 pt-2"><Row k="Expected cash" v={<span data-testid="expected-cash">{inr(expected)}</span>} strong /></div>
      {counted != null && diff != null && (
        <>
          <Row k="Actual counted cash" v={inr(counted)} />
          <div className={`flex items-center justify-between rounded-lg px-3 py-2 font-semibold ${RESULT_TONE[resultOf(diff)]}`}>
            <span>{diff === 0 ? 'Cash balanced' : diff < 0 ? 'Cash shortage' : 'Cash excess'}</span>
            <span data-testid="cash-difference" className="tabular-nums">{diff === 0 ? inr(0) : `${diff < 0 ? '−' : '+'}${inr(Math.abs(diff))}`}</span>
          </div>
        </>
      )}
    </dl>
  );
}

function ClockIn({ last, required, onOpened }: { last: Shift | null; required: boolean; onOpened: () => void }) {
  const [cash, setCash] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [error, setError] = useState('');
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busyRef.current) return;
    const value = amount(cash);
    if (value === null) { setError(cash.trim() ? 'Enter rupees with at most 2 decimals, for example 2000 or 1500.50.' : 'Opening cash is required: count the drawer and enter the amount (0 if it is empty).'); return; }
    if (value > 1_000_000) { setError('Opening cash cannot be more than ₹10,00,000.'); return; }
    busyRef.current = true;
    setBusy(true);
    setError('');
    const r = await send('/api/shifts/open', 'POST', { opening_cash: value.toFixed(2), note: note.trim() || null });
    busyRef.current = false;
    setBusy(false);
    if (r.ok) onOpened(); else setError(r.error);
  };
  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Card title="Start your shift">
        {required && (
          <p className="mb-4 rounded-lg bg-warn-soft px-3 py-2 text-sm text-warn-strong ring-1 ring-accent/40">
            Billing and held bills open once you clock in (for cashiers, refunds too).
          </p>
        )}
        <form onSubmit={submit} noValidate className="space-y-4">
          <div>
            <label htmlFor="opening" className="mb-1.5 block text-sm font-semibold">Opening cash in the drawer ₹ <span className="text-danger-strong">*</span></label>
            <input id="opening" inputMode="decimal" autoFocus value={cash} required onChange={e => setCash(e.target.value.replace(/[^\d.]/g, ''))}
              placeholder="0.00" aria-invalid={!!error || undefined} aria-describedby={error ? 'open-err' : 'open-help'} className={`${INPUT} text-2xl tabular-nums`} />
            <p id="open-help" className="mt-1 text-xs text-ink/55">Count the notes and coins before the first bill. It is saved with the shift and cannot be changed later.</p>
          </div>
          <div>
            <label htmlFor="open-note" className="mb-1.5 block text-sm font-semibold">Note <span className="font-normal text-ink/55">(optional)</span></label>
            <input id="open-note" value={note} maxLength={300} onChange={e => setNote(e.target.value)} placeholder="For example: float from the safe" className={INPUT} />
          </div>
          {error && <p id="open-err" role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
          <button type="submit" disabled={busy} className={`w-full py-3 text-lg ${PRIMARY_BTN}`}><LogIn size={19} /> {busy ? 'Starting…' : 'Clock in'}</button>
        </form>
      </Card>
      <Card title="Last shift">
        {last?.summary ? (
          <dl className="space-y-2 text-sm">
            <Row k="Clock in" v={dateTime(last.opened_at)} />
            <Row k="Clock out" v={dateTime(last.closed_at)} />
            <Row k="Duration" v={duration(last.duration_minutes)} />
            <Row k="Bills" v={String(last.summary.bills)} />
            <Row k="Expected cash" v={inr(last.summary.expected_cash)} />
            <Row k="Counted" v={inr(last.closing_cash ?? 0)} />
            <div className="flex justify-between pt-1"><dt className="text-ink/60">Result</dt><dd><DiffBadge diff={last.summary.cash_difference} result={last.summary.result} /></dd></div>
          </dl>
        ) : <p className="text-sm text-ink/60">This is your first shift in GROZIA.</p>}
      </Card>
    </div>
  );
}

function OpenShift({ data, readAt, onChanged, onClosed, onOpenBill }: {
  data: CurrentShift; readAt: number; onChanged: () => void; onClosed: () => void; onOpenBill: (id: number) => void;
}) {
  const s = data.shift!;
  const f = s.live!;
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30_000); return () => clearInterval(t); }, []);
  const minutes = liveMinutes(s, readAt || now, Math.max(now, readAt));
  const serverNowIso = new Date(Date.parse(s.server_time) + Math.max(0, now - readAt)).toISOString();
  const overnight = minutes >= 24 * 60 || istDay(s.opened_at) !== istDay(serverNowIso);

  const [closing, setClosing] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [counted, setCounted] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [error, setError] = useState('');
  const [closed, setClosed] = useState<Shift | null>(null);
  const value = amount(counted);
  const diff = value === null ? null : round2(value - f.expected_cash);
  const noteNeeded = diff !== null && diff !== 0;

  const review = () => {
    if (value === null) { setError(counted.trim() ? 'Enter the counted cash in rupees with at most 2 decimals (no minus sign).' : 'Enter the cash you counted in the drawer.'); return; }
    if (noteNeeded && note.trim().length < 3) { setError(`Explain the cash ${diff! < 0 ? 'shortage' : 'excess'} of ${inr(Math.abs(diff!))} in the note (at least 3 characters).`); return; }
    setError('');
    setReviewing(true);
  };

  const confirmClose = async () => {
    if (busyRef.current || value === null) return;     // one request, however many clicks
    busyRef.current = true;
    setBusy(true);
    setError('');
    const r = await send<Shift>(`/api/shifts/${s.id}/close`, 'POST',
      { closing_cash: value.toFixed(2), note: note.trim() || null, expected_cash: f.expected_cash.toFixed(2) });
    busyRef.current = false;
    setBusy(false);
    setReviewing(false);
    if (r.ok) { setClosed(r.data); onClosed(); }
    else { setError(r.error); onChanged(); }             // the shift stays open; fresh figures are loaded
  };

  if (closed?.summary) {
    const sum = closed.summary;
    return (
      <Card title={<span className="flex items-center gap-2"><CheckCircle2 size={20} className="text-success" aria-hidden="true" /> Shift closed</span>}>
        <div role="status" className="grid gap-6 sm:grid-cols-2">
          <dl className="space-y-2 text-sm">
            <Row k="Clock in" v={dateTime(closed.opened_at)} />
            <Row k="Clock out" v={dateTime(closed.closed_at)} />
            <Row k="Duration" v={duration(closed.duration_minutes)} />
            <Row k="Bills" v={String(sum.bills)} />
            {closed.closing_note && <Row k="Note" v={<span className="font-normal">“{closed.closing_note}”</span>} />}
          </dl>
          <Reconciliation opening={closed.opening_cash} cashSales={sum.cash_sales} cashReceipts={sum.cash_receipts} cashRefunds={sum.cash_refunds}
            expected={sum.expected_cash} counted={closed.closing_cash} />
        </div>
        <p className="mt-4 text-sm text-ink/60">UPI {inr(sum.upi_sales)} and card {inr(sum.card_sales)} were recorded separately. The shift is saved in Past shifts and cannot be changed.</p>
        <button onClick={onChanged} className={`mt-4 ${PRIMARY_BTN}`}>Done</button>
      </Card>
    );
  }

  return (
    <>
      <div role="status" className="mb-5 rounded-2xl bg-inverse px-5 py-4 text-white">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <p className="flex items-center gap-2 font-display text-lg font-bold"><span className="h-2.5 w-2.5 rounded-full bg-success-bright" aria-hidden="true" /> Shift active</p>
            <p className="text-sm text-white/80">
              Clocked in <span data-testid="clock-in" className="font-semibold text-white">{dateTime(s.opened_at)}</span>
              {' · '}running <span data-testid="shift-duration" className="font-semibold text-white">{duration(minutes)}</span>
              {' · '}opening cash {inr(s.opening_cash)}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Link href="/billing" className={`inline-flex min-h-[40px] items-center gap-2 rounded-xl px-4 text-sm font-semibold bg-primary text-on-primary shadow-sm hover:bg-primary-hover ${FOCUS}`}>
              <ReceiptText size={17} /> Go to billing
            </Link>
            {!closing && (
              <button onClick={() => { setClosing(true); setCounted(''); setNote(''); setError(''); }}
                className={`inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-white/12 px-4 text-sm font-semibold ring-1 ring-white/25 hover:bg-white/20 ${FOCUS}`}>
                <LogOut size={17} /> Close shift
              </button>
            )}
          </div>
        </div>
        {overnight && (
          <p role="alert" className="mt-3 flex gap-2 rounded-lg bg-warn-soft px-3 py-2 text-sm text-warn-strong">
            <AlertTriangle size={17} className="mt-0.5 shrink-0" aria-hidden="true" />
            <span>This shift started on {day(s.opened_at)} and was never closed, so it has run for {duration(minutes)}. Count the drawer and close it now; then clock in again for today.</span>
          </p>
        )}
      </div>

      <div className="mb-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <section aria-labelledby="sales-h">
          <h2 id="sales-h" className="mb-3 text-sm font-semibold uppercase tracking-wide text-ink/55">Sales in this shift</h2>
          <dl className="grid grid-cols-2 gap-3 sm:gap-4">
            <StatCard label="Bills" value={f.bills} icon={ReceiptText} hint={f.cancelled_bills ? `${inr(f.sales)} · ${f.cancelled_bills} cancelled (not counted)` : inr(f.sales)} />
            <StatCard label="Cash sales" value={inr(f.cash_sales)} icon={Banknote} tone="good" hint="Goes into the drawer" />
            <StatCard label="UPI sales" value={inr(f.upi_sales)} icon={Smartphone} hint="Not drawer cash" />
            <StatCard label="Card sales" value={inr(f.card_sales)} icon={CreditCard} hint="Not drawer cash" />
            <StatCard label="Refunds paid" value={inr(f.refunds)} icon={Undo2} tone={f.cash_refunds ? 'warn' : 'neutral'}
              hint={f.refund_count ? `${f.refund_count} refund${f.refund_count === 1 ? '' : 's'}, ${inr(f.cash_refunds)} in cash` : 'None'} />
            <StatCard label="Held bills" value={data.held.length} icon={PauseCircle} href="/billing" hint={data.held.length ? 'Waiting in Billing (not sales)' : 'None'} />
          </dl>
        </section>
        <section aria-labelledby="recon-h" className={`${CARD} p-5`}>
          <h2 id="recon-h" className="mb-3 flex items-center gap-2 font-display text-lg font-semibold"><Wallet size={18} aria-hidden="true" /> Cash in the drawer</h2>
          <Reconciliation opening={s.opening_cash} cashSales={f.cash_sales} cashReceipts={f.cash_receipts} cashRefunds={f.cash_refunds} expected={f.expected_cash} />
          <p className="mt-3 text-xs text-ink/55">UPI and card sales, and refunds paid by UPI or card, never touch the drawer. Held and cancelled bills are not counted.</p>
        </section>
      </div>

      {closing && (
        <Card title="Close shift" className="mb-5">
          <div className="grid gap-5 md:grid-cols-2">
            <div className="space-y-4">
              <div>
                <label htmlFor="counted" className="mb-1.5 block text-sm font-semibold">Actual cash counted in the drawer ₹</label>
                <input id="counted" autoFocus inputMode="decimal" value={counted} disabled={busy}
                  onChange={e => { setCounted(e.target.value.replace(/[^\d.]/g, '')); setError(''); }}
                  placeholder="0.00" className={`${INPUT} text-2xl tabular-nums`} aria-describedby="close-help" />
                <p id="close-help" className="mt-1 text-xs text-ink/55">Count notes and coins only. UPI and card are not in the drawer.</p>
              </div>
              <div>
                <label htmlFor="close-note" className="mb-1.5 block text-sm font-semibold">
                  Note {noteNeeded ? <span className="font-normal text-danger-strong">(required: explain the difference)</span> : <span className="font-normal text-ink/55">(optional)</span>}
                </label>
                <textarea id="close-note" rows={2} value={note} maxLength={500} disabled={busy} onChange={e => { setNote(e.target.value); setError(''); }} className={INPUT} />
              </div>
            </div>
            <div className="rounded-xl bg-mist p-4" aria-live="polite">
              <Reconciliation opening={s.opening_cash} cashSales={f.cash_sales} cashReceipts={f.cash_receipts} cashRefunds={f.cash_refunds}
                expected={f.expected_cash} counted={value} />
              {value === null && <p className="mt-3 rounded-md bg-surface px-3 py-2 text-center text-sm text-ink/60">Enter the counted cash to see the difference</p>}
            </div>
          </div>
          {error && <p role="alert" className="mt-4 rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <button onClick={() => { setClosing(false); setError(''); }} disabled={busy} className={SECONDARY_BTN}>Keep the shift open</button>
            <button onClick={review} disabled={busy} className={PRIMARY_BTN}><LogOut size={18} /> Review and close</button>
          </div>
        </Card>
      )}

      {reviewing && value !== null && (
        <Modal title="Close this shift?" onClose={() => !busy && setReviewing(false)} dismissible={!busy}
          footer={
            <div className="flex flex-wrap justify-end gap-2">
              <button onClick={() => setReviewing(false)} disabled={busy} className={SECONDARY_BTN}>Back</button>
              <button onClick={confirmClose} disabled={busy} className={PRIMARY_BTN}><CheckCircle2 size={18} /> {busy ? 'Closing…' : 'Confirm and close shift'}</button>
            </div>
          }>
          <div className="px-6 py-5">
          <dl className="mb-4 space-y-2 text-sm">
            <Row k="Clock in" v={dateTime(s.opened_at)} />
            <Row k="Duration" v={duration(minutes)} />
            <Row k="Bills" v={String(f.bills)} />
          </dl>
          <div className="rounded-xl bg-mist p-4">
            <Reconciliation opening={s.opening_cash} cashSales={f.cash_sales} cashReceipts={f.cash_receipts} cashRefunds={f.cash_refunds}
              expected={f.expected_cash} counted={value} />
          </div>
          {note.trim() && <p className="mt-3 text-sm"><span className="text-ink/60">Note:</span> “{note.trim()}”</p>}
          <p className="mt-3 text-xs text-ink/55">Once closed, the shift and its cash count are saved as they are and cannot be edited.</p>
          </div>
        </Modal>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
        <Card title="Bills in this shift" padded={false}>
          <BillsTable bills={data.recent_bills} onOpen={onOpenBill}
            empty={<EmptyState compact icon={ReceiptText} title="No bills yet in this shift" action={<Link href="/billing" className={PRIMARY_BTN}>Start billing</Link>} />} />
        </Card>
        <Card title="Held bills (not sales)" padded={false}>
          <HeldList held={data.held} />
        </Card>
      </div>
    </>
  );
}

function BillsTable({ bills, onOpen, empty }: { bills: ShiftBill[]; onOpen: (id: number) => void; empty: React.ReactNode }) {
  if (bills.length === 0) return <>{empty}</>;
  return (
    <ul className="divide-y divide-ink/8" aria-label="Bills in this shift">
      {bills.map(b => (
        <li key={b.id}>
          <button onClick={() => onOpen(b.id)} className={`flex w-full flex-wrap items-center justify-between gap-x-4 gap-y-1 px-5 py-3 text-left text-sm hover:bg-mist ${FOCUS}`}>
            <span className="min-w-0">
              <span className="font-semibold tabular-nums underline-offset-2 hover:underline">{b.bill_number}</span>
              <span className="text-ink/60"> · {dateTime(b.created_at)}</span>
              <span className="block text-xs text-ink/60">{b.customer || 'Walk-in customer'}</span>
            </span>
            <span className="flex items-center gap-2">
              <span className="text-xs text-ink/60">{paymentSummary({ payment_method: b.payment_method as Bill['payment_method'] })}</span>
              {b.payment_status === 'cancelled'
                ? <span className="rounded-full bg-danger-soft px-2 py-0.5 text-xs font-semibold text-danger-strong">Cancelled</span>
                : <span className="rounded-full bg-success-soft px-2 py-0.5 text-xs font-semibold text-success-strong">Paid</span>}
              <span className={`font-semibold tabular-nums ${b.payment_status === 'cancelled' ? 'text-ink/45 line-through' : ''}`}>{inr(b.total)}</span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function HeldList({ held }: { held: HeldInShift[] }) {
  if (held.length === 0) return <p className="px-5 py-4 text-sm text-ink/60">No bills on hold.</p>;
  return (
    <ul className="divide-y divide-ink/8" aria-label="Held bills">
      {held.map(h => (
        <li key={h.id} className="px-5 py-3 text-sm">
          <p className="flex justify-between gap-2"><span className="font-semibold tabular-nums">{h.reference}</span><span className="text-xs text-ink/60">{dateTime(h.created_at)}</span></p>
          <p className="text-xs text-ink/60">{h.customer_name || h.customer_phone || 'No customer'} · {h.items} item{h.items === 1 ? '' : 's'}</p>
        </li>
      ))}
      <li className="px-5 py-2.5 text-xs"><Link href="/billing" className="font-semibold text-success hover:underline">Resume them in Billing</Link></li>
    </ul>
  );
}

function PastShifts({ items, showCashier, onOpen }: { items: Shift[]; showCashier: boolean; onOpen: (id: number) => void }) {
  const th = 'px-3 py-2.5 font-semibold';
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[980px] text-left text-sm">
        <thead className="bg-mist text-xs uppercase tracking-wide text-ink/55">
          <tr>
            <th className={th}>Shift date</th>
            {showCashier && <th className={th}>Cashier</th>}
            <th className={th}>In – out</th>
            <th className={th}>Duration</th>
            <th className={`${th} text-right`}>Bills</th>
            <th className={`${th} text-right`}>Opening</th>
            <th className={`${th} text-right`}>Cash sales</th>
            <th className={`${th} text-right`}>Cash refunds</th>
            <th className={`${th} text-right`}>Expected</th>
            <th className={`${th} text-right`}>Counted</th>
            <th className={`${th} text-right`}>Result</th>
          </tr>
        </thead>
        <tbody>
          {items.map(s => {
            const sum = s.summary!;
            return (
              <tr key={s.id} className="border-t border-ink/8 align-top hover:bg-mist/60">
                <td className="px-3 py-3">
                  <button onClick={() => onOpen(s.id)} className={`font-semibold text-success hover:underline ${FOCUS}`} aria-label={`Shift of ${day(s.opened_at)}: details`}>{day(s.opened_at)}</button>
                  {s.closing_note && <p className="mt-0.5 max-w-[14rem] text-xs text-ink/65">“{s.closing_note}”</p>}
                  {s.closed_by && s.closed_by !== s.cashier && <p className="text-xs text-ink/55">closed by {s.closed_by}</p>}
                </td>
                {showCashier && <td className="px-3 py-3">{s.cashier}</td>}
                <td className="whitespace-nowrap px-3 py-3 tabular-nums">{time(s.opened_at)} – {istDay(s.opened_at) === istDay(s.closed_at!) ? time(s.closed_at) : dateTime(s.closed_at)}</td>
                <td className="whitespace-nowrap px-3 py-3">{duration(s.duration_minutes)}</td>
                <td className="px-3 py-3 text-right tabular-nums">{sum.bills}</td>
                <td className="px-3 py-3 text-right tabular-nums">{inr(s.opening_cash)}</td>
                <td className="px-3 py-3 text-right tabular-nums">{inr(sum.cash_sales)}</td>
                <td className="px-3 py-3 text-right tabular-nums">{inr(sum.cash_refunds)}</td>
                <td className="px-3 py-3 text-right tabular-nums">{inr(sum.expected_cash)}</td>
                <td className="px-3 py-3 text-right tabular-nums">{inr(s.closing_cash ?? 0)}</td>
                <td className="px-3 py-3 text-right"><DiffBadge diff={sum.cash_difference} result={sum.result} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ShiftDetailModal({ id, onClose, onOpenBill }: { id: number; onClose: () => void; onOpenBill: (id: number) => void }) {
  const [d, setD] = useState<ShiftDetail | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<ShiftDetail>(`/api/shifts/${id}`, ctrl.signal).then(x => x && setD(x)).catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [id]);
  const sum = d?.summary;
  return (
    <Modal title={d ? `Shift of ${day(d.opened_at)}${d.cashier ? ` · ${d.cashier}` : ''}` : 'Shift'} onClose={onClose} size="lg">
      <div className="px-6 py-5">
      {error ? <ErrorBox message={error} /> : !d || !sum ? <Skeleton rows={3} h="h-10" /> : (
        <div className="space-y-5">
          <div className="grid gap-6 sm:grid-cols-2">
            <dl className="space-y-2 text-sm">
              <Row k="Clock in" v={dateTime(d.opened_at)} />
              <Row k="Clock out" v={dateTime(d.closed_at)} />
              <Row k="Duration" v={duration(d.duration_minutes)} />
              <Row k="Bills" v={String(sum.bills)} />
              <Row k="UPI · card" v={`${inr(sum.upi_sales)} · ${inr(sum.card_sales)}`} />
              {d.closed_by && d.closed_by !== d.cashier && <Row k="Closed by" v={d.closed_by} />}
              <Row k="Closing note" v={<span className="font-normal">{d.closing_note ? `“${d.closing_note}”` : '—'}</span>} />
            </dl>
            <Reconciliation opening={d.opening_cash} cashSales={sum.cash_sales} cashReceipts={sum.cash_receipts} cashRefunds={sum.cash_refunds}
              expected={sum.expected_cash} counted={d.closing_cash} />
          </div>
          <div className={`${CARD} overflow-hidden`}>
            <BillsTable bills={d.bills} onOpen={onOpenBill} empty={<p className="px-5 py-4 text-sm text-ink/60">No bills in this shift.</p>} />
          </div>
          <p className="text-xs text-ink/55">Figures saved at clock-out. A closed shift cannot be edited.</p>
        </div>
      )}
      </div>
    </Modal>
  );
}
