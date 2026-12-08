'use client';

import { useEffect, useState, useSyncExternalStore } from 'react';
import { createPortal } from 'react-dom';
import { Bill, PaperSize, PAPER_LABEL, PAYMENT_LABEL, ShopProfile, dateTime, getJSON } from '@/lib/billing';

/* ------------------------------------------------------------------ shop profile */

const FALLBACK_SHOP: ShopProfile = {
  name: 'GROZIA', tagline: 'Supermarket', address: '', phone: '', gstin: '', footer: 'Thank you for shopping with us!',
};
let shopPromise: Promise<ShopProfile> | null = null;

/** Shop details for the receipt header (from the server's environment settings), fetched once per page load. */
export function useShopProfile(): ShopProfile {
  const [shop, setShop] = useState<ShopProfile>(FALLBACK_SHOP);
  useEffect(() => {
    shopPromise ??= getJSON<ShopProfile>('/api/shop-profile')
      .then(p => p ?? FALLBACK_SHOP)
      .catch(() => {
        shopPromise = null; // retry next time
        return FALLBACK_SHOP;
      });
    let alive = true;
    shopPromise.then(p => alive && setShop(p));
    return () => {
      alive = false;
    };
  }, []);
  return shop;
}

/* ------------------------------------------------------------------ paper size */

const PAPER_KEY = 'grozia.receiptPaper';
const PAPER_EVENT = 'grozia:paper';
let memoryPaper: PaperSize = '80mm'; // used when localStorage is unavailable (private mode, blocked storage)

function readPaper(): PaperSize {
  try {
    const saved = localStorage.getItem(PAPER_KEY);
    if (saved === '80mm' || saved === '58mm' || saved === 'a4') return saved;
  } catch {}
  return memoryPaper;
}

function subscribePaper(onChange: () => void) {
  window.addEventListener('storage', onChange);
  window.addEventListener(PAPER_EVENT, onChange);
  return () => {
    window.removeEventListener('storage', onChange);
    window.removeEventListener(PAPER_EVENT, onChange);
  };
}

/** The till's paper size, remembered in this browser and shared by every receipt on the page. */
export function usePaperSize(): [PaperSize, (p: PaperSize) => void] {
  const paper = useSyncExternalStore(subscribePaper, readPaper, () => '80mm' as PaperSize);
  const update = (p: PaperSize) => {
    memoryPaper = p;
    try {
      localStorage.setItem(PAPER_KEY, p);
    } catch {}
    window.dispatchEvent(new Event(PAPER_EVENT));
  };
  return [paper, update];
}

export function PaperSelect({ value, onChange }: { value: PaperSize; onChange: (p: PaperSize) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="font-semibold">Paper</span>
      <select
        value={value}
        onChange={e => onChange(e.target.value as PaperSize)}
        className="rounded-md border border-ink/25 bg-field px-2.5 py-1.5 outline-none focus:ring-2 focus:ring-accent"
      >
        {(Object.keys(PAPER_LABEL) as PaperSize[]).map(p => (
          <option key={p} value={p}>{PAPER_LABEL[p]}</option>
        ))}
      </select>
    </label>
  );
}

/* ------------------------------------------------------------------ logo */

export function GroziaLogo({ size = 40, mono = false }: { size?: number; mono?: boolean }) {
  const fill = mono ? '#000' : '#111111';
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" role="img" aria-label="GROZIA logo">
      <circle cx="20" cy="20" r="20" fill={fill} />
      <path d="M27.5 13.2A10 10 0 1 0 30 20h-9" fill="none" stroke="#fff" strokeWidth="3.6" strokeLinecap="round" />
      <path d="M26 6.5c3.6.2 6 2.6 6.2 6.2-3.6-.2-6-2.6-6.2-6.2Z" fill={mono ? '#fff' : '#8a8a8a'} />
    </svg>
  );
}

/* ------------------------------------------------------------------ printing */

const PRINT_ROOT_ID = 'grozia-print-root';

/**
 * Renders children into a container attached directly to <body>. On screen it is hidden;
 * when printing, it is the only thing shown, so dashboard menus and buttons never print.
 */
const noopSubscribe = () => () => {};

