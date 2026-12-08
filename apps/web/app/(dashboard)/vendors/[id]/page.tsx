'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams, useSearchParams } from 'next/navigation';
import { ArrowLeft, Ban, CheckCircle2, Download, Eye, Pencil, Plus, Printer, Search } from 'lucide-react';
import { getJSON, inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { todayIST } from '@/lib/inventory';
import { useDebounced } from '@/lib/pagination';
import { qty as unitQty } from '@/lib/units';
import { INVOICE_STATUS, Invoice, LedgerRow, Payment, ReceivedBatch, Vendor, VendorProduct, VendorStatement, lineMoney } from '@/lib/vendors';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, SMALL_INPUT, Skeleton } from '@/components/accounts-ui';
import { Notice, useNotice } from '@/components/notice';
import { Pagination } from '@/components/pagination';
import { VendorForm } from '@/components/vendor-form';
import { ProductThumb } from '@/components/product-image';
import { ReceiptModal } from '@/components/supplier-receipt';

type Tab = 'overview' | 'products' | 'purchases' | 'payments' | 'ledger';
const ERR = 'rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink';
const TREATMENT = { intra_state: 'CGST + SGST (same state)', inter_state: 'IGST (other state)', unknown: 'GST (add both GSTINs to split CGST/SGST or IGST)' };

function useData<T>(url: string | null, tick: number) {
  const [d, setD] = useState<{ key: string; data: T } | null>(null);
  const [error, setError] = useState('');
  const key = `${url}|${tick}`;
  useEffect(() => {
    if (!url) return;
    const ctrl = new AbortController();
    getJSON<T>(url, ctrl.signal).then(x => { if (x) { setD({ key, data: x }); setError(''); } }).catch(e => { if (!ctrl.signal.aborted) setError(e.message); });
    return () => ctrl.abort();
  }, [url, key]);
  return { data: d?.data ?? null, error };
}

export default function VendorPage() {
  const { id } = useParams<{ id: string }>();
  const added = useSearchParams().get('added') === '1';
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick(t => t + 1), []);
  const { data: v, error } = useData<Vendor>(`/api/vendors/${id}`, tick);
  const [tab, setTab] = useState<Tab>('overview');
  const [editing, setEditing] = useState(false);
  const [recording, setRecording] = useState<'invoice' | 'payment' | null>(null);
  const { notice, show } = useNotice();
  if (error) return <div className="p-6"><ErrorBox message={error} /></div>;
  if (!v) return <div className="p-6"><Skeleton rows={4} h="h-16" /></div>;
  const s = v.summary;
  const done = (m: string, next?: Tab) => { setRecording(null); show('success', m); if (next) setTab(next); reload(); };
  const tabs: [Tab, string][] = [['overview', 'Overview'], ['products', 'Products'], ['purchases', `Purchases (${s.invoices})`], ['payments', 'Payments'], ['ledger', 'Ledger']];
  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-6xl space-y-4">
        <Link href="/vendors" className={`inline-flex items-center gap-1.5 text-sm font-semibold text-ink/70 hover:text-ink ${FOCUS}`}><ArrowLeft size={16} /> Vendors</Link>
        <Notice notice={notice} />
        {added && !notice && <p role="status" className="flex items-center gap-2 rounded-lg bg-success-soft px-4 py-3 text-sm font-semibold text-success-strong"><CheckCircle2 size={18} /> Vendor {v.company_name} saved ({v.ref}).</p>}
        <section className={`${CARD} space-y-4 p-5`}>
          <div className="flex flex-wrap items-start gap-4">
            {v.logo_url && <ProductThumb src={v.logo_url} name={v.company_name} size={64} />}
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold uppercase tracking-wide text-ink/55">{v.ref}{!v.is_active && ' · inactive'}</p>
              <h1 className="font-display text-2xl font-extrabold">{v.company_name}</h1>
              <p className="text-sm text-ink/65">{[v.gstin && `GSTIN ${v.gstin}`, v.phone, v.email].filter(Boolean).join(' · ')}</p>
            </div>
            {v.can_edit && (
              <div className="flex flex-wrap gap-2">
                <button onClick={() => setEditing(true)} className={`${SECONDARY_BTN} py-2 text-sm`}><Pencil size={15} /> Edit vendor</button>
                {v.is_active && <button onClick={() => setRecording('invoice')} className={`${PRIMARY_BTN} py-2 text-sm`}><Plus size={15} /> Record invoice</button>}
                <button onClick={() => setRecording('payment')} disabled={s.outstanding <= 0} title={s.outstanding <= 0 ? 'Nothing is outstanding' : undefined}
                  className={`${SECONDARY_BTN} py-2 text-sm`}><Plus size={15} /> Record payment</button>
              </div>
            )}
          </div>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {([['Purchases', s.total_purchases, `${s.invoices} invoice(s)${s.last_purchase_date ? ` · last ${s.last_purchase_date}` : ''}`],
               ['Paid', s.total_paid, s.last_payment_date ? `last ${s.last_payment_date}` : 'no payments yet'],
               ['Outstanding', s.outstanding, s.opening_balance ? `incl. opening ${inr(s.opening_balance)}` : 'payable to the vendor'],
               ['Overdue', s.overdue_amount, `${s.overdue_invoices} invoice(s) past due`]] as const).map(([l, val, hint]) => (
              <div key={l} className="rounded-lg bg-mist px-3 py-2.5">
                <dt className="text-xs font-semibold text-ink/60">{l}</dt>
                <dd className={`font-display text-xl font-extrabold tabular-nums ${l === 'Overdue' && val > 0 ? 'text-danger-strong' : ''}`}>{inr(val)}</dd>
                <dd className="text-[11px] text-ink/55">{hint}</dd>
              </div>
            ))}
          </dl>
          {v.damage_claims && v.damage_claims.items.length > 0 && (
            <p className="text-sm text-ink/75">Damaged-stock claims: {v.damage_claims.open_claims} open · {inr(v.damage_claims.recovered)} recovered
              (replacements and compensation received) · {inr(v.damage_claims.pending_recovery)} still pending
              {s.damage_credit_notes > 0 && <> · credit notes {inr(s.damage_credit_notes)} deducted from the outstanding</>} ·{' '}
              <Link href="/damage?recovery=open" className="font-semibold underline">Damage &amp; Loss</Link></p>
          )}
          {s.pending_deliveries > 0 && <p className="text-sm text-warn-strong">{s.pending_deliveries} delivery(ies) from this vendor are received but not fully invoiced. Received stock is not owed until its invoice is recorded.</p>}
        </section>
        <div role="tablist" aria-label="Vendor" className="inline-flex max-w-full flex-wrap gap-0.5 rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]">
          {tabs.map(([k, l]) => (
            <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
              className={`rounded-lg px-3.5 py-1.5 text-sm font-semibold transition ${FOCUS} ${tab === k ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`}>{l}</button>
          ))}
        </div>
        {tab === 'overview' && <Overview v={v} tick={tick} />}
        {tab === 'products' && <Products id={v.id} />}
        {tab === 'purchases' && <Purchases v={v} tick={tick} onChange={m => done(m)} />}
        {tab === 'payments' && <Payments v={v} tick={tick} onChange={m => done(m)} />}
        {tab === 'ledger' && <Ledger v={v} tick={tick} />}
      </div>
      {editing && <VendorForm vendor={v} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); show('success', 'Vendor details saved.'); reload(); }} />}
      {recording === 'invoice' && <InvoiceForm v={v} onClose={() => setRecording(null)} onSaved={i => done(`✓ Invoice ${i.invoice_number} recorded: ${inr(i.total)} payable to ${v.company_name}.`, 'purchases')} />}
      {recording === 'payment' && <PaymentForm v={v} onClose={() => setRecording(null)} onSaved={p => done(`✓ Payment ${p.ref} of ${inr(p.amount)} recorded.`, 'payments')} />}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------------------ overview

