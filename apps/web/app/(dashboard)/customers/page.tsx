'use client';

import { useState, useEffect } from 'react';
import { Users, Search, Plus, CreditCard, History, Pencil, Trash2, Contact, Mail, MapPin } from 'lucide-react';
import { inr, dateTime, dateOnly, formatPhone, normalizePhone, errorMessage, getJSON } from '@/lib/billing';
import { Modal, PRIMARY_BTN, SECONDARY_BTN, PaymentStatusBadge, type PayStatus } from '@/components/billing';
import { CustomerFormModal, CustomerProfileModal } from '@/components/customers';
import type { Customer, CustomerProfile } from '@/lib/customers';
import { Notice, useNotice } from '@/components/notice';
import { useCurrentUser } from '@/lib/user-context';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { HeadingIcon, EmptyState } from '@/components/ui';

const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';

type Tab = 'directory' | 'history' | 'credit';

export default function CustomersPage() {
  const [tab, setTab] = useState<Tab>('directory');
  const tabs: { key: Tab; label: string; icon: typeof History }[] = [
    { key: 'directory', label: 'All customers', icon: Contact },
    { key: 'history', label: 'Purchase history', icon: History },
    { key: 'credit', label: 'Credit accounts', icon: CreditCard },
  ];

  return (
    <div
      className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12"
      style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}
    >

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
        {tab === 'directory' ? <Directory /> : tab === 'history' ? <PurchaseHistory /> : <CreditAccounts />}
      </div>
    </div>
  );
}

/** Every customer (GET /api/customers/directory), with Add customer and the full profile on click. */
type DirectoryRow = Customer & { credit_limit: number; visits: number; total_spent: number; last_visit: string | null };

