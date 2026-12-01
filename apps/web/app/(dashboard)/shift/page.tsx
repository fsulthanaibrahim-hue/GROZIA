'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import {
  Banknote, CalendarClock, CheckCircle2, Clock, CreditCard, History, LogIn, LogOut, PauseCircle, ReceiptText, Smartphone, Undo2, Wallet,
} from 'lucide-react';
import { dateTime, getJSON, inr, paymentSummary, Bill } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { CurrentShift, RESULT_LABEL, Shift, duration } from '@/lib/shifts';
import { usePagedList } from '@/lib/pagination';
import { useCurrentUser } from '@/lib/user-context';
import { FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { Card, EmptyState, PageHeader, StatCard } from '@/components/ui';
import { Pagination } from '@/components/pagination';

const amount = (raw: string) => {
  const n = Number(raw);
  return raw.trim() !== '' && Number.isFinite(n) && n >= 0 && /^\d+(\.\d{1,2})?$/.test(raw.trim()) ? Math.round(n * 100) / 100 : null;
};

/** My Shift: clock in with the opening cash, watch the shift's figures, clock out with the counted cash. */
export default function ShiftPage() {
  const user = useCurrentUser();
  const seesAll = user?.role === 'Owner' || user?.role === 'Store Manager';
  const [data, setData] = useState<CurrentShift | null>(null);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick(t => t + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<CurrentShift>('/api/shifts/current', ctrl.signal)
      .then(d => { if (d) { setData(d); setError(''); } })
      .catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [tick]);

  // the open shift's figures move with every bill: refresh when the cashier comes back to this tab, and every minute
  useEffect(() => {
    if (!data?.shift) return;
    const t = setInterval(reload, 60_000);
    window.addEventListener('focus', reload);
    return () => { clearInterval(t); window.removeEventListener('focus', reload); };
  }, [data?.shift, reload]);

  const [scope, setScope] = useState<'mine' | 'all'>('mine');
  const history = usePagedList<Shift>(scope, (page, size) => `/api/shifts?scope=${scope}&status=closed&page=${page}&page_size=${size}`, 10);
  const reloadHistory = history.reload;
  const reloadHistoryRef = useRef(reloadHistory);
  useEffect(() => { reloadHistoryRef.current = reloadHistory; }, [reloadHistory]);
  useEffect(() => { if (tick) reloadHistory(); }, [tick, reloadHistory]); // a shift just closed: it belongs in the list

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-6 text-[#17261F] sm:px-8 sm:py-8">
      <div className="mx-auto max-w-6xl">
        <PageHeader icon={Clock} title="My Shift"
          description="Clock in with the cash in the drawer, bill during your shift, and clock out with a cash count. UPI and card payments are recorded separately and are never counted as cash." />

        {error ? <ErrorBox message={error} onRetry={reload} />
          : !data ? <Skeleton rows={2} h="h-32" />
          : data.shift ? <OpenShift data={data} onChanged={reload} onClosed={() => reloadHistoryRef.current()} />
          : <ClockIn last={data.last_closed} required={data.required} onOpened={reload} />}

        <section aria-labelledby="past-h" className="mt-8">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h2 id="past-h" className="font-display flex items-center gap-2 text-xl font-semibold"><History size={19} aria-hidden="true" /> Past shifts</h2>
            {seesAll && (
              <div role="group" aria-label="Whose shifts" className="flex rounded-lg border border-[#17261F]/15 bg-white p-0.5 text-sm font-semibold">
                {(['mine', 'all'] as const).map(s => (
                  <button key={s} onClick={() => setScope(s)} aria-pressed={scope === s}
                    className={`rounded-md px-3 py-1.5 ${scope === s ? 'bg-[#17261F] text-white' : 'text-[#17261F]/70 hover:bg-[#F6F9F4]'} ${FOCUS}`}>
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
              : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[760px] text-left text-sm">
                    <thead className="bg-[#F6F9F4] text-xs uppercase tracking-wide text-[#17261F]/55">
                      <tr>
                        <th className="px-4 py-2.5 font-semibold">Shift</th>
                        {scope === 'all' && <th className="px-4 py-2.5 font-semibold">Cashier</th>}
                        <th className="px-4 py-2.5 text-right font-semibold">Bills</th>
                        <th className="px-4 py-2.5 text-right font-semibold">Cash · UPI · Card</th>
                        <th className="px-4 py-2.5 text-right font-semibold">Expected</th>
                        <th className="px-4 py-2.5 text-right font-semibold">Counted</th>
                        <th className="px-4 py-2.5 text-right font-semibold">Difference</th>
                      </tr>
                    </thead>
                    <tbody>
                      {history.items.map(s => {
                        const sum = s.summary!;
                        return (
                          <tr key={s.id} className="border-t border-[#17261F]/8 align-top">
                            <td className="px-4 py-3">
                              <p className="font-semibold">{dateTime(s.opened_at)}</p>
                              <p className="text-xs text-[#17261F]/55">{duration(s.duration_minutes)}{s.closed_by && s.closed_by !== s.cashier ? ` · closed by ${s.closed_by}` : ''}</p>
                              {s.closing_note && <p className="mt-0.5 max-w-xs text-xs text-[#17261F]/65">“{s.closing_note}”</p>}
                            </td>
                            {scope === 'all' && <td className="px-4 py-3">{s.cashier}</td>}
                            <td className="px-4 py-3 text-right tabular-nums">{sum.bills}</td>
                            <td className="px-4 py-3 text-right tabular-nums">{inr(sum.cash_sales)} · {inr(sum.upi_sales)} · {inr(sum.card_sales)}</td>
                            <td className="px-4 py-3 text-right tabular-nums">{inr(sum.expected_cash)}</td>
                            <td className="px-4 py-3 text-right tabular-nums">{inr(s.closing_cash ?? 0)}</td>
                            <td className="px-4 py-3 text-right"><DiffBadge diff={sum.cash_difference} result={sum.result} /></td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            {history.data && <Pagination page={history.page} pages={history.data.pages} onPage={history.setPage} busy={history.loading} label="Shifts" />}
          </div>
        </section>
      </div>
    </div>
  );
}

function DiffBadge({ diff, result }: { diff: number; result: 'matched' | 'short' | 'excess' }) {
  const cls = result === 'matched' ? 'bg-[#E3F2E8] text-[#1F5A34]' : result === 'short' ? 'bg-[#FDECEA] text-[#B42318]' : 'bg-[#FFF4D6] text-[#8A5A00]';
  return (
    <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold tabular-nums ${cls}`}>
      {result === 'matched' ? RESULT_LABEL.matched : `${RESULT_LABEL[result]} ${inr(Math.abs(diff))}`}
    </span>
  );
}

function ClockIn({ last, required, onOpened }: { last: Shift | null; required: boolean; onOpened: () => void }) {
  const [cash, setCash] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const value = amount(cash);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (value === null) { setError('Enter the opening cash in rupees, for example 2000 or 1500.50.'); return; }
    setBusy(true);
    setError('');
    const r = await send('/api/shifts/open', 'POST', { opening_cash: value, note: note.trim() || null });
    setBusy(false);
    if (r.ok) onOpened(); else setError(r.error);
  };
  return (
    <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Card title="Start your shift">
        {required && (
          <p className="mb-4 rounded-lg bg-[#FFF6DD] px-3 py-2 text-sm text-[#6B4E00] ring-1 ring-[#F2B705]/40">
            Billing, held bills and refunds open once you clock in.
          </p>
        )}
        <form onSubmit={submit} noValidate className="space-y-4">
          <div>
            <label htmlFor="opening" className="mb-1.5 block text-sm font-semibold">Opening cash in the drawer ₹</label>
            <input id="opening" inputMode="decimal" autoFocus value={cash} onChange={e => setCash(e.target.value.replace(/[^\d.]/g, ''))}
              placeholder="0.00" aria-invalid={!!error || undefined} aria-describedby={error ? 'open-err' : 'open-help'} className={`${INPUT} text-2xl tabular-nums`} />
            <p id="open-help" className="mt-1 text-xs text-[#17261F]/55">Count the notes and coins in the drawer before the first bill.</p>
          </div>
          <div>
            <label htmlFor="open-note" className="mb-1.5 block text-sm font-semibold">Note <span className="font-normal text-[#17261F]/55">(optional)</span></label>
            <input id="open-note" value={note} maxLength={300} onChange={e => setNote(e.target.value)} placeholder="For example: float from the safe" className={INPUT} />
          </div>
          {error && <p id="open-err" role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
          <button type="submit" disabled={busy} className={`w-full py-3 text-lg ${PRIMARY_BTN}`}><LogIn size={19} /> {busy ? 'Starting…' : 'Clock in'}</button>
        </form>
      </Card>
      <Card title="Last shift">
        {last?.summary ? (
          <dl className="space-y-2 text-sm">
            <Row k="Started" v={dateTime(last.opened_at)} />
            <Row k="Ended" v={dateTime(last.closed_at)} />
            <Row k="Bills" v={String(last.summary.bills)} />
            <Row k="Expected cash" v={inr(last.summary.expected_cash)} />
            <Row k="Counted" v={inr(last.closing_cash ?? 0)} />
            <div className="flex justify-between pt-1"><dt className="text-[#17261F]/60">Result</dt><dd><DiffBadge diff={last.summary.cash_difference} result={last.summary.result} /></dd></div>
          </dl>
        ) : <p className="text-sm text-[#17261F]/60">This is your first shift in GROZIA.</p>}
      </Card>
    </div>
  );
}

const Row = ({ k, v }: { k: string; v: React.ReactNode }) => (
  <div className="flex justify-between gap-3"><dt className="text-[#17261F]/60">{k}</dt><dd className="text-right font-semibold tabular-nums">{v}</dd></div>
);

function OpenShift({ data, onChanged, onClosed }: { data: CurrentShift; onChanged: () => void; onClosed: () => void }) {
  const s = data.shift!;
  const f = s.live!;
  const [closing, setClosing] = useState(false);
  const [counted, setCounted] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [closed, setClosed] = useState<Shift | null>(null);
  const value = amount(counted);
  const diff = value === null ? null : Math.round((value - f.expected_cash) * 100) / 100;

  const close = async () => {
    if (value === null) { setError('Enter the cash you counted in the drawer.'); return; }
    if (diff !== 0 && note.trim().length < 3) { setError('Explain the difference in the note before closing the shift.'); return; }
    setBusy(true);
    setError('');
    const r = await send<Shift>(`/api/shifts/${s.id}/close`, 'POST', { closing_cash: value, note: note.trim() || null });
    setBusy(false);
    if (r.ok) { setClosed(r.data); onClosed(); } else setError(r.error);
  };

  if (closed?.summary) {
    const sum = closed.summary;
    return (
      <Card title={<span className="flex items-center gap-2"><CheckCircle2 size={20} className="text-[#1F7A4D]" aria-hidden="true" /> Shift closed</span>}>
        <div role="status" className="grid gap-4 sm:grid-cols-2">
          <dl className="space-y-2 text-sm">
            <Row k="Started" v={dateTime(closed.opened_at)} />
            <Row k="Ended" v={dateTime(closed.closed_at)} />
            <Row k="Duration" v={duration(closed.duration_minutes)} />
            <Row k="Bills" v={String(sum.bills)} />
          </dl>
          <dl className="space-y-2 text-sm">
            <Row k="Opening cash" v={inr(closed.opening_cash)} />
            <Row k="Cash sales" v={inr(sum.cash_sales)} />
            <Row k="Cash refunds" v={sum.cash_refunds ? `−${inr(sum.cash_refunds)}` : inr(0)} />
            <Row k="Expected cash" v={inr(sum.expected_cash)} />
            <Row k="Counted cash" v={inr(closed.closing_cash ?? 0)} />
            <div className="flex justify-between"><dt className="text-[#17261F]/60">Difference</dt><dd><DiffBadge diff={sum.cash_difference} result={sum.result} /></dd></div>
          </dl>
        </div>
        <p className="mt-4 text-sm text-[#17261F]/60">UPI {inr(sum.upi_sales)} and card {inr(sum.card_sales)} were recorded separately. A closed shift cannot be changed.</p>
        <button onClick={onChanged} className={`mt-4 ${SECONDARY_BTN}`}>Done</button>
      </Card>
    );
  }

  return (
    <>
      <div role="status" className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-[#17261F] px-5 py-4 text-white">
        <div>
          <p className="flex items-center gap-2 font-display text-lg font-bold"><span className="h-2.5 w-2.5 rounded-full bg-[#5BD08A]" aria-hidden="true" /> Shift active</p>
          <p className="text-sm text-white/75">Since {dateTime(s.opened_at)} · {duration(s.duration_minutes)} · opening cash {inr(s.opening_cash)}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link href="/billing" className={`inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-[#F2B705] px-4 text-sm font-semibold text-[#17261F] hover:bg-[#FFC928] ${FOCUS}`}>
            <ReceiptText size={17} /> Go to billing
          </Link>
          {!closing && (
            <button onClick={() => { setClosing(true); setCounted(''); setNote(''); setError(''); }}
              className={`inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-white/12 px-4 text-sm font-semibold ring-1 ring-white/25 hover:bg-white/20 ${FOCUS}`}>
              <LogOut size={17} /> Clock out
            </button>
          )}
        </div>
      </div>

      <dl className="mb-5 grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        <StatCard label="Bills" value={f.bills} icon={ReceiptText} hint={f.cancelled_bills ? `${f.cancelled_bills} cancelled (not counted)` : inr(f.sales)} />
        <StatCard label="Cash sales" value={inr(f.cash_sales)} icon={Banknote} tone="good" />
        <StatCard label="UPI sales" value={inr(f.upi_sales)} icon={Smartphone} />
        <StatCard label="Card sales" value={inr(f.card_sales)} icon={CreditCard} />
        <StatCard label="Opening cash" value={inr(s.opening_cash)} icon={Wallet} />
        <StatCard label="Cash refunds paid" value={inr(f.cash_refunds)} icon={Undo2} tone={f.cash_refunds ? 'warn' : 'neutral'}
          hint={f.refund_count ? `${f.refund_count} refund${f.refund_count === 1 ? '' : 's'} (${inr(f.refunds)} in all)` : undefined} />
        <StatCard label="Expected cash now" value={inr(f.expected_cash)} icon={Banknote} hint="Opening + cash sales − cash refunds" />
        <StatCard label="Held bills" value={data.held_bills} icon={PauseCircle} href="/billing" hint={data.held_bills ? 'Waiting in Billing (not sales)' : undefined} />
      </dl>

      {closing && (
        <Card title="Clock out" className="mb-5">
          <div className="grid gap-5 md:grid-cols-2">
            <div className="space-y-4">
              <div>
                <label htmlFor="counted" className="mb-1.5 block text-sm font-semibold">Cash counted in the drawer ₹</label>
                <input id="counted" autoFocus inputMode="decimal" value={counted} onChange={e => setCounted(e.target.value.replace(/[^\d.]/g, ''))}
                  placeholder="0.00" className={`${INPUT} text-2xl tabular-nums`} aria-describedby="diff-live" />
              </div>
              <div>
                <label htmlFor="close-note" className="mb-1.5 block text-sm font-semibold">
                  Note {diff === 0 || diff === null ? <span className="font-normal text-[#17261F]/55">(optional)</span> : <span className="font-normal text-[#B42318]">(required: explain the difference)</span>}
                </label>
                <textarea id="close-note" rows={2} value={note} maxLength={500} onChange={e => setNote(e.target.value)} className={INPUT} />
              </div>
            </div>
            <div className="rounded-xl bg-[#F6F9F4] p-4 text-sm">
              <dl className="space-y-2">
                <Row k="Opening cash" v={inr(s.opening_cash)} />
                <Row k="+ Cash sales" v={inr(f.cash_sales)} />
                <Row k="− Cash refunds" v={inr(f.cash_refunds)} />
                <div className="border-t border-[#17261F]/10 pt-2"><Row k="Expected cash" v={inr(f.expected_cash)} /></div>
              </dl>
              <p id="diff-live" aria-live="polite" className={`mt-3 rounded-md px-3 py-2 text-center font-semibold tabular-nums ${
                diff === null ? 'bg-white text-[#17261F]/60' : diff === 0 ? 'bg-[#E3F2E8] text-[#1F5A34]' : diff < 0 ? 'bg-[#FDECEA] text-[#B42318]' : 'bg-[#FFF4D6] text-[#8A5A00]'}`}>
                {diff === null ? 'Enter the counted cash' : diff === 0 ? 'Cash matches' : diff < 0 ? `Short by ${inr(-diff)}` : `Excess of ${inr(diff)}`}
              </p>
              <p className="mt-2 text-xs text-[#17261F]/55">UPI and card payments are not part of the drawer count.</p>
            </div>
          </div>
          {error && <p role="alert" className="mt-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <button onClick={() => setClosing(false)} disabled={busy} className={SECONDARY_BTN}>Keep the shift open</button>
            <button onClick={close} disabled={busy || value === null} className={PRIMARY_BTN}><LogOut size={18} /> {busy ? 'Closing…' : 'Close shift'}</button>
          </div>
        </Card>
      )}

      <Card title="Bills in this shift" padded={false}>
        {data.recent_bills.length === 0 ? (
          <EmptyState compact icon={ReceiptText} title="No bills yet in this shift" action={<Link href="/billing" className={PRIMARY_BTN}>Start billing</Link>} />
        ) : (
          <ul className="divide-y divide-[#17261F]/8">
            {data.recent_bills.map(b => (
              <li key={b.id} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm">
                <span>
                  <span className="font-semibold tabular-nums">{b.bill_number}</span>
                  <span className="text-[#17261F]/60"> · {dateTime(b.created_at)}{b.customer ? ` · ${b.customer}` : ''}</span>
                </span>
                <span className="flex items-center gap-2">
                  <span className="text-xs text-[#17261F]/60">{paymentSummary({ payment_method: b.payment_method as Bill['payment_method'] })}</span>
                  {b.payment_status === 'cancelled'
                    ? <span className="rounded-full bg-[#FDECEA] px-2 py-0.5 text-xs font-semibold text-[#B42318]">Cancelled</span>
                    : <span className="font-semibold tabular-nums">{inr(b.total)}</span>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
