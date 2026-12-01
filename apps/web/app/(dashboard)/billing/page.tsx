'use client';

import { HeadingIcon } from '@/components/ui';
import { ProductThumb } from '@/components/product-image';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import {
  Search, Minus, Plus, Trash2, UserCheck, UserPlus, History, RotateCcw, CheckCircle2, Banknote, CreditCard,
  Smartphone, FileClock, PackageOpen, ShoppingBasket, ReceiptText, ChevronDown, X, ArrowDown, Undo2, ShoppingCart,
  ScanLine, PauseCircle, PlayCircle, Layers, Users, Clock, ShieldCheck, AlertTriangle,
} from 'lucide-react';
import {
  Bill, CustomerSummary, Product, PAYMENT_LABEL, inr, formatPhone, isValidMobile, getJSON, errorMessage, uuid4, paymentSummary, dateTime,
} from '@/lib/billing';
import { send } from '@/lib/accounts';
import { BarcodeScanner } from '@/components/barcode-scanner';
import {
  BillModal, BillRow, DiscountInput, Modal, StatGrid, FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN,
} from '@/components/billing';
import { PhoneInput } from '@/components/phone-input';
import { Pagination } from '@/components/pagination';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { useCurrentUser } from '@/lib/user-context';
import { canPrintBills } from '@/lib/permissions';
import { hardRedirect } from '@/lib/navigation';

import { qty as unitQty, unitWord } from '@/lib/units';
import { CustomerProfileModal } from '@/components/customers';

/** A bill line. With `batch` (a scanned batch code) the sale takes exactly that batch; otherwise first expiry first out. */
type LineBatch = { id: number; batch_number: string; expires_on: string | null; remaining_quantity: number };
type CartLine = { product: Product; quantity: number; discount: string; batch?: LineBatch | null };
const keyOf = (l: { product: Product; batch?: LineBatch | null }) => `${l.product.id}:${l.batch?.id ?? 0}`;
/** GET /api/billing/settings: this till's discount limit (null = no limit) and whether a shift is needed. */
type TillSettings = { discount_limit_percent: number | null; shift_required: boolean; shift: { id: number; opened_at: string } | null;
                     payments?: Record<'cash' | 'upi' | 'card' | 'split', boolean> }; // Settings > Payments
type HeldBill = {
  id: number; held_by: string; created_at: string; customer_phone: string | null; customer_name: string | null; note: string | null;
  bill_discount: number; lines: { product: Product; quantity: number; discount: number; batch?: LineBatch | null }[]; item_count: number;
  estimated_total: number; problems: string[];
};
type SplitForm = { cash: string; upi: string; card: string; tendered: string; upiRef: string; cardRef: string };
const NO_SPLIT: SplitForm = { cash: '', upi: '', card: '', tendered: '', upiRef: '', cardRef: '' };
type Lookup =
  | { state: 'idle' }
  | { state: 'loading'; phone: string }
  | { state: 'new'; phone: string }
  | { state: 'found'; phone: string; customer: CustomerSummary; recent: Bill[] }
  | { state: 'error'; phone: string; message: string };

const round2 = (n: number) => Math.round(n * 100) / 100;
// Most units of a product this bill may hold: its counted stock (never-counted products are not limited).
const maxUnits = (p: Product) => (p.stock == null ? 9999 : Math.max(0, Math.min(9999, p.stock)));
const toAmount = (s: string) => {
  const n = parseFloat(s);
  return Number.isFinite(n) && n > 0 ? round2(n) : 0;
};
const money = (n: number) => n.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const CARD = 'rounded-xl border border-[#17261F]/12 bg-white shadow-[0_1px_2px_rgba(23,38,31,0.04)]';
const today = () => new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', timeZone: 'Asia/Kolkata' });

