'use client';

import { Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { CheckCircle2, AlertTriangle, ArrowDownLeft, ArrowUpRight, Plus, Ban, Pencil, Lock, ReceiptText } from 'lucide-react';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { CashMovement, DENOMINATIONS, Verification, dateParam, longDate, send, todayIST } from '@/lib/accounts';
import { useCurrentUser } from '@/lib/user-context';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { CARD, DateStepper, ErrorBox, Panel, Skeleton } from '@/components/accounts-ui';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';

type CashDay = {
  business_date: string;
  figures: { cash_sales: number; cash_bills: number; cash_refunds: number; cash_inflows: number; cash_outflows: number; cash_expenses: number };
  suggested_opening: number | null;
  suggested_opening_from: string | null;
  current: Verification | null;
  recorded_figures_changed: boolean | null;
  history: Verification[];
  movements: CashMovement[];
};

const r2 = (n: number) => Math.round(n * 100) / 100;
const amount = (s: string) => (s.trim() === '' ? NaN : Number(s));
const STATUS_STYLE = {
  matched: 'bg-[#3E8E5A]/12 text-[#1F5A34] border-[#3E8E5A]/30',
  shortage: 'bg-[#C8321E]/10 text-[#9E2414] border-[#C8321E]/30',
  excess: 'bg-[#D9822B]/12 text-[#6B3A0A] border-[#D9822B]/40',
} as const;

export default function CashVerificationPage() {
  return (
    <Suspense fallback={<Skeleton rows={3} />}>
      <CashVerification />
    </Suspense>
  );
}

function CashVerification() {
  // The day comes from the address bar (?date=YYYY-MM-DD), so "Verify cash" links from Daily Sales, back/forward
  // and reloads always show the right day; picking another day updates the address.
  const params = useSearchParams();
  const router = useRouter();
  const raw = params.get('date');
  const date = dateParam(raw) ?? todayIST();
  const badDate = raw !== null && dateParam(raw) === null;
  const setDate = (d: string) => router.replace(`/accounts/cash?date=${d}`, { scroll: false });
  const user = useCurrentUser();
  const isOwner = user?.role === 'Owner';
  const { notice, show } = useNotice();
  const [day, setDay] = useState<CashDay | null>(null);
  const [error, setError] = useState('');
  // Bumped after every load so the history table refetches (a verification or correction may have been saved).
  const [historyVersion, setHistoryVersion] = useState(0);

  const load = useCallback(async () => {
    try {
      const d = await getJSON<CashDay>(`/api/accounts/cash?business_date=${date}`);
      if (d) setDay(d);
      setHistoryVersion(v => v + 1);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load cash figures.');
    }
  }, [date]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    setDay(null);
    load();
  }, [load]);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <DateStepper value={date} onChange={setDate} />
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
          <span className="text-[#17261F]/60">Verification is per business day (IST).</span>
          <Link href={`/accounts/sales?date=${date}`} className={`inline-flex items-center gap-1.5 py-1 font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
            <ReceiptText size={15} /> Daily sales for this day
          </Link>
        </div>
      </div>
      {badDate && (
        <p role="status" className="rounded-lg border border-[#D9822B]/40 bg-[#D9822B]/10 px-4 py-2.5 text-sm text-[#6B3A0A]">
          &ldquo;{raw}&rdquo; is not a past business date, so today is shown instead.
        </p>
      )}
      <Notice notice={notice} />
      {error && <ErrorBox message={error} onRetry={load} />}
      {!day ? <Skeleton rows={3} /> : (
        <>
          {day.current ? (
            <VerifiedView day={day} isOwner={isOwner} onCorrected={async () => { show('success', 'Correction saved. The original stays in the history.'); await load(); }} />
          ) : (
            <VerifyForm key={day.business_date} day={day} onSaved={async () => { show('success', 'Cash verification saved.'); await load(); }} />
          )}
          <Movements day={day} reload={load} show={show} />
          <HistoryTable version={historyVersion} />
        </>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ calculation */

function Breakdown({ opening, f }: { opening: number; f: CashDay['figures'] }) {
  const expected = r2(opening + f.cash_sales - f.cash_refunds + f.cash_inflows - f.cash_outflows - f.cash_expenses);
  const rows: [string, number, string][] = [
    ['Opening cash', opening, ''],
    [`Cash sales (${f.cash_bills} ${f.cash_bills === 1 ? 'bill' : 'bills'})`, f.cash_sales, '+'],
    ['Cash refunds', f.cash_refunds, '−'],
    ['Other cash in', f.cash_inflows, '+'],
    ['Other cash out', f.cash_outflows, '−'],
    ['Expenses paid in cash', f.cash_expenses, '−'],
  ];
  return (
    <dl className="space-y-1.5 text-sm tabular-nums">
      {rows.map(([label, v, sign]) => (
        <div key={label} className="flex justify-between gap-4">
          <dt className="text-[#17261F]/70"><span className="inline-block w-4 font-semibold">{sign}</span>{label}</dt>
          <dd>{inr(v)}</dd>
        </div>
      ))}
      <div className="flex justify-between gap-4 border-t-2 border-[#17261F] pt-2 text-base font-extrabold">
        <dt>Expected cash</dt><dd>{inr(expected)}</dd>
      </div>
    </dl>
  );
}

function statusOf(diff: number) {
  return diff === 0 ? 'matched' : diff < 0 ? 'shortage' : 'excess';
}

function DifferenceBadge({ diff }: { diff: number }) {
  const st = statusOf(diff);
  const Icon = st === 'matched' ? CheckCircle2 : AlertTriangle;
  return (
    <div className={`flex items-center justify-between gap-3 rounded-lg border px-4 py-3 ${STATUS_STYLE[st]}`} aria-live="polite">
      <span className="flex items-center gap-2 font-semibold"><Icon size={18} /> {st === 'matched' ? 'Matched' : st === 'shortage' ? 'Shortage' : 'Excess'}</span>
      <span className="font-display text-xl font-extrabold tabular-nums">{diff > 0 ? '+' : diff < 0 ? '−' : ''}{inr(Math.abs(diff))}</span>
    </div>
  );
}

/* ------------------------------------------------------------------ count form (shared by verify + correct) */

function useCount(initialOpening: string, initialActual = '') {
  const [opening, setOpening] = useState(initialOpening);
  const [actual, setActual] = useState(initialActual);
  const [byNotes, setByNotes] = useState(false);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const noteTotal = useMemo(() => r2(DENOMINATIONS.reduce((s, d) => s + Number(d) * (parseInt(notes[d] || '0', 10) || 0), 0)), [notes]);
  const actualValue = byNotes ? noteTotal : amount(actual);
  return { opening, setOpening, actual, setActual, byNotes, setByNotes, notes, setNotes, noteTotal, actualValue };
}

function CountFields({ c, idPrefix }: { c: ReturnType<typeof useCount>; idPrefix: string }) {
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <span className="text-sm font-semibold">Actual cash counted</span>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={c.byNotes} onChange={e => c.setByNotes(e.target.checked)} className="h-4 w-4 accent-[#17261F]" />
          Count note by note
        </label>
      </div>
      {c.byNotes ? (
        <div>
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-3">
            {DENOMINATIONS.map(d => (
              <label key={d} className="flex items-center gap-2 rounded-md border border-[#17261F]/15 px-2 py-1.5 text-sm">
                <span className="w-10 shrink-0 font-semibold tabular-nums">₹{d}</span>
                <span className="text-[#17261F]/50">×</span>
                <input inputMode="numeric" value={c.notes[d] ?? ''} aria-label={`Number of ₹${d}`}
                  onChange={e => c.setNotes(n => ({ ...n, [d]: e.target.value.replace(/\D/g, '').slice(0, 6) }))}
                  className="w-full min-w-0 bg-transparent text-right tabular-nums outline-none" placeholder="0" />
              </label>
            ))}
          </div>
          <p className="mt-2 text-right text-sm">Counted total <b className="tabular-nums">{inr(c.noteTotal)}</b></p>
        </div>
      ) : (
        <input id={`${idPrefix}-actual`} aria-label="Actual cash counted" inputMode="decimal" value={c.actual}
          onChange={e => c.setActual(e.target.value.replace(/[^\d.]/g, ''))} placeholder="0.00" className={`${INPUT} text-xl tabular-nums`} />
      )}
    </div>
  );
}

function payload(c: ReturnType<typeof useCount>, date: string, notes: string) {
  const denominations = c.byNotes
    ? Object.fromEntries(Object.entries(c.notes).map(([k, v]) => [k, parseInt(v || '0', 10) || 0]).filter(([, v]) => v))
    : null;
  return { business_date: date, opening_cash: amount(c.opening), actual_cash: c.actualValue, denominations, notes: notes.trim() || null };
}

function validate(c: ReturnType<typeof useCount>): string {
  const o = amount(c.opening);
  if (!Number.isFinite(o) || o < 0) return 'Enter the opening cash (0 or more).';
  if (!/^\d+(\.\d{1,2})?$/.test(c.opening.trim())) return 'Opening cash can have at most 2 decimal places.';
  if (!c.byNotes && (!Number.isFinite(c.actualValue) || c.actualValue < 0 || !/^\d+(\.\d{1,2})?$/.test(c.actual.trim()))) return 'Enter the cash you counted (up to 2 decimal places).';
  return '';
}

/* ------------------------------------------------------------------ new verification */

function VerifyForm({ day, onSaved }: { day: CashDay; onSaved: () => void }) {
  const c = useCount(day.suggested_opening !== null ? String(day.suggested_opening) : '');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [saving, setSaving] = useState(false);
  const opening = Number.isFinite(amount(c.opening)) ? amount(c.opening) : 0;
  const f = day.figures;
  const expected = r2(opening + f.cash_sales - f.cash_refunds + f.cash_inflows - f.cash_outflows - f.cash_expenses);
  const diff = Number.isFinite(c.actualValue) ? r2(c.actualValue - expected) : null;

  const submit = async () => {
    setSaving(true);
    const r = await send<Verification>('/api/accounts/cash/verifications', 'POST', payload(c, day.business_date, notes));
    setSaving(false);
    setConfirming(false);
    if (r.ok) onSaved();
    else setError(r.error);
  };

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title={`Expected cash · ${longDate(day.business_date)}`}>
        <label htmlFor="opening" className="mb-1.5 block text-sm font-semibold">Opening cash in the till</label>
        <input id="opening" inputMode="decimal" value={c.opening} onChange={e => c.setOpening(e.target.value.replace(/[^\d.]/g, ''))} placeholder="0.00" className={`${INPUT} tabular-nums`} />
        <p className="mb-4 mt-1.5 text-xs text-[#17261F]/60">
          {day.suggested_opening_from ? `Pre-filled from the cash counted on ${longDate(day.suggested_opening_from)}. Change it if money was taken out or added since.` : 'No earlier verification to carry forward; enter the float the day started with.'}
        </p>
        <Breakdown opening={opening} f={f} />
      </Panel>
      <Panel title="Count and verify">
        <CountFields c={c} idPrefix="verify" />
        <div className="mt-4">{diff !== null ? <DifferenceBadge diff={diff} /> : <p className="rounded-lg border border-dashed border-[#17261F]/20 px-4 py-3 text-sm text-[#17261F]/60">Enter the counted cash to see the difference.</p>}</div>
        <label htmlFor="cash-notes" className="mb-1.5 mt-4 block text-sm font-semibold">Notes <span className="font-normal text-[#17261F]/55">(optional)</span></label>
        <textarea id="cash-notes" rows={2} maxLength={500} value={notes} onChange={e => setNotes(e.target.value)} className={INPUT} placeholder="e.g. ₹10 coin roll counted separately" />
        {error && <p role="alert" className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <button onClick={() => { const v = validate(c); setError(v); if (!v) setConfirming(true); }} className={`mt-4 w-full ${PRIMARY_BTN}`}>
          <Lock size={16} /> Submit verification
        </button>
      </Panel>

      {confirming && diff !== null && (
        <Modal title="Submit cash verification?" onClose={() => !saving && setConfirming(false)}
          footer={<>
            <button onClick={() => setConfirming(false)} disabled={saving} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
            <button onClick={submit} disabled={saving} className={`flex-1 ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Submit'}</button>
          </>}>
          <div className="space-y-3 px-6 py-5 text-sm">
            <p>Expected <b className="tabular-nums">{inr(expected)}</b>, counted <b className="tabular-nums">{inr(c.actualValue)}</b>.</p>
            <DifferenceBadge diff={diff} />
            <p className="text-[#17261F]/70">Once submitted this record is final. Only the Owner can correct it, and the original is kept.</p>
          </div>
        </Modal>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ submitted verification */

function VerifiedView({ day, isOwner, onCorrected }: { day: CashDay; isOwner: boolean; onCorrected: () => void }) {
  const v = day.current!;
  const [correcting, setCorrecting] = useState(false);
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Panel title={`Verified · ${longDate(v.business_date)}`} action={<span className="flex items-center gap-1 text-xs text-[#17261F]/60"><Lock size={13} /> Final</span>}>
        <Breakdown opening={v.opening_cash} f={{ cash_sales: v.cash_sales, cash_bills: day.figures.cash_bills, cash_refunds: v.cash_refunds, cash_inflows: v.cash_inflows, cash_outflows: v.cash_outflows, cash_expenses: v.cash_expenses }} />
        <div className="mt-3 flex justify-between text-sm tabular-nums"><span>Actual cash counted</span><b>{inr(v.actual_cash)}</b></div>
      </Panel>
      <Panel title="Result">
        <DifferenceBadge diff={v.difference} />
        <dl className="mt-4 space-y-1 text-sm">
          <div className="flex justify-between gap-3"><dt className="text-[#17261F]/60">Verified by</dt><dd>{v.verified_by}</dd></div>
          <div className="flex justify-between gap-3"><dt className="text-[#17261F]/60">Verified at</dt><dd>{dateTime(v.verified_at)}</dd></div>
          {v.notes && <div className="flex justify-between gap-3"><dt className="text-[#17261F]/60">Notes</dt><dd className="text-right">{v.notes}</dd></div>}
          {v.correction_reason && <div className="flex justify-between gap-3"><dt className="text-[#17261F]/60">Correction</dt><dd className="text-right">{v.correction_reason}</dd></div>}
          {v.denominations && <div className="flex justify-between gap-3"><dt className="text-[#17261F]/60">Notes counted</dt><dd className="text-right tabular-nums">{Object.entries(v.denominations).map(([k, n]) => `₹${k}×${n}`).join(', ')}</dd></div>}
        </dl>
        {day.recorded_figures_changed && (
          <p role="note" className="mt-4 flex gap-2 rounded-lg border border-[#D9822B]/40 bg-[#D9822B]/10 px-3 py-2.5 text-sm text-[#6B3A0A]">
            <AlertTriangle size={18} className="shrink-0" />
            Cash records for this day changed after verification (a bill, expense or cash entry was added or voided). The figures above are what was verified{isOwner ? '; correct it if needed.' : '; ask the Owner to correct it if needed.'}
          </p>
        )}
        {isOwner ? (
          <button onClick={() => setCorrecting(true)} className={`mt-4 w-full ${SECONDARY_BTN}`}><Pencil size={16} /> Correct this verification</button>
        ) : (
          <p className="mt-4 text-xs text-[#17261F]/55">Only the Owner can correct a submitted verification.</p>
        )}
      </Panel>
      {correcting && <CorrectionModal day={day} onClose={() => setCorrecting(false)} onSaved={() => { setCorrecting(false); onCorrected(); }} />}
    </div>
  );
}

