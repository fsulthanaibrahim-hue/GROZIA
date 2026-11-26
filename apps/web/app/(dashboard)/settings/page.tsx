'use client';

import { useEffect, useState } from 'react';
import { Settings, Bot, Users, Store, Save } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { ShopProfile, errorMessage, fetchShared, getJSON } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { PRIMARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';

type TeamMember = { id: number; email: string; role: string; pages: string[] };

const PAGE_LABEL: Record<string, string> = {
  billing: 'Billing',
  returns: 'Returns (cashier)',
  alerts: 'Alerts & approvals',
  products: 'Inventory',
  customers: 'Customers',
  complaints: 'Complaints',
  accounts: 'Accounts',
  settings: 'Settings',
};

const card = 'overflow-hidden rounded-lg border border-[#17261F]/15 bg-white';

export default function SettingsPage() {
  const user = useCurrentUser();
  const isOwner = user?.role === 'Owner';

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-3xl space-y-6">
        <header>
          <h1 className="font-display flex items-center gap-3 text-4xl font-extrabold tracking-tight sm:text-5xl">
            <Settings className="h-9 w-9 text-[#17261F]/40" strokeWidth={1.75} />
            Settings
          </h1>
          <p className="mt-2 text-[#17261F]/65">Team access, shop details and the AI assistant.</p>
        </header>

        {isOwner ? <TeamAccess currentEmail={user?.email ?? ''} /> : (
          <section className={`${card} px-6 py-5 text-sm text-[#17261F]/70`}>Only the Owner can change who can open which pages.</section>
        )}
        <ShopDetails />
        <AssistantStatus />
      </div>
    </div>
  );
}

function TeamAccess({ currentEmail }: { currentEmail: string }) {
  const { notice, show } = useNotice();
  const [pages, setPages] = useState<string[]>([]);
  // Unsaved ticks per person; kept while moving between pages of the team list.
  const [draft, setDraft] = useState<Record<number, string[]>>({});
  const [savingId, setSavingId] = useState<number | null>(null);
  const list = usePagedList<TeamMember>('', (page, size) => `/api/users?page=${page}&page_size=${size}`);
  const team = list.items;

  useEffect(() => {
    getJSON<string[]>('/api/pages')
      .then(p => { if (p) setPages(p); })
      .catch(e => show('error', e instanceof Error ? e.message : 'Could not load the page list.'));
  }, [show]);

  useEffect(() => {
    if (!team) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- seed drafts for people shown for the first time
    setDraft(d => ({ ...Object.fromEntries(team.map(m => [m.id, [...m.pages].sort()])), ...d }));
  }, [team]);
  useEffect(() => { if (list.error) show('error', list.error); }, [list.error, show]);

  const toggle = (id: number, page: string) =>
    setDraft(d => {
      const cur = new Set(d[id] ?? []);
      if (cur.has(page)) cur.delete(page);
      else cur.add(page);
      return { ...d, [id]: [...cur].sort() };
    });

  const changed = (m: TeamMember) => JSON.stringify([...m.pages].sort()) !== JSON.stringify(draft[m.id] ?? []);

  const save = async (m: TeamMember) => {
    setSavingId(m.id);
    try {
      const res = await fetch(`/api/users/${m.id}/pages`, {
        method: 'PUT',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pages: draft[m.id] ?? [] }),
      });
      if (res.ok) {
        const data: { pages: string[] } = await res.json();
        setDraft(d => ({ ...d, [m.id]: data.pages }));
        list.reload();
        show('success', `Access updated for ${m.email}. They will see the change the next time they load a page.`);
      } else show('error', await errorMessage(res, 'Could not update access.'));
    } catch {
      show('error', 'Could not reach the server.');
    } finally {
      setSavingId(null);
    }
  };

  return (
    <section className={card}>
      <div className="border-b border-[#17261F]/15 px-6 py-5">
        <h2 className="font-display flex items-center gap-2 text-lg font-semibold"><Users size={18} /> Team &amp; page access</h2>
        <p className="mt-0.5 text-sm text-[#17261F]/65">Choose which pages each person can open. The server enforces these permissions on every request.</p>
      </div>
      <div className="px-6 pt-4"><Notice notice={notice} /></div>
      {team === null ? (
        <div className="space-y-2 px-6 pb-6" aria-busy="true">{[0, 1, 2].map(i => <div key={i} className="h-12 animate-pulse rounded bg-[#EAEFE7]" />)}</div>
      ) : (
        <ul>
          {team.map(m => (
            <li key={m.id} className="border-t border-[#17261F]/10 px-6 py-4 first:border-t-0">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-semibold">{m.email}{m.email === currentEmail && <span className="ml-2 text-xs font-normal text-[#17261F]/55">(you)</span>}</p>
                  <p className="text-sm text-[#17261F]/60">{m.role}</p>
                </div>
                <button onClick={() => save(m)} disabled={!changed(m) || savingId === m.id} className={`${PRIMARY_BTN} px-3 py-1.5 text-sm`}>
                  <Save size={15} /> {savingId === m.id ? 'Saving…' : 'Save'}
                </button>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {pages.map(page => {
                  const on = (draft[m.id] ?? []).includes(page);
                  const locked = m.email === currentEmail && page === 'settings';
                  return (
                    <label
                      key={page}
                      className={`flex cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-[#F2B705] ${
                        on ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/20 hover:bg-[#F6F9F4]'
                      } ${locked ? 'cursor-not-allowed opacity-70' : ''}`}
                      title={locked ? 'You cannot remove Settings from your own account' : undefined}
                    >
                      <input type="checkbox" className="sr-only" checked={on} disabled={locked} onChange={() => toggle(m.id, page)} />
                      {PAGE_LABEL[page] ?? page}
                    </label>
                  );
                })}
              </div>
            </li>
          ))}
        </ul>
      )}
      {list.data && (
        <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Team members" />
      )}
    </section>
  );
}