export function PrintPortal({ paper, children }: { paper: PaperSize; children: React.ReactNode }) {
  // true in the browser, false during server rendering (no document there)
  const isClient = useSyncExternalStore(noopSubscribe, () => true, () => false);
  if (!isClient) return null;
  return createPortal(
    <div id={PRINT_ROOT_ID}>
      <style>{`
        @media screen { #${PRINT_ROOT_ID} { display: none; } }
        @media print {
          body > *:not(#${PRINT_ROOT_ID}) { display: none !important; }
          #${PRINT_ROOT_ID} { display: block; }
          html, body { background: #fff !important; height: auto !important; overflow: visible !important; }
          * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
          ${paper === 'a4'
            ? '@page { size: A4; margin: 12mm; }'
            : /* Thermal rolls: the printer driver defines the roll; no page margins. */ '@page { margin: 0; }'}
        }
      `}</style>
      {children}
    </div>,
    document.body,
  );
}

/* ------------------------------------------------------------------ receipt */

const money = (n: number) => n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const rate = (r: number) => `${Number(r.toFixed(2))}%`;

function paymentRows(bill: Bill): [string, string][] {
  const rows: [string, string][] = [['Payment', `${PAYMENT_LABEL[bill.payment_method]} · ${bill.payment_status.toUpperCase()}`]];
  if (bill.payment_method === 'split') { // each part as recorded at the till
    for (const p of bill.payments ?? []) {
      rows.push([`  ${PAYMENT_LABEL[p.method]}`, money(p.amount) + (p.reference ? ` (ref ${p.reference})` : '')]);
      if (p.tendered !== null && p.change !== null) {
        rows.push(['  Cash received', money(p.tendered)]);
        rows.push(['  Change', money(p.change)]);
      }
    }
    return rows;
  }
  if (bill.payment_reference) rows.push(['Reference', bill.payment_reference]);
  if (bill.amount_tendered !== null && bill.change_due !== null) {
    rows.push(['Cash received', money(bill.amount_tendered)]);
    rows.push(['Change', money(bill.change_due)]);
  }
  return rows;
}

/** The invoice itself. Same data and layout on screen (preview) and on paper. */
export function Receipt({ bill, shop, paper, duplicate = false }: {
  bill: Bill; shop: ShopProfile; paper: PaperSize; duplicate?: boolean;
}) {
  return paper === 'a4'
    ? <A4Invoice bill={bill} shop={shop} duplicate={duplicate} />
    : <ThermalReceipt bill={bill} shop={shop} narrow={paper === '58mm'} duplicate={duplicate} />;
}

function Row({ left, right, bold = false, big = false }: { left: React.ReactNode; right: React.ReactNode; bold?: boolean; big?: boolean }) {
  return (
    <div className={`flex justify-between gap-2 ${bold ? 'font-bold' : ''} ${big ? 'text-[1.3em]' : ''}`}>
      <span className="min-w-0">{left}</span>
      <span className="shrink-0 text-right tabular-nums">{right}</span>
    </div>
  );
}

const Rule = () => <div className="my-[0.45em] border-t border-dashed border-black" />;

