'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ShoppingCart, Search, Minus, Plus, Trash2, UserCheck, UserPlus, History, RotateCcw, Phone } from 'lucide-react';
import {
  Bill, CustomerSummary, Product, PAYMENT_LABEL, inr, dateTime, formatPhone, normalizePhone, getJSON, errorMessage,
} from '@/lib/billing';
import { BillModal, BillRow, CustomerHistoryModal, StatGrid, FOCUS, INPUT } from '@/components/billing';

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

export default function BillingPage() {
  // Products
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<Product[]>([]);
  const [highlight, setHighlight] = useState(0);
  const searchRef = useRef<HTMLInputElement>(null);

  // Cart
  const [cart, setCart] = useState<CartLine[]>([]);
  const [billDiscount, setBillDiscount] = useState('');
  const [payment, setPayment] = useState<Bill['payment_method']>('cash');

  // Customer
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [nameFromLookup, setNameFromLookup] = useState(false);
  const [lookupResult, setLookupResult] = useState<Extract<Lookup, { state: 'found' | 'new' | 'error' }> | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);

  // Checkout
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [completed, setCompleted] = useState<{ bill: Bill; customer: CustomerSummary; isNew: boolean } | null>(null);
  const [receipt, setReceipt] = useState<Bill | null>(null);
  const [historyFor, setHistoryFor] = useState<number | null>(null);

  // --- Product search (debounced) ---
  useEffect(() => {
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      getJSON<Product[]>(`/api/billing/products?q=${encodeURIComponent(query.trim())}`, ctrl.signal)
        .then(r => {
          if (r) {
            setResults(r);
            setHighlight(0);
          }
        })
        .catch(e => e.name !== 'AbortError' && setError(e.message));
    }, query ? 150 : 0);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [query]);

  const addToCart = (p: Product) => {
    setCart(c => {
      const i = c.findIndex(l => l.product.id === p.id);
      if (i === -1) return [...c, { product: p, quantity: 1, discount: '' }];
      return c.map((l, j) => (j === i ? { ...l, quantity: Math.min(9999, l.quantity + 1) } : l));
    });
    setQuery('');
    setError('');
    searchRef.current?.focus();
  };

  const onSearchKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!query) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setHighlight(h => Math.min(h + 1, results.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setHighlight(h => Math.max(h - 1, 0));
    } else if (e.key === 'Enter' && results[highlight]) {
      e.preventDefault();
      addToCart(results[highlight]);
    } else if (e.key === 'Escape') {
      setQuery('');
    }
  };

  const setQty = (id: number, qty: number) =>
    setCart(c => c.map(l => (l.product.id === id ? { ...l, quantity: Math.max(1, Math.min(9999, qty || 1)) } : l)));
  const setLineDiscount = (id: number, v: string) =>
    setCart(c => c.map(l => (l.product.id === id ? { ...l, discount: v } : l)));
  const removeLine = (id: number) => setCart(c => c.filter(l => l.product.id !== id));

  // --- Totals (display only; the server recomputes from product prices) ---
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
      discount: round2(lineDisc + bd),
      total: round2(Math.max(0, subtotal - lineDisc - bd)),
      count,
      invalid,
    };
  }, [cart, billDiscount]);

  // --- Phone lookup: runs as soon as a full mobile number is typed ---
  const normalized = normalizePhone(phone);
  // Idle/loading are derived from the typed number; only fetched results are stored.
  const lookup: Lookup = !normalized
    ? { state: 'idle' }
    : lookupResult && lookupResult.phone === normalized
      ? lookupResult
      : { state: 'loading', phone: normalized };

  const onPhoneChange = (value: string) => {
    const next = value.replace(/[^\d+\s-]/g, '');
    // A different number means a different customer: drop the auto-filled name.
    if (nameFromLookup && normalizePhone(next) !== normalized) {
      setName('');
      setNameFromLookup(false);
    }
    setPhone(next);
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

  const blocker = cart.length === 0
    ? 'Add products to the bill'
    : !normalized
      ? 'Enter the customer’s 10-digit mobile number'
      : !name.trim()
        ? 'Enter the customer’s name'
        : totals.invalid
          ? 'A discount is larger than the amount'
          : '';

  const completeBill = async () => {
    if (!canSubmit) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await fetch('/api/billing/checkout', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          customer_phone: normalized,
          customer_name: name.trim(),
          items: cart.map(l => ({ product_id: l.product.id, quantity: l.quantity, discount: toAmount(l.discount) })),
          bill_discount: toAmount(billDiscount),
          payment_method: payment,
        }),
      });
      if (res.status === 401) {
        window.location.href = '/login';
        return;
      }
      if (!res.ok) {
        setError(await errorMessage(res, 'Could not complete the bill. Try again.'));
        return;
      }
      const data = await res.json();
      setCompleted({ bill: data.bill, customer: data.customer, isNew: data.new_customer });
    } catch {
      setError('Could not reach the server. The bill was not saved.');
    } finally {
      setSubmitting(false);
    }
  };

  const newBill = useCallback(() => {
    setCompleted(null);
    setCart([]);
    setBillDiscount('');
    setPayment('cash');
    setPhone('');
    setName('');
    setNameFromLookup(false);
    setLookupResult(null);
    setError('');
    setQuery('');
    setTimeout(() => searchRef.current?.focus(), 0);
  }, []);

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-6 text-[#17261F] sm:px-8 sm:py-8" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-7xl">
        <header className="mb-6 flex flex-wrap items-end justify-between gap-4 print:hidden">
          <div>
            <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight">
              <ShoppingCart className="h-8 w-8 text-[#17261F]/40" strokeWidth={1.75} />
              Billing
            </h1>
            <p className="mt-1 text-[#17261F]/65">Scan or search products, then take the customer’s mobile number.</p>
          </div>
          {(cart.length > 0 || phone) && (
            <button onClick={newBill} className={`flex items-center gap-2 rounded-md border border-[#17261F]/25 bg-white px-4 py-2 text-sm font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>
              <RotateCcw size={16} /> Clear bill
            </button>
          )}
        </header>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_400px] print:hidden">
          {/* ---------- Left: products & cart ---------- */}
          <section className="min-w-0 space-y-4">
            <div className="relative">
              <label className="flex items-center gap-3 rounded-lg border border-[#17261F]/15 bg-white px-4 py-3 focus-within:ring-2 focus-within:ring-[#F2B705]">
                <Search size={20} className="text-[#17261F]/45" />
                <span className="sr-only">Search products</span>
                <input
                  ref={searchRef}
                  autoFocus
                  value={query}
                  onChange={e => setQuery(e.target.value)}
                  onKeyDown={onSearchKey}
                  placeholder="Product name, category or code — Enter to add"
                  className="w-full bg-transparent text-base outline-none placeholder:text-[#17261F]/45"
                  role="combobox"
                  aria-expanded={!!query && results.length > 0}
                  aria-controls="product-results"
                />
              </label>
              {query && (
                <ul id="product-results" role="listbox" className="absolute z-20 mt-1 max-h-80 w-full overflow-y-auto rounded-lg border border-[#17261F]/15 bg-white shadow-lg">
                  {results.length === 0 && <li className="px-4 py-3 text-sm text-[#17261F]/60">No product matches “{query}”.</li>}
                  {results.map((p, i) => (
                    <li key={p.id} role="option" aria-selected={i === highlight}>
                      <button
                        onMouseDown={e => e.preventDefault()}
                        onClick={() => addToCart(p)}
                        onMouseEnter={() => setHighlight(i)}
                        className={`flex w-full items-center justify-between gap-4 px-4 py-2.5 text-left ${i === highlight ? 'bg-[#F2B705]/20' : ''}`}
                      >
                        <span className="min-w-0">
                          <span className="block truncate font-semibold">{p.name}</span>
                          <span className="text-xs text-[#17261F]/60">#{p.id} · {p.category}</span>
                        </span>
                        <span className="font-semibold tabular-nums">{inr(p.price)}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
              {cart.length === 0 ? (
                <div className="px-4 py-12 text-center">
                  <p className="font-display text-xl font-semibold">No items yet</p>
                  <p className="mt-1 text-sm text-[#17261F]/60">Search above or pick a product below to start the bill.</p>
                  {!query && results.length > 0 && (
                    <div className="mx-auto mt-5 flex max-w-2xl flex-wrap justify-center gap-2">
                      {results.slice(0, 12).map(p => (
                        <button key={p.id} onClick={() => addToCart(p)} className={`rounded-md border border-[#17261F]/20 px-3 py-1.5 text-sm hover:bg-[#F6F9F4] ${FOCUS}`}>
                          {p.name} <span className="text-[#17261F]/55 tabular-nums">{inr(p.price)}</span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[620px] text-left">
                    <thead>
                      <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                        <th className="px-4 py-3 font-medium">Item</th>
                        <th className="px-2 py-3 text-right font-medium">Rate</th>
                        <th className="px-2 py-3 text-center font-medium">Qty</th>
                        <th className="px-2 py-3 text-right font-medium">Discount ₹</th>
                        <th className="px-4 py-3 text-right font-medium">Amount</th>
                        <th className="w-10" />
                      </tr>
                    </thead>
                    <tbody>
                      {cart.map(l => {
                        const gross = round2(l.product.price * l.quantity);
                        const d = toAmount(l.discount);
                        return (
                          <tr key={l.product.id} className="border-b border-[#17261F]/10 last:border-b-0">
                            <td className="px-4 py-2.5">
                              <p className="font-semibold">{l.product.name}</p>
                              <p className="text-xs text-[#17261F]/55">{l.product.category}</p>
                            </td>
                            <td className="px-2 py-2.5 text-right tabular-nums">{inr(l.product.price)}</td>
                            <td className="px-2 py-2.5">
                              <div className="mx-auto flex w-max items-center rounded-md border border-[#17261F]/25">
                                <button aria-label={`Decrease ${l.product.name}`} onClick={() => setQty(l.product.id, l.quantity - 1)} className={`p-1.5 hover:bg-[#EAEFE7] ${FOCUS}`}><Minus size={14} /></button>
                                <input
                                  aria-label={`Quantity of ${l.product.name}`}
                                  inputMode="numeric"
                                  value={l.quantity}
                                  onChange={e => setQty(l.product.id, parseInt(e.target.value.replace(/\D/g, ''), 10))}
                                  className="w-12 bg-transparent text-center tabular-nums outline-none"
                                />
                                <button aria-label={`Increase ${l.product.name}`} onClick={() => setQty(l.product.id, l.quantity + 1)} className={`p-1.5 hover:bg-[#EAEFE7] ${FOCUS}`}><Plus size={14} /></button>
                              </div>
                            </td>
                            <td className="px-2 py-2.5 text-right">
                              <input
                                aria-label={`Discount on ${l.product.name}`}
                                inputMode="decimal"
                                value={l.discount}
                                onChange={e => setLineDiscount(l.product.id, e.target.value.replace(/[^\d.]/g, ''))}
                                placeholder="0"
                                className={`w-20 rounded-md border px-2 py-1 text-right tabular-nums outline-none focus:ring-2 focus:ring-[#F2B705] ${d > gross ? 'border-red-500' : 'border-[#17261F]/25'}`}
                              />
                            </td>
                            <td className="px-4 py-2.5 text-right font-semibold tabular-nums">{inr(Math.max(0, gross - d))}</td>
                            <td className="pr-3">
                              <button aria-label={`Remove ${l.product.name}`} onClick={() => removeLine(l.product.id)} className={`rounded p-1.5 text-[#17261F]/50 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}>
                                <Trash2 size={16} />
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </section>

          {/* ---------- Right: customer & checkout ---------- */}
          <aside className="space-y-4">
            <section className="rounded-lg border border-[#17261F]/15 bg-white p-5">
              <h2 className="font-display mb-3 text-lg font-semibold">Customer</h2>
              <label htmlFor="cust-phone" className="mb-1.5 block text-sm font-semibold">Mobile number</label>
              <div className="relative">
                <Phone size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#17261F]/45" />
                <input
                  id="cust-phone"
                  type="tel"
                  inputMode="numeric"
                  autoComplete="off"
                  maxLength={16}
                  value={phone}
                  onChange={e => onPhoneChange(e.target.value)}
                  placeholder="98765 43210"
                  className={`${INPUT} pl-9 text-lg tabular-nums tracking-wide`}
                />
              </div>
              <p className="mt-1.5 min-h-5 text-xs" aria-live="polite">
                {lookup.state === 'loading' && <span className="text-[#17261F]/60">Searching customers…</span>}
                {lookup.state === 'error' && <span className="text-red-700">{lookup.message}</span>}
                {lookup.state === 'idle' && phone.replace(/\D/g, '').length >= 10 && !normalized && (
                  <span className="text-red-700">Not a valid mobile number.</span>
                )}
              </p>

              {lookup.state === 'found' && (
                <div className="mb-3 flex items-center gap-2 rounded-md bg-[#3E8E5A]/12 px-3 py-2 text-sm font-semibold text-[#25673D]">
                  <UserCheck size={16} /> Returning customer
                </div>
              )}
              {lookup.state === 'new' && (
                <div className="mb-3 flex items-center gap-2 rounded-md bg-[#F2B705]/25 px-3 py-2 text-sm font-semibold text-[#5C4500]">
                  <UserPlus size={16} /> New customer — enter their name to save
                </div>
              )}

              <label htmlFor="cust-name" className="mb-1.5 block text-sm font-semibold">Customer name</label>
              <input
                id="cust-name"
                ref={nameRef}
                value={name}
                maxLength={200}
                onChange={e => {
                  setName(e.target.value);
                  setNameFromLookup(false);
                }}
                onKeyDown={e => e.key === 'Enter' && completeBill()}
                placeholder={lookup.state === 'found' ? '' : 'Full name'}
                className={INPUT}
              />
              {lookup.state === 'found' && name.trim() && name.trim() !== lookup.customer.name && (
                <p className="mt-1.5 text-xs text-[#5C4500]">The saved name will be updated to “{name.trim()}”.</p>
              )}

              {lookup.state === 'found' && (
                <div className="mt-4 space-y-3">
                  <StatGrid customer={lookup.customer} />
                  {lookup.recent.length > 0 && (
                    <div>
                      <div className="mb-1.5 flex items-center justify-between">
                        <h3 className="text-sm font-semibold text-[#17261F]/70">Recent bills</h3>
                        <button onClick={() => setHistoryFor(lookup.customer.id)} className={`flex items-center gap-1 text-sm font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
                          <History size={14} /> Full history
                        </button>
                      </div>
                      <ul className="max-h-72 overflow-y-auto rounded-lg border border-[#17261F]/15">
                        {lookup.recent.map(b => <BillRow key={b.id} bill={b} onOpen={setReceipt} />)}
                      </ul>
                    </div>
                  )}
                </div>
              )}
            </section>

            <section className="rounded-lg border border-[#17261F]/15 bg-white p-5">
              <dl className="grid grid-cols-[1fr_auto] gap-y-2 tabular-nums">
                <dt className="text-[#17261F]/65">Items</dt>
                <dd className="text-right">{totals.count}</dd>
                <dt className="text-[#17261F]/65">Subtotal</dt>
                <dd className="text-right">{inr(totals.subtotal)}</dd>
                <dt className="self-center text-[#17261F]/65"><label htmlFor="bill-disc">Bill discount ₹</label></dt>
                <dd className="text-right">
                  <input
                    id="bill-disc"
                    inputMode="decimal"
                    value={billDiscount}
                    onChange={e => setBillDiscount(e.target.value.replace(/[^\d.]/g, ''))}
                    placeholder="0"
                    className="w-24 rounded-md border border-[#17261F]/25 px-2 py-1 text-right outline-none focus:ring-2 focus:ring-[#F2B705]"
                  />
                </dd>
                {totals.discount > 0 && (
                  <>
                    <dt className="text-[#17261F]/65">Total discount</dt>
                    <dd className="text-right text-[#25673D]">−{inr(totals.discount)}</dd>
                  </>
                )}
                <dt className="font-display mt-1 border-t border-[#17261F]/15 pt-3 text-2xl font-extrabold">Total</dt>
                <dd className="font-display mt-1 border-t border-[#17261F]/15 pt-3 text-right text-2xl font-extrabold">{inr(totals.total)}</dd>
              </dl>

              <fieldset className="mt-4">
                <legend className="mb-1.5 text-sm font-semibold">Payment</legend>
                <div className="grid grid-cols-3 gap-2">
                  {(Object.keys(PAYMENT_LABEL) as Bill['payment_method'][]).map(m => (
                    <label key={m} className={`cursor-pointer rounded-md border py-2 text-center text-sm font-semibold has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-[#17261F] ${payment === m ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/25 hover:bg-[#F6F9F4]'}`}>
                      <input type="radio" name="payment" value={m} checked={payment === m} onChange={() => setPayment(m)} className="sr-only" />
                      {PAYMENT_LABEL[m]}
                    </label>
                  ))}
                </div>
              </fieldset>

              {error && <p role="alert" className="mt-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

              <button
                onClick={completeBill}
                disabled={!canSubmit}
                className={`mt-4 w-full rounded-md bg-[#17261F] py-3.5 text-lg font-semibold text-[#EAEFE7] transition-colors hover:bg-[#25392F] disabled:cursor-not-allowed disabled:opacity-50 ${FOCUS}`}
              >
                {submitting ? 'Saving bill…' : `Complete bill · ${inr(totals.total)}`}
              </button>
              {blocker && <p className="mt-2 text-center text-xs text-[#17261F]/60">{blocker}</p>}
            </section>
          </aside>
        </div>
      </div>

      {completed && (
        <BillModal
          bill={completed.bill}
          onClose={newBill}
          extraActions={
            <button autoFocus onClick={newBill} className={`flex-1 rounded-md bg-[#17261F] py-2.5 font-semibold text-[#EAEFE7] hover:bg-[#25392F] ${FOCUS}`}>
              Next customer
            </button>
          }
        />
      )}
      {completed && (
        <div className="pointer-events-none fixed inset-x-0 top-4 z-[60] flex justify-center px-4 print:hidden" aria-live="polite">
          <p className="rounded-md bg-[#25673D] px-4 py-2 text-sm font-semibold text-white shadow-lg">
            {completed.isNew
              ? `Saved new customer ${completed.customer.name} (${formatPhone(completed.customer.phone)})`
              : `Added to ${completed.customer.name}’s history · visit ${completed.customer.visits}`}
            {' · '}{dateTime(completed.bill.created_at)}
          </p>
        </div>
      )}
      {receipt && <BillModal bill={receipt} onClose={() => setReceipt(null)} />}
      {historyFor !== null && <CustomerHistoryModal customerId={historyFor} onClose={() => setHistoryFor(null)} />}
    </div>
  );
}
