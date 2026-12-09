'use client';

import { HeadingIcon } from '@/components/ui';
import { ProductThumb } from '@/components/product-image';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import {
  Search, Minus, Plus, Trash2, UserCheck, UserPlus, History, RotateCcw, CheckCircle2, Banknote, CreditCard,
  Smartphone, FileClock, PackageOpen, ShoppingBasket, ReceiptText, ChevronDown, X, ArrowDown, Undo2, ShoppingCart,
  ScanLine, PauseCircle, PlayCircle, Layers, Users, Clock, ShieldCheck, AlertTriangle, NotebookPen, Pencil, UserX, RefreshCw,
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
import { CustomerFormModal, CustomerProfileModal } from '@/components/customers';
import { Customer, CustomerForm } from '@/lib/customers';

/** A bill line. With `batch` (a scanned batch code) the sale takes exactly that batch; otherwise first expiry first out. */
type LineBatch = { id: number; batch_number: string; expires_on: string | null; remaining_quantity: number };
type CartLine = { product: Product; quantity: number; discount: string; batch?: LineBatch | null };
const keyOf = (l: { product: Product; batch?: LineBatch | null }) => `${l.product.id}:${l.batch?.id ?? 0}`;
/** GET /api/billing/settings: this till's discount limit (null = no limit) and whether a shift is needed. */
type TillSettings = { discount_limit_percent: number | null; shift_required: boolean; can_sell?: boolean; shift: { id: number; opened_at: string } | null;
                     payments?: Record<'cash' | 'upi' | 'card' | 'split', boolean> }; // Settings > Payments
type HeldBill = {
  id: number; held_by: string; created_at: string; customer_phone: string | null; customer_name: string | null; note: string | null;
  bill_discount: number; lines: { product: Product; quantity: number; discount: number; batch?: LineBatch | null }[]; item_count: number;
  estimated_total: number; problems: string[];
};
type SplitForm = { cash: string; upi: string; card: string; account: string; tendered: string; upiRef: string; cardRef: string };
const NO_SPLIT: SplitForm = { cash: '', upi: '', card: '', account: '', tendered: '', upiRef: '', cardRef: '' };
/** POST /api/billing/quote: the server's price of the cart (database prices and GST rates, the checkout calculation). */
type Quote = {
  ok: boolean; problems: string[]; gst_missing: string[]; discount_approval_needed: boolean; discount_allowed: number | null;
  lines: { product_id: number; batch_id: number | null; gst_rate: number | null; gst_amount: number | null; line_total: number; bill_discount_share: number }[];
  totals: { subtotal: number; line_discounts: number; bill_discount: number; discount_total: number; total_tax: number; taxable_value: number;
            grand_total: number; items: number } | null;
};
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
const CARD = 'rounded-xl border border-ink/12 bg-surface shadow-[0_1px_2px_rgba(0,0,0,0.04)]';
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
  const [lookupNonce, setLookupNonce] = useState(0); // bump to fetch the customer again (after an add / edit)
  const nameRef = useRef<HTMLInputElement>(null);

  // Checkout
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [completed, setCompleted] = useState<{ bill: Bill; customer: CustomerSummary; isNew: boolean } | null>(null);
  const [printed, setPrinted] = useState(false);
  const newBillRef = useRef<HTMLButtonElement>(null);
  const billPanelRef = useRef<HTMLDivElement>(null);

  // Payment (in the bill panel): the bill is saved only when the cashier confirms the money was received.
  const [showCustomerMore, setShowCustomerMore] = useState(false);
  const [tendered, setTendered] = useState('');
  const [payRef, setPayRef] = useState('');
  // One idempotency key per unchanged cart+customer, so a retry can never create a second bill.
  const txnRef = useRef<{ key: string; id: string } | null>(null);
  const [receipt, setReceipt] = useState<Bill | null>(null);
  const [historyFor, setHistoryFor] = useState<number | null>(null);

  // --- The till: shift and discount limit (the API enforces both; this only explains them up front) ---
  const [till, setTill] = useState<TillSettings | null>(null);
  const loadTill = useCallback(() => {
    getJSON<TillSettings>('/api/billing/settings').then(t => {
      if (!t) return;
      setTill(t);
      // the chosen method was turned off in Settings > Payments: start with the first one this till offers
      const on = t.payments;
      if (on) setPayment(cur => (cur !== 'credit' && !on[cur as 'cash'] ? (['cash', 'upi', 'card', 'split'] as const).find(m => on[m]) ?? 'cash' : cur));
    }).catch(() => {});
  }, []);
  useEffect(() => {
    loadTill();
    window.addEventListener('focus', loadTill); // a shift opened in My Shift (another tab) is picked up here
    return () => window.removeEventListener('focus', loadTill);
  }, [loadTill]);
  const cannotSell = till?.can_sell === false;                       // an Accountant never sells (D1)
  const shiftMissing = !cannotSell && !!till?.shift_required && !till.shift;   // every seller clocks in first (D1)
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
  // Adding / editing a customer uses the Customers module's own form and API (POST / PATCH /api/customers), so the
  // same permission applies: staff with the Customers page (Cashiers included) may; the API checks it again.
  const canManageCustomers = (user?.pages ?? []).includes('customers');
  const [customerForm, setCustomerForm] = useState<null | { mode: 'add'; initial: Partial<CustomerForm> } | { mode: 'edit'; customer: Customer }>(null);
  const [customerNotice, setCustomerNotice] = useState('');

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
      setError((maxUnits(p) === 0 ? `${p.name} is out of stock.` : `Only ${maxUnits(p)} of ${p.name} in stock.`)
        + (p.godown_available ? ' Additional stock is available in the Godown. Request a transfer to Store.' : ''));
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
  // `unknownIsQuiet`: a 404 (no product has that code) is not reported - the caller falls back to the name search.
  const lookupCode = async (code: string, fromCamera: boolean, unknownIsQuiet = false): Promise<boolean | 'unknown'> => {
    setScanBusy(true);
    try {
      const res = await fetch(`/api/billing/products/scan?code=${encodeURIComponent(code)}`, { credentials: 'include' });
      if (res.status === 401) { hardRedirect('/login'); return false; }
      if (res.status === 404 && unknownIsQuiet) return 'unknown';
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

  // Enter in the search adds exactly one product, never a stale one and never silently nothing:
  //  - the results on screen were loaded for exactly what is typed: the first of them;
  //  - otherwise (still typing / the search is loading - a barcode scanner is faster than the search): the code is looked
  //    up on the server (barcode, QR or product code); if no product has that code it is a name, so the first result of
  //    that search is added as soon as it has loaded (`pendingEnter`), or "no product matches" is said.
  const [pendingEnter, setPendingEnter] = useState<string | null>(null);
  const onSearchKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    const typed = query.trim();
    if (e.key === 'Enter' && typed) {
      e.preventDefault();
      if (term === typed && cat.current) {
        if (visible[0]) { addToCart(visible[0]); setQuery(''); }
        else lookupCode(typed, false, true).then(ok => {
          if (ok === true) setQuery('');
          else if (ok === 'unknown') setError(`No product matches “${typed}”. Check the spelling, or search by barcode or product code.`);
        });
        return;
      }
      lookupCode(typed, false, true).then(ok => {
        if (ok === true) setQuery('');
        else if (ok === 'unknown') setPendingEnter(typed);
      });
    } else if (e.key === 'Escape') {
      setQuery('');
      setPendingEnter(null);
    }
  };
  useEffect(() => {
    // typing on cancels the Enter (search box onChange); here: wait for this text's own results, then finish it once
    if (pendingEnter === null || query.trim() !== pendingEnter || term !== pendingEnter || !cat.current) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- completing the Enter once its search has loaded
    setPendingEnter(null);
    if (visible[0]) { addToCart(visible[0]); setQuery(''); }
    else setError(`No product matches “${pendingEnter}”. Check the spelling, or search by barcode or product code.`);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs when the search state changes; addToCart reads the latest cart
  }, [pendingEnter, query, term, cat.current, visible]);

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

  // --- The server's price of the cart (subtotal, discounts, GST, total), refreshed as the cart changes ---
  const quoteItems = useMemo(() => cart.map(l => ({ product_id: l.product.id, quantity: l.quantity, discount: toAmount(l.discount), batch_id: l.batch?.id ?? null })), [cart]);
  const quoteKey = JSON.stringify([quoteItems, toAmount(billDiscount)]);
  const [quote, setQuote] = useState<{ key: string; data: Quote } | null>(null);
  useEffect(() => {
    if (quoteItems.length === 0) return;
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      fetch('/api/billing/quote', {
        method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, signal: ctrl.signal,
        body: JSON.stringify({ items: quoteItems, bill_discount: toAmount(billDiscount) }),
      }).then(r => (r.ok ? r.json() : null)).then((d: Quote | null) => d && setQuote({ key: quoteKey, data: d })).catch(() => {});
    }, 200);
    return () => { clearTimeout(t); ctrl.abort(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- quoteKey captures the cart and the bill discount
  }, [quoteKey]);
  const q = cart.length > 0 && quote?.key === quoteKey ? quote.data : null;   // only a quote for exactly this cart is shown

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
  }, [normalized, lookupNonce]);

  /** Use this customer on the bill: their details are always fetched fresh from the server by mobile number. */
  const selectCustomer = (mobile: string) => {
    setLookupResult(null);
    setName('');
    setNameFromLookup(false);
    setShowRecent(false);
    setPhone(mobile);
    setLookupNonce(n => n + 1);
  };
  const clearCustomer = () => {
    setPhone('');
    setName('');
    setNameFromLookup(false);
    setLookupResult(null);
    setShowRecent(false);
    setCustomerNotice('');
    if (payment === 'credit') setPayment('cash');
  };
  const customerSaved = (c: Customer, message: string) => {
    setCustomerForm(null);
    setCustomerNotice(message);
    if (c.phone) selectCustomer(c.phone);
  };

  // Discounts above the cashier's limit need an Owner / Store Manager at the till (the API checks it again).
  const limitAmount = till?.discount_limit_percent != null ? round2((totals.subtotal * till.discount_limit_percent) / 100) : null;
  const needsApproval = limitAmount !== null && totals.discount > limitAmount;
  const approvalNeeded = q ? q.discount_approval_needed : needsApproval;   // the server decides; the local figure only until it answers

  const canSubmit =
    cart.length > 0 && !!normalized && name.trim().length > 0 && !totals.invalid && lookup.state !== 'loading' && !submitting && !shiftMissing && !cannotSell;

  const billMsg = discountMsg.bill
    || (totals.billDiscount > totals.maxBillDiscount ? `Bill discount is more than the ${inr(totals.maxBillDiscount)} left to pay` : '');

  const blocker = cannotSell
    ? 'Your role cannot complete sales'
    : shiftMissing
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


  // A credit customer (credit limit set by the Owner / Manager / Accountant) may take all or part of the bill on account.
  const creditCustomer = lookup.state === 'found' && lookup.customer.credit_limit > 0 ? lookup.customer : null;
  const available = creditCustomer?.available_credit ?? 0;
  const tenderedAmount = toAmount(tendered);
  const cashShort = payment === 'cash' && tenderedAmount < totals.total;
  // split: the parts must add up to the total exactly; the cash part may be handed over with change
  const parts = { cash: toAmount(split.cash), upi: toAmount(split.upi), card: toAmount(split.card), account: creditCustomer ? toAmount(split.account) : 0 };
  const splitSum = round2(parts.cash + parts.upi + parts.card + parts.account);
  const splitLeft = round2(totals.total - splitSum);
  const splitTendered = split.tendered.trim() ? toAmount(split.tendered) : null;
  const splitError = payment !== 'split' ? ''
    : [parts.cash, parts.upi, parts.card, parts.account].filter(a => a > 0).length < 2 ? 'Enter at least two payment methods'
    : parts.account > available ? `Only ${inr(available)} can go on account`
    : splitLeft !== 0 ? (splitLeft > 0 ? `${inr(splitLeft)} still to collect` : `${inr(-splitLeft)} more than the total`)
    : splitTendered !== null && splitTendered < parts.cash ? 'Cash received is less than the cash part' : '';
  const approvalMissing = approvalNeeded && (!approver.email.trim() || !approver.password);
  const creditError = payment !== 'credit' ? ''
    : !creditCustomer ? 'This customer has no credit limit'
    : (creditCustomer.overdue ?? 0) > 0 ? `${inr(creditCustomer.overdue ?? 0)} is overdue: record their payment first`
    : totals.total > available ? `Only ${inr(available)} can go on account` : '';
  const payBlocked = cashShort || !!splitError || !!creditError || approvalMissing;

  const submitPayment = async () => {
    if (!canSubmit || payBlocked) return;
    const order = {
      customer_phone: normalized,
      customer_name: name.trim(),
      // the customer shown on screen: the bill is linked to exactly this record (the API checks the mobile number)
      customer_id: lookup.state === 'found' ? lookup.customer.id : null,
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
          ...(approvalNeeded ? { discount_approval: { email: approver.email.trim(), password: approver.password } } : {}),
          ...(payment === 'split'
            ? { payments: [
                ...(parts.cash > 0 ? [{ method: 'cash', amount: parts.cash, tendered: splitTendered }] : []),
                ...(parts.upi > 0 ? [{ method: 'upi', amount: parts.upi, reference: split.upiRef.trim() || null }] : []),
                ...(parts.card > 0 ? [{ method: 'card', amount: parts.card, reference: split.cardRef.trim() || null }] : []),
              ], credit_amount: parts.account }
            : payment === 'credit'
            ? { payment_method: 'credit' }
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
        const msg = await errorMessage(res, 'Could not complete the bill. Try again.');
        setError(msg);
        if (res.status === 409 && msg.startsWith('Start your shift first')) loadTill();   // shift closed elsewhere: show the banner
        if (res.status === 409 && msg.includes('Select the customer again')) { setLookupResult(null); setLookupNonce(n => n + 1); }
        return;
      }
      const data = await res.json();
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
    setCustomerNotice('');
    setError('');
    setQuery('');
    setCategory(null);
    loadCatalogue(); // prices or availability may have changed
    setTimeout(() => searchRef.current?.focus(), 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reload is a stable intent; the hook object is recreated each render
  }, []);

  const holdBill = async () => {
    if (cart.length === 0 || shiftMissing || cannotSell) return;
    setHeldBusy(true);
    setError('');
    const r = await send<HeldBill>('/api/billing/held', 'POST', {
      customer_phone: normalized, customer_name: name.trim() || null, held_bill_id: heldId,
      items: cart.map(l => ({ product_id: l.product.id, quantity: l.quantity, discount: toAmount(l.discount), batch_id: l.batch?.id ?? null })),
      bill_discount: toAmount(billDiscount),
    });
    setHeldBusy(false);
    if (!r.ok) { setError(r.error); if (r.error.startsWith('Start your shift first')) loadTill(); return; }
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

  const navBtn = `inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-semibold text-ink/75 hover:bg-mist hover:text-ink ${FOCUS}`;
  const grand = q?.totals?.grand_total ?? totals.total;
  const enabledMethods = ([['cash', Banknote], ['card', CreditCard], ['upi', Smartphone], ['split', Layers], ['credit', NotebookPen]] as const)
    .filter(([m]) => (m === 'credit' ? !!creditCustomer : till?.payments?.[m as 'cash'] !== false));

  return (
    <div className="min-h-full bg-canvas text-ink" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className={`mx-auto max-w-[1480px] px-4 pt-4 sm:px-6 lg:px-8 lg:pb-8 ${cart.length > 0 ? 'pb-24' : 'pb-8'}`}>
        {/* ---------- Header: title, business date and the till's other screens ---------- */}
        <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="font-display flex items-center gap-2.5 text-2xl font-extrabold tracking-tight"><HeadingIcon icon={ShoppingCart} /> Billing</h1>
            <span className="rounded-md bg-surface px-2.5 py-1 text-sm font-medium text-ink/65 ring-1 ring-ink/10" title="Business date (IST)">{today()}</span>
          </div>
          <nav aria-label="Billing actions" className="flex flex-wrap items-center gap-0.5 rounded-lg border border-ink/12 bg-surface p-1 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
            <button onClick={() => { setHeldOpen(true); setHeldError(''); loadHeld(); }} className={navBtn}>
              <PauseCircle size={15} /> Held bills
              {held && held.length > 0 ? <span className="rounded-full bg-primary px-1.5 text-xs font-bold text-on-primary">{held.length}</span> : null}
            </button>
            <Link href="/billing/history" className={navBtn}><FileClock size={15} /> Billing history</Link>
            {(user?.pages ?? []).includes('returns') && <Link href="/returns/new" className={navBtn}><Undo2 size={15} /> Return request</Link>}
            {(cart.length > 0 || phone) && (
              <>
                <span aria-hidden="true" className="mx-1 h-5 w-px bg-ink/12" />
                <button onClick={newBill} className={navBtn}><RotateCcw size={15} /> New bill</button>
              </>
            )}
          </nav>
        </header>

        {cannotSell && (
          <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 rounded-xl bg-warn-soft px-4 py-3 ring-1 ring-accent/40">
            <Clock size={20} className="shrink-0 text-warn-strong" aria-hidden="true" />
            <p className="min-w-0 flex-1 text-sm"><b>Your role cannot complete sales.</b> Only the Owner, Store Manager and Cashier sell at the till. You can still search products.</p>
          </div>
        )}
        {shiftMissing && (
          <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 rounded-xl bg-warn-soft px-4 py-3 ring-1 ring-accent/40">
            <Clock size={20} className="shrink-0 text-warn-strong" aria-hidden="true" />
            <p className="min-w-0 flex-1 text-sm"><b>Your shift has not started.</b> Clock in with the opening cash to start billing. You can still search products.</p>
            <Link href="/shift" className={PRIMARY_BTN}>Open My Shift</Link>
          </div>
        )}
        {notice && (
          <div role="status" className="mb-4 flex items-start gap-3 rounded-xl bg-success-soft px-4 py-3 text-sm text-success-strong ring-1 ring-success/20">
            <CheckCircle2 size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
            <p className="min-w-0 flex-1">{notice}</p>
            <button onClick={() => setNotice('')} aria-label="Dismiss" className={`rounded p-0.5 hover:bg-surface/60 ${FOCUS}`}><X size={16} /></button>
          </div>
        )}

        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_420px] xl:grid-cols-[minmax(0,1fr)_460px]">
          {/* ================= Left: product selection ================= */}
          <section aria-label="Products" className={`${CARD} min-w-0 overflow-hidden`}>
            <div className="border-b border-ink/10 p-3 sm:p-4">
              <div className="flex flex-col gap-2 sm:flex-row">
                <label className="flex h-11 min-w-0 flex-1 items-center gap-2.5 rounded-lg border border-ink/20 bg-mist px-3 focus-within:border-ink focus-within:bg-surface focus-within:ring-2 focus-within:ring-accent">
                  <Search size={18} className="shrink-0 text-ink/45" />
                  <span className="sr-only">Search products by name, barcode or product code</span>
                  <input ref={searchRef} autoFocus type="search" value={query} onChange={e => { setQuery(e.target.value); if (pendingEnter !== null && e.target.value.trim() !== pendingEnter) setPendingEnter(null); }} onKeyDown={onSearchKey}
                    placeholder="Name, barcode or product code (GRZ-PROD-…)" className="min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-ink/45" />
                  {query && (
                    <button onClick={() => { setQuery(''); searchRef.current?.focus(); }} aria-label="Clear search" className={`rounded p-1 text-ink/50 hover:text-ink ${FOCUS}`}>
                      <X size={16} />
                    </button>
                  )}
                </label>
                <div className="flex gap-2">
                  <button onClick={() => { setScanMsg(null); setScanOpen(true); }} title="Scan a barcode or QR code with the camera"
                    className={`flex h-11 items-center justify-center gap-2 rounded-lg border border-ink/20 bg-surface px-3.5 text-sm font-semibold hover:bg-mist ${FOCUS}`}>
                    <ScanLine size={18} /> Scan
                  </button>
                  <label htmlFor="billing-category" className="sr-only">Category</label>
                  <select id="billing-category" value={category ?? ''} onChange={e => setCategory(e.target.value || null)}
                    className={`h-11 min-w-0 flex-1 rounded-lg border border-ink/20 bg-surface px-3 text-sm font-semibold text-ink hover:border-ink/40 sm:w-52 sm:flex-none ${FOCUS}`}>
                    <option value="">All categories ({onSale})</option>
                    {categories.map(([c, n]) => <option key={c} value={c}>{c} ({n})</option>)}
                    {category && !categories.some(([c]) => c === category) && <option value={category}>{category} (0)</option>}
                  </select>
                </div>
              </div>
              <div className="mt-2 flex min-h-[18px] flex-wrap items-center justify-between gap-x-3 text-xs text-ink/55">
                <span>
                  {query.trim() && visible.length > 0 ? <>Press Enter to add <b className="text-ink/80">{visible[0].name}</b></>
                    : 'A barcode scanner types the code and presses Enter: the product is added.'}
                </span>
                {cat.data && <span className="tabular-nums">{cat.data.total} product{cat.data.total === 1 ? '' : 's'}{category ? ` in ${category}` : ''}</span>}
                {(query || category) && (
                  <button onClick={() => { setQuery(''); setCategory(null); }} className={`font-semibold text-accent underline-offset-2 hover:text-accent-strong hover:underline ${FOCUS}`}>Clear filters</button>
                )}
              </div>
            </div>

            <div className="p-3 sm:p-4">
              {catalogueError ? (
                <div className="py-12 text-center" role="alert">
                  <p className="font-semibold text-danger-strong">{catalogueError}</p>
                  <button onClick={loadCatalogue} className={`mx-auto mt-4 ${SECONDARY_BTN}`}>Try again</button>
                </div>
              ) : catalogue === null ? (
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 2xl:grid-cols-4" aria-busy="true" aria-label="Loading products">
                  {Array.from({ length: 8 }, (_, i) => <div key={i} className="h-[178px] animate-pulse rounded-lg bg-canvas" />)}
                </div>
              ) : onSale === 0 ? (
                <div className="py-14 text-center">
                  <PackageOpen size={36} className="mx-auto text-ink/30" />
                  <p className="font-display mt-3 text-xl font-semibold">No products on sale yet</p>
                  <p className="mx-auto mt-1 max-w-sm text-sm text-ink/60">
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
                <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 2xl:grid-cols-4" aria-label="Product results">
                  {visible.map(p => <ProductCard key={p.id} p={p} qty={inCart.get(p.id) ?? 0} flash={flash === p.id} onAdd={() => addToCart(p)} />)}
                </ul>
              )}
            </div>
            {cat.data && <Pagination page={cat.page} pages={cat.data.pages} onPage={cat.setPage} busy={cat.loading} label="Products" />}
          </section>

          {/* ================= Right: customer, bill and payment ================= */}
          <aside ref={billPanelRef} id="current-bill" aria-label="Current bill"
            className={`${CARD} min-w-0 lg:sticky lg:top-4 lg:flex lg:max-h-[calc(100dvh-5rem-var(--assistant-clearance))] lg:flex-col lg:overflow-hidden`}>
            <div className="lg:min-h-0 lg:flex-1 lg:overflow-y-auto lg:overscroll-contain">
              {/* ---- Customer ---- */}
              <section aria-label="Customer" className="border-b border-ink/10 px-4 py-3.5">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <h2 className="flex items-center gap-2 text-sm font-bold uppercase tracking-wide text-ink/60">
                    Customer
                    {lookup.state === 'found' && <span className="flex items-center gap-1 rounded-full bg-success/12 px-2 py-0.5 text-[11px] font-semibold normal-case tracking-normal text-success-strong"><UserCheck size={12} /> Returning</span>}
                    {lookup.state === 'new' && <span className="flex items-center gap-1 rounded-full bg-accent/25 px-2 py-0.5 text-[11px] font-semibold normal-case tracking-normal text-warn-strong"><UserPlus size={12} /> New</span>}
                  </h2>
                  <div className="flex items-center gap-3 text-sm">
                    <button onClick={() => setPickOpen(true)} className={`inline-flex items-center gap-1 font-semibold text-accent underline-offset-2 hover:text-accent-strong hover:underline ${FOCUS}`}>
                      {lookup.state === 'found' ? <><RefreshCw size={13} /> Change</> : <><Users size={13} /> Find customer</>}
                    </button>
                    {canManageCustomers && lookup.state !== 'found' && (
                      <button onClick={() => setCustomerForm({ mode: 'add', initial: { phone: /^\d{10}$/.test(phone) ? phone : '', name: name.trim() } })}
                        className={`inline-flex items-center gap-1 font-semibold text-accent underline-offset-2 hover:text-accent-strong hover:underline ${FOCUS}`}>
                        <UserPlus size={13} /> Add customer
                      </button>
                    )}
                  </div>
                </div>
                <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
                  <div>
                    <label htmlFor="cust-phone" className="mb-1 block text-xs font-semibold text-ink/70">Mobile number</label>
                    <PhoneInput id="cust-phone" value={phone} onChange={onPhoneChange} required status={phoneStatus} />
                  </div>
                  <div>
                    <label htmlFor="cust-name" className="mb-1 block text-xs font-semibold text-ink/70">Customer name</label>
                    <input id="cust-name" ref={nameRef} value={name} maxLength={200}
                      onChange={e => { setName(e.target.value); setNameFromLookup(false); }}
                      onKeyDown={e => { if (e.key === 'Enter') document.getElementById(payment === 'cash' ? 'tendered' : 'pay-ref')?.focus(); }}
                      placeholder={lookup.state === 'new' ? 'New customer’s name' : 'Full name'} className={INPUT} />
                  </div>
                </div>
                {lookup.state === 'found' && name.trim() && name.trim() !== lookup.customer.name && (
                  <p className="mt-1.5 text-xs text-warn-strong">The saved name will be updated to “{name.trim()}”.</p>
                )}
                {customerNotice && <p role="status" className="mt-2 rounded-lg bg-success/10 px-3 py-2 text-sm text-success-strong">{customerNotice}</p>}
                {lookup.state === 'found' && (
                  <div className="mt-2.5 rounded-lg border border-ink/12 bg-mist px-3 py-2.5" aria-label="Selected customer">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate font-semibold">{lookup.customer.name} <span className="font-normal text-ink/50">#{lookup.customer.id}</span></p>
                        <p className="truncate text-xs text-ink/65">
                          {formatPhone(lookup.customer.phone)}{lookup.customer.email ? ` · ${lookup.customer.email}` : ''} · {lookup.customer.credit_limit > 0 ? 'Credit customer' : 'Regular customer'}
                        </p>
                        {lookup.customer.credit_limit > 0 && (
                          <p className="text-xs tabular-nums text-ink/70">Owes {inr(lookup.customer.outstanding ?? 0)} · available {inr(lookup.customer.available_credit ?? 0)}</p>
                        )}
                      </div>
                      <span className="shrink-0 text-xs text-ink/55">{lookup.customer.visits} visit{lookup.customer.visits === 1 ? '' : 's'}</span>
                    </div>
                    <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs font-semibold">
                      <button onClick={() => setShowCustomerMore(v => !v)} aria-expanded={showCustomerMore} className={`flex items-center gap-1 underline-offset-2 hover:underline ${FOCUS}`}>
                        <ChevronDown size={13} className={showCustomerMore ? 'rotate-180' : ''} /> {showCustomerMore ? 'Hide details' : 'Details'}
                      </button>
                      <button onClick={() => setHistoryFor(lookup.customer.id)} className={`flex items-center gap-1 underline-offset-2 hover:underline ${FOCUS}`}><History size={13} /> History</button>
                      {canManageCustomers && (
                        <button onClick={() => setCustomerForm({ mode: 'edit', customer: lookup.customer as unknown as Customer })} className={`flex items-center gap-1 underline-offset-2 hover:underline ${FOCUS}`}>
                          <Pencil size={13} /> Edit
                        </button>
                      )}
                      <button onClick={clearCustomer} className={`flex items-center gap-1 underline-offset-2 hover:underline ${FOCUS}`}><UserX size={13} /> Clear</button>
                    </div>
                    {showCustomerMore && (
                      <div className="mt-3 space-y-3">
                        <CustomerDetails customer={lookup.customer} />
                        <StatGrid customer={lookup.customer} />
                        {lookup.recent.length > 0 && (
                          <div>
                            <button onClick={() => setShowRecent(v => !v)} aria-expanded={showRecent} className={`flex items-center gap-1 text-xs font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
                              <ChevronDown size={13} className={showRecent ? 'rotate-180' : ''} /> Recent bills ({lookup.recent.length})
                            </button>
                            {showRecent && (
                              <ul className="mt-1.5 max-h-56 overflow-y-auto rounded-lg border border-ink/12 bg-surface">
                                {lookup.recent.map(b => <BillRow key={b.id} bill={b} onOpen={setReceipt} />)}
                              </ul>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </section>

              {/* ---- Cart ---- */}
              <section aria-label="Bill items">
                <div className="flex items-center justify-between px-4 pb-2 pt-3.5">
                  <h2 className="flex items-center gap-2 text-sm font-bold uppercase tracking-wide text-ink/60"><ShoppingBasket size={15} /> Current bill</h2>
                  <span className="text-sm text-ink/60 tabular-nums">{totals.count} {totals.count === 1 ? 'item' : 'items'} · {cart.length} line{cart.length === 1 ? '' : 's'}</span>
                </div>
                {cart.length === 0 ? (
                  <div className="mx-4 mb-4 rounded-lg border border-dashed border-ink/20 px-4 py-7 text-center">
                    <ShoppingCart size={26} className="mx-auto text-ink/30" />
                    <p className="mt-2 font-semibold">The bill is empty</p>
                    <p className="mt-0.5 text-sm text-ink/60">Tap a product, scan it, or type its name and press Enter.</p>
                  </div>
                ) : (
                  <ul className="divide-y divide-ink/8 border-y border-ink/8">
                    {cart.map((l, idx) => {
                      const gross = round2(l.product.price * l.quantity);
                      const d = toAmount(l.discount);
                      const k = keyOf(l);
                      const ql = q?.lines[idx];
                      const lineMsg = discountMsg[k] || (d > gross ? `Discount is more than this item's ${inr(gross)}` : '');
                      return (
                        <li key={k} className="px-4 py-2.5" data-testid="cart-line">
                          <div className="flex items-start justify-between gap-3">
                            <div className="flex min-w-0 items-start gap-2.5">
                              <ProductThumb src={l.product.image_url} name={l.product.name} size={36} />
                              <div className="min-w-0">
                                <p className="truncate font-semibold leading-tight">{l.product.name}</p>
                                <p className="mt-0.5 text-xs tabular-nums text-ink/60">
                                  {inr(l.product.price)} / {unitWord(l.product.unit, 1)} ·{' '}
                                  {l.product.gst_rate != null ? `GST ${l.product.gst_rate}%` : <span className="font-semibold text-warn-strong">GST not set</span>}
                                  {ql?.gst_amount != null && ql.gst_amount > 0 ? ` (${inr(ql.gst_amount)} incl.)` : ''}
                                </p>
                                {l.batch && <p className="text-xs font-semibold text-success">Batch {l.batch.batch_number}{l.batch.expires_on ? ` · exp ${l.batch.expires_on}` : ''}</p>}
                              </div>
                            </div>
                            <div className="shrink-0 text-right">
                              <p className="font-semibold tabular-nums">{inr(Math.max(0, gross - d))}</p>
                              {d > 0 && <p className="text-[11px] tabular-nums text-ink/50 line-through">{inr(gross)}</p>}
                            </div>
                          </div>
                          <div className="mt-2 flex items-center justify-between gap-2 pl-[46px]">
                            <div className="flex items-center rounded-lg border border-ink/20 bg-surface">
                              <button aria-label={`Decrease ${l.product.name}`} onClick={() => setQty(k, l.quantity - 1)} disabled={l.quantity <= 1} className={`p-1.5 hover:bg-canvas disabled:opacity-35 ${FOCUS}`}><Minus size={14} /></button>
                              <input aria-label={`Quantity of ${l.product.name}`} inputMode="numeric" value={l.quantity}
                                onChange={e => setQty(k, parseInt(e.target.value.replace(/\D/g, ''), 10))}
                                className="w-10 bg-transparent py-1 text-center text-sm font-semibold tabular-nums outline-none" />
                              <button aria-label={`Increase ${l.product.name}`} onClick={() => setQty(k, l.quantity + 1)} disabled={l.quantity >= lineCap(l)} className={`p-1.5 hover:bg-canvas disabled:opacity-35 ${FOCUS}`}><Plus size={14} /></button>
                            </div>
                            <label className="flex items-center gap-1.5 text-xs text-ink/60">
                              Discount ₹
                              <DiscountInput aria-label={`Discount on ${l.product.name}`} aria-describedby={lineMsg ? `disc-msg-${k}` : undefined}
                                value={l.discount} onChange={v => setLineDiscount(k, v)} onMessage={m => setMsg(k, m)} invalid={!!lineMsg} className="w-16 text-sm" />
                            </label>
                            <button aria-label={`Remove ${l.product.name}`} onClick={() => removeLine(k)} className={`rounded p-1.5 text-ink/45 hover:bg-danger-soft hover:text-danger ${FOCUS}`}>
                              <Trash2 size={16} />
                            </button>
                          </div>
                          {lineMsg && <p id={`disc-msg-${k}`} role="alert" className="mt-1 text-right text-xs font-medium text-danger-strong">{lineMsg}</p>}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>

              {/* ---- Totals (the server's figures: database prices and GST rates) ---- */}
              {cart.length > 0 && (
                <section aria-label="Bill totals" className="bg-mist px-4 py-3">
                  <dl className="space-y-1.5 text-sm tabular-nums">
                    <div className="flex justify-between"><dt className="text-ink/65">Subtotal</dt><dd>{inr(q?.totals?.subtotal ?? totals.subtotal)}</dd></div>
                    {totals.lineDiscount > 0 && (
                      <div className="flex justify-between"><dt className="text-ink/65">Item discounts</dt><dd className="text-success-strong">−{inr(q?.totals?.line_discounts ?? totals.lineDiscount)}</dd></div>
                    )}
                    <div className="flex items-center justify-between">
                      <dt><label htmlFor="bill-disc" className="text-ink/65">Bill discount ₹</label></dt>
                      <dd>
                        <DiscountInput id="bill-disc" aria-describedby={billMsg ? 'bill-disc-msg' : undefined} value={billDiscount}
                          onChange={setBillDiscount} onMessage={m => setMsg('bill', m)} invalid={!!billMsg} className="w-24" />
                      </dd>
                    </div>
                    {billMsg && <p id="bill-disc-msg" role="alert" className="text-right text-xs font-medium text-danger-strong">{billMsg}</p>}
                    {totals.discount > 0 && (
                      <div className="flex justify-between"><dt className="text-ink/65">Total discount</dt><dd className="text-success-strong">−{inr(q?.totals?.discount_total ?? totals.discount)}</dd></div>
                    )}
                    <div className="flex justify-between">
                      <dt className="text-ink/65">GST included <span className="text-xs">(prices include GST)</span></dt>
                      <dd data-testid="total-tax">{q?.totals ? inr(q.totals.total_tax) : <span className="text-ink/45">calculating…</span>}</dd>
                    </div>
                  </dl>
                  <div className="mt-2.5 flex items-baseline justify-between border-t border-ink/15 pt-2.5">
                    <span className="font-display text-lg font-extrabold">Grand total</span>
                    <span className="font-display text-[1.75rem] font-extrabold leading-none tabular-nums" data-testid="grand-total">{inr(grand)}</span>
                  </div>
                  {q && q.gst_missing.length > 0 && (
                    <p className="mt-2 flex items-start gap-1.5 rounded-md bg-warn-soft px-2.5 py-1.5 text-xs text-warn-strong">
                      <AlertTriangle size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
                      <span>GST is not configured for {q.gst_missing.join(', ')}: no GST is recorded on {q.gst_missing.length === 1 ? 'that line' : 'those lines'}. Set the rate in Inventory.</span>
                    </p>
                  )}
                  {q && q.problems.length > 0 && (
                    <ul role="alert" className="mt-2 space-y-1 rounded-md bg-danger-soft px-2.5 py-1.5 text-xs text-danger-ink">
                      {q.problems.map(m => <li key={m}>{m}</li>)}
                    </ul>
                  )}
                  {heldId && <p className="mt-2 text-xs text-ink/60">Resumed from a held bill: completing it removes it from Held bills.</p>}
                </section>
              )}

              {/* ---- Payment ---- */}
              {cart.length > 0 && (
                <section aria-label="Payment" className="space-y-3 border-t border-ink/10 px-4 py-3.5">
                  <fieldset>
                    <legend className="mb-1.5 text-sm font-bold uppercase tracking-wide text-ink/60">Payment method</legend>
                    <div className="grid gap-1.5" style={{ gridTemplateColumns: `repeat(${enabledMethods.length}, minmax(0, 1fr))` }}>
                      {enabledMethods.map(([m, Icon]) => (
                        <label key={m} className={`flex cursor-pointer flex-col items-center gap-0.5 rounded-lg border py-2 text-xs font-semibold has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ink ${payment === m ? 'border-primary bg-primary text-on-primary' : 'border-ink/20 bg-surface hover:bg-mist'}`}>
                          <input type="radio" name="payment" value={m} checked={payment === m} onChange={() => setPayment(m)} className="sr-only" disabled={submitting} />
                          <Icon size={17} /> {PAYMENT_LABEL[m]}
                        </label>
                      ))}
                    </div>
                  </fieldset>

                  {creditCustomer && (payment === 'credit' || payment === 'split') && (
                    <p className="rounded-md bg-mist px-3 py-2 text-xs" aria-live="polite">
                      Credit account: owes <b className="tabular-nums">{inr(creditCustomer.outstanding ?? 0)}</b>
                      {(creditCustomer.overdue ?? 0) > 0 && <> (<b className="text-danger-ink">{inr(creditCustomer.overdue ?? 0)} overdue</b>)</>}
                      {' '}· available <b className="tabular-nums">{inr(available)}</b> of {inr(creditCustomer.credit_limit)} · {creditCustomer.credit_days ?? 30} days to pay
                    </p>
                  )}

                  {payment === 'credit' ? (
                    <div>
                      <p className="text-sm text-ink/75">The whole bill goes on {creditCustomer?.name}’s account, due in {creditCustomer?.credit_days ?? 30} days. Nothing is collected now.</p>
                      {creditError && <p role="alert" className="mt-2 rounded-md bg-accent/20 px-3 py-2 text-sm font-semibold text-warn-strong">{creditError}</p>}
                    </div>
                  ) : payment === 'split' ? (
                    <div className="space-y-2">
                      {([['cash', 'Cash', Banknote], ['upi', 'UPI', Smartphone], ['card', 'Card', CreditCard]] as const).filter(([m]) => till?.payments?.[m] !== false).map(([m, label, Icon]) => (
                        <div key={m} className="rounded-lg border border-ink/15 bg-surface p-2.5">
                          <div className="flex items-center gap-2.5">
                            <label htmlFor={`split-${m}`} className="flex w-16 shrink-0 items-center gap-1.5 text-sm font-semibold"><Icon size={15} /> {label}</label>
                            <input id={`split-${m}`} inputMode="decimal" value={split[m]} disabled={submitting} placeholder="0.00"
                              onChange={e => setSplit(f => ({ ...f, [m]: e.target.value.replace(/[^\d.]/g, '') }))} className={`${INPUT} py-1.5 tabular-nums`} />
                            {splitLeft > 0 && !split[m] && (
                              <button type="button" onClick={() => setSplit(f => ({ ...f, [m]: String(splitLeft) }))}
                                className={`shrink-0 rounded-lg border border-ink/18 px-2 py-1 text-xs font-semibold hover:bg-mist ${FOCUS}`}>Rest</button>
                            )}
                          </div>
                          {m === 'cash' && parts.cash > 0 && (
                            <div className="mt-2 flex items-center gap-2.5">
                              <label htmlFor="split-tendered" className="w-16 shrink-0 text-xs text-ink/65">Received</label>
                              <input id="split-tendered" inputMode="decimal" value={split.tendered} disabled={submitting} placeholder={money(parts.cash)}
                                onChange={e => setSplit(f => ({ ...f, tendered: e.target.value.replace(/[^\d.]/g, '') }))} className={`${INPUT} py-1.5 text-sm tabular-nums`} />
                              {splitTendered !== null && splitTendered >= parts.cash && <span className="shrink-0 text-xs font-semibold text-success-strong">Change {inr(splitTendered - parts.cash)}</span>}
                            </div>
                          )}
                          {m !== 'cash' && parts[m] > 0 && (
                            <div className="mt-2 flex items-center gap-2.5">
                              <label htmlFor={`split-${m}-ref`} className="w-16 shrink-0 text-xs text-ink/65">Reference</label>
                              <input id={`split-${m}-ref`} value={m === 'upi' ? split.upiRef : split.cardRef} maxLength={60} disabled={submitting} placeholder="optional"
                                onChange={e => setSplit(f => ({ ...f, [m === 'upi' ? 'upiRef' : 'cardRef']: e.target.value }))} className={`${INPUT} py-1.5 text-sm`} />
                            </div>
                          )}
                        </div>
                      ))}
                      {creditCustomer && (
                        <div className="rounded-lg border border-ink/15 bg-surface p-2.5">
                          <div className="flex items-center gap-2.5">
                            <label htmlFor="split-account" className="flex w-16 shrink-0 items-center gap-1.5 text-sm font-semibold"><NotebookPen size={15} /> Account</label>
                            <input id="split-account" inputMode="decimal" value={split.account} disabled={submitting} placeholder="0.00"
                              onChange={e => setSplit(f => ({ ...f, account: e.target.value.replace(/[^\d.]/g, '') }))} className={`${INPUT} py-1.5 tabular-nums`} />
                            {splitLeft > 0 && !split.account && (
                              <button type="button" onClick={() => setSplit(f => ({ ...f, account: String(Math.min(splitLeft, available)) }))}
                                className={`shrink-0 rounded-lg border border-ink/18 px-2 py-1 text-xs font-semibold hover:bg-mist ${FOCUS}`}>Rest</button>
                            )}
                          </div>
                        </div>
                      )}
                      <p aria-live="polite" className={`rounded-md px-3 py-1.5 text-center text-sm font-semibold tabular-nums ${splitError ? 'bg-accent/20 text-warn-strong' : 'bg-success/12 text-success-strong'}`}>
                        {splitError || `Parts add up to ${inr(splitSum)}`}
                      </p>
                      <p className="text-xs text-ink/60">Confirm UPI and card parts only after the app or machine shows them as successful.</p>
                    </div>
                  ) : payment === 'cash' ? (
                    <div>
                      <div className="flex items-end gap-2">
                        <div className="min-w-0 flex-1">
                          <label htmlFor="tendered" className="mb-1 block text-xs font-semibold text-ink/70">Amount received ₹</label>
                          <input id="tendered" inputMode="decimal" value={tendered} disabled={submitting} placeholder={money(totals.total)}
                            onChange={e => setTendered(e.target.value.replace(/[^\d.]/g, ''))}
                            onKeyDown={e => e.key === 'Enter' && submitPayment()} className={`${INPUT} text-lg tabular-nums`} />
                        </div>
                        <div className={`w-[46%] shrink-0 rounded-lg px-3 py-2 text-right ${cashShort ? 'bg-accent/20 text-warn-strong' : 'bg-success/12 text-success-strong'}`} aria-live="polite">
                          <p className="text-[11px] font-semibold uppercase tracking-wide">{tendered === '' ? 'Change' : cashShort ? 'Balance due' : 'Change to return'}</p>
                          <p className="font-display text-lg font-extrabold tabular-nums" data-testid="change">
                            {tendered === '' ? '—' : inr(Math.abs(round2(tenderedAmount - totals.total)))}
                          </p>
                        </div>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {[...new Set([totals.total, ...[10, 50, 100, 500].map(step => Math.ceil(totals.total / step) * step)])].slice(0, 4).map(v => (
                          <button key={v} type="button" onClick={() => setTendered(String(v))} className={`rounded-lg border border-ink/18 bg-surface px-2.5 py-1 text-xs font-semibold tabular-nums hover:bg-mist ${FOCUS}`}>
                            {v === totals.total ? 'Exact' : inr(v)}
                          </button>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <div>
                      <label htmlFor="pay-ref" className="mb-1 block text-xs font-semibold text-ink/70">
                        {payment === 'upi' ? 'UPI transaction ID' : 'Card approval / reference'} <span className="font-normal text-ink/55">(optional)</span>
                      </label>
                      <input id="pay-ref" value={payRef} maxLength={60} onChange={e => setPayRef(e.target.value)} className={INPUT} disabled={submitting} />
                      <p className="mt-1.5 text-xs text-ink/65">Complete the bill only after the {payment === 'upi' ? 'UPI app' : 'card machine'} shows the payment as successful.</p>
                    </div>
                  )}

                  {approvalNeeded && (
                    <fieldset className="rounded-lg border border-accent/50 bg-warn-soft p-3">
                      <legend className="flex items-center gap-1.5 px-1 text-sm font-semibold"><ShieldCheck size={15} /> Manager approval for the discount</legend>
                      <p className="mb-2 text-xs text-warn-strong">
                        {inr(totals.discount)} off is above your {till?.discount_limit_percent}% limit ({inr(q?.discount_allowed ?? limitAmount ?? 0)}). An Owner or Store Manager signs in here to allow it.
                      </p>
                      <label htmlFor="appr-email" className="sr-only">Approver email</label>
                      <input id="appr-email" type="email" autoComplete="off" value={approver.email} disabled={submitting} placeholder="Approver email"
                        onChange={e => setApprover(a => ({ ...a, email: e.target.value }))} className={`${INPUT} mb-2 py-2 text-sm`} />
                      <label htmlFor="appr-pass" className="sr-only">Approver password</label>
                      <input id="appr-pass" type="password" autoComplete="new-password" value={approver.password} disabled={submitting} placeholder="Approver password"
                        onChange={e => setApprover(a => ({ ...a, password: e.target.value }))} className={`${INPUT} py-2 text-sm`} />
                    </fieldset>
                  )}
                </section>
              )}
            </div>

            {/* ---- Actions: always visible at the foot of the panel ---- */}
            <div className="border-t border-ink/12 bg-surface px-4 py-3">
              <button onClick={submitPayment} disabled={!canSubmit || payBlocked}
                className={`flex w-full items-center justify-center gap-2 rounded-lg bg-primary py-3 text-base font-semibold text-on-primary transition-colors hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-45 ${FOCUS}`}>
                <CheckCircle2 size={18} /> {submitting ? 'Saving bill…' : `Complete bill · ${inr(grand)}`}
              </button>
              {cart.length > 0 && (
                <button onClick={holdBill} disabled={heldBusy || shiftMissing || cannotSell || submitting} className={`mt-2 w-full ${SECONDARY_BTN} py-2`}>
                  <PauseCircle size={16} /> {heldBusy ? 'Holding…' : 'Hold bill'}
                </button>
              )}
              {(blocker || (cart.length > 0 && payBlocked)) && !submitting && (
                <p className="mt-2 text-center text-xs text-ink/60">
                  {blocker || (cashShort ? (tendered ? `Short by ${inr(round2(totals.total - tenderedAmount))}` : 'Enter the amount received')
                    : approvalMissing ? 'An Owner or Store Manager must approve the discount' : splitError || creditError)}
                </p>
              )}
              {error && <p role="alert" className="mt-2 rounded-lg border border-danger/20 bg-danger-soft px-3 py-2 text-sm text-danger-ink">{error}</p>}
            </div>
          </aside>
        </div>
      </div>

      {/* Phones and tablets: the bill is below the products, so keep the total and the way to it in reach (pr-24 keeps the button clear of the AI assistant button). */}
      {cart.length > 0 && (
        <div className="fixed inset-x-0 bottom-0 z-20 border-t border-ink/15 bg-surface/95 py-3 pl-4 pr-24 backdrop-blur lg:hidden">
          <div className="mx-auto flex max-w-[1480px] items-center justify-between gap-3">
            <div>
              <p className="text-xs text-ink/60">{totals.count} {totals.count === 1 ? 'item' : 'items'}</p>
              <p className="font-display text-xl font-extrabold tabular-nums">{inr(grand)}</p>
            </div>
            <button onClick={() => billPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })} className={PRIMARY_BTN}>
              <ArrowDown size={16} /> Review & pay
            </button>
          </div>
        </div>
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
            <div className="border-b border-ink/10 bg-success/10 px-6 py-4" role="status">
              <p className="flex items-center gap-2 font-display text-lg font-extrabold text-success-strong">
                <CheckCircle2 size={22} /> Bill generated successfully
              </p>
              <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
                <div><dt className="text-ink/60">Bill no.</dt><dd className="font-semibold tabular-nums">{completed.bill.bill_number}</dd></div>
                <div><dt className="text-ink/60">Total</dt><dd className="font-semibold tabular-nums">{inr(completed.bill.total)}</dd></div>
                <div><dt className="text-ink/60">Paid by</dt><dd className="font-semibold">{paymentSummary(completed.bill)} · {(completed.bill.balance_due ?? 0) > 0 ? `${inr(completed.bill.balance_due ?? 0)} on account, due ${completed.bill.due_date ? new Date(completed.bill.due_date + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : ''}` : 'Paid'}</dd></div>
                {completed.bill.change_due !== null && (
                  <div><dt className="text-ink/60">Change to return</dt><dd className="font-display text-lg font-extrabold tabular-nums">{inr(completed.bill.change_due)}</dd></div>
                )}
              </dl>
              <p className="mt-2 text-sm text-ink/70">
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
        <CustomerPicker canAdd={canManageCustomers} onClose={() => setPickOpen(false)}
          onPick={c => {
            setPickOpen(false);
            setCustomerNotice('');
            if (c.phone) selectCustomer(c.phone);
          }}
          onAdd={initial => { setPickOpen(false); setCustomerForm({ mode: 'add', initial }); }} />
      )}
      {customerForm && (
        <CustomerFormModal
          title={customerForm.mode === 'add' ? 'Add customer' : `Edit ${customerForm.customer.name}`}
          customer={customerForm.mode === 'edit' ? customerForm.customer : null}
          initial={customerForm.mode === 'add' ? customerForm.initial : undefined}
          endpoint={customerForm.mode === 'add' ? '/api/customers' : `/api/customers/${customerForm.customer.id}`}
          method={customerForm.mode === 'add' ? 'POST' : 'PATCH'}
          onClose={() => setCustomerForm(null)}
          onSaved={customerSaved} />
      )}
      {heldOpen && (
        <Modal title="Held bills" size="lg" onClose={() => setHeldOpen(false)}>
          <div className="px-6 py-5">
            <p className="mb-3 text-sm text-ink/65">Bills you parked while the customer stepped away. They are not sales: stock and prices are checked again when you resume.</p>
            {heldError && <p role="alert" className="mb-3 rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{heldError}</p>}
            {held === null ? <div className="h-24 animate-pulse rounded-lg bg-canvas" aria-busy="true" />
              : held.length === 0 ? (
                <div className="py-10 text-center">
                  <PauseCircle size={32} className="mx-auto text-ink/30" />
                  <p className="font-display mt-2 text-lg font-semibold">No held bills</p>
                  <p className="text-sm text-ink/60">Use “Hold bill” in the bill panel to park a bill.</p>
                </div>
              ) : (
                <ul className="divide-y divide-ink/10 rounded-lg border border-ink/12">
                  {held.map(h => (
                    <li key={h.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                      <div className="min-w-0 flex-1">
                        <p className="flex flex-wrap items-baseline gap-x-2">
                          <span className="rounded bg-ink/8 px-1.5 py-0.5 text-xs font-bold tabular-nums">HB-{String(h.id).padStart(5, '0')}</span>
                          <span className="font-semibold">{h.customer_name || 'No customer yet'}</span>
                          {h.customer_phone && <span className="text-sm text-ink/60">{formatPhone(h.customer_phone)}</span>}
                          <span className="ml-auto font-display font-extrabold tabular-nums">{inr(h.estimated_total)}</span>
                        </p>
                        <p className="mt-0.5 truncate text-sm text-ink/75">{h.lines.map(l => `${l.product.name} × ${l.quantity}`).join(', ')}</p>
                        <p className="text-xs text-ink/55">{dateTime(h.created_at)} · held by {h.held_by} · {h.item_count} item{h.item_count === 1 ? '' : 's'}{h.note ? ` · ${h.note}` : ''}</p>
                        {h.problems.length > 0 && <p className="mt-0.5 flex items-center gap-1 text-xs text-warn-strong"><AlertTriangle size={12} /> {h.problems.join('; ')}</p>}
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


/** One product in the POS grid: name, category, price (GST included), GST rate, Store quantity and stock status.
 *  Out-of-stock products cannot be added (the API refuses them too). */
function ProductCard({ p, qty, flash, onAdd }: { p: Product; qty: number; flash: boolean; onAdd: () => void }) {
  const out = p.stock != null && p.stock <= 0;
  const status = p.stock == null ? { label: 'Not counted', cls: 'bg-ink/8 text-ink/60' }
    : out ? { label: 'Out of stock', cls: 'bg-danger-soft text-danger-strong' }
    : p.stock_status === 'low' ? { label: 'Low stock', cls: 'bg-warn-soft text-warn-strong' }
    : { label: 'In stock', cls: 'bg-success/12 text-success-strong' };
  return (
    <li>
      <button onClick={onAdd} disabled={out}
        aria-label={out ? `${p.name}, out of stock` : `Add ${p.name}, ${inr(p.price)}${qty ? `, ${qty} in bill` : ''}`}
        className={`group relative flex h-[178px] w-full flex-col rounded-lg border p-3 text-left transition-colors ${FOCUS} ${
          out ? 'cursor-not-allowed border-ink/10 bg-mist opacity-70'
            : qty ? 'border-ink bg-mist' : 'border-ink/12 bg-surface hover:border-ink/40 hover:shadow-md'
        } ${flash ? 'ring-2 ring-accent' : ''}`}>
        {qty > 0 && <span className="absolute right-2 top-2 rounded-full bg-primary px-2 py-0.5 text-xs font-bold tabular-nums text-on-primary">×{qty}</span>}
        <span className="flex items-start gap-2.5 pr-7">
          <ProductThumb src={p.image_url} name={p.name} size={40} />
          <span className="min-w-0">
            <span className="line-clamp-2 font-semibold leading-snug">{p.name}</span>
            <span className="mt-0.5 block truncate text-[11px] font-medium uppercase tracking-wide text-ink/50">{p.category}</span>
          </span>
        </span>
        <span className="mt-auto block">
          <span className="flex items-baseline justify-between gap-2">
            <span className="font-display text-lg font-extrabold tabular-nums">{inr(p.price)}</span>
            <span className={`text-[11px] ${p.gst_rate != null ? 'text-ink/55' : 'font-semibold text-warn-strong'}`}>{p.gst_rate != null ? `GST ${p.gst_rate}%` : 'GST not set'}</span>
          </span>
          {/* wraps instead of cutting off ("9 pieces avail…"): the badge moves under the text on narrow cards */}
          <span className="mt-1.5 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
            <span className="min-w-0 text-xs leading-snug text-ink/65 tabular-nums">
              {p.stock == null ? 'Store stock not counted' : out ? (p.godown_available ? 'More in the Godown' : 'None in the Store') : `${unitQty(p.stock, p.unit)} available`}
            </span>
            <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${status.cls}`}>{status.label}</span>
          </span>
        </span>
      </button>
    </li>
  );
}

const NOT_RECORDED = <span className="italic text-ink/45">Not recorded</span>;

/** The selected customer's details, straight from their record (missing details say so, never a blank or a zero). */
function CustomerDetails({ customer: c }: { customer: CustomerSummary }) {
  const credit = c.credit_limit > 0;
  const rows: [string, React.ReactNode, boolean?][] = [
    ['Customer ID', `#${c.id}`],
    ['Type', credit ? 'Credit customer' : 'Regular customer'],
    ['Mobile', c.phone ? formatPhone(c.phone) : NOT_RECORDED],
    ['Email', c.email || NOT_RECORDED],
    ['Address', c.address || NOT_RECORDED, true],
    ['City', c.city || NOT_RECORDED],
    ['State', c.state || NOT_RECORDED],
    ['PIN code', c.postal_code || NOT_RECORDED],
    ['Country', c.country || NOT_RECORDED],
  ];
  return (
    <div aria-label="Customer details" className="rounded-lg border border-ink/12 bg-mist px-3.5 py-3">
      <p className="font-display text-base font-semibold">{c.name}</p>
      <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm">
        {rows.map(([label, value, wide]) => (
          <div key={label} className={wide ? 'col-span-2' : ''}>
            <dt className="text-xs text-ink/55">{label}</dt>
            <dd className="break-words font-medium">{value}</dd>
          </div>
        ))}
        {credit && (
          <div className="col-span-2">
            <dt className="text-xs text-ink/55">Credit account</dt>
            <dd className="font-medium tabular-nums">
              Owes {inr(c.outstanding ?? 0)}{(c.overdue ?? 0) > 0 && <span className="text-danger-ink"> ({inr(c.overdue ?? 0)} overdue)</span>}
              {' '}· available {inr(c.available_credit ?? 0)} of {inr(c.credit_limit)}
            </dd>
          </div>
        )}
      </dl>
      {!(c.address || c.city || c.state || c.postal_code) && (
        <p className="mt-1.5 text-xs text-ink/55">No address on record: the bill shows the name and mobile number only.</p>
      )}
    </div>
  );
}

/** Find an existing customer by name, mobile number or email (the Customers records) and use them on this bill. */
function CustomerPicker({ onPick, onClose, onAdd, canAdd }: {
  onPick: (c: CustomerSummary) => void; onClose: () => void; onAdd: (initial: Partial<CustomerForm>) => void; canAdd: boolean;
}) {
  const [q, setQ] = useState('');
  const term = useDebounced(q.trim(), 250);
  const [result, setResult] = useState<{ term: string; items: CustomerSummary[] } | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (term.length < 2) return;
    const ctrl = new AbortController();
    getJSON<{ items: CustomerSummary[]; term: string }>(`/api/billing/customers/search?q=${encodeURIComponent(term)}`, ctrl.signal)
      .then(d => { if (d) { setResult({ term, items: d.items }); setError(''); } })
      .catch(e => e.name !== 'AbortError' && setError(e.message));
    return () => ctrl.abort();
  }, [term]);
  const shown = term.length < 2 ? null : result?.term === term ? result.items : undefined;
  const digits = term.replace(/\D/g, '');
  const initial: Partial<CustomerForm> = term.includes('@') ? { email: term }
    : /^[\d\s+()-]+$/.test(term) ? { phone: digits.length === 10 ? digits : '' } : { name: term };
  return (
    <Modal title="Find a customer" onClose={onClose}>
      <div className="px-6 py-5">
        <label htmlFor="pick-q" className="mb-1.5 block text-sm font-semibold">Name, mobile number or email</label>
        <input id="pick-q" autoFocus value={q} onChange={e => setQ(e.target.value)} placeholder="At least 2 letters or digits" className={INPUT} />
        {error && <p role="alert" className="mt-3 rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
        <div className="mt-3 max-h-80 overflow-y-auto" aria-live="polite">
          {shown === null ? <p className="py-4 text-center text-sm text-ink/55">Type to search the customers.</p>
            : shown === undefined ? <p className="py-4 text-center text-sm text-ink/55">Searching…</p>
            : shown.length === 0 ? (
              <div className="py-4 text-center text-sm text-ink/60">
                <p>No customer matches “{term}”.</p>
                {canAdd && (
                  <button onClick={() => onAdd(initial)} className={`mt-2 inline-flex items-center gap-1 font-semibold text-success underline-offset-2 hover:underline ${FOCUS}`}>
                    <UserPlus size={14} /> Add a new customer
                  </button>
                )}
              </div>
            ) : (
              <ul className="divide-y divide-ink/10 rounded-lg border border-ink/12">
                {shown.map(c => (
                  <li key={c.id}>
                    <button onClick={() => onPick(c)} className={`flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-mist ${FOCUS}`}>
                      <span className="min-w-0">
                        <span className="block truncate font-semibold">{c.name} <span className="font-normal text-ink/50">#{c.id}</span></span>
                        <span className="block truncate text-xs text-ink/60">
                          {formatPhone(c.phone)}{c.email ? ` · ${c.email}` : ''}{c.city ? ` · ${c.city}` : ''}
                        </span>
                      </span>
                      <span className="shrink-0 text-xs text-ink/55">{c.visits} visit{c.visits === 1 ? '' : 's'}</span>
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