function Overview({ v, tick }: { v: Vendor; tick: number }) {
  const { data: invs } = useData<Invoice[]>(`/api/vendors/${v.id}/invoices`, tick);
  const { data: pays } = useData<Payment[]>(`/api/vendors/${v.id}/payments`, tick);
  const rows: [string, React.ReactNode][] = [
    ['Vendor ID', v.ref], ['GSTIN', v.gstin], ['Phone', v.phone], ['Email', v.email], ['Address', v.address], ['Registration no.', v.registration_number],
    ['Salesperson', [v.salesperson_name, v.salesperson_phone, v.salesperson_email].filter(Boolean).join(' · ')], ['Alternative contact', v.alternative_contact],
    ['Bank', [v.bank_account_name, v.bank_account_number, v.bank_ifsc, v.bank_name].filter(Boolean).join(' · ')], ['UPI ID', v.upi_id],
    ['Categories', v.categories.join(', ')], ['Payment terms', v.payment_terms_days != null ? `${v.payment_terms_days} days` : null],
    ['Credit limit', v.credit_limit != null ? inr(v.credit_limit) : null], ['GST on purchases', v.tax_treatment ? TREATMENT[v.tax_treatment] : null], ['Notes', v.notes],
  ];
  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <section className={`${CARD} p-5 lg:col-span-2`} aria-label="Vendor details"><dl className="grid gap-x-8 gap-y-2 text-sm sm:grid-cols-2">
        {rows.map(([k, val]) => <div key={k} className="flex gap-3"><dt className="w-32 shrink-0 text-ink/55">{k}</dt><dd className="min-w-0 break-words">{val || <span className="text-ink/40">Not recorded</span>}</dd></div>)}
      </dl></section>
      <section className={`${CARD} space-y-4 p-5`} aria-label="Recent activity">
        <div><h3 className="mb-1.5 text-sm font-semibold">Recent invoices</h3>
          {!invs ? <Skeleton rows={2} h="h-6" /> : invs.length === 0 ? <p className="text-sm text-ink/55">None recorded.</p> : (
            <ul className="space-y-1 text-sm">{invs.slice(0, 4).map(i => <li key={i.id} className="flex justify-between gap-2"><span className="truncate">{i.invoice_number} · {i.invoice_date}</span><span className="tabular-nums">{inr(i.total)}</span></li>)}</ul>)}
        </div>
        <div><h3 className="mb-1.5 text-sm font-semibold">Recent payments</h3>
          {!pays ? <Skeleton rows={2} h="h-6" /> : pays.length === 0 ? <p className="text-sm text-ink/55">None recorded.</p> : (
            <ul className="space-y-1 text-sm">{pays.slice(0, 4).map(p => <li key={p.id} className={`flex justify-between gap-2 ${p.voided ? 'text-ink/45 line-through' : ''}`}><span>{p.ref} · {p.payment_date}</span><span className="tabular-nums">{inr(p.amount)}</span></li>)}</ul>)}
        </div>
      </section>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------------------ products

function Products({ id }: { id: number }) {
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [page, setPage] = useState(1);
  const { data, error } = useData<{ items: VendorProduct[]; total: number; page: number; pages: number }>(
    `/api/vendors/${id}/products?page=${page}&page_size=20&search=${encodeURIComponent(search)}`, 0);
  return (
    <section className={CARD} aria-label="Vendor products">
      <div className="flex flex-wrap items-center gap-3 border-b border-ink/10 px-4 py-3">
        <label className="relative min-w-[220px] flex-1"><span className="sr-only">Search products</span>
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
          <input value={term} onChange={e => { setTerm(e.target.value); setPage(1); }} placeholder="Name, category or barcode" className={`${SMALL_INPUT} w-full pl-9`} /></label>
        <p className="text-xs text-ink/60">From goods received from (or invoiced by) this vendor.</p>
      </div>
      {error && <ErrorBox message={error} />}
      {!data ? <div className="p-4"><Skeleton rows={3} h="h-10" /></div> : data.items.length === 0 ? (
        <p className="p-5 text-sm text-ink/60">{search ? 'No product matches.' : 'No deliveries from this vendor yet. Choose the vendor when recording goods received, or record its invoice.'}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[980px] text-sm">
            <thead className="bg-mist text-left text-xs uppercase tracking-wide text-ink/55"><tr>
              <th className="px-4 py-2">Product</th><th className="px-3 py-2">Category · unit</th><th className="px-3 py-2 text-right">Cost</th><th className="px-3 py-2 text-right">Price</th>
              <th className="px-3 py-2 text-right">Store</th><th className="px-3 py-2 text-right">Godown</th><th className="px-3 py-2 text-right">Received</th>
              <th className="px-3 py-2">Last batch</th><th className="px-3 py-2">Last received</th></tr></thead>
            <tbody className="divide-y divide-ink/8">{data.items.map(p => (
              <tr key={p.product_id}>
                <td className="px-4 py-2"><div className="flex items-center gap-3"><ProductThumb src={p.image_url} name={p.name} size={36} />
                  <div><Link href={`/products/${p.product_id}`} className="font-semibold hover:underline">{p.name}</Link>{p.barcode && <p className="text-xs tabular-nums text-ink/55">{p.barcode}</p>}</div></div></td>
                <td className="px-3 py-2">{p.category} · {p.unit}</td>
                <td className="px-3 py-2 text-right tabular-nums">{p.purchase_cost != null ? inr(p.purchase_cost) : <span className="text-ink/40">not recorded</span>}</td>
                <td className="px-3 py-2 text-right tabular-nums">{inr(p.selling_price)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{p.store_stock ?? '—'}</td><td className="px-3 py-2 text-right tabular-nums">{p.godown_stock}</td>
                <td className="px-3 py-2 text-right tabular-nums">{unitQty(p.received_quantity, p.unit)} <span className="text-xs text-ink/55">({p.deliveries})</span></td>
                <td className="px-3 py-2">{p.last_batch}<p className="text-xs text-ink/55">{[p.last_manufactured_on && `mfg ${p.last_manufactured_on}`, p.last_expires_on && `exp ${p.last_expires_on}`].filter(Boolean).join(' · ')}</p></td>
                <td className="px-3 py-2">{p.last_received_on}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {data && data.pages > 1 && <Pagination page={data.page} pages={data.pages} onPage={setPage} label="Products" />}
    </section>
  );
}

// ------------------------------------------------------------------------------------------------------------ purchases

function Purchases({ v, tick, onChange }: { v: Vendor; tick: number; onChange: (m: string) => void }) {
  const [term, setTerm] = useState('');
  const search = useDebounced(term.trim());
  const [status, setStatus] = useState('');
  const [ptype, setPtype] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const q = new URLSearchParams({ search, ...(status ? { status } : {}), ...(ptype ? { purchase_type: ptype } : {}), ...(from ? { date_from: from } : {}), ...(to ? { date_to: to } : {}) });
  const { data, error } = useData<Invoice[]>(`/api/vendors/${v.id}/invoices?${q}`, tick);
  const [viewing, setViewing] = useState<number | null>(null);
  return (
    <section className={CARD} aria-label="Purchases">
      <div className="flex flex-wrap items-center gap-2 border-b border-ink/10 px-4 py-3">
        <label className="relative min-w-[200px] flex-1"><span className="sr-only">Search invoices</span>
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-ink/45" />
          <input value={term} onChange={e => setTerm(e.target.value)} placeholder="Invoice number" className={`${SMALL_INPUT} w-full pl-9`} /></label>
        <label className="sr-only" htmlFor="inv-status">Payment status</label>
        <select id="inv-status" value={status} onChange={e => setStatus(e.target.value)} className={SMALL_INPUT}>
          <option value="">All statuses</option><option value="open">Not fully paid</option><option value="unpaid">Unpaid</option><option value="partly_paid">Partly paid</option>
          <option value="overdue">Overdue</option><option value="paid">Paid</option><option value="cancelled">Cancelled</option></select>
        <label className="sr-only" htmlFor="inv-type">Purchase type</label>
        <select id="inv-type" value={ptype} onChange={e => setPtype(e.target.value)} className={SMALL_INPUT}>
          <option value="">Cash and credit</option><option value="cash">Cash purchases</option><option value="credit">Credit purchases</option></select>
        <label className="flex items-center gap-1 text-xs font-semibold">From<input type="date" value={from} onChange={e => setFrom(e.target.value)} className={SMALL_INPUT} /></label>
        <label className="flex items-center gap-1 text-xs font-semibold">To<input type="date" value={to} onChange={e => setTo(e.target.value)} className={SMALL_INPUT} /></label>
      </div>
      {error && <ErrorBox message={error} />}
      {!data ? <div className="p-4"><Skeleton rows={3} h="h-10" /></div> : data.length === 0 ? (
        <p className="p-5 text-sm text-ink/60">{search || status || ptype || from || to ? 'No invoice matches these filters.' : 'No invoices recorded yet. Use Record invoice above for goods received.'}</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[900px] text-sm">
            <thead className="bg-mist text-left text-xs uppercase tracking-wide text-ink/55"><tr>
              <th className="px-4 py-2">Invoice</th><th className="px-3 py-2">Date · due</th><th className="px-3 py-2">GRN</th><th className="px-3 py-2 text-right">Taxable</th>
              <th className="px-3 py-2 text-right">GST</th><th className="px-3 py-2 text-right">Total</th><th className="px-3 py-2 text-right">Paid</th>
              <th className="px-3 py-2 text-right">Outstanding</th><th className="px-3 py-2">Status</th><th className="px-3 py-2" /></tr></thead>
            <tbody className="divide-y divide-ink/8">{data.map(i => (
              <tr key={i.id} className={i.status === 'cancelled' ? 'text-ink/50' : ''}>
                <td className="px-4 py-2 font-semibold">{i.invoice_number}<span className={`ml-2 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ring-current/15 ${i.purchase_type === 'cash' ? 'bg-success-soft text-success-strong' : 'bg-info-soft text-info-strong'}`}>{i.purchase_type}</span></td>
                <td className="px-3 py-2 tabular-nums">{i.invoice_date}{i.due_date ? <p className="text-xs text-ink/55">due {i.due_date}</p> : null}</td>
                <td className="px-3 py-2 text-xs">{[...new Set(i.lines?.map(l => l.grn_ref))].join(', ')}</td>
                <td className="px-3 py-2 text-right tabular-nums">{inr(i.taxable_total)}</td><td className="px-3 py-2 text-right tabular-nums">{inr(i.tax_total)}</td>
                <td className="px-3 py-2 text-right font-semibold tabular-nums">{inr(i.total)}</td><td className="px-3 py-2 text-right tabular-nums">{inr(i.paid)}</td>
                <td className="px-3 py-2 text-right tabular-nums">{inr(i.outstanding)}</td>
                <td className="px-3 py-2"><span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 ${INVOICE_STATUS[i.status][1]}`}>{INVOICE_STATUS[i.status][0]}</span></td>
                <td className="px-3 py-2"><button onClick={() => setViewing(i.id)} aria-label={`View invoice ${i.invoice_number}`} className={`${SECONDARY_BTN} px-2.5 py-1 text-xs`}><Eye size={13} /> View</button></td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {viewing && <InvoiceView v={v} id={viewing} onClose={() => setViewing(null)} onCancelled={m => { setViewing(null); onChange(m); }} />}
    </section>
  );
}

function InvoiceView({ v, id, onClose, onCancelled }: { v: Vendor; id: number; onClose: () => void; onCancelled: (m: string) => void }) {
  const { data: i, error } = useData<Invoice>(`/api/vendors/${v.id}/invoices/${id}`, 0);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState('');
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState(false);
  const cancel = async () => {
    if (reason.trim().length < 3) return setErr('Give the reason for cancelling it.');
    setBusy(true);
    const r = await send<Invoice>(`/api/purchase-invoices/${id}/cancel`, 'POST', { reason: reason.trim() });
    setBusy(false);
    if (!r.ok) return setErr(r.error);
    onCancelled(`Invoice ${r.data.invoice_number} cancelled: its ledger entry was reversed and its goods can be invoiced again.`);
  };
  const print = () => {
    if (!i) return;
    const w = window.open('', '_blank', 'width=900,height=700');
    if (!w) return;
    const esc = (s: string) => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
    w.document.write(`<!doctype html><title>Invoice ${esc(i.invoice_number)}</title><style>body{font:14px system-ui;margin:32px}table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #ddd;padding:6px;text-align:left}td.n,th.n{text-align:right}</style>
      <h2>Purchase invoice ${esc(i.invoice_number)}</h2><p>${esc(v.company_name)} (${esc(v.ref)}${v.gstin ? `, GSTIN ${esc(v.gstin)}` : ''})<br>Date ${i.invoice_date}${i.due_date ? ` · due ${i.due_date}` : ''} · ${i.status === 'cancelled' ? 'CANCELLED' : `outstanding ₹${i.outstanding.toFixed(2)}`}</p>
      <table><tr><th>Product</th><th>GRN · batch</th><th class=n>Qty</th><th class=n>Cost</th><th class=n>GST %</th><th class=n>Taxable</th><th class=n>GST</th><th class=n>Total</th></tr>
      ${(i.lines ?? []).map(l => `<tr><td>${esc(l.product)}</td><td>${esc(l.grn_ref ?? '')} · ${esc(l.batch_number)}</td><td class=n>${l.quantity}</td><td class=n>${l.unit_cost.toFixed(2)}</td><td class=n>${l.gst_rate ?? 0}</td><td class=n>${l.taxable.toFixed(2)}</td><td class=n>${l.tax.toFixed(2)}</td><td class=n>${l.total.toFixed(2)}</td></tr>`).join('')}
      </table><p>Taxable ₹${i.taxable_total.toFixed(2)} · ${i.tax_treatment === 'intra_state' ? `CGST ₹${i.cgst.toFixed(2)} · SGST ₹${i.sgst.toFixed(2)}` : i.tax_treatment === 'inter_state' ? `IGST ₹${i.igst.toFixed(2)}` : `GST ₹${i.tax_total.toFixed(2)}`} · <b>Total ₹${i.total.toFixed(2)}</b></p>
      <p style="color:#666;font-size:12px">Printed from GROZIA records ${new Date().toLocaleString('en-IN')}</p><script>print()</script>`);
    w.document.close();
  };
  return (
    <Modal title={i ? `Invoice ${i.invoice_number}` : 'Invoice'} size="xl" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Close</button>
      {i && <button onClick={print} className={`flex-1 ${SECONDARY_BTN}`}><Printer size={16} /> Print</button>}
      {i && v.can_edit && i.status !== 'cancelled' && !cancelling && <button onClick={() => setCancelling(true)} disabled={i.paid > 0}
        title={i.paid > 0 ? 'Void its payments first' : undefined} className={`flex-1 ${SECONDARY_BTN} text-danger-strong`}><Ban size={16} /> Cancel invoice</button>}
      {cancelling && <button onClick={cancel} disabled={busy} className="flex-1 rounded-md bg-danger-fill px-4 py-2.5 font-semibold text-white hover:bg-danger-hover disabled:opacity-50">{busy ? 'Cancelling…' : 'Confirm cancellation'}</button>}</>}>
      <div className="space-y-4 px-6 py-5 text-sm">
        {error && <ErrorBox message={error} />}
        {!i ? <Skeleton rows={3} h="h-8" /> : (
          <>
            <p>{i.invoice_date}{i.due_date ? ` · due ${i.due_date}` : ''} · <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ring-current/15 ${INVOICE_STATUS[i.status][1]}`}>{INVOICE_STATUS[i.status][0]}</span>
              {i.cancel_reason && <span className="ml-2 text-danger-strong">Cancelled: {i.cancel_reason}</span>}</p>
            <table className="w-full">
              <thead className="text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="py-1">Product</th><th className="py-1">Delivery</th><th className="py-1 text-right">Qty</th>
                <th className="py-1 text-right">Cost</th><th className="py-1 text-right">GST %</th><th className="py-1 text-right">Taxable</th><th className="py-1 text-right">GST</th><th className="py-1 text-right">Total</th></tr></thead>
              <tbody>{i.lines?.map(l => (
                <tr key={l.batch_id} className="border-t border-ink/8"><td className="py-1.5 font-semibold">{l.product}</td>
                  <td className="py-1.5 text-xs">{l.grn_ref} · batch {l.batch_number}<br />{l.received_on} · {l.location}</td>
                  <td className="py-1.5 text-right tabular-nums">{l.quantity}</td><td className="py-1.5 text-right tabular-nums">{inr(l.unit_cost)}</td>
                  <td className="py-1.5 text-right tabular-nums">{l.gst_rate ?? 0}</td><td className="py-1.5 text-right tabular-nums">{inr(l.taxable)}</td>
                  <td className="py-1.5 text-right tabular-nums">{inr(l.tax)}</td><td className="py-1.5 text-right tabular-nums">{inr(l.total)}</td></tr>))}</tbody>
            </table>
            <p>Taxable {inr(i.taxable_total)} · {i.tax_treatment === 'intra_state' ? `CGST ${inr(i.cgst)} · SGST ${inr(i.sgst)}` : i.tax_treatment === 'inter_state' ? `IGST ${inr(i.igst)}` : `GST ${inr(i.tax_total)}`} · <b>Total {inr(i.total)}</b> · paid {inr(i.paid)} · outstanding <b>{inr(i.outstanding)}</b></p>
            {i.payments && i.payments.length > 0 && <p className="text-xs text-ink/65">Payments: {i.payments.map(p => `${p.ref} ${p.payment_date} ${inr(p.amount)}`).join(' · ')}</p>}
            {i.notes && <p className="text-xs text-ink/65">Notes: {i.notes}</p>}
            {cancelling && (
              <div className="rounded-lg bg-danger-soft p-3">
                <p className="mb-2">Cancelling keeps this invoice in the history, reverses its ledger entry and frees its goods to be invoiced again. It cannot be undone.</p>
                <label className="block font-semibold">Reason<input value={reason} maxLength={300} onChange={e => setReason(e.target.value)} className={`${INPUT} mt-1`} /></label>
              </div>
            )}
            {err && <p role="alert" className={ERR}>{err}</p>}
          </>
        )}
      </div>
    </Modal>
  );
}

type Picked = { quantity: string; unit_cost: string; gst_rate: string };

function InvoiceForm({ v, onClose, onSaved }: { v: Vendor; onClose: () => void; onSaved: (i: Invoice) => void }) {
  const [batches, setBatches] = useState<ReceivedBatch[] | null>(null);
  const [number, setNumber] = useState('');
  const [date, setDate] = useState(todayIST());
  const [due, setDue] = useState('');
  const [dueTouched, setDueTouched] = useState(false);
  const [notes, setNotes] = useState('');
  // Cash purchase: paid in full now (invoice + payment saved together). Credit purchase: payable later (optionally part now).
  const [purchaseType, setPurchaseType] = useState<'credit' | 'cash'>('credit');
  const [payMethod, setPayMethod] = useState('cash');
  const [payRef, setPayRef] = useState('');
  const [initial, setInitial] = useState('');
  const [picked, setPicked] = useState<Record<number, Picked>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [requestId] = useState(() => crypto.randomUUID());
  useEffect(() => { getJSON<ReceivedBatch[]>(`/api/vendors/${v.id}/received-batches`).then(b => setBatches(b ?? [])).catch(() => setBatches([])); }, [v.id]);
  const termsDue = (d: string) => {
    if (v.payment_terms_days == null || !d) return '';
    const x = new Date(`${d}T00:00:00Z`); x.setUTCDate(x.getUTCDate() + v.payment_terms_days); return x.toISOString().slice(0, 10);
  };
  const dueShown = dueTouched ? due : termsDue(date);
  const toggle = (b: ReceivedBatch) => setPicked(p => {
    const n = { ...p };
    if (n[b.batch_id]) delete n[b.batch_id];
    else n[b.batch_id] = { quantity: String(b.invoiceable_quantity), unit_cost: b.unit_cost != null ? String(b.unit_cost) : '', gst_rate: b.gst_rate != null ? String(b.gst_rate) : '' };
    return n;
  });
  const lines = Object.entries(picked).map(([bid, l]) => ({ b: batches?.find(x => x.batch_id === Number(bid)), bid: Number(bid), l, ...lineMoney(Number(l.quantity) || 0, l.unit_cost || '0', l.gst_rate) }));
  const taxable = lines.reduce((t, x) => t + x.taxable, 0);
  const tax = lines.reduce((t, x) => t + x.tax, 0);
  const half = Math.round((tax * 100) / 2) / 100;
  const check = () => {
    const e: Record<string, string> = {};
    if (!number.trim()) e.number = 'Invoice number: required (the number printed on the vendor’s invoice).';
    if (!date) e.date = 'Invoice date: required.';
    if (date > todayIST()) e.date = 'Invoice date: it cannot be in the future.';
    if (dueShown && dueShown < date) e.due = 'Due date: it cannot be before the invoice date.';
    if (!lines.length) e.lines = 'Tick the goods received this invoice is for.';
    if (purchaseType === 'credit' && initial.trim()) {
      if (!/^\d+(\.\d{1,2})?$/.test(initial.trim())) e.initial = 'Initial payment: an amount like 1000 or 1000.50.';
      else if (Math.round(Number(initial) * 100) > Math.round((taxable + tax) * 100)) e.initial = 'Initial payment: not more than the invoice total.';
    }
    for (const x of lines) {
      const q = Number(x.l.quantity);
      if (!/^\d+$/.test(x.l.quantity) || q < 1) e[`q${x.bid}`] = 'Whole number, at least 1.';
      else if (x.b && q > x.b.invoiceable_quantity) e[`q${x.bid}`] = `At most ${x.b.invoiceable_quantity} (not invoiced yet).`;
      if (!/^\d+(\.\d{1,2})?$/.test(x.l.unit_cost)) e[`c${x.bid}`] = 'Cost per unit, e.g. 42.50.';
      if (x.l.gst_rate && (!/^\d+(\.\d{1,2})?$/.test(x.l.gst_rate) || Number(x.l.gst_rate) > 100)) e[`g${x.bid}`] = '0 to 100.';
    }
    setErrors(e);
    return !Object.keys(e).length;
  };
  const submit = async () => {
    setError('');
    if (!check()) return setConfirming(false);
    if (!confirming) return setConfirming(true);       // a second click records it
    setBusy(true);
    const r = await send<Invoice>(`/api/vendors/${v.id}/invoices`, 'POST', {
      invoice_number: number.trim(), invoice_date: date, due_date: dueShown || null, notes: notes.trim() || null, client_request_id: requestId,
      purchase_type: purchaseType,
      payment: purchaseType === 'cash' ? { amount: (taxable + tax).toFixed(2), method: payMethod, reference: payRef.trim() || null, payment_date: date }
        : Number(initial) > 0 ? { amount: Number(initial).toFixed(2), method: payMethod, reference: payRef.trim() || null, payment_date: date } : null,
      lines: lines.map(x => ({ batch_id: x.bid, quantity: Number(x.l.quantity), unit_cost: x.l.unit_cost, gst_rate: x.l.gst_rate || null })),
    });
    setBusy(false);
    setConfirming(false);
    if (!r.ok) return setError(`${r.error} Nothing was saved; your entries are kept.`);
    onSaved(r.data);
  };
  const fieldCls = (k: string) => `${INPUT} mt-1 ${errors[k] ? 'border-danger-strong ring-2 ring-danger-strong/20' : ''}`;
  return (
    <Modal title={`Record invoice · ${v.company_name}`} size="xl" onClose={() => !busy && onClose()} footer={<>
      <button onClick={() => (confirming ? setConfirming(false) : onClose())} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>{confirming ? 'Back' : 'Cancel'}</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : confirming ? `Confirm: record ${inr(taxable + tax)}` : `Record invoice (${inr(taxable + tax)})`}</button></>}>
      <div className="space-y-4 px-6 py-5">
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-sm font-semibold">Invoice number <span className="text-danger-strong">*</span>
            <input value={number} maxLength={40} onChange={e => { setNumber(e.target.value); setErrors(x => ({ ...x, number: '' })); }} placeholder="As printed, e.g. MFD/2026/118" className={fieldCls('number')} autoFocus />
            {errors.number && <span className="mt-1 block text-xs font-medium text-danger-strong">{errors.number}</span>}</label>
          <label className="text-sm font-semibold">Invoice date <span className="text-danger-strong">*</span>
            <input type="date" max={todayIST()} value={date} onChange={e => setDate(e.target.value)} className={fieldCls('date')} />
            {errors.date && <span className="mt-1 block text-xs font-medium text-danger-strong">{errors.date}</span>}</label>
          <label className="text-sm font-semibold">Due date <span className="font-normal text-ink/55">{v.payment_terms_days != null ? `(terms: ${v.payment_terms_days} days)` : '(optional)'}</span>
            <input type="date" min={date} value={dueShown} onChange={e => { setDue(e.target.value); setDueTouched(true); }} className={fieldCls('due')} />
            {errors.due && <span className="mt-1 block text-xs font-medium text-danger-strong">{errors.due}</span>}</label>
        </div>
        <div>
          <p className="text-sm font-semibold">Goods received, not invoiced yet <span className="text-danger-strong">*</span></p>
          {errors.lines && <p className="text-xs font-medium text-danger-strong">{errors.lines}</p>}
        </div>
        {batches === null ? <Skeleton rows={2} h="h-8" /> : batches.length === 0 ? (
          <p className="rounded-lg border border-dashed border-ink/20 px-3 py-4 text-sm text-ink/60">No deliveries waiting for an invoice. Record the delivery first: Inventory → Record stock → Goods received, choosing this vendor.</p>
        ) : (
          <div className="max-h-[45vh] overflow-auto rounded-lg border border-ink/12">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-mist text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="px-2 py-1.5" /><th className="py-1.5">Delivery</th>
                <th className="py-1.5 text-right">Qty</th><th className="py-1.5 text-right">Cost / unit ₹ (excl. GST)</th><th className="py-1.5 text-right">GST %</th><th className="px-2 py-1.5 text-right">Line total</th></tr></thead>
              <tbody>{batches.map(b => {
                const l = picked[b.batch_id];
                const m = l ? lineMoney(Number(l.quantity) || 0, l.unit_cost || '0', l.gst_rate) : null;
                return (
                  <tr key={b.batch_id} className={`border-t border-ink/8 align-top ${l ? 'bg-mist' : ''}`}>
                    <td className="px-2 py-2"><input type="checkbox" aria-label={`Invoice ${b.product} batch ${b.batch_number}`} checked={!!l} onChange={() => toggle(b)} className="h-4 w-4 accent-ink" /></td>
                    <td className="py-2"><p className="font-semibold">{b.product}</p>
                      <p className="text-xs text-ink/60">{b.grn_ref} · batch {b.batch_number} · {b.received_on} · {b.location}{b.supplier_reference ? ` · ${b.supplier_reference}` : ''}</p>
                      <p className="text-xs text-ink/60">Received {b.received_quantity}{b.invoiced_quantity ? `, already invoiced ${b.invoiced_quantity}` : ''} · <b>{b.invoiceable_quantity} to invoice</b>{b.vendor_id == null ? ' · vendor not recorded on delivery' : ''}</p></td>
                    {(['quantity', 'unit_cost', 'gst_rate'] as const).map(k => {
                      const ek = `${k[0] === 'q' ? 'q' : k[0] === 'u' ? 'c' : 'g'}${b.batch_id}`;
                      return (
                        <td key={k} className="py-2 pl-2 text-right">{l && <>
                          <input aria-label={`${k === 'quantity' ? 'Quantity' : k === 'unit_cost' ? 'Cost per unit' : 'GST %'} for ${b.product}`} value={l[k]} inputMode="decimal"
                            onChange={e => setPicked(p => ({ ...p, [b.batch_id]: { ...p[b.batch_id], [k]: e.target.value } }))}
                            className={`${SMALL_INPUT} w-24 text-right tabular-nums ${errors[ek] ? 'border-danger-strong' : ''}`} />
                          {errors[ek] && <span className="mt-0.5 block text-[11px] text-danger-strong">{errors[ek]}</span>}</>}</td>
                      );
                    })}
                    <td className="px-2 py-2 text-right tabular-nums">{m && <>{inr(m.taxable + m.tax)}<p className="text-[11px] text-ink/55">{inr(m.taxable)} + GST {inr(m.tax)}</p></>}</td>
                  </tr>
                );
              })}</tbody>
            </table>
          </div>
        )}
        <fieldset className="rounded-lg border border-ink/12 p-3">
          <legend className="px-1 text-sm font-semibold">Purchase type <span className="text-danger-strong">*</span></legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {([['credit', 'Credit purchase', 'Pay the supplier later (or part now); the rest stays payable'], ['cash', 'Cash purchase', 'Paid to the supplier in full now']] as const).map(([k, t, h]) => (
              <label key={k} className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2 text-sm ${purchaseType === k ? 'border-ink bg-mist' : 'border-ink/20'}`}>
                <input type="radio" name="purchase-type" checked={purchaseType === k} onChange={() => setPurchaseType(k)} className="mt-1 accent-ink" />
                <span><b>{t}</b><span className="block text-xs text-ink/60">{h}</span></span>
              </label>
            ))}
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-3">
            {purchaseType === 'credit' && (
              <label className="text-sm font-semibold">Paid now ₹ <span className="font-normal text-ink/55">(optional)</span>
                <input value={initial} inputMode="decimal" placeholder="0" onChange={e => setInitial(e.target.value)} className={fieldCls('initial')} />
                {errors.initial && <span className="mt-1 block text-xs font-medium text-danger-strong">{errors.initial}</span>}</label>
            )}
            {(purchaseType === 'cash' || Number(initial) > 0) && <>
              <label className="text-sm font-semibold">Paid by
                <select value={payMethod} onChange={e => setPayMethod(e.target.value)} className={`${INPUT} mt-1`}>
                  {[['cash', 'Cash (from the till)'], ['bank', 'Bank transfer'], ['upi', 'UPI (bank)'], ['cheque', 'Cheque (bank)'], ['card', 'Card (bank)']].map(([m, l]) => <option key={m} value={m}>{l}</option>)}</select></label>
              <label className="text-sm font-semibold">Payment reference <span className="font-normal text-ink/55">(optional)</span>
                <input value={payRef} maxLength={60} onChange={e => setPayRef(e.target.value)} placeholder="UTR / cheque no." className={`${INPUT} mt-1`} /></label>
            </>}
          </div>
          <p className="mt-2 text-xs text-ink/60">{purchaseType === 'cash'
            ? `The full ${inr(taxable + tax)} is recorded as paid now: the invoice is Paid, with a payment receipt and payment voucher.`
            : `Outstanding after saving: ${inr(Math.max(0, taxable + tax - (Number(initial) || 0)))}${dueShown ? `, due ${dueShown}` : ''}. Selling the stock does not pay the supplier: record payments when you pay.`}</p>
        </fieldset>
        <label className="block text-sm font-semibold">Notes <span className="font-normal text-ink/55">(optional)</span>
          <input value={notes} maxLength={500} onChange={e => setNotes(e.target.value)} className={`${INPUT} mt-1`} /></label>
        <div className="rounded-lg bg-mist px-4 py-3 text-sm">
          <p>Taxable {inr(taxable)} · {v.tax_treatment === 'intra_state' ? `CGST ${inr(half)} + SGST ${inr(Math.round((tax - half) * 100) / 100)}` : v.tax_treatment === 'inter_state' ? `IGST ${inr(tax)}` : `GST ${inr(tax)}`} · <b>Total {inr(taxable + tax)}</b></p>
          <p className="text-xs text-ink/60">Line: taxable = quantity × cost; GST = taxable × rate ÷ 100. {v.tax_treatment ? TREATMENT[v.tax_treatment] : ''}. Recording an invoice does not change stock.</p>
        </div>
        {confirming && <p role="status" className="rounded-md bg-warn-soft px-3 py-2 text-sm text-warn-strong">Record {purchaseType} purchase invoice <b>{number.trim()}</b> for <b>{inr(taxable + tax)}</b>{purchaseType === 'cash' ? `, paid now by ${payMethod},` : Number(initial) > 0 ? ` (${inr(Number(initial))} paid now)` : ' payable'} to {v.company_name}{dueShown ? `, due ${dueShown}` : ''}? Posted invoices are not edited (a wrong one is cancelled and recorded again).</p>}
        {error && <p role="alert" className={ERR}>{error}</p>}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------------------------ payments

function Payments({ v, tick, onChange }: { v: Vendor; tick: number; onChange: (m: string) => void }) {
  const { data, error } = useData<Payment[]>(`/api/vendors/${v.id}/payments`, tick);
  const [voiding, setVoiding] = useState<Payment | null>(null);
  const [receipt, setReceipt] = useState<number | null>(null);
  if (error) return <ErrorBox message={error} />;
  if (!data) return <Skeleton rows={3} h="h-12" />;
  return (
    <section className={CARD} aria-label="Payments">
      <p className="border-b border-ink/10 px-4 py-3 text-sm text-ink/65">Outstanding: <b>{inr(v.summary.outstanding)}</b>. A wrong payment is voided (kept in the history, its ledger entry reversed), never deleted.</p>
      {data.length === 0 ? <p className="p-5 text-sm text-ink/60">No payments recorded.</p> : (
        <ul className="divide-y divide-ink/8">{data.map(p => (
          <li key={p.id} className={`flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-sm ${p.voided ? 'text-ink/50' : ''}`}>
            <span className={`font-semibold ${p.voided ? 'line-through' : ''}`}>{p.ref}</span><span className="text-ink/60">{p.payment_date} · {p.method.toUpperCase()}{p.reference ? ` · ${p.reference}` : ''}</span>
            <span className="flex-1 text-xs text-ink/60">{p.allocations.map(a => `${a.invoice_number}: ${inr(a.amount)}`).join(' · ')}{p.notes ? ` · ${p.notes}` : ''}
              {p.voided && <span className="ml-2 font-semibold text-danger-strong">Voided: {p.void_reason}</span>}</span>
            <span className={`font-semibold tabular-nums ${p.voided ? 'line-through' : ''}`}>{inr(p.amount)}</span>
            <button onClick={() => setReceipt(p.id)} className={`${SECONDARY_BTN} px-2.5 py-1 text-xs`}><Eye size={13} /> Receipt</button>
            {v.can_edit && !p.voided && <button onClick={() => setVoiding(p)} className={`${SECONDARY_BTN} px-2.5 py-1 text-xs text-danger-strong`}><Ban size={13} /> Void</button>}
          </li>))}</ul>
      )}
      {receipt && <ReceiptModal paymentId={receipt} onClose={() => setReceipt(null)} />}
      {voiding && <VoidPayment p={voiding} onClose={() => setVoiding(null)} onSaved={m => { setVoiding(null); onChange(m); }} />}
    </section>
  );
}

function VoidPayment({ p, onClose, onSaved }: { p: Payment; onClose: () => void; onSaved: (m: string) => void }) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (reason.trim().length < 3) return setError('Give the reason.');
    setBusy(true);
    const r = await send<Payment>(`/api/supplier-payments/${p.id}/void`, 'POST', { reason: reason.trim() });
    setBusy(false);
    if (!r.ok) return setError(r.error);
    onSaved(`${p.ref} voided: ${inr(p.amount)} is outstanding again and its ledger entry was reversed.`);
  };
  return (
    <Modal title={`Void ${p.ref}`} onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
      <button onClick={submit} disabled={busy} className="flex-1 rounded-md bg-danger-fill px-4 py-2.5 font-semibold text-white hover:bg-danger-hover disabled:opacity-50">{busy ? 'Voiding…' : 'Void payment'}</button></>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p>{inr(p.amount)} paid on {p.payment_date} by {p.method}. Voiding keeps it in the history and makes the invoices it paid outstanding again.</p>
        <label className="block font-semibold">Reason<input value={reason} maxLength={300} onChange={e => setReason(e.target.value)} className={`${INPUT} mt-1`} /></label>
        {error && <p role="alert" className={ERR}>{error}</p>}
      </div>
    </Modal>
  );
}

function PaymentForm({ v, onClose, onSaved }: { v: Vendor; onClose: () => void; onSaved: (p: Payment) => void }) {
  const { data: invs } = useData<Invoice[]>(`/api/vendors/${v.id}/invoices?status=open`, 0);
  // from the server: the opening balance still unpaid (damage credit notes reduce what is owed overall, not this figure)
  const openingLeft = v.summary.opening_outstanding ?? 0;
  const [alloc, setAlloc] = useState<Record<string, string>>({});
  const [method, setMethod] = useState('bank');
  const [date, setDate] = useState(todayIST());
  const [reference, setReference] = useState('');
  const [notes, setNotes] = useState('');
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [requestId] = useState(() => crypto.randomUUID());
  const totalPaise = Object.values(alloc).reduce((t, a) => t + (/^\d+(\.\d{1,2})?$/.test(a) ? Math.round(Number(a) * 100) : 0), 0);
  const rows: [string, string, number][] = [...(openingLeft > 0 ? [['opening', 'Opening balance', openingLeft] as [string, string, number]] : []),
    ...(invs ?? []).map(i => [String(i.id), `Invoice ${i.invoice_number}${i.due_date ? ` (due ${i.due_date})` : ''}`, i.outstanding] as [string, string, number])];
  const submit = async () => {
    setError('');
    for (const [k, label, left] of rows) {
      const a = alloc[k];
      if (a && !/^\d+(\.\d{1,2})?$/.test(a)) return setError(`${label}: enter an amount like 1500 or 1500.50.`);
      if (a && Number(a) > left + 1e-9) return setError(`${label}: only ${inr(left)} is outstanding.`);
    }
    const allocations = Object.entries(alloc).filter(([, a]) => Number(a) > 0).map(([k, a]) => ({ invoice_id: k === 'opening' ? null : Number(k), amount: a }));
    if (!allocations.length) return setError('Enter how much goes to each invoice.');
    if (!confirming) return setConfirming(true);
    setBusy(true);
    const r = await send<Payment>(`/api/vendors/${v.id}/payments`, 'POST', { payment_date: date, amount: (totalPaise / 100).toFixed(2), method,
      reference: reference.trim() || null, notes: notes.trim() || null, allocations, client_request_id: requestId });
    setBusy(false);
    setConfirming(false);
    if (!r.ok) return setError(`${r.error} Nothing was saved.`);
    onSaved(r.data);
  };
  return (
    <Modal title={`Record payment · ${v.company_name}`} size="lg" onClose={() => !busy && onClose()} footer={<>
      <button onClick={() => (confirming ? setConfirming(false) : onClose())} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>{confirming ? 'Back' : 'Cancel'}</button>
      <button onClick={submit} disabled={busy || totalPaise <= 0} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : confirming ? `Confirm: pay ${inr(totalPaise / 100)}` : `Record ${inr(totalPaise / 100)}`}</button></>}>
      <div className="space-y-4 px-6 py-5">
        <div className="grid gap-3 sm:grid-cols-3">
          <label className="text-sm font-semibold">Date<input type="date" max={todayIST()} value={date} onChange={e => setDate(e.target.value)} className={`${INPUT} mt-1`} /></label>
          <label className="text-sm font-semibold">Method<select value={method} onChange={e => setMethod(e.target.value)} className={`${INPUT} mt-1`}>
            {[['bank', 'Bank transfer (from the bank account)'], ['upi', 'UPI (bank account)'], ['cheque', 'Cheque (bank account)'], ['card', 'Card (bank account)'], ['cash', 'Cash (from the till)']].map(([m, l]) => <option key={m} value={m}>{l}</option>)}</select></label>
          <label className="text-sm font-semibold">Reference<input value={reference} maxLength={60} onChange={e => setReference(e.target.value)} placeholder="UTR / cheque no." className={`${INPUT} mt-1`} /></label>
        </div>
        {!invs ? <Skeleton rows={2} h="h-8" /> : (
          <table className="w-full text-sm"><tbody>{rows.map(([k, label, left]) => (
            <tr key={k} className="border-t border-ink/8">
              <td className="py-1.5">{label}</td><td className="py-1.5 text-right tabular-nums text-ink/65">{inr(left)} due</td>
              <td className="py-1.5 pl-3 text-right"><input aria-label={`Pay towards ${label}`} inputMode="decimal" value={alloc[k] ?? ''} placeholder="0"
                onChange={e => { setAlloc(a => ({ ...a, [k]: e.target.value })); setConfirming(false); }} className={`${SMALL_INPUT} w-28 text-right tabular-nums`} /></td>
              <td className="py-1.5 pl-2"><button onClick={() => setAlloc(a => ({ ...a, [k]: left.toFixed(2) }))} className={`${SECONDARY_BTN} px-2 py-1 text-xs`}>Full</button></td>
            </tr>))}</tbody></table>
        )}
        {v.summary.damage_credit_notes > 0 && (
          <p className="rounded-md bg-success-soft px-3 py-2 text-xs text-ink/75">
            This vendor has given {inr(v.summary.damage_credit_notes)} in damage credit notes, already deducted from the total outstanding
            ({inr(v.summary.outstanding)}). Pay less than the invoices show to use them.
          </p>
        )}
        <label className="block text-sm font-semibold">Notes <span className="font-normal text-ink/55">(optional)</span><input value={notes} maxLength={300} onChange={e => setNotes(e.target.value)} className={`${INPUT} mt-1`} /></label>
        <p className="text-xs text-ink/60">Partial payments are fine; a payment can never be more than what is outstanding on an invoice.</p>
        {confirming && <p role="status" className="rounded-md bg-warn-soft px-3 py-2 text-sm text-warn-strong">Pay <b>{inr(totalPaise / 100)}</b> to {v.company_name} by {method}{reference ? ` (${reference})` : ''} on {date}?</p>}
        {error && <p role="alert" className={ERR}>{error}</p>}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------------------------ ledger

function Ledger({ v, tick }: { v: Vendor; tick: number }) {
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const q = new URLSearchParams({ ...(from ? { date_from: from } : {}), ...(to ? { date_to: to } : {}) });
  const { data, error } = useData<VendorStatement>(`/api/vendors/${v.id}/ledger?${q}`, tick);
  const exportCsv = () => {
    if (!data) return;
    const cell = (x: string | number) => `"${String(x).replace(/"/g, '""')}"`;
    const lines = [['Date', 'Reference', 'Description', 'Debit (paid / reduced)', 'Credit (owed)', 'Balance payable'].map(cell).join(','),
      ...(from ? [['', '', 'Opening balance', '', '', data.opening_balance.toFixed(2)].map(cell).join(',')] : []),
      ...data.rows.map((r: LedgerRow) => [r.date, r.reference, r.description, r.debit.toFixed(2), r.credit.toFixed(2), r.balance.toFixed(2)].map(cell).join(','))];
    const blob = new Blob([`${v.company_name} (${v.ref}) vendor ledger, INR\n${lines.join('\n')}\n`], { type: 'text/csv' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `${v.ref}-ledger${from ? `-${from}` : ''}${to ? `-${to}` : ''}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <section className={`${CARD} space-y-3 p-5`} aria-label="Supplier ledger">
      <div className="flex flex-wrap items-center gap-2">
        <label className="flex items-center gap-1 text-xs font-semibold">From<input type="date" value={from} onChange={e => setFrom(e.target.value)} className={SMALL_INPUT} /></label>
        <label className="flex items-center gap-1 text-xs font-semibold">To<input type="date" value={to} onChange={e => setTo(e.target.value)} className={SMALL_INPUT} /></label>
        <button onClick={exportCsv} disabled={!data} className={`${SECONDARY_BTN} ml-auto py-1.5 text-sm`}><Download size={15} /> Export CSV</button>
      </div>
      <p className="text-xs text-ink/60">Payable side: <b>Credit</b> = we owe more (invoices, opening balance, voided payments); <b>Debit</b> = we owe less (payments, cancelled invoices). Balance = amount payable after each line.</p>
      {error && <ErrorBox message={error} />}
      {!data ? <Skeleton rows={3} h="h-8" /> : (
        <>
          {data.rows.length === 0 && !from ? <p className="text-sm text-ink/60">No transactions yet.</p> : (
            <div className="overflow-x-auto"><table className="w-full min-w-[720px] text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-ink/55"><tr><th className="py-1">Date</th><th className="py-1">Reference</th><th className="py-1">Description</th>
                <th className="py-1 text-right">Debit</th><th className="py-1 text-right">Credit</th><th className="py-1 text-right">Balance</th></tr></thead>
              <tbody>
                {from && <tr className="border-t border-ink/8 text-ink/65"><td colSpan={5} className="py-1.5">Opening balance on {from}</td><td className="py-1.5 text-right tabular-nums">{inr(data.opening_balance)}</td></tr>}
                {data.rows.map((r, k) => (
                  <tr key={k} className="border-t border-ink/8"><td className="py-1.5 tabular-nums">{r.date}</td><td className="py-1.5">{r.reference}</td><td className="py-1.5">{r.description}</td>
                    <td className="py-1.5 text-right tabular-nums">{r.debit ? inr(r.debit) : ''}</td><td className="py-1.5 text-right tabular-nums">{r.credit ? inr(r.credit) : ''}</td>
                    <td className="py-1.5 text-right font-semibold tabular-nums">{inr(r.balance)}</td></tr>))}
                <tr className="border-t-2 border-ink/25 font-semibold"><td colSpan={5} className="py-2">Closing balance payable</td><td className="py-2 text-right tabular-nums">{inr(data.closing_balance)}</td></tr>
              </tbody></table></div>
          )}
          <p className={`flex items-center gap-1.5 text-sm font-semibold ${data.reconciled ? 'text-success-strong' : 'text-danger-strong'}`}>
            {data.reconciled ? <CheckCircle2 size={16} /> : <Ban size={16} />} General ledger (Supplier Payables for this vendor): {inr(data.general_ledger)} — {data.reconciled ? 'matches this ledger' : `differs from this ledger (${inr(data.current_balance)})`}</p>
        </>
      )}
    </section>
  );
}
