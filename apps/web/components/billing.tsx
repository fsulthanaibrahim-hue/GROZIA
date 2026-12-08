'use client';

import { useEffect, useRef, useState } from 'react';
import { X, Printer, ChevronDown, Receipt as ReceiptIcon, Download, Eye, Share2, Ban } from 'lucide-react';
import {
  Bill, CustomerSummary, inr, dateTime, dateOnly, downloadBillPdf, discountInputError, DISCOUNT_NEGATIVE, paymentSummary, shareBill,
} from '@/lib/billing';
import { PaperSelect, PrintPortal, Receipt, usePaperSize, useShopProfile } from '@/components/receipt';
import { send } from '@/lib/accounts';
import { canPrintBills } from '@/lib/permissions';
import { useCurrentUser } from '@/lib/user-context';

export const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink';
export const INPUT =
  'w-full rounded-lg border border-ink/18 bg-field px-3.5 py-2.5 shadow-[0_1px_1px_rgba(0,0,0,0.03)] outline-none hover:border-ink/30 focus:border-ink focus:ring-4 focus:ring-ink/15 disabled:cursor-not-allowed disabled:bg-mist disabled:text-ink/50 aria-[invalid=true]:border-danger aria-[invalid=true]:focus:ring-danger/15';

/**
 * Rupee discount box. Never holds a negative or malformed amount: "-", "+" and "e" are blocked as they are typed,
 * and a pasted or typed value that is not a valid amount is refused (the previous value stays) with a reason
 * passed to onMessage. The parent shows the message and also checks the discount against the amount it reduces.
 */
export function DiscountInput({ value, onChange, onMessage, invalid, className = '', ...rest }: {
  value: string;
  onChange: (v: string) => void;
  onMessage: (msg: string) => void;
  invalid?: boolean;
  className?: string;
  id?: string;
  'aria-label'?: string;
  'aria-describedby'?: string;
}) {
  // A blocked key ("-", "+", "e") keeps its warning while the box has focus, even as valid digits follow,
  // so typing "-5" shows why only "5" was taken. Leaving the box clears refusal messages.
  const blocked = useRef('');
  return (
    <input
      {...rest}
      inputMode="decimal"
      autoComplete="off"
      value={value}
      placeholder="0"
      aria-invalid={invalid || undefined}
      onKeyDown={e => {
        if (e.key === '-' || e.key === '+' || e.key === 'e' || e.key === 'E') {
          e.preventDefault();
          blocked.current = e.key === '-' ? DISCOUNT_NEGATIVE : 'Discount must be a number, like 10 or 12.50';
          onMessage(blocked.current);
        }
      }}
      onChange={e => {
        const raw = e.target.value.trim();
        const error = discountInputError(raw);
        onMessage(error ?? blocked.current);
        if (!error) onChange(raw);
      }}
      onBlur={() => {
        blocked.current = '';
        onMessage('');
      }}
      className={`rounded-md border bg-field px-2 py-1 text-right tabular-nums text-ink outline-none focus:ring-2 focus:ring-accent ${invalid ? 'border-danger' : 'border-ink/20'} ${className}`}
    />
  );
}

export function Modal({
  title, onClose, children, size = 'md', footer, dismissible = true,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  size?: 'md' | 'lg' | 'xl';
  footer?: React.ReactNode;
  /** false: Escape and clicking outside do nothing (use for screens that must end with a button). */
  dismissible?: boolean;
}) {
  useEffect(() => {
    if (!dismissible) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, dismissible]);

  const width = size === 'xl' ? 'max-w-4xl' : size === 'lg' ? 'max-w-3xl' : 'max-w-md';
  return (
    <div
      className="animate-fade fixed inset-0 z-50 flex items-center justify-center bg-ink/55 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onMouseDown={e => dismissible && e.target === e.currentTarget && onClose()}
    >
      <div className={`animate-pop flex max-h-[92vh] w-full flex-col overflow-hidden rounded-2xl bg-surface text-ink shadow-[var(--shadow-pop)] ring-1 ring-ink/8 ${width}`}>
        <div className="flex items-center justify-between gap-4 border-b border-ink/8 px-6 py-4">
          <h2 className="font-display text-xl font-bold tracking-tight">{title}</h2>
          {dismissible && (
            <button onClick={onClose} aria-label="Close" className={`-mr-1.5 rounded-lg p-1.5 text-ink/50 transition hover:bg-mist hover:text-ink ${FOCUS}`}>
              <X size={20} />
            </button>
          )}
        </div>
        <div className="overflow-y-auto">{children}</div>
        {footer && <div className="flex flex-wrap gap-3 border-t border-ink/8 bg-mist/70 px-6 py-4">{footer}</div>}
      </div>
    </div>
  );
}