function CorrectionModal({ day, onClose, onSaved }: { day: CashDay; onClose: () => void; onSaved: () => void }) {
  const v = day.current!;
  const c = useCount(String(v.opening_cash), String(v.actual_cash));
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const opening = Number.isFinite(amount(c.opening)) ? amount(c.opening) : 0;
  const f = day.figures;
  const expected = r2(opening + f.cash_sales - f.cash_refunds + f.cash_inflows - f.cash_outflows - f.cash_expenses);

  const save = async () => {
    const problem = validate(c) || (reason.trim().length < 5 ? 'Give a reason for the correction (at least 5 characters).' : '');
    setError(problem);
    if (problem) return;
    setSaving(true);
    const r = await send<Verification>(`/api/accounts/cash/verifications/${v.id}/correct`, 'POST', { ...payload(c, v.business_date, v.notes ?? ''), reason: reason.trim() });
    setSaving(false);
    if (r.ok) onSaved();
    else setError(r.error);
  };

  return (
    <Modal title="Correct cash verification" onClose={() => !saving && onClose()} size="lg"
      footer={<>
        <button onClick={onClose} disabled={saving} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button onClick={save} disabled={saving} className={`flex-1 ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Save correction'}</button>
      </>}>
      <div className="grid gap-5 px-6 py-5 sm:grid-cols-2">
        <div>
          <label htmlFor="c-opening" className="mb-1.5 block text-sm font-semibold">Opening cash</label>
          <input id="c-opening" inputMode="decimal" value={c.opening} onChange={e => c.setOpening(e.target.value.replace(/[^\d.]/g, ''))} className={`${INPUT} mb-4 tabular-nums`} />
          <Breakdown opening={opening} f={f} />
          <p className="mt-2 text-xs text-[#17261F]/55">Uses today&rsquo;s recorded figures for this date.</p>
        </div>
        <div className="space-y-4">
          <CountFields c={c} idPrefix="correct" />
          {Number.isFinite(c.actualValue) && <DifferenceBadge diff={r2(c.actualValue - expected)} />}
          <div>
            <label htmlFor="c-reason" className="mb-1.5 block text-sm font-semibold">Reason for correction</label>
            <textarea id="c-reason" rows={2} maxLength={300} value={reason} onChange={e => setReason(e.target.value)} className={INPUT} placeholder="e.g. Recounted; one ₹500 note was in the cheque tray" />
          </div>
          {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        </div>
      </div>
    </Modal>
  );
}

/* ------------------------------------------------------------------ cash movements */

function Movements({ day, reload, show }: { day: CashDay; reload: () => Promise<void>; show: (k: 'success' | 'error', t: string) => void }) {
  const [adding, setAdding] = useState(false);
  const [direction, setDirection] = useState<'in' | 'out'>('out');
  const [amt, setAmt] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [voiding, setVoiding] = useState<CashMovement | null>(null);
  const [voidReason, setVoidReason] = useState('');
  const [busy, setBusy] = useState(false);

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    const n = Number(amt);
    if (!/^\d+(\.\d{1,2})?$/.test(amt) || !(n > 0)) return setError('Enter an amount above 0 with up to 2 decimals.');
    if (reason.trim().length < 3) return setError('Describe what the cash was for.');
    setBusy(true);
    const r = await send('/api/accounts/cash-movements', 'POST', { movement_date: day.business_date, direction, amount: n, reason: reason.trim() });
    setBusy(false);
    if (r.ok) {
      setAdding(false); setAmt(''); setReason(''); setError('');
      show('success', 'Cash entry added.');
      await reload();
    } else setError(r.error);
  };

  const doVoid = async () => {
    if (!voiding) return;
    if (voidReason.trim().length < 3) return setError('Give a reason (at least 3 characters).');
    setBusy(true);
    const r = await send(`/api/accounts/cash-movements/${voiding.id}/void`, 'POST', { reason: voidReason.trim() });
    setBusy(false);
    setVoiding(null); setVoidReason(''); setError('');
    if (r.ok) { show('success', 'Cash entry voided.'); await reload(); } else show('error', r.error);
  };

  return (
    <Panel title="Other cash in / out" action={<button onClick={() => { setAdding(true); setError(''); }} className={`${SECONDARY_BTN} px-3 py-1.5 text-sm`}><Plus size={15} /> Add entry</button>}>
      <p className="-mt-1 mb-3 text-sm text-[#17261F]/60">Money added to or taken from the till that isn&rsquo;t a sale or an expense, e.g. a float top-up or a bank deposit. Expenses paid in cash are counted automatically.</p>
      {day.movements.length === 0 ? (
        <p className="text-sm text-[#17261F]/55">No entries for this day.</p>
      ) : (
        <ul className="divide-y divide-[#17261F]/8">
          {day.movements.map(m => (
            <li key={m.id} className={`flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm ${m.voided ? 'opacity-55' : ''}`}>
              <span className="flex items-center gap-2">
                {m.direction === 'in' ? <ArrowDownLeft size={16} className="text-[#25673D]" /> : <ArrowUpRight size={16} className="text-[#9E2414]" />}
                <span>
                  <span className="font-medium">{m.reason}</span>
                  <span className="block text-xs text-[#17261F]/55">{m.created_by} · {dateTime(m.created_at)}{m.voided && ` · voided: ${m.void_reason}`}</span>
                </span>
              </span>
              <span className="flex items-center gap-3">
                <b className={`tabular-nums ${m.voided ? 'line-through' : ''}`}>{m.direction === 'in' ? '+' : '−'}{inr(m.amount)}</b>
                {!m.voided && <button onClick={() => { setVoiding(m); setError(''); }} aria-label={`Void ${m.reason}`} className={`rounded p-1.5 text-[#17261F]/50 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}><Ban size={15} /></button>}
              </span>
            </li>
          ))}
        </ul>
      )}

      {adding && (
        <Modal title="Add cash entry" onClose={() => !busy && setAdding(false)}>
          <form onSubmit={add} className="space-y-4 p-6">
            <fieldset>
              <legend className="mb-1.5 text-sm font-semibold">Direction</legend>
              <div className="grid grid-cols-2 gap-2">
                {([['in', 'Cash in', ArrowDownLeft], ['out', 'Cash out', ArrowUpRight]] as const).map(([d, label, Icon]) => (
                  <label key={d} className={`flex cursor-pointer items-center justify-center gap-2 rounded-lg border py-2.5 text-sm font-semibold has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-[#F2B705] ${direction === d ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/25'}`}>
                    <input type="radio" name="dir" className="sr-only" checked={direction === d} onChange={() => setDirection(d)} /><Icon size={16} /> {label}
                  </label>
                ))}
              </div>
            </fieldset>
            <div>
              <label htmlFor="mv-amount" className="mb-1.5 block text-sm font-semibold">Amount (₹)</label>
              <input id="mv-amount" inputMode="decimal" value={amt} onChange={e => setAmt(e.target.value.replace(/[^\d.]/g, ''))} className={`${INPUT} tabular-nums`} autoFocus />
            </div>
            <div>
              <label htmlFor="mv-reason" className="mb-1.5 block text-sm font-semibold">Reason</label>
              <input id="mv-reason" maxLength={300} value={reason} onChange={e => setReason(e.target.value)} className={INPUT} placeholder="e.g. Deposited at bank" />
            </div>
            {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
            <button type="submit" disabled={busy} className={`w-full ${PRIMARY_BTN}`}>{busy ? 'Saving…' : 'Save entry'}</button>
          </form>
        </Modal>
      )}
      {voiding && (
        <Modal title="Void cash entry?" onClose={() => !busy && setVoiding(null)}
          footer={<>
            <button onClick={() => setVoiding(null)} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
            <button onClick={doVoid} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>Void entry</button>
          </>}>
          <div className="space-y-3 px-6 py-5">
            <p className="text-sm">Void <b>{voiding.reason}</b> ({inr(voiding.amount)})? It stays on record, marked as voided.</p>
            <label htmlFor="void-mv" className="block text-sm font-semibold">Reason</label>
            <input id="void-mv" maxLength={300} value={voidReason} onChange={e => setVoidReason(e.target.value)} className={INPUT} autoFocus />
            {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
          </div>
        </Modal>
      )}
    </Panel>
  );
}

