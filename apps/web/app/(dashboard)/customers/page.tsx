'use client';

import { useState, useEffect, useMemo } from 'react';
import { useRouter } from 'next/navigation';
import { Users, Search, Plus, X, CreditCard, History } from 'lucide-react';
import { CustomerSummary, inr, dateTime, formatPhone, normalizePhone, getJSON, errorMessage } from '@/lib/billing';
import { CustomerHistoryModal } from '@/components/billing';
import { useCurrentUser } from '@/lib/user-context';

const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';

type Tab = 'history' | 'credit';

export default function CustomersPage() {
  const [tab, setTab] = useState<Tab>('history');
  const tabs: { key: Tab; label: string; icon: typeof History }[] = [
    { key: 'history', label: 'Purchase history', icon: History },
    { key: 'credit', label: 'Credit accounts', icon: CreditCard },
  ];

  return (
    <div
      className="min-h-screen bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12"
      style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800&family=Figtree:wght@400;500;600&display=swap');
        .font-display { font-family: 'Bricolage Grotesque', 'Figtree', system-ui, sans-serif; }
        @keyframes modal-in { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
        .modal-in { animation: modal-in 160ms ease-out; }
        @media (prefers-reduced-motion: reduce) { .modal-in { animation: none; } }
      `}</style>

      <div className="mx-auto max-w-5xl">
        <div role="tablist" aria-label="Customer views" className="mb-6 inline-flex rounded-lg border border-[#17261F]/15 bg-white p-1 print:hidden">
          {tabs.map(({ key, label, icon: Icon }) => (
            <button
              key={key}
              role="tab"
              aria-selected={tab === key}
              onClick={() => setTab(key)}
              className={`flex items-center gap-2 rounded-md px-4 py-2 text-sm font-semibold transition-colors ${FOCUS} ${
                tab === key ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-[#F6F9F4]'
              }`}
            >
              <Icon size={16} /> {label}
            </button>
          ))}
        </div>
        {tab === 'history' ? <PurchaseHistory /> : <CreditAccounts />}
      </div>
    </div>
  );
}

/** Every customer who has been billed, searchable by phone number or name. */
function PurchaseHistory() {
  const [search, setSearch] = useState('');
  const [rows, setRows] = useState<CustomerSummary[] | null>(null);
  const [error, setError] = useState('');
  const [openId, setOpenId] = useState<number | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      getJSON<CustomerSummary[]>(`/api/customers/directory?search=${encodeURIComponent(search.trim())}`, ctrl.signal)
        .then(r => {
          if (!r) return;
          setRows(r);
          setError('');
          // A full phone number that matches exactly one customer opens their history straight away.
          const exact = normalizePhone(search);
          if (exact && r.length === 1 && r[0].phone === exact) setOpenId(r[0].id);
        })
        .catch(e => e.name !== 'AbortError' && setError(e.message));
    }, search ? 200 : 0);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [search]);

  return (
    <>
      <header className="mb-6">
        <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight sm:text-5xl">
          <Users className="h-9 w-9 text-[#17261F]/40" strokeWidth={1.75} />
          Customers
        </h1>
        <p className="mt-2 text-[#17261F]/65">
          {rows === null
            ? 'Loading customers…'
            : search
              ? `${rows.length} ${rows.length === 1 ? 'match' : 'matches'}`
              : `${rows.length} ${rows.length === 1 ? 'customer' : 'customers'} billed at the till`}
        </p>
      </header>

      <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
        <label className="flex items-center gap-3 border-b border-[#17261F]/15 px-4 py-3 focus-within:bg-[#F6F9F4]">
          <Search size={18} className="text-[#17261F]/45" />
          <span className="sr-only">Search customers by phone number or name</span>
          <input
            autoFocus
            type="search"
            value={search}
            onChange={e => setSearch(e.target.value)}
            placeholder="Search by phone number or name"
            className="w-full bg-transparent text-base outline-none placeholder:text-[#17261F]/45"
          />
        </label>

        {error && <p role="alert" className="m-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

        {rows && rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left">
              <thead>
                <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                  <th className="px-4 py-3 font-medium">Customer</th>
                  <th className="px-4 py-3 font-medium">Phone</th>
                  <th className="px-4 py-3 text-right font-medium">Visits</th>
                  <th className="px-4 py-3 text-right font-medium">Total spent</th>
                  <th className="px-4 py-3 text-right font-medium">Last visit</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(c => (
                  <tr
                    key={c.id}
                    onClick={() => setOpenId(c.id)}
                    className="cursor-pointer border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]"
                  >
                    <td className="px-4 py-3.5">
                      <button onClick={() => setOpenId(c.id)} className={`text-left font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
                        {c.name}
                      </button>
                    </td>
                    <td className="px-4 py-3.5 tabular-nums">{formatPhone(c.phone)}</td>
                    <td className="px-4 py-3.5 text-right tabular-nums">{c.visits}</td>
                    <td className="font-display px-4 py-3.5 text-right text-base font-extrabold tabular-nums">{inr(c.total_spent)}</td>
                    <td className="px-4 py-3.5 text-right text-sm tabular-nums text-[#17261F]/70">{dateTime(c.last_visit)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {rows && rows.length === 0 && (
          <div className="px-4 py-14 text-center">
            <p className="font-display text-xl font-semibold">{search ? `No customer matches “${search}”` : 'No customers yet'}</p>
            <p className="mt-1 text-sm text-[#17261F]/60">
              {search ? 'Check the number, or search with fewer digits.' : 'Customers are saved automatically when a bill is completed.'}
            </p>
          </div>
        )}
      </div>

      {openId !== null && <CustomerHistoryModal customerId={openId} onClose={() => setOpenId(null)} />}
    </>
  );
}

/** Customers who buy on credit (the original Customers page). */
function CreditAccounts() {
  const user = useCurrentUser();
  const readOnly = user?.role === 'Cashier';
  const router = useRouter();
  const [customers, setCustomers] = useState<any[]>([]);
  const [formError, setFormError] = useState('');
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [query, setQuery] = useState('');
  const [name, setName] = useState('');
  const [creditLimit, setCreditLimit] = useState('');
  const [phone, setPhone] = useState('');

  // One call on load. Authentication is already checked by the dashboard layout,
  // and the API itself returns 401/403 if the session or page assignment is missing.
  useEffect(() => {
    fetchCustomers();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const fetchCustomers = async () => {
    try {
      const res = await fetch('/api/customers', {
        cache: 'no-store',
        credentials: 'include',
      });
      if (res.ok) setCustomers(await res.json());
      else if (res.status === 401) window.location.href = '/login';
      else if (res.status === 403) router.replace('/403');
    } catch (error) {
      console.error(error);
    }
  };

  const openModal = () => {
    setFormError('');
    setIsModalOpen(true);
  };

  const closeModal = () => {
    setIsModalOpen(false);
    setFormError('');
    setName('');
    setCreditLimit('');
    setPhone('');
  };

  const handleAddCustomer = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');

    const limit = parseFloat(creditLimit);
    if (!Number.isFinite(limit) || limit <= 0) {
      setFormError('Credit limit must be a positive number.');
      return;
    }
    const cleanPhone = phone.trim() ? normalizePhone(phone) : null;
    if (phone.trim() && !cleanPhone) {
      setFormError('Enter a valid 10-digit mobile number, or leave it blank.');
      return;
    }

    setIsLoading(true);
    try {
      const res = await fetch('/api/customers', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ name: name.trim(), credit_limit: limit, phone: cleanPhone }),
      });
      if (res.ok) {
        closeModal();
        await fetchCustomers();
      } else if (res.status === 409) {
        setFormError(await errorMessage(res, 'A customer with this phone number already exists.'));
      } else if (res.status === 422) {
        setFormError('Please enter a valid name and a positive credit limit.');
      } else if (res.status === 403) {
        setFormError('You do not have permission to add customers.');
      } else {
        setFormError('Could not save the customer. Try again.');
      }
    } catch (error) {
      console.error(error);
      setFormError('Could not save the customer. Try again.');
    } finally {
      setIsLoading(false);
    }
  };

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return customers;
    return customers.filter((c: any) => c.name.toLowerCase().includes(q));
  }, [customers, query]);

  return (
    <>
      <div>
        <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight sm:text-5xl">
              <Users className="h-9 w-9 text-[#17261F]/40" strokeWidth={1.75} />
              Credit customers
            </h1>
            <p className="mt-2 text-[#17261F]/65">
              {customers.length === 0
                ? 'Customers who buy on credit will be listed here.'
                : `${customers.length} ${customers.length === 1 ? 'customer' : 'customers'} buying on credit`}
            </p>
          </div>
          {!readOnly && <button
            onClick={openModal}
            className={`flex items-center gap-2 rounded-md bg-[#17261F] px-5 py-2.5 font-semibold text-[#EAEFE7] transition-colors hover:bg-[#25392F] ${FOCUS}`}
          >
            <Plus size={18} strokeWidth={2.5} /> Add customer
          </button>}
        </header>

        <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
          <label className="flex items-center gap-3 border-b border-[#17261F]/15 px-4 py-3 focus-within:bg-[#F6F9F4]">
            <Search size={18} className="text-[#17261F]/45" />
            <span className="sr-only">Search customers</span>
            <input
              type="text"
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder="Search by name"
              className="w-full bg-transparent text-sm outline-none placeholder:text-[#17261F]/45"
            />
          </label>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[420px] text-left">
              <thead>
                <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                  <th className="px-4 py-3 font-medium">Customer</th>
                  <th className="px-4 py-3 font-medium">Phone</th>
                  <th className="px-4 py-3 text-right font-medium">Credit limit</th>
                  <th className="px-4 py-3 text-right font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((c: any) => (
                  <tr key={c.id} className="border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]">
                    <td className="px-4 py-3.5 font-semibold">{c.name}</td>
                    <td className="px-4 py-3.5 tabular-nums">{formatPhone(c.phone ?? null)}</td>
                    <td className="font-display px-4 py-3.5 text-right text-base font-extrabold tabular-nums">
                      ₹{Number(c.credit_limit).toLocaleString('en-IN')}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <span className="rounded bg-[#3E8E5A]/12 px-2.5 py-1 text-xs font-semibold text-[#25673D]">
                        Active
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {visible.length === 0 && (
            <div className="px-4 py-14 text-center">
              {customers.length === 0 ? (
                <>
                  <p className="font-display text-xl font-semibold">No credit customers yet</p>
                  <p className="mt-1 text-sm text-[#17261F]/60">Add a customer and set how much they can owe you.</p>
                  {!readOnly && <button
                    onClick={openModal}
                    className={`mt-5 rounded-md bg-[#17261F] px-4 py-2 text-sm font-semibold text-[#EAEFE7] ${FOCUS}`}
                  >
                    Add customer
                  </button>}
                </>
              ) : (
                <>
                  <p className="font-display text-xl font-semibold">Nobody named "{query}"</p>
                  <p className="mt-1 text-sm text-[#17261F]/60">Check the spelling or try a shorter name.</p>
                </>
              )}
            </div>
          )}
        </div>
      </div>

      {isModalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#17261F]/55 p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="add-customer-title"
        >
          <div className="modal-in w-full max-w-md overflow-hidden rounded-lg bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#17261F]/15 px-6 py-5">
              <h2 id="add-customer-title" className="font-display text-2xl font-extrabold">
                Add customer
              </h2>
              <button
                onClick={closeModal}
                aria-label="Close"
                className={`rounded p-1 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}
              >
                <X size={22} />
              </button>
            </div>

            <form onSubmit={handleAddCustomer} className="space-y-5 p-6">
              <div>
                <label htmlFor="cu-name" className="mb-1.5 block text-sm font-semibold">Customer name</label>
                <input
                  id="cu-name"
                  required
                  type="text"
                  value={name}
                  onChange={e => setName(e.target.value)}
                  className="w-full rounded-md border border-[#17261F]/25 px-3.5 py-2.5 outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705]"
                />
              </div>
              <div>
                <label htmlFor="cu-phone" className="mb-1.5 block text-sm font-semibold">
                  Mobile number <span className="font-normal text-[#17261F]/55">(optional)</span>
                </label>
                <input
                  id="cu-phone"
                  type="tel"
                  inputMode="numeric"
                  value={phone}
                  onChange={e => setPhone(e.target.value)}
                  placeholder="98765 43210"
                  className="w-full rounded-md border border-[#17261F]/25 px-3.5 py-2.5 tabular-nums outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705]"
                />
              </div>
              <div>
                <label htmlFor="cu-limit" className="mb-1.5 block text-sm font-semibold">Credit limit (₹)</label>
                <input
                  id="cu-limit"
                  required
                  type="number"
                  min="1"
                  step="any"
                  value={creditLimit}
                  onChange={e => setCreditLimit(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === '-' || e.key === '+' || e.key === 'e' || e.key === 'E') e.preventDefault();
                  }}
                  className="w-full rounded-md border border-[#17261F]/25 px-3.5 py-2.5 tabular-nums outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705]"
                />
              </div>

              {formError && (
                <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
                  {formError}
                </p>
              )}

              <button
                disabled={isLoading}
                type="submit"
                className={`w-full rounded-md bg-[#17261F] py-3 font-semibold text-[#EAEFE7] transition-colors hover:bg-[#25392F] disabled:opacity-60 ${FOCUS}`}
              >
                {isLoading ? 'Saving…' : 'Save customer'}
              </button>
            </form>
          </div>
        </div>
      )}
    </>
  );
}