export const SECONDARY_BTN =
  `flex items-center justify-center gap-2 rounded-lg border border-ink/15 bg-surface px-4 py-2.5 font-semibold text-ink shadow-[0_1px_2px_rgba(0,0,0,0.05)] transition hover:border-ink/30 hover:bg-mist active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50 disabled:active:translate-y-0 ${FOCUS}`;
export const PRIMARY_BTN =
  `flex items-center justify-center gap-2 rounded-lg bg-primary px-4 py-2.5 font-semibold text-on-primary shadow-[0_1px_2px_rgba(0,0,0,0.18),inset_0_1px_0_rgba(255,255,255,0.08)] transition hover:bg-primary-hover active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50 disabled:active:translate-y-0 ${FOCUS}`;

/**
 * A saved bill: receipt preview, paper size, Print/Reprint and Download PDF.
 * Everything here reads the bill; nothing changes totals or stock.
 * Printing is for cashiers only: other roles see the same bill with no print, PDF or paper controls, and the
 * hidden print area holds a notice instead of the receipt, so the browser's own Print can't output the bill.
 */
/** The shop-local (IST) calendar day of a time: bills can be cancelled only on the day they were made. */
const istDay = (iso: string) => new Date(iso).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' });

export function BillModal({
  bill: initial, onClose, reprint = false, title, header, extraActions, dismissible = true, onPrinted, printAutoFocus = false,
  printPrimary, onChanged,
}: {
  bill: Bill;
  onClose: () => void;
  /** Opened from history: prints as "Duplicate" and the button says Reprint. */
  reprint?: boolean;
  title?: string;
  header?: React.ReactNode;
  extraActions?: React.ReactNode;
  dismissible?: boolean;
  onPrinted?: () => void;
  printAutoFocus?: boolean;
  /** Style Print as the main action (default: when there are no extra actions). */
  printPrimary?: boolean;
  /** Called with the updated bill after it was cancelled here. */
  onChanged?: (b: Bill) => void;
}) {
  const shop = useShopProfile();
  const [paper, setPaper] = usePaperSize();
  const [pdfBusy, setPdfBusy] = useState(false);
  const [printBusy, setPrintBusy] = useState(false);
  const [shareBusy, setShareBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [bill, setBill] = useState(initial);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [reason, setReason] = useState('');
  const [cancelBusy, setCancelBusy] = useState(false);
  const me = useCurrentUser();
  const cancelled = bill.payment_status === 'cancelled';
  const canPrint = canPrintBills(me?.role) && !cancelled; // a cancelled bill is not a receipt
  // Offered for today's paid bills: the Owner / Store Manager for any, a cashier for their own (the API also checks
  // that it is from their current shift, that today's cash is not verified yet and that it has no return).
  const canCancel = !cancelled && (me?.pages ?? []).includes('billing') && istDay(bill.created_at) === istDay(new Date().toISOString())
    && (me?.role === 'Owner' || me?.role === 'Store Manager' || bill.cashier === me?.email)
    && !(bill.returns ?? []).some(r => r.status !== 'cancelled');

  const cancelBill = async () => {
    setCancelBusy(true);
    setError('');
    const r = await send<Bill>(`/api/bills/${bill.id}/cancel`, 'POST', { reason: reason.trim() });
    setCancelBusy(false);
    if (!r.ok) { setError(r.error); return; }
    setBill(r.data);
    setCancelOpen(false);
    onChanged?.(r.data);
  };

  const share = async () => {
    setShareBusy(true);
    setError('');
    setNotice('');
    try {
      const how = await shareBill(bill, shop.name, paper);
      if (how === 'whatsapp') setNotice('WhatsApp opened with the bill summary for the customer.');
      if (how === 'shared') setNotice('Invoice shared.');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not share the bill.');
    } finally {
      setShareBusy(false);
    }
  };

  // The server checks the role (and records the print) before the print dialog opens.
  const print = async () => {
    setPrintBusy(true);
    setError('');
    const r = await send(`/api/bills/${bill.id}/print`, 'POST', { copy: reprint ? 'duplicate' : 'original', paper });
    setPrintBusy(false);
    if (r.ok) window.print();
    else setError(r.error);
  };

  useEffect(() => {
    if (!onPrinted) return;
    window.addEventListener('afterprint', onPrinted);
    return () => window.removeEventListener('afterprint', onPrinted);
  }, [onPrinted]);

  const download = async () => {
    setPdfBusy(true);
    setError('');
    try {
      await downloadBillPdf(bill, paper, reprint);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not create the PDF.');
    } finally {
      setPdfBusy(false);
    }
  };

  return (
    <Modal
      title={title ?? `Bill ${bill.bill_number}`}
      onClose={onClose}
      size={paper === 'a4' ? 'xl' : 'md'}
      dismissible={dismissible}
      footer={canPrint ? (
        <>
          <button autoFocus={printAutoFocus} onClick={print} disabled={printBusy} className={`flex-1 ${(printPrimary ?? !extraActions) ? PRIMARY_BTN : SECONDARY_BTN}`}>
            <Printer size={18} /> {printBusy ? 'Preparing…' : reprint ? 'Reprint' : 'Print bill'}
          </button>
          <button onClick={download} disabled={pdfBusy} className={`flex-1 ${SECONDARY_BTN}`}>
            <Download size={18} /> {pdfBusy ? 'Preparing…' : 'Download PDF'}
          </button>
          <button onClick={share} disabled={shareBusy} className={`flex-1 ${SECONDARY_BTN}`}>
            <Share2 size={18} /> {shareBusy ? 'Preparing…' : 'Share'}
          </button>
          {extraActions}
        </>
      ) : (extraActions ?? (dismissible ? <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Close</button> : undefined))}
    >
      {cancelled ? (
        <div role="status" className="border-b border-danger/25 bg-danger-soft px-6 py-3 text-sm text-danger-ink">
          <p className="flex items-center gap-2 font-display text-base font-extrabold"><Ban size={18} /> Bill cancelled</p>
          {bill.cancellation && (
            <p className="mt-0.5">{dateTime(bill.cancellation.at)}{bill.cancellation.by ? ` by ${bill.cancellation.by}` : ''}: {bill.cancellation.reason}</p>
          )}
          <p className="mt-0.5 text-danger-ink/80">Not counted as a sale. The money was returned and the items were put back in stock.</p>
        </div>
      ) : header}
      {(bill.payment_method === 'split' || bill.discount_approved_by) && !cancelled && (
        <div className="border-b border-ink/10 px-6 py-2.5 text-sm">
          {bill.payment_method === 'split' && <p><span className="text-ink/60">Paid by</span> <b>{paymentSummary(bill)}</b></p>}
          {bill.discount_approved_by && <p className="text-ink/70">Discount approved by {bill.discount_approved_by}</p>}
        </div>
      )}
      {canCancel && !cancelOpen && (
        <div className="flex justify-end border-b border-ink/10 px-6 py-2">
          <button onClick={() => { setCancelOpen(true); setReason(''); }}
            className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-sm font-semibold text-danger-strong hover:bg-danger-soft ${FOCUS}`}>
            <Ban size={15} /> Cancel this bill
          </button>
        </div>
      )}
      {cancelOpen && (
        <div className="border-b border-danger/25 bg-danger-soft px-6 py-4">
          <p className="font-semibold">Cancel bill {bill.bill_number}?</p>
          <p className="mt-0.5 text-sm text-ink/70">
            Give the customer back {inr(bill.total)} ({paymentSummary(bill)}). The items go back in stock and the bill stops counting
            as a sale. This cannot be undone.
          </p>
          <label htmlFor="cancel-reason" className="mb-1 mt-3 block text-sm font-semibold">Reason</label>
          <textarea id="cancel-reason" value={reason} onChange={e => setReason(e.target.value)} maxLength={500} rows={2} autoFocus
            placeholder="For example: wrong items billed, customer changed their mind" className={INPUT} />
          <div className="mt-3 flex flex-wrap justify-end gap-2">
            <button onClick={() => setCancelOpen(false)} disabled={cancelBusy} className={SECONDARY_BTN}>Keep the bill</button>
            <button onClick={cancelBill} disabled={cancelBusy || reason.trim().length < 3}
              className={`flex items-center justify-center gap-2 rounded-md bg-danger-hover px-4 py-2.5 font-semibold text-white hover:bg-danger-hover disabled:opacity-50 ${FOCUS}`}>
              {cancelBusy ? 'Cancelling…' : 'Cancel bill'}
            </button>
          </div>
        </div>
      )}
      {canPrint && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ink/10 px-6 py-3">
          <PaperSelect value={paper} onChange={setPaper} />
          {reprint && <span className="rounded bg-accent/30 px-2 py-0.5 text-xs font-semibold text-warn-strong">Prints as DUPLICATE</span>}
        </div>
      )}
      {error && <p role="alert" className="mx-6 mt-3 rounded-md border border-danger/20 bg-danger-soft px-3 py-2 text-sm text-danger-ink">{error}</p>}
      {notice && <p role="status" className="mx-6 mt-3 rounded-md border border-success/25 bg-success-soft px-3 py-2 text-sm text-success-strong">{notice}</p>}
      <div className="bg-mist p-4 sm:p-6">
        <div className={`mx-auto overflow-x-auto bg-surface shadow-sm ${paper === 'a4' ? 'p-6' : 'w-fit'}`}>
          <Receipt bill={bill} shop={shop} paper={paper} duplicate={reprint} />
        </div>
      </div>
      <PrintPortal paper={paper}>
        {canPrint ? <Receipt bill={bill} shop={shop} paper={paper} duplicate={reprint} /> : (
          <p style={{ font: '14px system-ui, sans-serif', padding: '24px' }}>
            Bill {bill.bill_number}: printing is restricted to cashiers. Ask a cashier to print this bill.
          </p>
        )}
      </PrintPortal>
    </Modal>
  );
}

export function StatGrid({ customer }: { customer: CustomerSummary }) {
  const stats = [
    { label: 'Visits', value: String(customer.visits) },
    { label: 'Total spent', value: inr(customer.total_spent) },
    { label: 'Last visit', value: dateOnly(customer.last_visit) },
  ];
  return (
    <dl className="grid grid-cols-3 divide-x divide-ink/15 rounded-lg border border-ink/15">
      {stats.map(s => (
        <div key={s.label} className="px-3 py-2.5">
          <dt className="text-xs text-ink/60">{s.label}</dt>
          <dd className="font-display truncate text-base font-extrabold tabular-nums">{s.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** One bill as an expandable row: summary line, then the purchased items. */
export type PayStatus = 'paid' | 'partial' | 'unpaid';
const PAY_LOOK: Record<PayStatus, [string, string]> = {
  paid: ['Paid', 'bg-success-soft text-success-strong'],
  partial: ['Partial', 'bg-warn-soft text-warn-strong'],
  unpaid: ['Unpaid', 'bg-danger-soft text-danger-strong'],
};
/** Paid / Partial / Unpaid, from the amount paid against the bill (calculated by the API). */
export function PaymentStatusBadge({ status }: { status: PayStatus }) {
  const [label, cls] = PAY_LOOK[status];
  return <span className={`inline-flex items-center inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 ${cls}`}>{label}</span>;
}
export const payStatus = (total: number, paid: number): PayStatus => (paid >= total ? 'paid' : paid <= 0 ? 'unpaid' : 'partial');

export function BillRow({ bill, onOpen }: { bill: Bill; onOpen: (b: Bill) => void }) {
  const [open, setOpen] = useState(false);
  const canPrint = canPrintBills(useCurrentUser()?.role);
  return (
    <li className="border-b border-ink/10 last:border-b-0">
      <button
        onClick={() => setOpen(o => !o)}
        aria-expanded={open}
        className={`flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-mist ${FOCUS}`}
      >
        <ChevronDown size={16} className={`shrink-0 text-ink/45 transition-transform ${open ? '' : '-rotate-90'}`} />
        <div className="min-w-0 flex-1">
          <p className="font-semibold tabular-nums">{dateTime(bill.created_at)}</p>
          <p className="text-xs text-ink/60">
            {bill.bill_number} · {bill.item_count} {bill.item_count === 1 ? 'item' : 'items'} · {paymentSummary(bill)}
          </p>
        </div>
        <span className="flex flex-col items-end gap-0.5">
          <span className="font-display text-base font-extrabold tabular-nums">{inr(bill.total)}</span>
          {bill.payment_status === 'cancelled' ? (
            <span className="rounded-full bg-danger-soft px-2 py-0.5 text-xs font-semibold text-danger-strong">Cancelled</span>
          ) : bill.amount_paid !== undefined && (
            <span className="flex items-center gap-1.5 text-xs">
              {(bill.balance_due ?? 0) > 0 && <span className="tabular-nums text-danger-strong">{inr(bill.balance_due!)} due</span>}
              <PaymentStatusBadge status={payStatus(bill.total, bill.amount_paid)} />
            </span>
          )}
        </span>
      </button>
      {open && (
        <div className="bg-mist px-4 pb-3 pl-11">
          <table className="w-full text-sm">
            <tbody>
              {bill.items.map((i, idx) => (
                <tr key={idx}>
                  <td className="py-1">{i.name}</td>
                  <td className="py-1 text-right tabular-nums text-ink/65">
                    {i.quantity} × {inr(i.unit_price)}
                  </td>
                  <td className="w-28 py-1 text-right tabular-nums">{inr(i.line_total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {bill.discount_total > 0 && (
            <p className="mt-1 text-right text-xs text-success-strong">Discount −{inr(bill.discount_total)}</p>
          )}
          <button onClick={() => onOpen(bill)} className={`mt-2 inline-flex items-center gap-1.5 text-sm font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
            {canPrint ? <><ReceiptIcon size={14} /> View / reprint</> : <><Eye size={14} /> View bill</>}
          </button>
        </div>
      )}
    </li>
  );
}