export default function BillingPage() {
  const user = useCurrentUser();
  const canPrint = canPrintBills(user?.role); // only cashiers print; others finish with "New bill"
  const canManageProducts = (user?.pages ?? []).includes('products') && user?.role !== 'Cashier';

  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<string | null>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  // Cart
  const [cart, setCart] = useState<CartLine[]>([]);
  const [billDiscount, setBillDiscount] = useState('');
  // Why the last thing typed into a discount box was refused, keyed by product id or 'bill'.
  const [discountMsg, setDiscountMsg] = useState<Record<string, string>>({});
  const setMsg = (key: string, msg: string) => setDiscountMsg(m => (m[key] === msg ? m : { ...m, [key]: msg }));
  const [payment, setPayment] = useState<Bill['payment_method']>('cash');
  const [flash, setFlash] = useState<number | null>(null);

  // Customer
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [nameFromLookup, setNameFromLookup] = useState(false);
  const [lookupResult, setLookupResult] = useState<Extract<Lookup, { state: 'found' | 'new' | 'error' }> | null>(null);
  const [showRecent, setShowRecent] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);

  // Checkout
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [completed, setCompleted] = useState<{ bill: Bill; customer: CustomerSummary; isNew: boolean } | null>(null);
  const [printed, setPrinted] = useState(false);
  const newBillRef = useRef<HTMLButtonElement>(null);
  const billPanelRef = useRef<HTMLDivElement>(null);

  // Payment step: the bill is saved only after the cashier confirms the money was received.
  const [paymentOpen, setPaymentOpen] = useState(false);
  const [tendered, setTendered] = useState('');
  const [payRef, setPayRef] = useState('');
  // One idempotency key per unchanged cart+customer, so a retry can never create a second bill.
  const txnRef = useRef<{ key: string; id: string } | null>(null);
  const [receipt, setReceipt] = useState<Bill | null>(null);
  const [historyFor, setHistoryFor] = useState<number | null>(null);

  // --- The till: shift and discount limit (the API enforces both; this only explains them up front) ---
  const [till, setTill] = useState<TillSettings | null>(null);
  const loadTill = useCallback(() => {
    getJSON<TillSettings>('/api/billing/settings').then(t => t && setTill(t)).catch(() => {});
  }, []);
  useEffect(() => {
    loadTill();
    window.addEventListener('focus', loadTill); // a shift opened in My Shift (another tab) is picked up here
    return () => window.removeEventListener('focus', loadTill);
  }, [loadTill]);
  const shiftMissing = !!till?.shift_required && !till.shift;
  const [approver, setApprover] = useState({ email: '', password: '' });

  // --- Split payment ---
  const [split, setSplit] = useState<SplitForm>(NO_SPLIT);

  // --- Held bills (saved on the server, so a refresh or another tab never loses them) ---
  const [heldId, setHeldId] = useState<number | null>(null);
  const [heldOpen, setHeldOpen] = useState(false);
  const [held, setHeld] = useState<HeldBill[] | null>(null);
  const [heldError, setHeldError] = useState('');
  const [heldBusy, setHeldBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const loadHeld = useCallback(() => {
    getJSON<HeldBill[]>('/api/billing/held').then(h => { if (h) { setHeld(h); setHeldError(''); } }).catch(e => setHeldError(e.message));
  }, []);
  useEffect(() => { loadHeld(); }, [loadHeld]);

  // --- Scanning and finding customers ---
  const [scanOpen, setScanOpen] = useState(false);
  const [scanBusy, setScanBusy] = useState(false);
  const [scanMsg, setScanMsg] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const canFindCustomers = (user?.pages ?? []).includes('customers');

  // --- Catalogue: search, category and paging run on the server; the chips count everything on sale ---
  const term = useDebounced(query.trim(), 200);
  const cat = usePagedList<Product, { categories: { name: string; count: number }[]; on_sale: number }>(`${term}|${category ?? ''}`,
    (page, size) => {
      const p = new URLSearchParams({ q: term, page: String(page), page_size: String(size) });
      if (category) p.set('category', category);
      return `/api/billing/products?${p}`;
    },
    20,
  );
  const catalogue = cat.items;
  const catalogueError = cat.error;
  const loadCatalogue = cat.reload;
  const categories = useMemo(() => (cat.data?.categories ?? []).map(c => [c.name, c.count] as const), [cat.data]);
  const visible = catalogue ?? [];
  const onSale = cat.data?.on_sale ?? 0;

  // units of each product in the bill (all its lines: a product can have a line per scanned batch)
  const inCart = useMemo(() => {
    const m = new Map<number, number>();
    for (const l of cart) m.set(l.product.id, (m.get(l.product.id) ?? 0) + l.quantity);
    return m;
  }, [cart]);
  // Most units this line may hold: its batch's units left, and never more than the product's stock across its lines.
  const lineCap = (l: CartLine) => {
    const others = (inCart.get(l.product.id) ?? 0) - l.quantity;
    const byProduct = Math.max(0, maxUnits(l.product) - others);
    return l.batch ? Math.min(l.batch.remaining_quantity, byProduct) : byProduct;
  };

  const addToCart = (p: Product, batch: LineBatch | null = null) => {
    const have = inCart.get(p.id) ?? 0;
    if (have >= maxUnits(p)) {
      setError(maxUnits(p) === 0 ? `${p.name} is out of stock.` : `Only ${maxUnits(p)} of ${p.name} in stock.`);
      return;
    }
    const key = keyOf({ product: p, batch });
    const existing = cart.find(l => keyOf(l) === key);
    if (batch && existing && existing.quantity >= batch.remaining_quantity) {
      setError(`Batch ${batch.batch_number} of ${p.name} has only ${batch.remaining_quantity} left.`);
      return;
    }
    setCart(c => {
      const i = c.findIndex(l => keyOf(l) === key);
      if (i === -1) return [...c, { product: p, quantity: 1, discount: '', batch }];
      return c.map((l, j) => (j === i ? { ...l, quantity: Math.min(maxUnits(p), l.quantity + 1) } : l));
    });
    setError('');
    setFlash(p.id);
    setTimeout(() => setFlash(f => (f === p.id ? null : f)), 600);
  };

  // A scanned / typed code -> the one product it identifies (the API decides; unknown codes are reported, never guessed).
  const lookupCode = async (code: string, fromCamera: boolean): Promise<boolean> => {
    setScanBusy(true);
    try {
      const res = await fetch(`/api/billing/products/scan?code=${encodeURIComponent(code)}`, { credentials: 'include' });
      if (res.status === 401) { hardRedirect('/login'); return false; }
      if (!res.ok) {
        const msg = await errorMessage(res, 'Could not look up that code.');
        if (fromCamera) setScanMsg({ tone: 'error', text: msg }); else setError(msg);
        return false;
      }
      const { product, batch } = (await res.json()) as { product: Product; batch: LineBatch | null };
      addToCart(product, batch);
      if (fromCamera) setScanMsg({ tone: 'ok', text: `Added ${product.name}${batch ? ` (batch ${batch.batch_number})` : ''} · ${inr(product.price)}` });
      return true;
    } catch {
      const msg = 'Could not reach the server to look up the code.';
      if (fromCamera) setScanMsg({ tone: 'error', text: msg }); else setError(msg);
      return false;
    } finally {
      setScanBusy(false);
    }
  };

  const onSearchKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    // Only when the results shown are for what is typed now (search runs on the server after a short pause).
    if (e.key === 'Enter' && query.trim() && term === query.trim() && !cat.loading && visible[0]) {
      e.preventDefault();
      addToCart(visible[0]);
      setQuery('');
    } else if (e.key === 'Enter' && query.trim() && term !== query.trim()) {
      // typed faster than the search (a barcode scanner): look the code up directly, one request
      e.preventDefault();
      const code = query.trim();
      lookupCode(code, false).then(ok => ok && setQuery(''));
    } else if (e.key === 'Escape') {
      setQuery('');
    }
  };

  const setQty = (key: string, qty: number) => {
    const line = cart.find(l => keyOf(l) === key);
    if (!line) return;
    const cap = Math.max(1, lineCap(line));
    setError((qty || 1) > cap ? `Only ${lineCap(line)} of ${line.product.name}${line.batch ? ` (batch ${line.batch.batch_number})` : ''} available.` : '');
    const next = Math.max(1, Math.min(cap, qty || 1));
    setCart(c => c.map(l => (keyOf(l) === key ? { ...l, quantity: next } : l)));
  };
  const setLineDiscount = (key: string, v: string) =>
    setCart(c => c.map(l => (keyOf(l) === key ? { ...l, discount: v } : l)));
  const removeLine = (key: string) => {
    setCart(c => c.filter(l => keyOf(l) !== key));
    setMsg(key, '');
  };

  // --- Totals (display only; the server recomputes everything from database prices) ---
  const totals = useMemo(() => {
    let subtotal = 0, lineDisc = 0, count = 0, invalid = false;
    for (const l of cart) {
      const gross = round2(l.product.price * l.quantity);
      const d = toAmount(l.discount);
      if (d > gross) invalid = true;
      subtotal += gross;
      lineDisc += d;
      count += l.quantity;
    }
    const bd = toAmount(billDiscount);
    if (bd > subtotal - lineDisc) invalid = true;
    return {
      subtotal: round2(subtotal),
      lineDiscount: round2(lineDisc),
      billDiscount: round2(bd),
      maxBillDiscount: round2(Math.max(0, subtotal - lineDisc)),
      discount: round2(lineDisc + bd),
      total: round2(Math.max(0, subtotal - lineDisc - bd)),
      count,
      invalid,
    };
  }, [cart, billDiscount]);

  // --- Customer lookup: runs as soon as a valid 10-digit number is entered ---
  const normalized = isValidMobile(phone) ? phone : null;
  const lookup: Lookup = !normalized
    ? { state: 'idle' }
    : lookupResult && lookupResult.phone === normalized
      ? lookupResult
      : { state: 'loading', phone: normalized };

  const onPhoneChange = (digits: string) => {
    // A different number means a different customer: drop the auto-filled name.
    if (nameFromLookup && digits !== normalized) {
      setName('');
      setNameFromLookup(false);
    }
    setShowRecent(false);
    setPhone(digits);
  };

  useEffect(() => {
    if (!normalized) return;
    const ctrl = new AbortController();
    getJSON<{ found: boolean; phone: string; customer?: CustomerSummary; recent_bills?: Bill[] }>(
      `/api/billing/customers/lookup?phone=${normalized}`,
      ctrl.signal,
    )
      .then(r => {
        if (!r) return;
        if (r.found && r.customer) {
          setLookupResult({ state: 'found', phone: r.phone, customer: r.customer, recent: r.recent_bills ?? [] });
          setName(r.customer.name);
          setNameFromLookup(true);
        } else {
          setLookupResult({ state: 'new', phone: r.phone });
          setTimeout(() => nameRef.current?.focus(), 0);
        }
      })
      .catch(e => e.name !== 'AbortError' && setLookupResult({ state: 'error', phone: normalized, message: e.message }));
    return () => ctrl.abort();
  }, [normalized]);

  // Discounts above the cashier's limit need an Owner / Store Manager at the till (the API checks it again).
  const limitAmount = till?.discount_limit_percent != null ? round2((totals.subtotal * till.discount_limit_percent) / 100) : null;
  const needsApproval = limitAmount !== null && totals.discount > limitAmount;

  const canSubmit =
    cart.length > 0 && !!normalized && name.trim().length > 0 && !totals.invalid && lookup.state !== 'loading' && !submitting && !shiftMissing;

  const billMsg = discountMsg.bill
    || (totals.billDiscount > totals.maxBillDiscount ? `Bill discount is more than the ${inr(totals.maxBillDiscount)} left to pay` : '');

  const blocker = shiftMissing
    ? 'Clock in from My Shift before billing'
    : cart.length === 0
    ? 'Add products to the bill'
    : !normalized
      ? 'Enter the customer’s 10-digit mobile number'
      : !name.trim()
        ? 'Enter the customer’s name'
        : totals.invalid
          ? 'A discount is more than the amount it reduces'
          : '';

  const openPayment = () => {
    if (!canSubmit) return;
    setError('');
    setTendered('');
    setPayRef('');
    setSplit(NO_SPLIT);
    if (till?.payments && !till.payments[payment]) {  // the chosen method was turned off: start with the first enabled one
      setPayment((['cash', 'upi', 'card', 'split'] as const).find(m => till.payments![m]) ?? 'cash');
    }
    setPaymentOpen(true);
  };

  const tenderedAmount = toAmount(tendered);
  const cashShort = payment === 'cash' && tenderedAmount < totals.total;
  // split: the parts must add up to the total exactly; the cash part may be handed over with change
  const parts = { cash: toAmount(split.cash), upi: toAmount(split.upi), card: toAmount(split.card) };
  const splitSum = round2(parts.cash + parts.upi + parts.card);
  const splitLeft = round2(totals.total - splitSum);
  const splitTendered = split.tendered.trim() ? toAmount(split.tendered) : null;
  const splitError = payment !== 'split' ? ''
    : [parts.cash, parts.upi, parts.card].filter(a => a > 0).length < 2 ? 'Enter at least two payment methods'
    : splitLeft !== 0 ? (splitLeft > 0 ? `${inr(splitLeft)} still to collect` : `${inr(-splitLeft)} more than the total`)
    : splitTendered !== null && splitTendered < parts.cash ? 'Cash received is less than the cash part' : '';
  const approvalMissing = needsApproval && (!approver.email.trim() || !approver.password);
  const payBlocked = cashShort || !!splitError || approvalMissing;

  const submitPayment = async () => {
    if (!canSubmit || payBlocked) return;
    const order = {
      customer_phone: normalized,
      customer_name: name.trim(),
      items: cart.map(l => ({ product_id: l.product.id, quantity: l.quantity, discount: toAmount(l.discount), batch_id: l.batch?.id ?? null })),
      bill_discount: toAmount(billDiscount),
    };
    const key = JSON.stringify(order);
    if (txnRef.current?.key !== key) txnRef.current = { key, id: uuid4() };

    setSubmitting(true);
    setError('');
    try {
      const res = await fetch('/api/billing/checkout', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          ...order,
          client_txn_id: txnRef.current.id,
          held_bill_id: heldId,
          ...(needsApproval ? { discount_approval: { email: approver.email.trim(), password: approver.password } } : {}),
          ...(payment === 'split'
            ? { payments: [
                ...(parts.cash > 0 ? [{ method: 'cash', amount: parts.cash, tendered: splitTendered }] : []),
                ...(parts.upi > 0 ? [{ method: 'upi', amount: parts.upi, reference: split.upiRef.trim() || null }] : []),
                ...(parts.card > 0 ? [{ method: 'card', amount: parts.card, reference: split.cardRef.trim() || null }] : []),
              ] }
            : {
                payment_method: payment,
                amount_tendered: payment === 'cash' ? tenderedAmount : null,
                payment_reference: payment === 'cash' ? null : payRef.trim() || null,
              }),
        }),
      });
      if (res.status === 401) {
        hardRedirect('/login');
        return;
      }
      if (!res.ok) {
        setError(await errorMessage(res, 'Could not complete the bill. Try again.'));
        return;
      }
      const data = await res.json();
      setPaymentOpen(false);
      setPrinted(false);
      setApprover({ email: '', password: '' });
      setCompleted({ bill: data.bill, customer: data.customer, isNew: data.new_customer });
      if (heldId) loadHeld();
    } catch {
      setError('Could not reach the server. Try again — retrying will not create a duplicate bill.');
    } finally {
      setSubmitting(false);
    }
  };

  const newBill = useCallback(() => {
    setHeldId(null);
    setSplit(NO_SPLIT);
    setApprover({ email: '', password: '' });
    setCompleted(null);
    setPrinted(false);
    setPaymentOpen(false);
    setTendered('');
    setPayRef('');
    txnRef.current = null;
    setCart([]);
    setBillDiscount('');
    setDiscountMsg({});
    setPayment('cash');
    setPhone('');
    setName('');
    setNameFromLookup(false);
    setLookupResult(null);
    setShowRecent(false);
    setError('');
    setQuery('');
    setCategory(null);
    loadCatalogue(); // prices or availability may have changed
    setTimeout(() => searchRef.current?.focus(), 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reload is a stable intent; the hook object is recreated each render
  }, []);

  const holdBill = async () => {
    if (cart.length === 0 || shiftMissing) return;
    setHeldBusy(true);
    setError('');
    const r = await send<HeldBill>('/api/billing/held', 'POST', {
      customer_phone: normalized, customer_name: name.trim() || null, held_bill_id: heldId,
      items: cart.map(l => ({ product_id: l.product.id, quantity: l.quantity, discount: toAmount(l.discount), batch_id: l.batch?.id ?? null })),
      bill_discount: toAmount(billDiscount),
    });
    setHeldBusy(false);
    if (!r.ok) { setError(r.error); return; }
    newBill();
    loadHeld();
    setNotice(`Bill held${name.trim() ? ` for ${name.trim()}` : ''}. Resume it from Held bills.`);
  };

  const resumeHeld = async (h: HeldBill) => {
    if (cart.length > 0) { setHeldError('Hold or clear the current bill before resuming another one.'); return; }
    setHeldBusy(true);
    try {
      const fresh = await getJSON<HeldBill>(`/api/billing/held/${h.id}`); // today's prices and stock
      if (!fresh) return;
      setCart(fresh.lines.map(l => ({ product: l.product, batch: l.batch ?? null, quantity: Math.max(1, Math.min(l.quantity, maxUnits(l.product) || l.quantity)),
                                       discount: l.discount ? String(l.discount) : '' })));
      setBillDiscount(fresh.bill_discount ? String(fresh.bill_discount) : '');
      setPhone(fresh.customer_phone ?? '');
      setName(fresh.customer_name ?? '');
      setNameFromLookup(false);
      setHeldId(fresh.id);
      setHeldOpen(false);
      setNotice(fresh.problems.length ? `Resumed. Check: ${fresh.problems.join('; ')}.` : 'Held bill resumed. Prices are today\u2019s and stock is checked again.');
    } catch (e) {
      setHeldError(e instanceof Error ? e.message : 'Could not open the held bill.');
    } finally {
      setHeldBusy(false);
    }
  };

  const discardHeld = async (h: HeldBill) => {
    if (!window.confirm(`Discard the held bill${h.customer_name ? ` for ${h.customer_name}` : ''}? Nothing was sold, so stock does not change.`)) return;
    setHeldBusy(true);
    const r = await send(`/api/billing/held/${h.id}/cancel`, 'POST', { reason: 'Discarded at the till' });
    setHeldBusy(false);
    if (!r.ok) setHeldError(r.error);
    if (heldId === h.id) setHeldId(null);
    loadHeld();
  };

  const phoneStatus =
    lookup.state === 'loading' ? 'Searching customers…'
      : lookup.state === 'error' ? lookup.message
        : lookup.state === 'idle' && !phone ? 'Returning customers are recognised automatically.'
          : '';

  return (
    <div className="min-h-full bg-[#EAEFE7] text-[#17261F]" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className={`mx-auto max-w-[1440px] px-4 pt-5 sm:px-6 lg:px-8 lg:pb-8 ${cart.length > 0 ? 'pb-6' : 'pb-8'}`}>
        {/* ---------- Header ---------- */}
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-sm font-medium text-[#17261F]/55">{today()}</p>
            <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl"><HeadingIcon icon={ShoppingCart} /> Billing</h1>
          </div>
          <div className="flex flex-wrap gap-2">
            <button onClick={() => { setHeldOpen(true); setHeldError(''); loadHeld(); }}
              className={`flex items-center gap-2 rounded-lg border border-[#17261F]/15 bg-white px-4 py-2 text-sm font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>
              <PauseCircle size={16} /> Held bills{held && held.length > 0 ? <span className="rounded-full bg-[#F2B705] px-1.5 text-xs font-bold text-[#17261F]">{held.length}</span> : null}
            </button>
            <Link href="/billing/history" className={`flex items-center gap-2 rounded-lg border border-[#17261F]/15 bg-white px-4 py-2 text-sm font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>
              <FileClock size={16} /> Billing history
            </Link>
            {(user?.pages ?? []).includes('returns') && (
              <Link href="/returns/new" className={`flex items-center gap-2 rounded-lg border border-[#17261F]/15 bg-white px-4 py-2 text-sm font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>
                <Undo2 size={16} /> Return request
              </Link>
            )}
            {(cart.length > 0 || phone) && (
              <button onClick={newBill} className={`flex items-center gap-2 rounded-lg border border-[#17261F]/15 bg-white px-4 py-2 text-sm font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>
                <RotateCcw size={16} /> New bill
              </button>
            )}
          </div>
        </header>

        {shiftMissing && (
          <div role="alert" className="mb-5 flex flex-wrap items-center gap-3 rounded-xl bg-[#FFF6DD] px-4 py-3 ring-1 ring-[#F2B705]/40">
            <Clock size={20} className="shrink-0 text-[#8A5A00]" aria-hidden="true" />
            <p className="min-w-0 flex-1 text-sm"><b>Your shift has not started.</b> Clock in with the opening cash to start billing. You can still search products.</p>
            <Link href="/shift" className={PRIMARY_BTN}>Open My Shift</Link>
          </div>
        )}
        {notice && (
          <div role="status" className="mb-5 flex items-start gap-3 rounded-xl bg-[#E3F2E8] px-4 py-3 text-sm text-[#1F5A34] ring-1 ring-[#1F7A4D]/20">
            <CheckCircle2 size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
            <p className="min-w-0 flex-1">{notice}</p>
            <button onClick={() => setNotice('')} aria-label="Dismiss" className={`rounded p-0.5 hover:bg-white/60 ${FOCUS}`}><X size={16} /></button>
          </div>
        )}
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_400px] xl:grid-cols-[minmax(0,1fr)_440px]">
          {/* ================= Catalogue ================= */}
          <section aria-label="Products" className={`${CARD} min-w-0 overflow-hidden`}>
            <div className="border-b border-[#17261F]/10 p-4">
              <div className="flex flex-col gap-2 sm:flex-row">
              <label className="flex min-w-0 flex-1 items-center gap-3 rounded-lg border border-[#17261F]/20 bg-[#F6F9F4] px-4 py-3 focus-within:border-[#17261F] focus-within:bg-white focus-within:ring-2 focus-within:ring-[#F2B705]">
                <Search size={20} className="shrink-0 text-[#17261F]/45" />
                <span className="sr-only">Search products</span>
                <input
                  ref={searchRef}
                  autoFocus
                  type="search"
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  onKeyDown={onSearchKey}
                  placeholder="Search by product name, barcode or code"
                  className="min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-[#17261F]/45"
                />
                {query && (
                  <button onClick={() => setQuery('')} aria-label="Clear search" className={`rounded p-1 text-[#17261F]/50 hover:text-[#17261F] ${FOCUS}`}>
                    <X size={16} />
                  </button>
                )}
              </label>
              <button onClick={() => { setScanMsg(null); setScanOpen(true); }} title="Scan with the camera"
                className={`flex items-center justify-center gap-2 rounded-lg border border-[#17261F]/20 bg-white px-4 py-3 text-sm font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>
                <ScanLine size={18} /> Scan
              </button>
              {/* category filter: categories and counts of the products on sale, from the API */}
              {(categories.length > 0 || category) && (
                <>
                  <label htmlFor="billing-category" className="sr-only">Category</label>
                  <select id="billing-category" value={category ?? ''} onChange={e => setCategory(e.target.value || null)}
                    className={`w-full rounded-lg border border-[#17261F]/20 bg-white px-3 py-3 text-sm font-semibold text-[#17261F] hover:border-[#17261F]/40 sm:w-56 ${FOCUS}`}>
                    <option value="">All Categories ({onSale})</option>
                    {categories.map(([c, n]) => <option key={c} value={c}>{c} ({n})</option>)}
                    {category && !categories.some(([c]) => c === category) && <option value={category}>{category} (0)</option>}
                  </select>
                </>
              )}
              </div>
              {query.trim() && visible.length > 0 && (
                <p className="mt-2 text-xs text-[#17261F]/55">Press Enter to add <b>{visible[0].name}</b></p>
              )}
            </div>

            <div className="p-4">
              {catalogueError ? (
                <div className="py-12 text-center" role="alert">
                  <p className="font-semibold text-[#9E2414]">{catalogueError}</p>
                  <button onClick={loadCatalogue} className={`mx-auto mt-4 ${SECONDARY_BTN}`}>Try again</button>
                </div>
              ) : catalogue === null ? (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 2xl:grid-cols-4" aria-busy="true" aria-label="Loading products">
                  {Array.from({ length: 8 }, (_, i) => <div key={i} className="h-[124px] animate-pulse rounded-lg bg-[#EAEFE7]" />)}
                </div>
              ) : onSale === 0 ? (
                <div className="py-14 text-center">
                  <PackageOpen size={36} className="mx-auto text-[#17261F]/30" />
                  <p className="font-display mt-3 text-xl font-semibold">No products on sale yet</p>
                  <p className="mx-auto mt-1 max-w-sm text-sm text-[#17261F]/60">
                    Bills are made from the products in Inventory.{canManageProducts ? '' : ' Ask your manager to add products.'}
                  </p>
                  {canManageProducts && <Link href="/products" className={`mx-auto mt-5 w-fit ${PRIMARY_BTN}`}>Add products in Inventory</Link>}
                </div>
              ) : visible.length === 0 ? (
                <div className="py-14 text-center">
                  <p className="font-display text-xl font-semibold">No product matches{query.trim() ? <> &ldquo;{query.trim()}&rdquo;</> : ' this filter'}</p>
                  <button onClick={() => { setQuery(''); setCategory(null); }} className={`mx-auto mt-4 ${SECONDARY_BTN}`}>Show all products</button>
                </div>
              ) : (
                <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 2xl:grid-cols-4">
                  {visible.map(p => {
                    const qty = inCart.get(p.id);
                    return (
                      <li key={p.id}>
                        <button
                          onClick={() => addToCart(p)}
                          className={`group relative flex h-full min-h-[124px] w-full flex-col rounded-lg border p-3 text-left transition-all hover:-translate-y-px hover:border-[#17261F]/40 hover:shadow-md ${FOCUS} ${
                            qty ? 'border-[#17261F] bg-[#F6F9F4]' : 'border-[#17261F]/12 bg-white'
                          } ${flash === p.id ? 'ring-2 ring-[#F2B705]' : ''}`}
                          aria-label={`Add ${p.name}, ${inr(p.price)}${qty ? `, ${qty} in bill` : ''}`}
                        >
                          {qty ? (
                            <span className="absolute right-2 top-2 rounded-full bg-[#17261F] px-2 py-0.5 text-xs font-bold tabular-nums text-[#EAEFE7]">×{qty}</span>
                          ) : null}
                          <span className="flex items-start gap-2.5 pr-8">
                            <ProductThumb src={p.image_url} name={p.name} size={44} />
                            <span className="min-w-0">
                              <span className="block text-xs font-medium uppercase tracking-wide text-[#17261F]/50">{p.category}</span>
                              <span className="mt-0.5 line-clamp-2 font-semibold leading-snug">{p.name}</span>
                            </span>
                          </span>
                          <span className="mt-auto flex items-end justify-between gap-2 pt-3">
                            <span className="min-w-0">
                              <span className="font-display block text-lg font-extrabold tabular-nums">{inr(p.price)}</span>
                              <span className="block truncate text-[11px] text-[#17261F]/50">{p.gst_rate != null ? `incl. ${p.gst_rate}% GST` : 'GST not set'}</span>
                              {p.stock != null && (
                                <span className={`block text-[11px] font-semibold ${p.stock <= 0 ? 'text-[#9E2414]' : p.stock <= 5 ? 'text-[#8A5A00]' : 'text-[#17261F]/55'}`}>
                                  {p.stock <= 0 ? 'Out of stock' : `${unitQty(p.stock, p.unit)} in stock${p.stock_status === 'low' ? ' · low' : ''}`}
                                </span>
                              )}
                            </span>
                            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#F2B705] text-[#17261F] transition-transform group-hover:scale-105">
                              <Plus size={18} strokeWidth={2.5} />
                            </span>
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
            {cat.data && (
              <Pagination page={cat.page} pages={cat.data.pages} onPage={cat.setPage} busy={cat.loading} label="Products" />
            )}
          </section>

          {/* ================= Customer + bill ================= */}
          <aside ref={billPanelRef} id="current-bill" className="space-y-4 lg:sticky lg:top-4 lg:max-h-[calc(100dvh-6rem)] lg:overflow-y-auto lg:overscroll-contain lg:pb-1">
            <section aria-label="Customer" className={`${CARD} p-5`}>
              <div className="mb-3 flex items-center justify-between">
                <h2 className="font-display text-lg font-semibold">Customer</h2>
                {lookup.state === 'found' && (
                  <span className="flex items-center gap-1 rounded-full bg-[#3E8E5A]/12 px-2.5 py-1 text-xs font-semibold text-[#25673D]"><UserCheck size={14} /> Returning</span>
                )}
                {lookup.state === 'new' && (
                  <span className="flex items-center gap-1 rounded-full bg-[#F2B705]/25 px-2.5 py-1 text-xs font-semibold text-[#5C4500]"><UserPlus size={14} /> New customer</span>
                )}
              </div>
              <div className="mb-1.5 flex items-center justify-between">
                <label htmlFor="cust-phone" className="block text-sm font-semibold">Mobile number</label>
                {canFindCustomers && (
                  <button onClick={() => setPickOpen(true)} className={`inline-flex items-center gap-1 text-sm font-semibold text-[#1F7A4D] underline-offset-2 hover:underline ${FOCUS}`}>
                    <Users size={14} /> Find customer
                  </button>
                )}
              </div>
              <PhoneInput id="cust-phone" value={phone} onChange={onPhoneChange} required large status={phoneStatus} />

              <label htmlFor="cust-name" className="mb-1.5 mt-1 block text-sm font-semibold">Customer name</label>
              <input
                id="cust-name"
                ref={nameRef}
                value={name}
                maxLength={200}
                onChange={e => {
                  setName(e.target.value);
                  setNameFromLookup(false);
                }}
                onKeyDown={e => e.key === 'Enter' && openPayment()}
                placeholder={lookup.state === 'new' ? 'Enter the new customer’s name' : 'Full name'}
                className={INPUT}
              />
              {lookup.state === 'found' && name.trim() && name.trim() !== lookup.customer.name && (
                <p className="mt-1.5 text-xs text-[#5C4500]">The saved name will be updated to “{name.trim()}”.</p>
              )}

              {lookup.state === 'found' && (
                <div className="mt-4 space-y-3">
                  <StatGrid customer={lookup.customer} />
                  <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                    {lookup.recent.length > 0 && (
                      <button onClick={() => setShowRecent(v => !v)} aria-expanded={showRecent} className={`flex items-center gap-1 font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
                        <ChevronDown size={14} className={showRecent ? 'rotate-180' : ''} /> Recent bills ({lookup.recent.length})
                      </button>
                    )}
                    <button onClick={() => setHistoryFor(lookup.customer.id)} className={`flex items-center gap-1 font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
                      <History size={14} /> Full history
                    </button>
                  </div>
                  {showRecent && (
                    <ul className="max-h-64 overflow-y-auto rounded-lg border border-[#17261F]/12">
                      {lookup.recent.map(b => <BillRow key={b.id} bill={b} onOpen={setReceipt} />)}
                    </ul>
                  )}
                </div>
              )}
            </section>

            <section aria-label="Current bill" className={CARD}>
              <div className="flex items-center justify-between border-b border-[#17261F]/10 px-5 py-4">
                <h2 className="font-display flex items-center gap-2 text-lg font-semibold">
                  <ShoppingBasket size={18} /> Current bill
                </h2>
                <span className="text-sm text-[#17261F]/60">
                  {totals.count} {totals.count === 1 ? 'item' : 'items'}
                </span>
              </div>

              {cart.length === 0 ? (
                <div className="px-5 py-8 text-center">
                  <p className="font-semibold">Your bill is empty</p>
                  <p className="mt-1 text-sm text-[#17261F]/60">Tap a product, or type its name and press Enter.</p>
                </div>
              ) : (
                <ul className="divide-y divide-[#17261F]/8 lg:max-h-[38vh] lg:overflow-y-auto">
                  {cart.map(l => {
                    const gross = round2(l.product.price * l.quantity);
                    const d = toAmount(l.discount);
                    const k = keyOf(l);
                    const lineMsg = discountMsg[k] || (d > gross ? `Discount is more than this item's ${inr(gross)}` : '');
                    return (
                      <li key={k} className="px-5 py-3">
                        <div className="flex items-start justify-between gap-3">
                          <div className="flex min-w-0 items-center gap-2.5">
                            <ProductThumb src={l.product.image_url} name={l.product.name} size={34} />
                            <div className="min-w-0">
                              <p className="truncate font-semibold">{l.product.name}</p>
                              <p className="text-xs text-[#17261F]/55 tabular-nums">{inr(l.product.price)} / {unitWord(l.product.unit, 1)} · {unitQty(l.quantity, l.product.unit)}</p>
                              {l.batch && <p className="text-xs font-semibold text-[#1F7A4D]">Batch {l.batch.batch_number}{l.batch.expires_on ? ` · exp ${l.batch.expires_on}` : ''}</p>}
                            </div>
                          </div>
                          <p className="shrink-0 font-semibold tabular-nums">{inr(Math.max(0, gross - d))}</p>
                        </div>
                        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center rounded-lg border border-[#17261F]/20">
                            <button aria-label={`Decrease ${l.product.name}`} onClick={() => setQty(k, l.quantity - 1)} className={`p-1.5 hover:bg-[#EAEFE7] ${FOCUS}`}><Minus size={14} /></button>
                            <input
                              aria-label={`Quantity of ${l.product.name}`}
                              inputMode="numeric"
                              value={l.quantity}
                              onChange={e => setQty(k, parseInt(e.target.value.replace(/\D/g, ''), 10))}
                              className="w-10 bg-transparent py-1 text-center text-sm font-semibold tabular-nums outline-none"
                            />
                            <button aria-label={`Increase ${l.product.name}`} onClick={() => setQty(k, l.quantity + 1)} disabled={l.quantity >= lineCap(l)} className={`p-1.5 hover:bg-[#EAEFE7] disabled:opacity-35 ${FOCUS}`}><Plus size={14} /></button>
                          </div>
                          <label className="flex items-center gap-1.5 text-xs text-[#17261F]/60">
                            Discount ₹
                            <DiscountInput
                              aria-label={`Discount on ${l.product.name}`}
                              aria-describedby={lineMsg ? `disc-msg-${k}` : undefined}
                              value={l.discount}
                              onChange={v => setLineDiscount(k, v)}
                              onMessage={m => setMsg(k, m)}
                              invalid={!!lineMsg}
                              className="w-16 text-sm"
                            />
                          </label>
                          <button aria-label={`Remove ${l.product.name}`} onClick={() => removeLine(k)} className={`rounded p-1.5 text-[#17261F]/45 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}>
                            <Trash2 size={16} />
                          </button>
                        </div>
                        {lineMsg && <p id={`disc-msg-${k}`} role="alert" className="mt-1 text-right text-xs font-medium text-[#9E2414]">{lineMsg}</p>}
                      </li>
                    );
                  })}
                </ul>
              )}

              <div className="border-t border-[#17261F]/10 bg-[#F6F9F4] px-5 py-4">
                <dl className="space-y-1.5 text-sm tabular-nums">
                  <div className="flex justify-between"><dt className="text-[#17261F]/65">Subtotal</dt><dd>{inr(totals.subtotal)}</dd></div>
                  {totals.lineDiscount > 0 && (
                    <div className="flex justify-between"><dt className="text-[#17261F]/65">Item discounts</dt><dd className="text-[#25673D]">−{inr(totals.lineDiscount)}</dd></div>
                  )}
                  <div className="flex items-center justify-between">
                    <dt><label htmlFor="bill-disc" className="text-[#17261F]/65">Bill discount ₹</label></dt>
                    <dd>
                      <DiscountInput
                        id="bill-disc"
                        aria-describedby={billMsg ? 'bill-disc-msg' : undefined}
                        value={billDiscount}
                        onChange={setBillDiscount}
                        onMessage={m => setMsg('bill', m)}
                        invalid={!!billMsg}
                        className="w-24"
                      />
                    </dd>
                  </div>
                  {billMsg && <p id="bill-disc-msg" role="alert" className="text-right text-xs font-medium text-[#9E2414]">{billMsg}</p>}
                </dl>
                <div className="mt-3 flex items-baseline justify-between border-t border-[#17261F]/15 pt-3">
                  <span className="font-display text-xl font-extrabold">Total</span>
                  <span className="font-display text-3xl font-extrabold tabular-nums">{inr(totals.total)}</span>
                </div>
                {totals.discount > 0 && <p className="mt-0.5 text-right text-xs text-[#25673D]">You save {inr(totals.discount)}</p>}
                {needsApproval && (
                  <p className="mt-2 flex items-start gap-1.5 rounded-md bg-[#FFF6DD] px-2.5 py-1.5 text-xs text-[#6B4E00]">
                    <ShieldCheck size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
                    Discount is above your {till?.discount_limit_percent}% limit ({inr(limitAmount ?? 0)}): an Owner or Store Manager approves it when you collect payment.
                  </p>
                )}
                {heldId && <p className="mt-2 text-xs text-[#17261F]/60">Resumed from a held bill: completing it removes it from Held bills.</p>}

                <button
                  onClick={openPayment}
                  disabled={!canSubmit}
                  className={`mt-4 w-full rounded-lg bg-[#17261F] py-3.5 text-lg font-semibold text-[#EAEFE7] transition-colors hover:bg-[#25392F] disabled:cursor-not-allowed disabled:opacity-45 ${FOCUS}`}
                >
                  Collect payment · {inr(totals.total)}
                </button>
                {cart.length > 0 && (
                  <button onClick={holdBill} disabled={heldBusy || shiftMissing || submitting}
                    className={`mt-2 w-full ${SECONDARY_BTN}`}>
                    <PauseCircle size={17} /> {heldBusy ? 'Holding…' : 'Hold bill'}
                  </button>
                )}
                {blocker && <p className="mt-2 text-center text-xs text-[#17261F]/60">{blocker}</p>}
                {error && !paymentOpen && <p role="alert" className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
              </div>
            </section>
          </aside>
        </div>
      </div>

      {/* Phones and tablets: the bill is below the catalogue, so keep the total in reach. */}
      {cart.length > 0 && (
        <div className="sticky bottom-0 z-20 border-t border-[#17261F]/15 bg-white/95 px-4 py-3 backdrop-blur lg:hidden">
          <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-3">
            <div>
              <p className="text-xs text-[#17261F]/60">{totals.count} {totals.count === 1 ? 'item' : 'items'}</p>
              <p className="font-display text-xl font-extrabold tabular-nums">{inr(totals.total)}</p>
            </div>
            <button onClick={() => billPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })} className={PRIMARY_BTN}>
              <ArrowDown size={16} /> Review bill
            </button>
          </div>
        </div>
      )}

      {paymentOpen && !completed && (
        <Modal
          title="Collect payment"
          onClose={() => !submitting && setPaymentOpen(false)}
          dismissible={!submitting}
          footer={
            <>
              <button onClick={() => setPaymentOpen(false)} disabled={submitting} className={`flex-1 ${SECONDARY_BTN}`}>
                Back to bill
              </button>
              <button onClick={submitPayment} disabled={submitting || payBlocked} className={`flex-[2] ${PRIMARY_BTN}`}>
                {submitting ? 'Saving bill…' : 'Payment received · Generate bill'}
              </button>
            </>
          }
        >
          <div className="space-y-5 px-6 py-5">
            <div className="text-center">
              <p className="text-sm text-[#17261F]/65">Amount due from {name.trim() || 'customer'}</p>
              <p className="font-display text-4xl font-extrabold tabular-nums">{inr(totals.total)}</p>
            </div>

            <fieldset>
              <legend className="mb-1.5 text-sm font-semibold">Payment method</legend>
              <div className="grid grid-cols-4 gap-2">
                {([['cash', Banknote], ['card', CreditCard], ['upi', Smartphone], ['split', Layers]] as const).filter(([m]) => till?.payments?.[m] !== false).map(([m, Icon]) => (
                  <label key={m} className={`flex cursor-pointer flex-col items-center gap-1 rounded-lg border py-3 text-sm font-semibold has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-[#17261F] ${payment === m ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/25 hover:bg-[#F6F9F4]'}`}>
                    <input type="radio" name="payment" value={m} checked={payment === m} onChange={() => setPayment(m)} className="sr-only" disabled={submitting} />
                    <Icon size={20} /> {PAYMENT_LABEL[m]}
                  </label>
                ))}
              </div>
            </fieldset>

            {payment === 'split' ? (
              <div className="space-y-3">
                {([['cash', 'Cash', Banknote], ['upi', 'UPI', Smartphone], ['card', 'Card', CreditCard]] as const).filter(([m]) => till?.payments?.[m] !== false).map(([m, label, Icon]) => (
                  <div key={m} className="rounded-lg border border-[#17261F]/15 p-3">
                    <div className="flex items-center gap-3">
                      <label htmlFor={`split-${m}`} className="flex w-20 shrink-0 items-center gap-1.5 text-sm font-semibold"><Icon size={16} /> {label}</label>
                      <input id={`split-${m}`} inputMode="decimal" value={split[m]} disabled={submitting} placeholder="0.00"
                        onChange={e => setSplit(f => ({ ...f, [m]: e.target.value.replace(/[^\d.]/g, '') }))}
                        className={`${INPUT} tabular-nums`} />
                      {splitLeft > 0 && !split[m] && (
                        <button type="button" onClick={() => setSplit(f => ({ ...f, [m]: String(splitLeft) }))}
                          className={`shrink-0 rounded-md border border-[#17261F]/25 px-2 py-1 text-xs font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>Rest</button>
                      )}
                    </div>
                    {m === 'cash' && parts.cash > 0 && (
                      <div className="mt-2 flex items-center gap-3">
                        <label htmlFor="split-tendered" className="w-20 shrink-0 text-xs text-[#17261F]/65">Received</label>
                        <input id="split-tendered" inputMode="decimal" value={split.tendered} disabled={submitting} placeholder={money(parts.cash)}
                          onChange={e => setSplit(f => ({ ...f, tendered: e.target.value.replace(/[^\d.]/g, '') }))} className={`${INPUT} py-1.5 text-sm tabular-nums`} />
                        {splitTendered !== null && splitTendered >= parts.cash && <span className="shrink-0 text-xs font-semibold text-[#25673D]">Change {inr(splitTendered - parts.cash)}</span>}
                      </div>
                    )}
                    {m !== 'cash' && parts[m] > 0 && (
                      <div className="mt-2 flex items-center gap-3">
                        <label htmlFor={`split-${m}-ref`} className="w-20 shrink-0 text-xs text-[#17261F]/65">Reference</label>
                        <input id={`split-${m}-ref`} value={m === 'upi' ? split.upiRef : split.cardRef} maxLength={60} disabled={submitting}
                          placeholder="optional" onChange={e => setSplit(f => ({ ...f, [m === 'upi' ? 'upiRef' : 'cardRef']: e.target.value }))}
                          className={`${INPUT} py-1.5 text-sm`} />
                      </div>
                    )}
                  </div>
                ))}
                <p aria-live="polite" className={`rounded-md px-3 py-2 text-center text-sm font-semibold tabular-nums ${splitError ? 'bg-[#F2B705]/20 text-[#5C4500]' : 'bg-[#3E8E5A]/12 text-[#25673D]'}`}>
                  {splitError || `Parts add up to ${inr(splitSum)}`}
                </p>
                <p className="text-xs text-[#17261F]/60">Confirm UPI and card parts only after the app or machine shows them as successful.</p>
              </div>
            ) : payment === 'cash' ? (
              <div>
                <label htmlFor="tendered" className="mb-1.5 block text-sm font-semibold">Cash received ₹</label>
                <input
                  id="tendered"
                  autoFocus
                  inputMode="decimal"
                  value={tendered}
                  onChange={e => setTendered(e.target.value.replace(/[^\d.]/g, ''))}
                  onKeyDown={e => e.key === 'Enter' && submitPayment()}
                  placeholder={money(totals.total)}
                  className={`${INPUT} text-2xl tabular-nums`}
                  disabled={submitting}
                />
                <div className="mt-2 flex flex-wrap gap-2">
                  {[...new Set([totals.total, ...[10, 50, 100, 500].map(step => Math.ceil(totals.total / step) * step)])]
                    .slice(0, 4)
                    .map(v => (
                      <button key={v} type="button" onClick={() => setTendered(String(v))} className={`rounded-md border border-[#17261F]/25 px-3 py-1.5 text-sm font-semibold tabular-nums hover:bg-[#F6F9F4] ${FOCUS}`}>
                        {v === totals.total ? 'Exact' : inr(v)}
                      </button>
                    ))}
                </div>
                <p className={`mt-3 rounded-md px-3 py-2 text-center font-semibold tabular-nums ${cashShort ? 'bg-[#F2B705]/20 text-[#5C4500]' : 'bg-[#3E8E5A]/12 text-[#25673D]'}`} aria-live="polite">
                  {tendered === ''
                    ? 'Enter the cash received'
                    : cashShort
                      ? `Short by ${inr(totals.total - tenderedAmount)}`
                      : `Change to return: ${inr(tenderedAmount - totals.total)}`}
                </p>
              </div>
            ) : (
              <div>
                <label htmlFor="pay-ref" className="mb-1.5 block text-sm font-semibold">
                  {payment === 'upi' ? 'UPI transaction ID' : 'Card approval / reference'}{' '}
                  <span className="font-normal text-[#17261F]/55">(optional)</span>
                </label>
                <input id="pay-ref" autoFocus value={payRef} maxLength={60} onChange={e => setPayRef(e.target.value)} className={INPUT} disabled={submitting} />
                <p className="mt-2 text-sm text-[#17261F]/65">
                  Confirm only after the {payment === 'upi' ? 'UPI app' : 'card machine'} shows the payment as successful.
                </p>
              </div>
            )}

            {needsApproval && (
              <fieldset className="rounded-lg border border-[#F2B705]/50 bg-[#FFFBEF] p-3">
                <legend className="flex items-center gap-1.5 px-1 text-sm font-semibold"><ShieldCheck size={16} /> Manager approval for the discount</legend>
                <p className="mb-2 text-xs text-[#6B4E00]">
                  {inr(totals.discount)} off is above your {till?.discount_limit_percent}% limit ({inr(limitAmount ?? 0)}). An Owner or Store Manager signs in here to allow it.
                </p>
                <label htmlFor="appr-email" className="sr-only">Approver email</label>
                <input id="appr-email" type="email" autoComplete="off" value={approver.email} disabled={submitting} placeholder="Approver email"
                  onChange={e => setApprover(a => ({ ...a, email: e.target.value }))} className={`${INPUT} mb-2 py-2 text-sm`} />
                <label htmlFor="appr-pass" className="sr-only">Approver password</label>
                <input id="appr-pass" type="password" autoComplete="new-password" value={approver.password} disabled={submitting} placeholder="Approver password"
                  onChange={e => setApprover(a => ({ ...a, password: e.target.value }))} className={`${INPUT} py-2 text-sm`} />
              </fieldset>
            )}
            {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
          </div>
        </Modal>
      )}

      {completed && (
        <BillModal
          bill={completed.bill}
          title="Bill generated"
          onClose={newBill}
          dismissible={false}
          printAutoFocus={!printed}
          printPrimary={!printed}
          onPrinted={() => {
            setPrinted(true);
            setTimeout(() => newBillRef.current?.focus(), 0);
          }}
          header={
            <div className="border-b border-[#17261F]/10 bg-[#3E8E5A]/10 px-6 py-4" role="status">
              <p className="flex items-center gap-2 font-display text-lg font-extrabold text-[#25673D]">
                <CheckCircle2 size={22} /> Bill generated successfully
              </p>
              <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
                <div><dt className="text-[#17261F]/60">Bill no.</dt><dd className="font-semibold tabular-nums">{completed.bill.bill_number}</dd></div>
                <div><dt className="text-[#17261F]/60">Total</dt><dd className="font-semibold tabular-nums">{inr(completed.bill.total)}</dd></div>
                <div><dt className="text-[#17261F]/60">Paid by</dt><dd className="font-semibold">{paymentSummary(completed.bill)} · Paid</dd></div>
                {completed.bill.change_due !== null && (
                  <div><dt className="text-[#17261F]/60">Change to return</dt><dd className="font-display text-lg font-extrabold tabular-nums">{inr(completed.bill.change_due)}</dd></div>
                )}
              </dl>
              <p className="mt-2 text-sm text-[#17261F]/70">
                {completed.isNew
                  ? `New customer saved: ${completed.customer.name} (${formatPhone(completed.customer.phone)})`
                  : `Added to ${completed.customer.name}’s history · visit ${completed.customer.visits}`}
                {printed && ' · Printed ✓'}
              </p>
            </div>
          }
          extraActions={
            <button ref={newBillRef} autoFocus={!canPrint} onClick={newBill} className={`flex-1 ${printed || !canPrint ? PRIMARY_BTN : SECONDARY_BTN}`}>
              <ReceiptText size={18} /> New bill
            </button>
          }
        />
      )}
      {receipt && <BillModal bill={receipt} reprint onClose={() => setReceipt(null)} />}
      {scanOpen && (
        <BarcodeScanner onCode={code => { if (!scanBusy) lookupCode(code, true); }} busy={scanBusy} message={scanMsg}
          onClose={() => { setScanOpen(false); setTimeout(() => searchRef.current?.focus(), 0); }} />
      )}
      {pickOpen && (
        <CustomerPicker onClose={() => setPickOpen(false)} onPick={c => {
          setPickOpen(false);
          if (c.phone) onPhoneChange(c.phone);
        }} />
      )}
      {heldOpen && (
        <Modal title="Held bills" size="lg" onClose={() => setHeldOpen(false)}>
          <div className="px-6 py-5">
            <p className="mb-3 text-sm text-[#17261F]/65">Bills you parked while the customer stepped away. They are not sales: stock and prices are checked again when you resume.</p>
            {heldError && <p role="alert" className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{heldError}</p>}
            {held === null ? <div className="h-24 animate-pulse rounded-lg bg-[#EAEFE7]" aria-busy="true" />
              : held.length === 0 ? (
                <div className="py-10 text-center">
                  <PauseCircle size={32} className="mx-auto text-[#17261F]/30" />
                  <p className="font-display mt-2 text-lg font-semibold">No held bills</p>
                  <p className="text-sm text-[#17261F]/60">Use “Hold bill” under the current bill to park it.</p>
                </div>
              ) : (
                <ul className="divide-y divide-[#17261F]/10 rounded-lg border border-[#17261F]/12">
                  {held.map(h => (
                    <li key={h.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                      <div className="min-w-0">
                        <p className="font-semibold">{h.customer_name || 'No customer yet'}{h.customer_phone ? <span className="font-normal text-[#17261F]/60"> · {formatPhone(h.customer_phone)}</span> : null}</p>
                        <p className="text-xs text-[#17261F]/60">{dateTime(h.created_at)} · {h.item_count} item{h.item_count === 1 ? '' : 's'} · about {inr(h.estimated_total)}{h.note ? ` · ${h.note}` : ''}</p>
                        {h.problems.length > 0 && <p className="mt-0.5 flex items-center gap-1 text-xs text-[#8A5A00]"><AlertTriangle size={12} /> {h.problems.join('; ')}</p>}
                      </div>
                      <div className="flex gap-2">
                        <button onClick={() => discardHeld(h)} disabled={heldBusy} className={`${SECONDARY_BTN} py-2 text-sm`}><Trash2 size={15} /> Discard</button>
                        <button onClick={() => resumeHeld(h)} disabled={heldBusy || heldId === h.id} className={`${PRIMARY_BTN} py-2 text-sm`}>
                          <PlayCircle size={15} /> {heldId === h.id ? 'Open now' : 'Resume'}
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
          </div>
        </Modal>
      )}
      {historyFor !== null && <CustomerProfileModal customerId={historyFor} onClose={() => setHistoryFor(null)} />}
    </div>
  );
}


type DirectoryRow = CustomerSummary & { email?: string | null; city?: string | null };

/** Find an existing customer by name or mobile (Customers directory) and use them on this bill. */
function CustomerPicker({ onPick, onClose }: { onPick: (c: DirectoryRow) => void; onClose: () => void }) {
  const [q, setQ] = useState('');
  const term = useDebounced(q.trim(), 250);
  const [rows, setRows] = useState<DirectoryRow[] | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (term.length < 2) return;
    const ctrl = new AbortController();
    getJSON<{ items: DirectoryRow[] }>(`/api/customers/directory?search=${encodeURIComponent(term)}&page=1&page_size=10`, ctrl.signal)
      .then(d => { if (d) { setRows(d.items); setError(''); } })
      .catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [term]);
  const shown = term.length < 2 ? null : rows;
  return (
    <Modal title="Find a customer" onClose={onClose}>
      <div className="px-6 py-5">
        <label htmlFor="pick-q" className="mb-1.5 block text-sm font-semibold">Name or mobile number</label>
        <input id="pick-q" autoFocus value={q} onChange={e => setQ(e.target.value)} placeholder="At least 2 letters or digits" className={INPUT} />
        {error && <p role="alert" className="mt-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <div className="mt-3 max-h-80 overflow-y-auto" aria-live="polite">
          {shown === null ? <p className="py-4 text-center text-sm text-[#17261F]/55">Type to search the customers.</p>
            : shown.length === 0 ? <p className="py-4 text-center text-sm text-[#17261F]/60">No customer matches “{term}”. Enter the mobile number to add a new one.</p>
            : (
              <ul className="divide-y divide-[#17261F]/10 rounded-lg border border-[#17261F]/12">
                {shown.map(c => (
                  <li key={c.id}>
                    <button onClick={() => onPick(c)} className={`flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-[#F6F9F4] ${FOCUS}`}>
                      <span className="min-w-0">
                        <span className="block truncate font-semibold">{c.name}</span>
                        <span className="block text-xs text-[#17261F]/60">{formatPhone(c.phone)}{c.city ? ` · ${c.city}` : ''}</span>
                      </span>
                      <span className="shrink-0 text-xs text-[#17261F]/55">{c.visits} visit{c.visits === 1 ? '' : 's'}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
        </div>
      </div>
    </Modal>
  );
}
