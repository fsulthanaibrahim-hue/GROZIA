'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import Link from 'next/link';
import {
  Search, Minus, Plus, Trash2, UserCheck, UserPlus, History, RotateCcw, CheckCircle2, Banknote, CreditCard,
  Smartphone, FileClock, PackageOpen, ShoppingBasket, ReceiptText, ChevronDown, X, ArrowDown, Undo2,
} from 'lucide-react';
import {
  Bill, CustomerSummary, Product, PAYMENT_LABEL, inr, formatPhone, isValidMobile, getJSON, errorMessage, uuid4,
} from '@/lib/billing';
import {
  BillModal, BillRow, CustomerHistoryModal, DiscountInput, Modal, StatGrid, FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN,
} from '@/components/billing';
import { PhoneInput } from '@/components/phone-input';
import { Pagination } from '@/components/pagination';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { useCurrentUser } from '@/lib/user-context';
import { canPrintBills } from '@/lib/permissions';
import { hardRedirect } from '@/lib/navigation';

type CartLine = { product: Product; quantity: number; discount: string };
type Lookup =
  | { state: 'idle' }
  | { state: 'loading'; phone: string }
  | { state: 'new'; phone: string }
  | { state: 'found'; phone: string; customer: CustomerSummary; recent: Bill[] }
  | { state: 'error'; phone: string; message: string };