function Directory() {
  const user = useCurrentUser();
  // every role with the Customers page adds and edits contact details; credit limits are not for cashiers (API rule)
  const canEdit = !!user && (user.pages ?? []).includes('customers');
  const canSetCredit = canEdit && user?.role !== 'Cashier';
  const { notice, show } = useNotice();
  const [search, setSearch] = useState('');
  const [adding, setAdding] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);
  const term = useDebounced(search.trim(), 200);
  const list = usePagedList<DirectoryRow>(term, (page, size) =>
    `/api/customers/directory?${new URLSearchParams({ search: term, page: String(page), page_size: String(size) })}`);
  const rows = list.items;
  const total = list.data?.total ?? 0;

  return (
    <>
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
            <HeadingIcon icon={Users} />
            Customers
          </h1>
          <p className="mt-2 text-[#17261F]/65">
            {rows === null ? 'Loading customers…' : `${total} ${total === 1 ? 'customer' : 'customers'}${term ? ' match' : ''}`}
          </p>
        </div>
        {canEdit && (
          <button onClick={() => setAdding(true)} className={PRIMARY_BTN}><Plus size={18} strokeWidth={2.5} /> Add customer</button>
        )}
      </header>

      <Notice notice={notice} />

      <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
        <label className="flex items-center gap-3 border-b border-[#17261F]/15 px-4 py-3 focus-within:bg-[#F6F9F4]">
          <Search size={18} className="text-[#17261F]/45" />
          <span className="sr-only">Search customers by phone number or name</span>
          <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search by phone number or name"
            className="w-full bg-transparent py-1 text-base outline-none placeholder:text-[#17261F]/45" />
        </label>
        {list.error && <p role="alert" className="m-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{list.error}</p>}
        {rows === null ? (
          <div className="space-y-2 p-4" aria-busy="true">{[0, 1, 2].map(i => <div key={i} className="h-12 animate-pulse rounded bg-[#EAEFE7]" />)}</div>
        ) : rows.length === 0 ? (
          <EmptyState icon={Users} title={term ? 'No customer matches this search' : 'No customers yet'}
            text={term ? 'Check the number or name.' : 'Customers are added here or when a bill is completed at the till.'} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left">
              <thead>
                <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                  <th className="px-4 py-3 font-medium">Customer</th>
                  <th className="px-4 py-3 font-medium">Contact</th>
                  <th className="px-4 py-3 font-medium">Place</th>
                  <th className="px-4 py-3 text-right font-medium">Visits</th>
                  <th className="px-4 py-3 text-right font-medium">Total spent</th>
                  <th className="px-4 py-3 font-medium">Registered</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(c => (
                  <tr key={c.id} className="border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]">
                    <td className="px-4 py-3">
                      <button onClick={() => setOpenId(c.id)} className={`text-left font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{c.name}</button>
                      {c.credit_limit > 0 && <span className="ml-2 rounded bg-[#F2B705]/25 px-1.5 py-0.5 text-[11px] font-semibold text-[#5C4500]">Credit</span>}
                    </td>
                    <td className="px-4 py-3 text-sm">
                      <span className="block tabular-nums">{formatPhone(c.phone)}</span>
                      {c.email
                        ? <span className="flex items-center gap-1 text-xs text-[#17261F]/60"><Mail size={12} />{c.email}</span>
                        : <span className="text-xs text-[#17261F]/45">No email</span>}
                    </td>
                    <td className="px-4 py-3 text-sm text-[#17261F]/75">
                      {c.city || c.state
                        ? <span className="flex items-center gap-1"><MapPin size={13} className="text-[#17261F]/45" />{[c.city, c.state].filter(Boolean).join(', ')}</span>
                        : <span className="text-[#17261F]/45">—</span>}
                    </td>
                    <td className="px-4 py-3 text-right tabular-nums">{c.visits}</td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums">{inr(c.total_spent)}</td>
                    <td className="px-4 py-3 text-sm tabular-nums text-[#17261F]/75">{dateOnly(c.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Customers" />}
      </div>

      {adding && (
        <CustomerFormModal title="Add customer" customer={null} endpoint="/api/customers" method="POST" creditLimit={canSetCredit ? 'optional' : 'hidden'}
          onClose={() => setAdding(false)}
          onSaved={async (c, message) => { setAdding(false); show('success', message); await list.reload(); setOpenId(c.id); }} />
      )}
      {openId !== null && <CustomerProfileModal customerId={openId} onClose={() => setOpenId(null)} onChanged={() => list.reload()} />}
    </>
  );
}

/** Every customer purchase with what was paid and what is still owed (GET /api/customers/purchases). */
type Purchase = {
  bill_id: number; bill_number: string; created_at: string; customer: { id: number; name: string; phone: string | null };
  payment_method: string; total: number; paid: number; balance: number; status: PayStatus; refunded: number;
};

function PurchaseHistory() {
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState<'' | PayStatus>('');
  const [openId, setOpenId] = useState<number | null>(null);
  const term = useDebounced(search.trim(), 200);
  const list = usePagedList<Purchase>(`${term}|${status}`, (page, size) => {
    const q = new URLSearchParams({ search: term, page: String(page), page_size: String(size) });
    if (status) q.set('status', status);
    return `/api/customers/purchases?${q}`;
  });
  const rows = list.items;
  const total = list.data?.total ?? 0;
  const error = list.error;

  // A full phone number that matches one customer opens their history straight away.
  const exact = normalizePhone(term);
  const only = exact && rows?.length && rows.every(r => r.customer.phone === exact) ? rows[0].customer.id : null;
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reacting to a finished search
    if (only) setOpenId(only);
  }, [only]);

  return (
    <>
      <header className="mb-6">
        <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
          <HeadingIcon icon={Users} />
          Customers
        </h1>
        <p className="mt-2 text-[#17261F]/65">
          {rows === null ? 'Loading purchases…' : `${total} ${total === 1 ? 'purchase' : 'purchases'}${term || status ? ' match' : ' by customers'}`}
        </p>
      </header>

      <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
        <div className="flex flex-col gap-2 border-b border-[#17261F]/15 px-4 py-3 sm:flex-row sm:items-center">
          <label className="flex flex-1 items-center gap-3">
            <Search size={18} className="text-[#17261F]/45" />
            <span className="sr-only">Search purchases by customer phone number or name</span>
            <input autoFocus type="search" value={search} onChange={e => setSearch(e.target.value)}
              placeholder="Search by phone number or name" className="w-full bg-transparent text-base outline-none placeholder:text-[#17261F]/45" />
          </label>
          <label htmlFor="purchase-status" className="sr-only">Payment status</label>
          <select id="purchase-status" value={status} onChange={e => setStatus(e.target.value as '' | PayStatus)}
            className={`rounded-md border border-[#17261F]/20 bg-white px-3 py-1.5 text-sm font-medium ${FOCUS}`}>
            <option value="">All statuses</option>
            <option value="paid">Paid</option>
            <option value="partial">Partial</option>
            <option value="unpaid">Unpaid</option>
          </select>
        </div>

        {error && <p role="alert" className="m-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}

        {rows && rows.length > 0 && (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] text-left">
              <thead>
                <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                  <th className="px-4 py-3 font-medium">Customer</th>
                  <th className="px-4 py-3 font-medium">Invoice</th>
                  <th className="px-4 py-3 font-medium">Date</th>
                  <th className="px-4 py-3 text-right font-medium">Bill amount</th>
                  <th className="px-4 py-3 text-right font-medium">Paid</th>
                  <th className="px-4 py-3 text-right font-medium">Balance</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(r => (
                  <tr key={r.bill_id} className="border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]">
                    <td className="px-4 py-3">
                      <button onClick={() => setOpenId(r.customer.id)} className={`text-left font-semibold underline-offset-2 hover:underline ${FOCUS}`}>{r.customer.name}</button>
                      <span className="block text-xs tabular-nums text-[#17261F]/55">{formatPhone(r.customer.phone)}</span>
                    </td>
                    <td className="px-4 py-3 text-sm tabular-nums">{r.bill_number}</td>
                    <td className="px-4 py-3 text-sm tabular-nums text-[#17261F]/75">{dateTime(r.created_at)}</td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums">{inr(r.total)}</td>
                    <td className="px-4 py-3 text-right tabular-nums">{inr(r.paid)}</td>
                    <td className={`px-4 py-3 text-right font-semibold tabular-nums ${r.balance > 0 ? 'text-[#B42318]' : 'text-[#17261F]/55'}`}>{inr(r.balance)}</td>
                    <td className="px-4 py-3">
                      <PaymentStatusBadge status={r.status} />
                      {r.refunded > 0 && <span className="mt-0.5 block text-[11px] text-[#17261F]/55">{inr(r.refunded)} refunded</span>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {rows && rows.length === 0 && (
          <EmptyState icon={Users} title={term || status ? 'No purchase matches this search' : 'No purchases yet'}
            text={term || status ? 'Check the number or name, or choose another status.' : 'Purchases appear here when a bill is completed at the till.'} />
        )}
        {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Purchases" />}
      </div>

      {openId !== null && <CustomerProfileModal customerId={openId} onClose={() => setOpenId(null)} onChanged={() => list.reload()} />}
    </>
  );
}

/** Customers who currently owe money: the sum of their bills' balances is above zero (GET /api/customers/credit). */
type Outstanding = {
  id: number; name: string; phone: string | null; credit_limit: number;
  total_purchases: number; total_paid: number; outstanding: number; outstanding_bills: number;
};

function OutstandingBalances() {
  const [query, setQuery] = useState('');
  const [openId, setOpenId] = useState<number | null>(null);
  const term = useDebounced(query.trim());
  const list = usePagedList<Outstanding>(term, (page, size) =>
    `/api/customers/credit?${new URLSearchParams({ search: term, page: String(page), page_size: String(size) })}`);
  const rows = list.items;
  return (
    <section aria-labelledby="owed-h" className="mb-8 overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#17261F]/15 px-4 py-3">
        <div>
          <h2 id="owed-h" className="font-display text-lg font-semibold">Outstanding balances</h2>
          <p className="text-xs text-[#17261F]/60">Customers whose bills are not fully paid. A customer leaves this list when their balance reaches ₹0.</p>
        </div>
        <label className="flex items-center gap-2 rounded-md border border-[#17261F]/15 px-3 py-1.5 focus-within:border-[#17261F]">
          <Search size={15} className="text-[#17261F]/45" />
          <span className="sr-only">Search customers with a balance</span>
          <input type="search" value={query} onChange={e => setQuery(e.target.value)} placeholder="Name or phone"
            className="w-40 bg-transparent text-sm outline-none placeholder:text-[#17261F]/45" />
        </label>
      </div>
      {list.error && <p role="alert" className="m-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{list.error}</p>}
      {rows === null ? (
        <div className="space-y-2 p-4" aria-busy="true">{[0, 1].map(i => <div key={i} className="h-10 animate-pulse rounded bg-[#EAEFE7]" />)}</div>
      ) : rows.length === 0 ? (
        <EmptyState icon={CreditCard} compact title={term ? `Nobody with a balance matches “${term}”` : 'No outstanding customer credits.'}
          text={term ? undefined : 'Every customer bill is fully paid.'} />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[680px] text-left">
            <thead>
              <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                <th className="px-4 py-3 font-medium">Customer</th>
                <th className="px-4 py-3 text-right font-medium">Total purchases</th>
                <th className="px-4 py-3 text-right font-medium">Total paid</th>
                <th className="px-4 py-3 text-right font-medium">Outstanding</th>
                <th className="px-4 py-3 text-right font-medium">Bills due</th>
                <th className="px-4 py-3 text-right font-medium"><span className="sr-only">Details</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map(c => (
                <tr key={c.id} className="border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]">
                  <td className="px-4 py-3"><span className="font-semibold">{c.name}</span><span className="block text-xs tabular-nums text-[#17261F]/55">{formatPhone(c.phone)}</span></td>
                  <td className="px-4 py-3 text-right tabular-nums">{inr(c.total_purchases)}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{inr(c.total_paid)}</td>
                  <td className="font-display px-4 py-3 text-right text-base font-extrabold tabular-nums text-[#B42318]">{inr(c.outstanding)}</td>
                  <td className="px-4 py-3 text-right tabular-nums">{c.outstanding_bills}</td>
                  <td className="px-4 py-3 text-right">
                    <button onClick={() => setOpenId(c.id)} className={`rounded-md border border-[#17261F]/20 px-3 py-1.5 text-sm font-semibold hover:bg-[#F6F9F4] ${FOCUS}`}>View details</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Outstanding balances" />}
      {openId !== null && <CustomerProfileModal customerId={openId} onClose={() => setOpenId(null)} onChanged={() => list.reload()} />}
    </section>
  );
}

/** Credit limits: how much each customer may owe (not money owed). Managed here with add, edit and delete. */
type CreditCustomer = { id: number; name: string; phone: string | null; credit_limit: number };

function CreditAccounts() {
  const user = useCurrentUser();
  const readOnly = user?.role === 'Cashier';
  const { notice, show } = useNotice();
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<CreditCustomer | 'new' | null>(null);
  const [deleting, setDeleting] = useState<CreditCustomer | null>(null);
  const [busy, setBusy] = useState(false);

  const term = useDebounced(query.trim());
  const list = usePagedList<CreditCustomer>(term, (page, size) =>
    `/api/customers?${new URLSearchParams({ search: term, page: String(page), page_size: String(size) })}`);
  const customers = list.items;
  const visible = customers ?? [];
  const load = async () => list.reload();

  const remove = async () => {
    if (!deleting) return;
    setBusy(true);
    try {
      const res = await fetch(`/api/customers/${deleting.id}`, { method: 'DELETE', credentials: 'include' });
      if (res.ok) {
        show('success', `${deleting.name} was deleted.`);
        setDeleting(null);
        await load();
      } else {
        show('error', await errorMessage(res, 'Could not delete the customer.'));
        setDeleting(null);
      }
    } catch {
      show('error', 'Could not reach the server.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <header className="mb-6">
        <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
          <HeadingIcon icon={CreditCard} />
          Credit accounts
        </h1>
      </header>

      <OutstandingBalances />

      <div className="mb-3 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h2 className="font-display text-lg font-semibold">Credit limits</h2>
          <p className="text-sm text-[#17261F]/65">
            {!list.data
              ? 'Loading…'
              : term
                ? `${list.data.total} ${list.data.total === 1 ? 'match' : 'matches'}`
                : list.data.total === 0
                  ? 'How much a customer may owe. A limit is not money owed.'
                  : `${list.data.total} ${list.data.total === 1 ? 'customer has' : 'customers have'} a credit limit. A limit is how much they may owe, not money owed.`}
          </p>
        </div>
        {!readOnly && (
          <button onClick={() => setEditing('new')} className={PRIMARY_BTN}>
            <Plus size={18} strokeWidth={2.5} /> Add customer
          </button>
        )}
      </div>

      <Notice notice={notice} />

      <div className="overflow-hidden rounded-lg border border-[#17261F]/15 bg-white">
        <label className="flex items-center gap-3 border-b border-[#17261F]/15 px-4 py-3 focus-within:bg-[#F6F9F4]">
          <Search size={18} className="text-[#17261F]/45" />
          <span className="sr-only">Search credit customers</span>
          <input
            type="search"
            value={query}
            onChange={e => setQuery(e.target.value)}
            placeholder="Search by name or phone"
            className="w-full bg-transparent py-1 text-sm outline-none placeholder:text-[#17261F]/45"
          />
        </label>

        {customers === null ? (
          <div className="space-y-2 p-4" aria-busy="true">
            {[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-[#EAEFE7]" />)}
          </div>
        ) : visible.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="m-hide-2 w-full text-left sm:min-w-[520px]">
              <thead>
                <tr className="border-b border-[#17261F]/15 text-sm text-[#17261F]/60">
                  <th className="px-4 py-3 font-medium">Customer</th>
                  <th className="px-4 py-3 font-medium">Phone</th>
                  <th className="px-4 py-3 text-right font-medium">Credit limit</th>
                  {!readOnly && <th className="px-4 py-3 text-right font-medium">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {visible.map(c => (
                  <tr key={c.id} className="border-b border-[#17261F]/10 last:border-b-0 hover:bg-[#F6F9F4]">
                    <td className="px-4 py-3.5 font-semibold">{c.name}</td>
                    <td className="px-4 py-3.5 tabular-nums">{formatPhone(c.phone)}</td>
                    <td className="font-display px-4 py-3.5 text-right text-base font-extrabold tabular-nums">{inr(c.credit_limit)}</td>
                    {!readOnly && (
                      <td className="px-4 py-3">
                        <div className="flex justify-end gap-1">
                          <button onClick={() => setEditing(c)} aria-label={`Edit ${c.name}`} className={`rounded p-2 text-[#17261F]/60 hover:bg-[#EAEFE7] hover:text-[#17261F] ${FOCUS}`}>
                            <Pencil size={16} />
                          </button>
                          <button onClick={() => setDeleting(c)} aria-label={`Delete ${c.name}`} className={`rounded p-2 text-[#17261F]/60 hover:bg-red-50 hover:text-[#C8321E] ${FOCUS}`}>
                            <Trash2 size={16} />
                          </button>
                        </div>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="px-4 py-14 text-center">
            {!term ? (
              <>
                <p className="font-display text-xl font-semibold">No credit limits set</p>
                <p className="mt-1 text-sm text-[#17261F]/60">Add a customer and set how much they can owe you.</p>
              </>
            ) : (
              <>
                <p className="font-display text-xl font-semibold">Nobody matches &ldquo;{term}&rdquo;</p>
                <p className="mt-1 text-sm text-[#17261F]/60">Check the spelling or try fewer characters.</p>
              </>
            )}
          </div>
        )}
        {list.error && <p role="alert" className="m-4 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{list.error}</p>}
        {list.data && (
          <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Customers" />
        )}
      </div>

      {editing && (
        <CreditCustomerForm
          customer={editing === 'new' ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={async message => {
            setEditing(null);
            show('success', message);
            await load();
          }}
        />
      )}

      {deleting && (
        <Modal
          title="Delete customer?"
          onClose={() => !busy && setDeleting(null)}
          footer={
            <>
              <button onClick={() => setDeleting(null)} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
              <button onClick={remove} disabled={busy} className={`flex-1 rounded-md bg-[#C8321E] px-4 py-2.5 font-semibold text-white hover:bg-[#A72816] disabled:opacity-50 ${FOCUS}`}>
                {busy ? 'Deleting…' : 'Delete'}
              </button>
            </>
          }
        >
          <p className="px-6 py-5 text-[#17261F]/80">
            Delete <b>{deleting.name}</b>? Customers with bills or invoices are kept for your records and can&rsquo;t be deleted.
          </p>
        </Modal>
      )}
    </>
  );
}

/** Add or edit a credit customer with the shared customer form. Editing loads the full profile first, and saving
 * sends only the changed fields (PATCH), so contact details are never blanked. */
function CreditCustomerForm({ customer, onClose, onSaved }: {
  customer: CreditCustomer | null;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const [full, setFull] = useState<Customer | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!customer) return;
    getJSON<CustomerProfile>(`/api/customers/${customer.id}`)
      .then(p => p && setFull(p.customer))
      .catch(e => setError(e instanceof Error ? e.message : 'Could not load the customer.'));
  }, [customer]);

  if (!customer) {
    return <CustomerFormModal title="Add credit customer" customer={null} endpoint="/api/customers" method="POST" creditLimit="required"
      onClose={onClose} onSaved={(_c, m) => onSaved(m)} />;
  }
  if (!full) {
    return (
      <Modal title="Edit customer" onClose={onClose}>
        {error
          ? <p role="alert" className="m-6 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>
          : <p className="px-6 py-10 text-center text-[#17261F]/60" aria-busy="true">Loading customer…</p>}
      </Modal>
    );
  }
  return <CustomerFormModal title={`Edit ${full.name}`} customer={full} endpoint={`/api/customers/${full.id}`} method="PATCH"
    creditLimit="required" onClose={onClose} onSaved={(_c, m) => onSaved(m)} />;
}
