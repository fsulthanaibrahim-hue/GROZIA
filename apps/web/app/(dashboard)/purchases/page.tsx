'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Eye, Printer, Receipt, Search, ShoppingBasket } from 'lucide-react';
import { getJSON, inr } from '@/lib/billing';
import { useDebounced } from '@/lib/pagination';
import { FOCUS } from '@/components/billing';
import { CARD, ErrorBox, SMALL_INPUT, Skeleton } from '@/components/accounts-ui';
import { PageHeader } from '@/components/ui';
import { ReceiptModal, SupplierReceipt, printReceipt } from '@/components/supplier-receipt';

type Tab = 'overview' | 'register' | 'receipts' | 'vouchers';
type Summary = { cash_purchases: number; credit_purchases: number; invoices: number; supplier_payments: number; outstanding_payables: number;
  overdue_amount: number; overdue_invoices: number; partly_paid_invoices: number; unpaid_invoices: number; credit_stock_sold_units: number;
  credit_stock_remaining_units: number; credit_stock_sold_value: number; credit_stock_remaining_value: number; basis: string };
type Row = { invoice_id: number; invoice_number: string; invoice_date: string; due_date: string | null; vendor_id: number; vendor: string;
  purchase_type: 'cash' | 'credit'; product: string; unit: string; batch_number: string; grn_ref: string | null; received_quantity: number;
  invoiced_quantity: number; unit_cost: number; gst_rate: number | null; tax: number; line_total: number; sold: number; remaining: number;
  batch_sold: number; batch_remaining: number; sales_status: 'not_sold' | 'partially_sold' | 'fully_sold'; invoice_total: number;
  invoice_paid: number; invoice_outstanding: number; payment_status: 'unpaid' | 'partly_paid' | 'paid' | 'overdue' | 'cancelled' };
type Voucher = { voucher_number: string; type: string; type_label: string; date: string; vendor_id: number | null; vendor: string | null;
  reference: string; debit: string; credit: string; amount: number; narration: string; status: string; journal: string | null; created_by: string | null };

const PAY: Record<Row['payment_status'], [string, string]> = {
  unpaid: ['Unpaid', 'bg-warn-soft text-warn-strong'], partly_paid: ['Partly paid', 'bg-info-soft text-info-strong'], paid: ['Paid', 'bg-success-soft text-success-strong'],
  overdue: ['Overdue', 'bg-danger-soft text-danger-strong'], cancelled: ['Cancelled', 'bg-mist text-ink/60'],
};
const SOLD: Record<Row['sales_status'], string> = { not_sold: 'Not sold yet', partially_sold: 'Partly sold', fully_sold: 'Fully sold' };

function useData<T>(url: string) {
  const [d, setD] = useState<{ url: string; data: T } | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<T>(url, ctrl.signal).then(x => { if (x) { setD({ url, data: x }); setError(''); } }).catch(e => { if (!ctrl.signal.aborted) setError(e.message); });
    return () => ctrl.abort();
  }, [url]);
  return { data: d?.url === url ? d.data : null, error };
}

/** Purchases (Accountant / Owner): cash and credit purchases, what is owed, what was sold, receipts and vouchers. */
export default function PurchasesPage() {
  const [tab, setTab] = useState<Tab>('overview');
  const [vendorId, setVendorId] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const { data: vendors } = useData<{ items: { id: number; company_name: string }[] }>('/api/vendors?status=all&page=1&page_size=100');
  const f = new URLSearchParams({ ...(vendorId ? { vendor_id: vendorId } : {}), ...(from ? { date_from: from } : {}), ...(to ? { date_to: to } : {}) });
  const tabs: [Tab, string][] = [['overview', 'Overview'], ['register', 'Purchases & credit stock'], ['receipts', 'Payment receipts'], ['vouchers', 'Vouchers']];
  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-7xl space-y-4">
        <PageHeader icon={ShoppingBasket} title="Purchases" description="Cash and credit purchases from suppliers, what is still payable, how much of the stock bought on credit has sold, receipts and vouchers. Record invoices and payments on each supplier's page." />
        <div className="flex flex-wrap items-center gap-2">
          <label className="sr-only" htmlFor="pv">Supplier</label>
          <select id="pv" value={vendorId} onChange={e => setVendorId(e.target.value)} className={SMALL_INPUT}>
            <option value="">All suppliers</option>{vendors?.items.map(v => <option key={v.id} value={v.id}>{v.company_name}</option>)}</select>
          <label className="flex items-center gap-1 text-xs font-semibold">From<input type="date" value={from} onChange={e => setFrom(e.target.value)} className={SMALL_INPUT} /></label>
          <label className="flex items-center gap-1 text-xs font-semibold">To<input type="date" value={to} onChange={e => setTo(e.target.value)} className={SMALL_INPUT} /></label>
          {(vendorId || from || to) && <button onClick={() => { setVendorId(''); setFrom(''); setTo(''); }} className="text-sm font-semibold underline">Clear</button>}
        </div>
        <div role="tablist" aria-label="Purchases" className="inline-flex max-w-full flex-wrap gap-0.5 rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]">
          {tabs.map(([k, l]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
              className={`rounded-lg px-3.5 py-1.5 text-sm font-semibold transition ${FOCUS} ${tab === k ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`}>{l}</button>
          ))}
        </div>
        {tab === 'overview' && <Overview q={f.toString()} onOpen={() => setTab('register')} />}
        {tab === 'register' && <Register q={f} />}
        {tab === 'receipts' && <Receipts q={f} />}
        {tab === 'vouchers' && <Vouchers q={f} />}
      </div>
    </div>
  );
}

