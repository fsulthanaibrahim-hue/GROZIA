'use client';

import { useEffect, useRef, useState } from 'react';
import { X, Printer, ChevronDown, Receipt as ReceiptIcon, Download, Eye } from 'lucide-react';
import {
  Bill, CustomerSummary, PAYMENT_LABEL, inr, dateTime, dateOnly, formatPhone, downloadBillPdf, discountInputError, DISCOUNT_NEGATIVE,
} from '@/lib/billing';
import { PaperSelect, PrintPortal, Receipt, usePaperSize, useShopProfile } from '@/components/receipt';
import { Pagination } from '@/components/pagination';
import { usePagedList } from '@/lib/pagination';
import { send } from '@/lib/accounts';
import { canPrintBills } from '@/lib/permissions';
import { useCurrentUser } from '@/lib/user-context';

export const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';
export const INPUT =
  'w-full rounded-md border border-[#17261F]/25 bg-white px-3.5 py-2.5 outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705]';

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
      className={`rounded-md border bg-white px-2 py-1 text-right tabular-nums text-[#17261F] outline-none focus:ring-2 focus:ring-[#F2B705] ${invalid ? 'border-[#C8321E]' : 'border-[#17261F]/20'} ${className}`}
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
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#17261F]/55 p-4"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onMouseDown={e => dismissible && e.target === e.currentTarget && onClose()}
    >
      <div className={`flex max-h-[92vh] w-full flex-col overflow-hidden rounded-lg bg-white text-[#17261F] shadow-2xl ${width}`}>
        <div className="flex items-center justify-between border-b border-[#17261F]/15 px-6 py-4">
          <h2 className="font-display text-xl font-extrabold">{title}</h2>
          {dismissible && (
            <button onClick={onClose} aria-label="Close" className={`rounded p-1 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
              <X size={22} />
            </button>
          )}
        </div>
        <div className="overflow-y-auto">{children}</div>
        {footer && <div className="flex flex-wrap gap-3 border-t border-[#17261F]/15 px-6 py-4">{footer}</div>}
      </div>
    </div>
  );
}

export const SECONDARY_BTN =
  `flex items-center justify-center gap-2 rounded-md border border-[#17261F]/25 px-4 py-2.5 font-semibold hover:bg-[#EAEFE7] disabled:opacity-50 ${FOCUS}`;
export const PRIMARY_BTN =
  `flex items-center justify-center gap-2 rounded-md bg-[#17261F] px-4 py-2.5 font-semibold text-[#EAEFE7] hover:bg-[#25392F] disabled:opacity-50 ${FOCUS}`;

/**
 * A saved bill: receipt preview, paper size, Print/Reprint and Download PDF.
 * Everything here reads the bill; nothing changes totals or stock.
 * Printing is for cashiers only: other roles see the same bill with no print, PDF or paper controls, and the
 * hidden print area holds a notice instead of the receipt, so the browser's own Print can't output the bill.
 */
export function BillModal({
  bill, onClose, reprint = false, title, header, extraActions, dismissible = true, onPrinted, printAutoFocus = false,
  printPrimary,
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
}) {
  const shop = useShopProfile();
  const [paper, setPaper] = usePaperSize();
  const [pdfBusy, setPdfBusy] = useState(false);
  const [printBusy, setPrintBusy] = useState(false);
  const [error, setError] = useState('');
  const canPrint = canPrintBills(useCurrentUser()?.role);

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
          {extraActions}
        </>
      ) : (extraActions ?? (dismissible ? <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Close</button> : undefined))}
    >
      {header}
      {canPrint && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#17261F]/10 px-6 py-3">
          <PaperSelect value={paper} onChange={setPaper} />
          {reprint && <span className="rounded bg-[#F2B705]/30 px-2 py-0.5 text-xs font-semibold text-[#5C4500]">Prints as DUPLICATE</span>}
        </div>
      )}
      {error && <p role="alert" className="mx-6 mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      <div className="bg-[#EAEFE7] p-4 sm:p-6">
        <div className={`mx-auto overflow-x-auto bg-white shadow-sm ${paper === 'a4' ? 'p-6' : 'w-fit'}`}>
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
    <dl className="grid grid-cols-3 divide-x divide-[#17261F]/15 rounded-lg border border-[#17261F]/15">
      {stats.map(s => (
        <div key={s.label} className="px-3 py-2.5">
          <dt className="text-xs text-[#17261F]/60">{s.label}</dt>
          <dd className="font-display truncate text-base font-extrabold tabular-nums">{s.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** One bill as an expandable row: summary line, then the purchased items. */
export function BillRow({ bill, onOpen }: { bill: Bill; onOpen: (b: Bill) => void }) {
  const [open, setOpen] = useState(false);
  const canPrint = canPrintBills(useCurrentUser()?.role);
  return (
    <li className="border-b border-[#17261F]/10 last:border-b-0">
      <button
        onClick={() => setOpen(o => !o)}
        aria-expanded={open}
        className={`flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-[#F6F9F4] ${FOCUS}`}
      >
        <ChevronDown size={16} className={`shrink-0 text-[#17261F]/45 transition-transform ${open ? '' : '-rotate-90'}`} />
        <div className="min-w-0 flex-1">
          <p className="font-semibold tabular-nums">{dateTime(bill.created_at)}</p>
          <p className="text-xs text-[#17261F]/60">
            {bill.bill_number} · {bill.item_count} {bill.item_count === 1 ? 'item' : 'items'} · {PAYMENT_LABEL[bill.payment_method]}
          </p>
        </div>
        <span className="font-display text-base font-extrabold tabular-nums">{inr(bill.total)}</span>
      </button>
      {open && (
        <div className="bg-[#F6F9F4] px-4 pb-3 pl-11">
          <table className="w-full text-sm">
            <tbody>
              {bill.items.map((i, idx) => (
                <tr key={idx}>
                  <td className="py-1">{i.name}</td>
                  <td className="py-1 text-right tabular-nums text-[#17261F]/65">
                    {i.quantity} × {inr(i.unit_price)}
                  </td>
                  <td className="w-28 py-1 text-right tabular-nums">{inr(i.line_total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {bill.discount_total > 0 && (
            <p className="mt-1 text-right text-xs text-[#25673D]">Discount −{inr(bill.discount_total)}</p>
          )}
          <button onClick={() => onOpen(bill)} className={`mt-2 inline-flex items-center gap-1.5 text-sm font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
            {canPrint ? <><ReceiptIcon size={14} /> View / reprint</> : <><Eye size={14} /> View bill</>}
          </button>
        </div>
      )}
    </li>
  );
}

/** Full purchase history of one customer, loaded from the API. */
export function CustomerHistoryModal({ customerId, onClose }: { customerId: number; onClose: () => void }) {
  const [receipt, setReceipt] = useState<Bill | null>(null);
  const list = usePagedList<Bill, { customer: CustomerSummary }>(String(customerId), (page, size) =>
    `/api/customers/${customerId}/history?page=${page}&page_size=${size}`);
  const data = list.data;
  const error = list.error;

  if (receipt) return <BillModal bill={receipt} reprint onClose={() => setReceipt(null)} />;

  return (
    <Modal title={data ? data.customer.name : 'Customer history'} onClose={onClose} size="lg">
      {!data && !error && <p className="px-6 py-10 text-center text-[#17261F]/60">Loading history…</p>}
      {error && <p role="alert" className="m-6 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {data && (
        <div className="space-y-5 px-6 py-5">
          <p className="text-sm text-[#17261F]/65">
            <span className="font-semibold tabular-nums text-[#17261F]">{formatPhone(data.customer.phone)}</span>
            {' · '}Customer since {dateOnly(data.customer.first_visit ?? data.customer.member_since)}
          </p>
          <StatGrid customer={data.customer} />
          <section>
            <h3 className="mb-2 text-sm font-semibold text-[#17261F]/70">Billing history</h3>
            {data.items.length === 0 ? (
              <p className="rounded-lg border border-[#17261F]/15 px-4 py-8 text-center text-sm text-[#17261F]/60">No bills yet.</p>
            ) : (
              <div className="overflow-hidden rounded-lg border border-[#17261F]/15">
                <ul>{data.items.map(b => <BillRow key={b.id} bill={b} onOpen={setReceipt} />)}</ul>
                <Pagination page={list.page} pages={data.pages} onPage={list.setPage} busy={list.loading} label="Bills" />
              </div>
            )}
          </section>
        </div>
      )}
    </Modal>
  );
}
