'use client';

import { useEffect, useState } from 'react';
import { Printer } from 'lucide-react';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { Modal, SECONDARY_BTN } from '@/components/billing';
import { ErrorBox, Skeleton } from '@/components/accounts-ui';

export type SupplierReceipt = {
  id: number; receipt_number: string; voucher_number: string; vendor: string; vendor_id: number; payment_date: string; amount: number;
  method: string; reference: string | null; notes: string | null; paid_from: string; created_by: string | null; created_at: string;
  voided: boolean; void_reason: string | null; allocations: { invoice_id: number | null; invoice_number: string; amount: number }[];
};

const esc = (s: string) => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));

/** Print the receipt (the browser's print dialog also saves it as a PDF). Only real, saved payments have receipts. */
export function printReceipt(r: SupplierReceipt) {
  const w = window.open('', '_blank', 'width=720,height=720');
  if (!w) return;
  w.document.write(`<!doctype html><title>Receipt ${esc(r.receipt_number)}</title><style>body{font:14px system-ui;margin:36px;max-width:620px}td{padding:5px 0;vertical-align:top}td.l{color:#555;width:170px}h2{margin:0 0 4px}</style>
    <h2>Supplier payment receipt</h2><p>${esc(r.receipt_number)} · payment voucher ${esc(r.voucher_number)}${r.voided ? ' · <b style="color:#b42318">VOIDED</b>' : ''}</p>
    <table><tr><td class=l>Paid to</td><td><b>${esc(r.vendor)}</b></td></tr><tr><td class=l>Payment date</td><td>${esc(r.payment_date)}</td></tr>
    <tr><td class=l>Amount</td><td><b>₹${r.amount.toFixed(2)}</b></td></tr><tr><td class=l>Method</td><td>${esc(r.method.toUpperCase())}${r.reference ? ` · ref ${esc(r.reference)}` : ''}</td></tr>
    <tr><td class=l>Paid from</td><td>${esc(r.paid_from)}</td></tr>
    <tr><td class=l>Against</td><td>${r.allocations.map(a => `${esc(a.invoice_number)}: ₹${a.amount.toFixed(2)}`).join('<br>')}</td></tr>
    ${r.notes ? `<tr><td class=l>Notes</td><td>${esc(r.notes)}</td></tr>` : ''}${r.voided ? `<tr><td class=l>Voided</td><td>${esc(r.void_reason ?? '')}</td></tr>` : ''}
    <tr><td class=l>Recorded by</td><td>${esc(r.created_by ?? '')} · ${esc(new Date(r.created_at).toLocaleString('en-IN'))}</td></tr></table>
    <p style="color:#666;font-size:12px;margin-top:28px">From GROZIA records · printed ${new Date().toLocaleString('en-IN')}</p><script>print()</script>`);
  w.document.close();
}

export function ReceiptModal({ paymentId, onClose }: { paymentId: number; onClose: () => void }) {
  const [r, setR] = useState<SupplierReceipt | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<SupplierReceipt>(`/api/supplier-receipts/${paymentId}`, ctrl.signal).then(x => x && setR(x)).catch(e => { if (!ctrl.signal.aborted) setError(e.message); });
    return () => ctrl.abort();
  }, [paymentId]);
  return (
    <Modal title={r ? `Receipt ${r.receipt_number}` : 'Receipt'} onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Close</button>
      {r && <button onClick={() => printReceipt(r)} className={`flex-1 ${SECONDARY_BTN}`}><Printer size={16} /> Print / PDF</button>}</>}>
      <div className="px-6 py-5 text-sm">
        {error && <ErrorBox message={error} />}
        {!r ? <Skeleton rows={3} h="h-6" /> : (
          <dl className="grid grid-cols-[150px_1fr] gap-y-1.5">
            <dt className="text-[#17261F]/55">Paid to</dt><dd className="font-semibold">{r.vendor}</dd>
            <dt className="text-[#17261F]/55">Amount</dt><dd className="font-semibold tabular-nums">{inr(r.amount)}{r.voided && <span className="ml-2 text-[#9E2414]">VOIDED: {r.void_reason}</span>}</dd>
            <dt className="text-[#17261F]/55">Payment date</dt><dd>{r.payment_date}</dd>
            <dt className="text-[#17261F]/55">Method</dt><dd>{r.method.toUpperCase()}{r.reference ? ` · ref ${r.reference}` : ''}</dd>
            <dt className="text-[#17261F]/55">Paid from</dt><dd>{r.paid_from}</dd>
            <dt className="text-[#17261F]/55">Against</dt><dd>{r.allocations.map(a => `${a.invoice_number}: ${inr(a.amount)}`).join(' · ')}</dd>
            <dt className="text-[#17261F]/55">Payment voucher</dt><dd>{r.voucher_number}</dd>
            {r.notes && <><dt className="text-[#17261F]/55">Notes</dt><dd>{r.notes}</dd></>}
            <dt className="text-[#17261F]/55">Recorded by</dt><dd>{r.created_by} · {dateTime(r.created_at)}</dd>
          </dl>
        )}
      </div>
    </Modal>
  );
}
