'use client';

import { useState, useEffect } from 'react';
import { Users, Search, Plus, CreditCard, History, Pencil, Trash2 } from 'lucide-react';
import { CustomerSummary, inr, dateTime, formatPhone, normalizePhone, isValidMobile, sanitizeMobile, errorMessage } from '@/lib/billing';
import { CustomerHistoryModal, Modal, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { PhoneInput } from '@/components/phone-input';
import { useCurrentUser } from '@/lib/user-context';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';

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
      className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12"
      style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800&family=Figtree:wght@400;500;600&display=swap');
        .font-display { font-family: 'Bricolage Grotesque', 'Figtree', system-ui, sans-serif; }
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
  const [openId, setOpenId] = useState<number | null>(null);
  const term = useDebounced(search.trim(), 200);
  const list = usePagedList<CustomerSummary>(term, (page, size) =>
    `/api/customers/directory?${new URLSearchParams({ search: term, page: String(page), page_size: String(size) })}`);
  const rows = list.items;
  const total = list.data?.total ?? 0;
  const error = list.error;

  // A full phone number that matches exactly one customer opens their history straight away.
  const only = list.data?.total === 1 ? list.data.items[0] : null;
  useEffect(() => {
    const exact = normalizePhone(term);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reacting to a finished search
    if (exact && only && only.phone === exact) setOpenId(only.id);
  }, [term, only]);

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
            : term
              ? `${total} ${total === 1 ? 'match' : 'matches'}`
              : `${total} ${total === 1 ? 'customer' : 'customers'} billed at the till`}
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
            <table className="m-hide-3 m-hide-5 w-full text-left sm:min-w-[640px]">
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
            <p className="font-display text-xl font-semibold">{term ? `No customer matches “${term}”` : 'No customers yet'}</p>
            <p className="mt-1 text-sm text-[#17261F]/60">
              {term ? 'Check the number, or search with fewer digits.' : 'Customers are saved automatically when a bill is completed.'}
            </p>
          </div>
        )}
        {list.data && (
          <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Customers" />
        )}
      </div>

      {openId !== null && <CustomerHistoryModal customerId={openId} onClose={() => setOpenId(null)} />}
    </>
  );
}

/** Customers who buy on credit (the original Customers page), now with edit and delete. */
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
      <header className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight sm:text-5xl">
            <Users className="h-9 w-9 text-[#17261F]/40" strokeWidth={1.75} />
            Credit customers
          </h1>
          <p className="mt-2 text-[#17261F]/65">
            {!list.data
              ? 'Loading…'
              : term
                ? `${list.data.total} ${list.data.total === 1 ? 'match' : 'matches'}`
                : list.data.total === 0
                  ? 'Customers who buy on credit will be listed here.'
                  : `${list.data.total} ${list.data.total === 1 ? 'customer' : 'customers'} buying on credit`}
          </p>
        </div>
        {!readOnly && (
          <button onClick={() => setEditing('new')} className={PRIMARY_BTN}>
            <Plus size={18} strokeWidth={2.5} /> Add customer
          </button>
        )}
      </header>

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
                <p className="font-display text-xl font-semibold">No credit customers yet</p>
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

function CreditCustomerForm({ customer, onClose, onSaved }: {
  customer: CreditCustomer | null;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const [name, setName] = useState(customer?.name ?? '');
  const [creditLimit, setCreditLimit] = useState(customer ? String(customer.credit_limit) : '');
  const [phone, setPhone] = useState(sanitizeMobile(customer?.phone ?? ''));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    const limit = Number(creditLimit);
    if (!Number.isFinite(limit) || limit <= 0) return setError('Credit limit must be a positive number.');
    if (phone && !isValidMobile(phone)) return setError('Enter a valid 10-digit mobile number starting with 6–9, or leave it blank.');
    const cleanPhone = phone || null;

    setSaving(true);
    try {
      const res = await fetch(customer ? `/api/customers/${customer.id}` : '/api/customers', {
        method: customer ? 'PUT' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ name: name.trim(), credit_limit: limit, phone: cleanPhone }),
      });
      if (res.ok) onSaved(customer ? `${name.trim()} was updated.` : `${name.trim()} was added.`);
      else setError(await errorMessage(res, res.status === 403 ? 'You do not have permission to change customers.' : 'Could not save the customer.'));
    } catch {
      setError('Could not reach the server.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal title={customer ? 'Edit customer' : 'Add customer'} onClose={() => !saving && onClose()}>
      <form onSubmit={submit} className="space-y-4 p-6">
        <div>
          <label htmlFor="cu-name" className="mb-1.5 block text-sm font-semibold">Customer name</label>
          <input id="cu-name" required maxLength={200} value={name} onChange={e => setName(e.target.value)} className={INPUT} autoFocus />
        </div>
        <div>
          <label htmlFor="cu-phone" className="mb-1.5 block text-sm font-semibold">
            Mobile number <span className="font-normal text-[#17261F]/55">(optional)</span>
          </label>
          <PhoneInput id="cu-phone" value={phone} onChange={setPhone} />
        </div>
        <div>
          <label htmlFor="cu-limit" className="mb-1.5 block text-sm font-semibold">Credit limit (₹)</label>
          <input id="cu-limit" required type="number" min="1" step="any" value={creditLimit} onChange={e => setCreditLimit(e.target.value)} className={`${INPUT} tabular-nums`} />
        </div>
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
        <button type="submit" disabled={saving} className={`w-full ${PRIMARY_BTN}`}>{saving ? 'Saving…' : 'Save customer'}</button>
      </form>
    </Modal>
  );
}
