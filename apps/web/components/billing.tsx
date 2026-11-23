'use client';

import { useEffect, useState } from 'react';
import { X, Printer, ChevronDown, Receipt } from 'lucide-react';
import {
  Bill, CustomerSummary, PAYMENT_LABEL, inr, dateTime, dateOnly, formatPhone, getJSON,
} from '@/lib/billing';

export const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';
export const INPUT =
  'w-full rounded-md border border-[#17261F]/25 bg-white px-3.5 py-2.5 outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705]';

export function Modal({
  title, onClose, children, wide = false, footer,
}: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  wide?: boolean;
  footer?: React.ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-[#17261F]/55 p-4 print:static print:block print:bg-transparent print:p-0"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onMouseDown={e => e.target === e.currentTarget && onClose()}
    >
      <div
        className={`flex max-h-[90vh] w-full flex-col overflow-hidden rounded-lg bg-white text-[#17261F] shadow-2xl print:max-h-none print:shadow-none ${
          wide ? 'max-w-3xl' : 'max-w-md'
        }`}
      >
        <div className="flex items-center justify-between border-b border-[#17261F]/15 px-6 py-4 print:hidden">
          <h2 className="font-display text-xl font-extrabold">{title}</h2>
          <button onClick={onClose} aria-label="Close" className={`rounded p-1 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
            <X size={22} />
          </button>
        </div>
        <div className="overflow-y-auto print:overflow-visible">{children}</div>
        {footer && <div className="flex gap-3 border-t border-[#17261F]/15 px-6 py-4 print:hidden">{footer}</div>}
      </div>
    </div>
  );
}

/** Printable receipt. Printing hides everything on the page except the receipt. */
export function BillReceipt({ bill }: { bill: Bill }) {
  return (
    <div className="bill-receipt px-6 py-5 text-sm">
      <style>{`
        @media print {
          body * { visibility: hidden; }
          .bill-receipt, .bill-receipt * { visibility: visible; }
          .bill-receipt { position: absolute; inset: 0 auto auto 0; width: 80mm; padding: 0; font-size: 11px; }
        }
      `}</style>
      <div className="text-center">
        <p className="font-display text-2xl font-extrabold">Grozia</p>
        <p className="text-xs text-[#17261F]/60">Tax invoice</p>
      </div>
      <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-4 gap-y-0.5 text-xs">
        <dt className="text-[#17261F]/60">Bill no.</dt><dd className="text-right font-semibold tabular-nums">{bill.bill_number}</dd>
        <dt className="text-[#17261F]/60">Date</dt><dd className="text-right tabular-nums">{dateTime(bill.created_at)}</dd>
        {bill.customer && (
          <>
            <dt className="text-[#17261F]/60">Customer</dt><dd className="text-right">{bill.customer.name}</dd>
            <dt className="text-[#17261F]/60">Phone</dt><dd className="text-right tabular-nums">{formatPhone(bill.customer.phone)}</dd>
          </>
        )}
        <dt className="text-[#17261F]/60">Cashier</dt><dd className="truncate text-right">{bill.cashier}</dd>
      </dl>

      <table className="mt-4 w-full border-y border-dashed border-[#17261F]/30 text-left">
        <thead>
          <tr className="text-xs text-[#17261F]/60">
            <th className="py-2 font-medium">Item</th>
            <th className="py-2 text-right font-medium">Qty</th>
            <th className="py-2 text-right font-medium">Rate</th>
            <th className="py-2 text-right font-medium">Amount</th>
          </tr>
        </thead>
        <tbody>
          {bill.items.map((i, idx) => (
            <tr key={idx} className="align-top">
              <td className="py-1 pr-2">
                {i.name}
                {i.discount > 0 && <div className="text-xs text-[#25673D]">Discount −{inr(i.discount)}</div>}
              </td>
              <td className="py-1 text-right tabular-nums">{i.quantity}</td>
              <td className="py-1 text-right tabular-nums">{inr(i.unit_price)}</td>
              <td className="py-1 text-right font-medium tabular-nums">{inr(i.line_total)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <dl className="mt-3 grid grid-cols-[1fr_auto] gap-y-1 tabular-nums">
        <dt className="text-[#17261F]/60">Subtotal ({bill.item_count} {bill.item_count === 1 ? 'item' : 'items'})</dt>
        <dd className="text-right">{inr(bill.subtotal)}</dd>
        {bill.discount_total > 0 && (
          <>
            <dt className="text-[#17261F]/60">Discount</dt>
            <dd className="text-right text-[#25673D]">−{inr(bill.discount_total)}</dd>
          </>
        )}
        <dt className="font-display mt-1 border-t border-[#17261F]/20 pt-2 text-lg font-extrabold">Total</dt>
        <dd className="font-display mt-1 border-t border-[#17261F]/20 pt-2 text-right text-lg font-extrabold">{inr(bill.total)}</dd>
        <dt className="text-[#17261F]/60">Paid by</dt>
        <dd className="text-right">{PAYMENT_LABEL[bill.payment_method]}</dd>
      </dl>
      <p className="mt-5 text-center text-xs text-[#17261F]/60">Thank you for shopping with us!</p>
    </div>
  );
}

export function BillModal({ bill, onClose, extraActions }: { bill: Bill; onClose: () => void; extraActions?: React.ReactNode }) {
  return (
    <Modal
      title={`Bill ${bill.bill_number}`}
      onClose={onClose}
      footer={
        <>
          <button
            onClick={() => window.print()}
            className={`flex flex-1 items-center justify-center gap-2 rounded-md border border-[#17261F]/25 py-2.5 font-semibold hover:bg-[#EAEFE7] ${FOCUS}`}
          >
            <Printer size={18} /> Print
          </button>
          {extraActions}
        </>
      }
    >
      <BillReceipt bill={bill} />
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
            <Receipt size={14} /> View receipt
          </button>
        </div>
      )}
    </li>
  );
}

/** Full purchase history of one customer, loaded from the API. */
export function CustomerHistoryModal({ customerId, onClose }: { customerId: number; onClose: () => void }) {
  const [data, setData] = useState<{ customer: CustomerSummary; bills: Bill[] } | null>(null);
  const [error, setError] = useState('');
  const [receipt, setReceipt] = useState<Bill | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<{ customer: CustomerSummary; bills: Bill[] }>(`/api/customers/${customerId}/history`, ctrl.signal)
      .then(d => d && setData(d))
      .catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [customerId]);

  if (receipt) return <BillModal bill={receipt} onClose={() => setReceipt(null)} />;

  return (
    <Modal title={data ? data.customer.name : 'Customer history'} onClose={onClose} wide>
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
            {data.bills.length === 0 ? (
              <p className="rounded-lg border border-[#17261F]/15 px-4 py-8 text-center text-sm text-[#17261F]/60">No bills yet.</p>
            ) : (
              <ul className="overflow-hidden rounded-lg border border-[#17261F]/15">
                {data.bills.map(b => <BillRow key={b.id} bill={b} onOpen={setReceipt} />)}
              </ul>
            )}
          </section>
        </div>
      )}
    </Modal>
  );
}