function Overview({ q, onOpen }: { q: string; onOpen: () => void }) {
  const { data: s, error } = useData<Summary>(`/api/purchases/summary?${q}`);
  if (error) return <ErrorBox message={error} />;
  if (!s) return <Skeleton rows={2} h="h-24" />;
  const cards: [string, string, string?][] = [
    ['Cash purchases', inr(s.cash_purchases), 'paid when bought'], ['Credit purchases', inr(s.credit_purchases), `${s.invoices} invoice(s) in the period`],
    ['Supplier payments', inr(s.supplier_payments), 'paid in the period'], ['Outstanding payables', inr(s.outstanding_payables), 'owed to suppliers now'],
    ['Overdue', inr(s.overdue_amount), `${s.overdue_invoices} invoice(s) past due`], ['Unpaid invoices', String(s.unpaid_invoices), 'nothing paid yet'],
    ['Partly paid invoices', String(s.partly_paid_invoices), 'some still owed'],
    ['Credit stock sold', `${s.credit_stock_sold_units} units`, `${inr(s.credit_stock_sold_value)} at cost`],
    ['Credit stock remaining', `${s.credit_stock_remaining_units} units`, `${inr(s.credit_stock_remaining_value)} at cost`],
  ];
  return (
    <section aria-label="Purchase overview" className="space-y-3">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-5">
        {cards.map(([l, v, h]) => (
          <div key={l} className={`${CARD} p-4`}><p className="text-sm text-ink/65">{l}</p>
            <p className={`font-display mt-1 text-2xl font-extrabold tabular-nums ${l === 'Overdue' && s.overdue_amount > 0 ? 'text-danger-strong' : ''}`}>{v}</p>
            {h && <p className="text-xs text-ink/55">{h}</p>}</div>
        ))}
      </div>
      <p className="text-xs text-ink/60">{s.basis} Selling stock never pays a supplier: payments are recorded separately.</p>
      <button onClick={onOpen} className="text-sm font-semibold underline">See every purchase and its sales →</button>
    </section>
  );
}

