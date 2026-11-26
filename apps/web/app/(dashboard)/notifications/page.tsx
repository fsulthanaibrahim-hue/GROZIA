'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Bell, CheckCheck } from 'lucide-react';
import { dateTime } from '@/lib/billing';
import { usePagedList } from '@/lib/pagination';
import { FOCUS, SECONDARY_BTN } from '@/components/billing';
import { Pagination } from '@/components/pagination';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';

type Note = { id: number; kind: string; title: string; body: string | null; link: string | null; priority: string; created_at: string; read: boolean };

/** Every notification for the signed-in user (the header bell shows only the latest few). */
export default function NotificationsPage() {
  const router = useRouter();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const list = usePagedList<Note>(String(unreadOnly), (page, size) =>
    `/api/notifications?unread_only=${unreadOnly}&page=${page}&page_size=${size}`);
  const notes = list.items;

  const changed = () => {
    list.reload();
    window.dispatchEvent(new Event('grozia:notifications')); // keep the bell's count in step
  };

  const open = async (n: Note) => {
    if (!n.read) {
      await fetch(`/api/notifications/${n.id}/read`, { method: 'POST', credentials: 'include' }).catch(() => {});
      changed();
    }
    if (n.link) router.push(n.link);
  };

  const readAll = async () => {
    await fetch('/api/notifications/read-all', { method: 'POST', credentials: 'include' }).catch(() => {});
    changed();
  };

  return (
    <div className="min-h-full bg-[#EAEFE7] text-[#17261F]" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-4xl px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
            <Bell className="h-8 w-8 text-[#17261F]/40" strokeWidth={1.75} /> Notifications
          </h1>
          <button onClick={readAll} className={`${SECONDARY_BTN} px-3 py-2 text-sm`}><CheckCheck size={16} /> Mark all read</button>
        </header>

        <div role="group" aria-label="Show" className="mb-4 flex gap-2">
          {([[false, 'All'], [true, 'Unread']] as const).map(([v, label]) => (
            <button key={label} aria-pressed={unreadOnly === v} onClick={() => setUnreadOnly(v)}
              className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${unreadOnly === v ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/15 bg-white text-[#17261F]/75 hover:border-[#17261F]/35'}`}>
              {label}
            </button>
          ))}
        </div>

        {list.error && <ErrorBox message={list.error} onRetry={list.reload} />}
        <section className={`${CARD} overflow-hidden`} aria-label="Notifications">
          {notes === null ? <div className="p-4"><Skeleton rows={4} h="h-12" /></div> : notes.length === 0 ? (
            <p className="px-5 py-14 text-center text-sm text-[#17261F]/60">{unreadOnly ? 'You are all caught up.' : 'No notifications yet.'}</p>
          ) : (
            <ul className="divide-y divide-[#17261F]/8">
              {notes.map(n => (
                <li key={n.id}>
                  <button onClick={() => open(n)} className={`flex w-full gap-3 px-5 py-3.5 text-left hover:bg-[#F6F9F4] ${FOCUS} ${n.read ? '' : 'bg-[#F2B705]/8'}`}>
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read ? 'bg-transparent' : n.priority === 'high' || n.priority === 'urgent' ? 'bg-[#C8321E]' : 'bg-[#17261F]'}`} aria-hidden="true" />
                    <span className="min-w-0 flex-1">
                      <span className={`block ${n.read ? '' : 'font-semibold'}`}>{n.title}</span>
                      {n.body && <span className="mt-0.5 block text-sm text-[#17261F]/65">{n.body}</span>}
                      <span className="mt-0.5 block text-xs text-[#17261F]/50">{dateTime(n.created_at)}{!n.read && <span className="sr-only"> (unread)</span>}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {list.data && (
            <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Notifications" />
          )}
        </section>
      </div>
    </div>
  );
}