function ShopDetails() {
  const [shop, setShop] = useState<ShopProfile | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    getJSON<ShopProfile>('/api/shop-profile')
      .then(p => p && setShop(p))
      .catch(e => setError(e instanceof Error ? e.message : 'Could not load shop details.'));
  }, []);
  const rows: [string, string][] = shop
    ? [['Name', shop.name], ['Tagline', shop.tagline], ['Address', shop.address], ['Phone', shop.phone], ['GSTIN', shop.gstin], ['Receipt footer', shop.footer]]
    : [];
  return (
    <section className={card}>
      <div className="border-b border-[#17261F]/15 px-6 py-5">
        <h2 className="font-display flex items-center gap-2 text-lg font-semibold"><Store size={18} /> Shop details on bills</h2>
        <p className="mt-0.5 text-sm text-[#17261F]/65">
          Set with the <code className="rounded bg-[#EAEFE7] px-1">SHOP_*</code> values in <code className="rounded bg-[#EAEFE7] px-1">services/api/.env</code>; empty lines are left off receipts.
        </p>
      </div>
      {error && <p role="alert" className="m-6 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      <dl className="grid grid-cols-[minmax(0,140px)_1fr] gap-x-4 gap-y-2 px-6 py-5 text-sm">
        {shop === null && !error ? <dd className="col-span-2 text-[#17261F]/55">Loading…</dd> : rows.map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-[#17261F]/60">{k}</dt>
            <dd className={v ? 'font-medium' : 'text-[#17261F]/45'}>{v || 'Not set'}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function AssistantStatus() {
  const [enabled, setEnabled] = useState<boolean | null>(null);
  useEffect(() => {
    // fetchShared: one request even when React runs this effect twice (development StrictMode).
    fetchShared('/api/health')
      .then(r => setEnabled(r.ok ? Boolean((r.data as { agent_enabled?: boolean }).agent_enabled) : null))
      .catch(() => setEnabled(null));
  }, []);
  return (
    <section className={`${card} px-6 py-5`}>
      <div className="flex items-start gap-3">
        <Bot size={20} className="mt-0.5 shrink-0 text-[#17261F]/50" />
        <div>
          <h2 className="font-display text-lg font-semibold">AI assistant</h2>
          <p className="mt-0.5 text-sm text-[#17261F]/65">
            {enabled === null
              ? 'Checking status…'
              : enabled
                ? 'AI Business Insights and Ask AI are on. They use Claude through the server; the key never reaches the browser.'
                : 'Off. Add ANTHROPIC_API_KEY to services/api/.env and restart the API to turn on the AI analysis and Ask AI on the Dashboard. The calculated business figures work without it.'}
          </p>
          <span className={`mt-3 inline-block rounded px-2 py-0.5 text-xs font-semibold ${enabled ? 'bg-[#3E8E5A]/12 text-[#25673D]' : 'bg-[#17261F]/8 text-[#17261F]/70'}`}>
            {enabled ? 'Enabled' : 'Off'}
          </span>
        </div>
      </div>
    </section>
  );
}