function ThermalReceipt({ bill, shop, narrow, duplicate }: { bill: Bill; shop: ShopProfile; narrow: boolean; duplicate: boolean }) {
  return (
    <div
      className="theme-paper mx-auto bg-surface px-[2mm] py-[3mm] leading-[1.3] text-black"
      style={{ width: narrow ? '48mm' : '72mm', fontSize: narrow ? '10.5px' : '12px', fontFamily: "Arial, 'Helvetica Neue', sans-serif" }}
    >
      <div className="text-center">
        <div className="flex justify-center"><GroziaLogo size={narrow ? 30 : 36} mono /></div>
        <div className="mt-1 text-[1.55em] font-bold tracking-wide">{shop.name.toUpperCase()}</div>
        {shop.tagline && <div>{shop.tagline}</div>}
        {shop.address && <div>{shop.address}</div>}
        {shop.phone && <div>Ph: {shop.phone}</div>}
        {shop.gstin && <div>GSTIN: {shop.gstin}</div>}
        <div className="mt-[0.5em] font-bold">TAX INVOICE{duplicate ? ' — DUPLICATE' : ''}</div>
      </div>
      <Rule />
      <Row left="Bill No" right={bill.bill_number} bold />
      <Row left="Date" right={dateTime(bill.created_at)} />
      {bill.customer && (
        <>
          <Row left="Customer" right={bill.customer.name} />
          {bill.customer.phone && <Row left="Phone" right={bill.customer.phone} />}
          {bill.customer.address_line && <div className="break-words">{bill.customer.address_line}</div>}
        </>
      )}
      <Row left="Cashier" right={bill.cashier.split('@')[0]} />
      <Rule />
      <Row left="Item / Qty × Rate" right="Amount" bold />
      <Rule />
      {bill.items.map((i, n) => (
        <div key={n} className="mb-[0.25em]">
          <div className="font-bold">{i.name}</div>
          <Row
            left={<>&nbsp;&nbsp;{i.quantity} × {money(i.unit_price)}{i.gst_rate !== null ? `  GST ${rate(i.gst_rate)}` : ''}</>}
            right={money(i.quantity * i.unit_price)}
          />
          {i.discount > 0 && <Row left={<>&nbsp;&nbsp;Discount</>} right={`-${money(i.discount)}`} />}
        </div>
      ))}
      <Rule />
      <Row left={`Subtotal (${bill.item_count} ${bill.item_count === 1 ? 'item' : 'items'})`} right={money(bill.subtotal)} />
      {bill.discount_total > 0 && <Row left="Discount" right={`-${money(bill.discount_total)}`} />}
      <Row left="GRAND TOTAL" right={`₹${money(bill.total)}`} bold big />
      <Rule />
      {bill.tax.rows.length > 0 && shop.show_tax_breakup !== false && (
        <>
          <div className="font-bold">GST included in price</div>
          {bill.tax.rows.map(r => (
            <div key={r.rate}>
              <Row left={<>&nbsp;&nbsp;@{rate(r.rate)} on {money(r.taxable_value)}</>} right={money(r.tax)} />
              <div className="text-[0.9em]">
                <Row left={<>&nbsp;&nbsp;&nbsp;&nbsp;CGST {rate(r.rate / 2)} / SGST {rate(r.rate / 2)}</>} right={`${money(r.cgst)} / ${money(r.sgst)}`} />
              </div>
            </div>
          ))}
          <Row left="Total GST" right={money(bill.tax.total_tax)} bold />
        </>
      )}
      {bill.tax.items_without_rate > 0 && (
        <div className="text-[0.9em]">GST rate not set for {bill.tax.items_without_rate} item(s)</div>
      )}
      <Rule />
      {paymentRows(bill).map(([k, v]) => <Row key={k} left={k} right={v} />)}
      <Rule />
      <div className="text-center">
        {shop.footer && <div>{shop.footer}</div>}
        {shop.terms && <div className="text-[0.85em]">{shop.terms}</div>}
        <div className="text-[0.9em]">Prices are inclusive of GST</div>
      </div>
    </div>
  );
}