function Register({ q }: { q: URLSearchParams }) {
  const [type, setType] = useState('');
  const [pay, setPay] = useState('');
  const [sold, setSold] = useState('');
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const qs = new URLSearchParams(q);
  if (type) qs.set('purchase_type', type);
  if (pay) qs.set('payment_status', pay);
  if (sold) qs.set('sales_status', sold);
  if (search) qs.set('search', search);
  const { data, error } = useData<Row[]>(`/api/purchases?${qs}`);
  return (
    <section className={CARD} aria-label="Purchase register">
      <div className="flex flex-wrap items-center gap-2 border-b border-ink/10 px-4 py-3">
        <label className="relative min-w-[200px] flex-1"><span className="sr-only">Search</span>
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
          <input value={term} onChange={e => setTerm(e.target.value)} placeholder="Invoice, supplier or product" className={`${SMALL_INPUT} w-full pl-9`} /></label>
        <select aria-label="Purchase type" value={type} onChange={e => setType(e.target.value)} className={SMALL_INPUT}>
          <option value="">Cash and credit</option><option value="cash">Cash purchases</option><option value="credit">Credit purchases</option></select>
        <select aria-label="Payment status" value={pay} onChange={e => setPay(e.target.value)} className={SMALL_INPUT}>
          <option value="">Any payment status</option><option value="open">Still owed</option><option value="unpaid">Unpaid</option><option value="partly_paid">Partly paid</option>
          <option value="overdue">Overdue</option><option value="paid">Paid</option><option value="cancelled">Cancelled</option></select>
        <select aria-label="Sales status" value={sold} onChange={e => setSold(e.target.value)} className={SMALL_INPUT}>
          <option value="">Any sales status</option><option value="not_sold">Not sold yet</option><option value="partially_sold">Partly sold</option><option value="fully_sold">Fully sold</option></select>
      </div>
      {error && <ErrorBox message={error} />}
      {!data ? <div className="p-4"><Skeleton rows={4} h="h-10" /></div> : data.length === 0 ? <p className="p-5 text-sm text-ink/60">No purchases match.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1150px] text-sm">
            <thead className="bg-mist text-left text-xs uppercase tracking-wide text-ink/55"><tr>
              <th className="px-4 py-2">Invoice · supplier</th><th className="px-3 py-2">Type</th><th className="px-3 py-2">Product · delivery</th><th className="px-3 py-2 text-right">Bought</th>
              <th className="px-3 py-2 text-right">Cost</th><th className="px-3 py-2 text-right">Line total</th><th className="px-3 py-2 text-right">Sold</th><th className="px-3 py-2 text-right">Left</th>
              <th className="px-3 py-2">Sales</th><th className="px-3 py-2 text-right">Invoice paid</th><th className="px-3 py-2 text-right">Owed</th><th className="px-3 py-2">Payment</th></tr></thead>
            <tbody className="divide-y divide-ink/8">{data.map((r, i) => (
              <tr key={`${r.invoice_id}-${i}`}>
                <td className="px-4 py-2"><p className="font-semibold">{r.invoice_number}</p><Link href={`/vendors/${r.vendor_id}`} className="text-xs text-ink/65 hover:underline">{r.vendor}</Link>
                  <p className="text-xs text-ink/55">{r.invoice_date}{r.due_date ? ` · due ${r.due_date}` : ''}</p></td>
                <td className="px-3 py-2"><span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ring-current/15 ${r.purchase_type === 'cash' ? 'bg-success-soft text-success-strong' : 'bg-info-soft text-info-strong'}`}>{r.purchase_type}</span></td>
                <td className="px-3 py-2"><p className="font-semibold">{r.product}</p><p className="text-xs text-ink/55">{r.grn_ref} · batch {r.batch_number}</p></td>
                <td className="px-3 py-2 text-right tabular-nums">{r.invoiced_quantity}</td><td className="px-3 py-2 text-right tabular-nums">{inr(r.unit_cost)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{inr(r.line_total)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{r.sold}</td><td className="px-3 py-2 text-right tabular-nums">{r.remaining}</td>
                <td className="px-3 py-2 text-xs">{SOLD[r.sales_status]}</td>
                <td className="px-3 py-2 text-right tabular-nums">{inr(r.invoice_paid)}</td><td className="px-3 py-2 text-right font-semibold tabular-nums">{inr(r.invoice_outstanding)}</td>
                <td className="px-3 py-2"><span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 ${PAY[r.payment_status][1]}`}>{PAY[r.payment_status][0]}</span></td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      <p className="border-t border-ink/10 px-4 py-2 text-xs text-ink/55">Sold / left are counted per delivery (batch) from recorded sales (sales take the earliest-expiring batch first), including units moved between Store and Godown. Payment status is the invoice&rsquo;s; selling never marks it paid.</p>
    </section>
  );
}

function Receipts({ q }: { q: URLSearchParams }) {
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const qs = new URLSearchParams(q);
  if (search) qs.set('search', search);
  const { data, error } = useData<SupplierReceipt[]>(`/api/supplier-receipts?${qs}`);
  const [open, setOpen] = useState<number | null>(null);
  return (
    <section className={CARD} aria-label="Payment receipts">
      <div className="border-b border-ink/10 px-4 py-3">
        <label className="relative block max-w-md"><span className="sr-only">Search receipts</span>
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
          <input value={term} onChange={e => setTerm(e.target.value)} placeholder="SPAY-00012, supplier, invoice or reference" className={`${SMALL_INPUT} w-full pl-9`} /></label>
      </div>
      {error && <ErrorBox message={error} />}
      {!data ? <div className="p-4"><Skeleton rows={3} h="h-10" /></div> : data.length === 0 ? <p className="p-5 text-sm text-ink/60">No supplier payments recorded{search ? ' match' : ''}.</p> : (
        <ul className="divide-y divide-ink/8">{data.map(r => (
          <li key={r.id} className={`flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-sm ${r.voided ? 'text-ink/50' : ''}`}>
            <Receipt size={16} aria-hidden className="text-ink/45" />
            <span className={`font-semibold ${r.voided ? 'line-through' : ''}`}>{r.receipt_number}</span>
            <span className="min-w-0 flex-1">{r.vendor} · {r.payment_date} · {r.method.toUpperCase()}{r.reference ? ` · ${r.reference}` : ''} · {r.allocations.map(a => a.invoice_number).join(', ')}
              {r.voided && <b className="ml-2 text-danger-strong">voided</b>}</span>
            <span className="font-semibold tabular-nums">{inr(r.amount)}</span>
            <button onClick={() => setOpen(r.id)} className={`rounded-lg border border-ink/18 px-2.5 py-1 text-xs font-semibold ${FOCUS}`}><Eye size={13} className="mr-1 inline" />View</button>
            <button onClick={() => printReceipt(r)} className={`rounded-lg border border-ink/18 px-2.5 py-1 text-xs font-semibold ${FOCUS}`}><Printer size={13} className="mr-1 inline" />Print</button>
          </li>))}</ul>
      )}
      {open && <ReceiptModal paymentId={open} onClose={() => setOpen(null)} />}
    </section>
  );
}

function Vouchers({ q }: { q: URLSearchParams }) {
  const [type, setType] = useState('');
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const qs = new URLSearchParams(q);
  if (type) qs.set('type', type);
  if (search) qs.set('search', search);
  const { data, error } = useData<Voucher[]>(`/api/vouchers?${qs}`);
  return (
    <section className={CARD} aria-label="Vouchers">
      <div className="flex flex-wrap items-center gap-2 border-b border-ink/10 px-4 py-3">
        <select aria-label="Voucher type" value={type} onChange={e => setType(e.target.value)} className={SMALL_INPUT}>
          <option value="">All vouchers</option><option value="purchase">Purchase vouchers</option><option value="payment">Payment vouchers</option><option value="journal">Journal vouchers</option></select>
        <label className="relative min-w-[220px] flex-1"><span className="sr-only">Search vouchers</span>
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
          <input value={term} onChange={e => setTerm(e.target.value)} placeholder="Voucher no., supplier, invoice or narration" className={`${SMALL_INPUT} w-full pl-9`} /></label>
      </div>
      {error && <ErrorBox message={error} />}
      {!data ? <div className="p-4"><Skeleton rows={3} h="h-10" /></div> : data.length === 0 ? <p className="p-5 text-sm text-ink/60">No vouchers match.</p> : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-sm">
            <thead className="bg-mist text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="px-4 py-2">Voucher</th><th className="px-3 py-2">Date</th>
              <th className="px-3 py-2">Supplier · reference</th><th className="px-3 py-2">Debit</th><th className="px-3 py-2">Credit</th><th className="px-3 py-2 text-right">Amount</th>
              <th className="px-3 py-2">Narration</th><th className="px-3 py-2">Status</th></tr></thead>
            <tbody className="divide-y divide-ink/8">{data.map(v => (
              <tr key={v.voucher_number} className={v.status === 'reversed' ? 'text-ink/50' : ''}>
                <td className="px-4 py-2"><p className="font-semibold">{v.voucher_number}</p><p className="text-xs text-ink/55">{v.type_label}{v.journal ? ` · ${v.journal}` : ''}</p></td>
                <td className="px-3 py-2 tabular-nums">{v.date}</td><td className="px-3 py-2">{v.vendor ?? '—'}<p className="text-xs text-ink/55">{v.reference}</p></td>
                <td className="px-3 py-2 text-xs">{v.debit}</td><td className="px-3 py-2 text-xs">{v.credit}</td>
                <td className="px-3 py-2 text-right font-semibold tabular-nums">{inr(v.amount)}</td><td className="px-3 py-2 text-xs">{v.narration}{v.created_by ? ` · ${v.created_by}` : ''}</td>
                <td className="px-3 py-2"><span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 ${v.status === 'reversed' ? 'bg-danger-soft text-danger-strong' : 'bg-success-soft text-success-strong'}`}>{v.status === 'reversed' ? 'Reversed' : 'Posted'}</span></td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      <p className="border-t border-ink/10 px-4 py-2 text-xs text-ink/55">Every voucher is a posted document with its journal entry; nothing here is edited or deleted. Corrections appear as reversals (cancelled invoices, voided payments, reversed journals).</p>
    </section>
  );
}