const round2 = (n: number) => Math.round(n * 100) / 100;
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

  const inCart = useMemo(() => new Map(cart.map(l => [l.product.id, l.quantity])), [cart]);

  const addToCart = (p: Product) => {
    setCart(c => {
      const i = c.findIndex(l => l.product.id === p.id);
      if (i === -1) return [...c, { product: p, quantity: 1, discount: '' }];
      return c.map((l, j) => (j === i ? { ...l, quantity: Math.min(9999, l.quantity + 1) } : l));
    });
    setError('');
    setFlash(p.id);
    setTimeout(() => setFlash(f => (f === p.id ? null : f)), 600);
  };

  const onSearchKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    // Only when the results shown are for what is typed now (search runs on the server after a short pause).
    if (e.key === 'Enter' && query.trim() && term === query.trim() && !cat.loading && visible[0]) {
      e.preventDefault();
      addToCart(visible[0]);
      setQuery('');
    } else if (e.key === 'Escape') {
      setQuery('');
    }
  };

  const setQty = (id: number, qty: number) =>
    setCart(c => c.map(l => (l.product.id === id ? { ...l, quantity: Math.max(1, Math.min(9999, qty || 1)) } : l)));
  const setLineDiscount = (id: number, v: string) =>
    setCart(c => c.map(l => (l.product.id === id ? { ...l, discount: v } : l)));
  const removeLine = (id: number) => {
    setCart(c => c.filter(l => l.product.id !== id));
    setMsg(String(id), '');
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

  const canSubmit =
    cart.length > 0 && !!normalized && name.trim().length > 0 && !totals.invalid && lookup.state !== 'loading' && !submitting;

  const billMsg = discountMsg.bill
    || (totals.billDiscount > totals.maxBillDiscount ? `Bill discount is more than the ${inr(totals.maxBillDiscount)} left to pay` : '');

  const blocker = cart.length === 0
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
    setPaymentOpen(true);
  };

  const tenderedAmount = toAmount(tendered);
  const cashShort = payment === 'cash' && tenderedAmount < totals.total;

  const submitPayment = async () => {
    if (!canSubmit || cashShort) return;
    const order = {
      customer_phone: normalized,
      customer_name: name.trim(),
      items: cart.map(l => ({ product_id: l.product.id, quantity: l.quantity, discount: toAmount(l.discount) })),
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
          payment_method: payment,
          client_txn_id: txnRef.current.id,
          amount_tendered: payment === 'cash' ? tenderedAmount : null,
          payment_reference: payment === 'cash' ? null : payRef.trim() || null,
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
      setCompleted({ bill: data.bill, customer: data.customer, isNew: data.new_customer });
    } catch {
      setError('Could not reach the server. Try again — retrying will not create a duplicate bill.');
    } finally {
      setSubmitting(false);
    }
  };

  const newBill = useCallback(() => {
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
            <h1 className="font-display text-3xl font-extrabold tracking-tight sm:text-4xl">Billing</h1>
          </div>
          <div className="flex flex-wrap gap-2">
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

        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_400px] xl:grid-cols-[minmax(0,1fr)_440px]">
          {/* ================= Catalogue ================= */}
          <section aria-label="Products" className={`${CARD} min-w-0 overflow-hidden`}>
            <div className="border-b border-[#17261F]/10 p-4">
              <label className="flex items-center gap-3 rounded-lg border border-[#17261F]/20 bg-[#F6F9F4] px-4 py-3 focus-within:border-[#17261F] focus-within:bg-white focus-within:ring-2 focus-within:ring-[#F2B705]">
                <Search size={20} className="shrink-0 text-[#17261F]/45" />
                <span className="sr-only">Search products</span>
                <input
                  ref={searchRef}
                  autoFocus
                  type="search"
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  onKeyDown={onSearchKey}
                  placeholder="Search by product name, category or code"
                  className="min-w-0 flex-1 bg-transparent text-base outline-none placeholder:text-[#17261F]/45"
                />
                {query && (
                  <button onClick={() => setQuery('')} aria-label="Clear search" className={`rounded p-1 text-[#17261F]/50 hover:text-[#17261F] ${FOCUS}`}>
                    <X size={16} />
                  </button>
                )}
              </label>
              {query.trim() && visible.length > 0 && (
                <p className="mt-2 text-xs text-[#17261F]/55">Press Enter to add <b>{visible[0].name}</b></p>
              )}
              {categories.length > 1 && (
                <div className="mt-3 flex gap-2 overflow-x-auto pb-1" role="group" aria-label="Filter by category">
                  {[[null, 'All', onSale] as const, ...categories.map(([c, n]) => [c, c, n] as const)].map(([value, label, n]) => {
                    const active = category === value;
                    return (
                      <button
                        key={label}
                        onClick={() => setCategory(value)}
                        aria-pressed={active}
                        className={`shrink-0 rounded-full border px-3.5 py-1.5 text-sm font-semibold transition-colors ${FOCUS} ${
                          active ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/15 bg-white text-[#17261F]/75 hover:border-[#17261F]/35'
                        }`}
                      >
                        {label} <span className="tabular-nums opacity-60">{n}</span>
                      </button>
                    );
                  })}
                </div>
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
                          <span className="text-xs font-medium uppercase tracking-wide text-[#17261F]/50">{p.category}</span>
                          <span className="mt-1 line-clamp-2 pr-8 font-semibold leading-snug">{p.name}</span>
                          <span className="mt-auto flex items-end justify-between gap-2 pt-3">
                            <span className="min-w-0">
                              <span className="font-display block text-lg font-extrabold tabular-nums">{inr(p.price)}</span>
                              <span className="block truncate text-[11px] text-[#17261F]/50">{p.gst_rate != null ? `incl. ${p.gst_rate}% GST` : 'GST not set'}</span>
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
              <label htmlFor="cust-phone" className="mb-1.5 block text-sm font-semibold">Mobile number</label>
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
                    const lineMsg = discountMsg[String(l.product.id)] || (d > gross ? `Discount is more than this item's ${inr(gross)}` : '');
                    return (
                      <li key={l.product.id} className="px-5 py-3">
                        <div className="flex items-start justify-between gap-3">
                          <div className="min-w-0">
                            <p className="truncate font-semibold">{l.product.name}</p>
                            <p className="text-xs text-[#17261F]/55 tabular-nums">{inr(l.product.price)} each</p>
                          </div>
                          <p className="shrink-0 font-semibold tabular-nums">{inr(Math.max(0, gross - d))}</p>
                        </div>
                        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                          <div className="flex items-center rounded-lg border border-[#17261F]/20">
                            <button aria-label={`Decrease ${l.product.name}`} onClick={() => setQty(l.product.id, l.quantity - 1)} className={`p-1.5 hover:bg-[#EAEFE7] ${FOCUS}`}><Minus size={14} /></button>
                            <input
                              aria-label={`Quantity of ${l.product.name}`}
                              inputMode="numeric"
                              value={l.quantity}
                              onChange={e => setQty(l.product.id, parseInt(e.target.value.replace(/\D/g, ''), 10))}
                              className="w-10 bg-transparent py-1 text-center text-sm font-semibold tabular-nums outline-none"
                            />
                            <button aria-label={`Increase ${l.product.name}`} onClick={() => setQty(l.product.id, l.quantity + 1)} className={`p-1.5 hover:bg-[#EAEFE7] ${FOCUS}`}><Plus size={14} /></button>
                          </div>
                          <label className="flex items-center gap-1.5 text-xs text-[#17261F]/60">
                            Discount ₹
                            <DiscountInput
                              aria-label={`Discount on ${l.product.name}`}
                              aria-describedby={lineMsg ? `disc-msg-${l.product.id}` : undefined}
                              value={l.discount}
                              onChange={v => setLineDiscount(l.product.id, v)}
                              onMessage={m => setMsg(String(l.product.id), m)}
                              invalid={!!lineMsg}
                              className="w-16 text-sm"
                            />
                          </label>
                          <button aria-label={`Remove ${l.product.name}`} onClick={() => removeLine(l.product.id)} className={`rounded p-1.5 text-[#17261F]/45 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}>
                            <Trash2 size={16} />
                          </button>
                        </div>
                        {lineMsg && <p id={`disc-msg-${l.product.id}`} role="alert" className="mt-1 text-right text-xs font-medium text-[#9E2414]">{lineMsg}</p>}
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

                <button
                  onClick={openPayment}
                  disabled={!canSubmit}
                  className={`mt-4 w-full rounded-lg bg-[#17261F] py-3.5 text-lg font-semibold text-[#EAEFE7] transition-colors hover:bg-[#25392F] disabled:cursor-not-allowed disabled:opacity-45 ${FOCUS}`}
                >
                  Collect payment · {inr(totals.total)}
                </button>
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
              <button onClick={submitPayment} disabled={submitting || cashShort} className={`flex-[2] ${PRIMARY_BTN}`}>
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
              <div className="grid grid-cols-3 gap-2">
                {([['cash', Banknote], ['card', CreditCard], ['upi', Smartphone]] as const).map(([m, Icon]) => (
                  <label key={m} className={`flex cursor-pointer flex-col items-center gap-1 rounded-lg border py-3 text-sm font-semibold has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-[#17261F] ${payment === m ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/25 hover:bg-[#F6F9F4]'}`}>
                    <input type="radio" name="payment" value={m} checked={payment === m} onChange={() => setPayment(m)} className="sr-only" disabled={submitting} />
                    <Icon size={20} /> {PAYMENT_LABEL[m]}
                  </label>
                ))}
              </div>
            </fieldset>

            {payment === 'cash' ? (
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
                <div><dt className="text-[#17261F]/60">Paid by</dt><dd className="font-semibold">{PAYMENT_LABEL[completed.bill.payment_method]} · Paid</dd></div>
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
      {historyFor !== null && <CustomerHistoryModal customerId={historyFor} onClose={() => setHistoryFor(null)} />}
    </div>
  );
}