function A4Invoice({ bill, shop, duplicate }: { bill: Bill; shop: ShopProfile; duplicate: boolean }) {
  const cell = 'border-b border-gray-200 px-2 py-1.5';
  return (
    <div className="grozia-doc mx-auto w-full max-w-[186mm] bg-surface text-[12px] leading-snug text-ink" style={{ fontFamily: "Arial, 'Helvetica Neue', sans-serif" }}>
      <div className="flex items-start justify-between gap-6">
        <div className="flex gap-3">
          {shop.logo_url
            // eslint-disable-next-line @next/next/no-img-element -- logo address set by the Owner in Settings; shown as-is
            ? <img src={shop.logo_url} alt={`${shop.name} logo`} width={48} height={48} referrerPolicy="no-referrer" className="h-12 w-12 object-contain" />
            : <GroziaLogo size={48} />}
          <div>
            <div className="text-[22px] font-bold tracking-wide text-ink">{shop.name.toUpperCase()}</div>
            <div className="text-[11px] text-ink/65">
              {shop.tagline && <div>{shop.tagline}</div>}
              {shop.address && <div>{shop.address}</div>}
              {shop.phone && <div>Phone: {shop.phone}</div>}
              {shop.email && <div>Email: {shop.email}</div>}
              {shop.gstin && <div>GSTIN: {shop.gstin}</div>}
              {shop.registration && <div>{shop.registration}</div>}
            </div>
          </div>
        </div>
        <div className="text-right">
          <div className="text-[16px] font-bold">TAX INVOICE{duplicate ? ' (DUPLICATE)' : ''}</div>
          <div>Invoice No: <b>{bill.bill_number}</b></div>
          <div>Date: {dateTime(bill.created_at)}</div>
          <div>Cashier: {bill.cashier}</div>
        </div>
      </div>

      <div className="mt-5 rounded border border-ink/20 px-3 py-2">
        <div className="text-[11px] text-ink/55">Bill to</div>
        <div className="font-semibold">{bill.customer?.name ?? '—'}</div>
        <div>Phone: {bill.customer?.phone ?? '—'}</div>
        {bill.customer?.email && <div>Email: {bill.customer.email}</div>}
        {bill.customer?.address_line && <div>Address: {bill.customer.address_line}</div>}
      </div>

      <table className="mt-4 w-full border-collapse">
        <thead>
          <tr className="border-b-2 border-ink bg-mist text-left">
            <th className="px-2 py-1.5">#</th>
            <th className="px-2 py-1.5">Item</th>
            <th className="px-2 py-1.5 text-right">Qty</th>
            <th className="px-2 py-1.5 text-right">Rate</th>
            <th className="px-2 py-1.5 text-right">Discount</th>
            <th className="px-2 py-1.5 text-right">GST %</th>
            <th className="px-2 py-1.5 text-right">Amount</th>
          </tr>
        </thead>
        <tbody>
          {bill.items.map((i, n) => (
            <tr key={n} className="break-inside-avoid">
              <td className={cell}>{n + 1}</td>
              <td className={cell}>{i.name}</td>
              <td className={`${cell} text-right tabular-nums`}>{i.quantity}</td>
              <td className={`${cell} text-right tabular-nums`}>{money(i.unit_price)}</td>
              <td className={`${cell} text-right tabular-nums`}>{i.discount ? money(i.discount) : '—'}</td>
              <td className={`${cell} text-right`}>{i.gst_rate !== null ? rate(i.gst_rate) : 'not set'}</td>
              <td className={`${cell} text-right tabular-nums`}>{money(i.line_total)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div className="mt-3 ml-auto w-[75mm] break-inside-avoid tabular-nums">
        <Row left="Subtotal" right={money(bill.subtotal)} />
        {bill.discount_total > 0 && <Row left="Discount" right={`-${money(bill.discount_total)}`} />}
        {bill.tax.rows.length > 0 && <Row left="GST included" right={money(bill.tax.total_tax)} />}
        <div className="mt-1 border-t-2 border-ink pt-1 text-[15px]">
          <Row left="Grand total" right={`₹${money(bill.total)}`} bold />
        </div>
      </div>

      {bill.tax.rows.length > 0 && shop.show_tax_breakup !== false && (
        <div className="mt-5 break-inside-avoid">
          <div className="mb-1 text-[11px] text-ink/65">GST summary (prices are inclusive of GST)</div>
          <table className="border-collapse text-[11px]">
            <thead>
              <tr className="bg-gray-100">
                {['GST rate', 'Taxable value', 'CGST', 'SGST', 'Total GST'].map(h => (
                  <th key={h} className="border border-ink/20 px-2 py-1 text-right first:text-left">{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {bill.tax.rows.map(r => (
                <tr key={r.rate}>
                  <td className="border border-ink/20 px-2 py-1">{rate(r.rate)}</td>
                  {[r.taxable_value, r.cgst, r.sgst, r.tax].map((v, k) => (
                    <td key={k} className="border border-ink/20 px-2 py-1 text-right tabular-nums">{money(v)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {bill.tax.items_without_rate > 0 && (
        <div className="mt-2 text-[11px] text-ink/65">GST rate not set for {bill.tax.items_without_rate} item(s).</div>
      )}

      <div className="mt-4">{paymentRows(bill).map(([k, v]) => `${k}: ${v}`).join('  |  ')}</div>
      <div className="mt-6 text-[11px] text-ink/65">
        {shop.footer && <div>{shop.footer}</div>}
        {shop.terms && <div>Terms: {shop.terms}</div>}
        <div>This is a computer-generated invoice.</div>
      </div>
    </div>
  );
}