/* ------------------------------------------------------------------ history */

function HistoryTable({ version }: { version: number }) {
  const list = usePagedList<Verification, { date_from: string; date_to: string }>(String(version),
    (page, size) => `/api/accounts/cash/verifications?page=${page}&page_size=${size}`);
  const rows = list.items;
  return (
    <section className={`${CARD} overflow-hidden`} aria-label="Verification history">
      <div className="border-b border-[#17261F]/10 px-5 py-3.5">
        <h2 className="font-display text-lg font-semibold">Last 30 days</h2>
      </div>
      {rows === null ? <div className="p-5"><Skeleton rows={2} h="h-10" /></div> : rows.length === 0 ? (
        <p className="px-5 py-8 text-center text-sm text-[#17261F]/60">No cash verifications yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="m-hide-2 m-hide-3 m-hide-6 m-hide-7 w-full text-left text-sm tabular-nums sm:min-w-[720px]">
            <thead>
              <tr className="border-b border-[#17261F]/12 text-xs text-[#17261F]/60">
                {['Date', 'Expected', 'Counted', 'Difference', 'Status', 'Verified by', 'Verified at'].map((h, i) => (
                  <th key={h} className={`px-4 py-2.5 font-medium ${i >= 1 && i <= 3 ? 'text-right' : ''}`}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(r => (
                <tr key={r.id} className="border-b border-[#17261F]/8 last:border-b-0">
                  <td className="px-4 py-2.5 font-medium">{longDate(r.business_date)}{r.supersedes_id && <span className="ml-1.5 rounded bg-[#17261F]/8 px-1.5 py-0.5 text-[10px] font-semibold uppercase">corrected</span>}</td>
                  <td className="px-4 py-2.5 text-right">{inr(r.expected_cash)}</td>
                  <td className="px-4 py-2.5 text-right">{inr(r.actual_cash)}</td>
                  <td className="px-4 py-2.5 text-right font-semibold">{r.difference > 0 ? '+' : r.difference < 0 ? '−' : ''}{inr(Math.abs(r.difference))}</td>
                  <td className="px-4 py-2.5"><span className={`rounded border px-2 py-0.5 text-xs font-semibold capitalize ${STATUS_STYLE[r.status]}`}>{r.status}</span></td>
                  <td className="px-4 py-2.5">{r.verified_by}</td>
                  <td className="px-4 py-2.5 text-[#17261F]/70">{dateTime(r.verified_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.error && <div className="p-4"><ErrorBox message={list.error} /></div>}
      {list.data && (
        <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Verifications" />
      )}
    </section>
  );
}
