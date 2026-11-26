'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Bell, CheckCheck } from 'lucide-react';
import { dateTime, fetchShared } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';

type Note = { id: number; kind: string; title: string; body: string | null; link: string | null; priority: string; created_at: string; read: boolean };
// GROZIA has no push channel, so one light background check is needed to learn about notifications from other users.
const CHECK_EVERY_MS = 60_000;   // while the tab is visible; paused when it is hidden
const STALE_AFTER_MS = 60_000;   // returning to the tab re-checks only if the last check is older than this
const DEDUPE_MS = 2_000;         // calls this close together (e.g. React dev double-mount) share one request

/**
 * Header bell: the unread count is fetched only when needed - on load, right after the user's own actions
 * (window event 'grozia:notifications'), on returning to a tab whose count is stale, and once a minute while visible.
 * When the count changes it announces 'grozia:notifications-changed' so open lists (Alerts) refresh only then.
 */
export function NotificationBell() {
  const router = useRouter();
  const [count, setCount] = useState(0);
  const [urgent, setUrgent] = useState(0);
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState<Note[] | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const lastCheck = useRef(0);
  const inFlight = useRef(false);
  const lastCount = useRef<number | null>(null);

  /** `force`: the user just changed something, so always ask; otherwise skip if we asked a moment ago. */
  const refreshCount = useCallback(async (force = false) => {
    const now = Date.now();
    if (inFlight.current || (!force && now - lastCheck.current < DEDUPE_MS)) return;
    inFlight.current = true;
    lastCheck.current = now;
    try {
      const r = await fetchShared('/api/notifications/unread-count');
      if (r.status === 401) {
        // Signed out or the session expired: stop polling and go to the login page (as every other request does),
        // instead of asking again every minute with a dead session.
        hardRedirect('/login');
        return;
      }
      if (r.ok) {
        const d = r.data as { count: number; urgent: number };
        setCount(d.count);
        setUrgent(d.urgent);
        if (lastCount.current !== null && lastCount.current !== d.count) {
          window.dispatchEvent(new Event('grozia:notifications-changed'));
        }
        lastCount.current = d.count;
      }
    } catch {
      /* offline or API restarting: the next check will catch up */
    } finally {
      inFlight.current = false;
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading an external system (the server's unread count)
    refreshCount();
    const t = setInterval(() => { if (document.visibilityState === 'visible') refreshCount(); }, CHECK_EVERY_MS);
    const onVisible = () => {
      if (document.visibilityState === 'visible' && Date.now() - lastCheck.current > STALE_AFTER_MS) refreshCount();
    };
    const onAction = () => refreshCount(true); // e.g. an alert was opened or a notification read
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('grozia:notifications', onAction);
    return () => {
      clearInterval(t);
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('grozia:notifications', onAction);
    };
  }, [refreshCount]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const toggle = async () => {
    const next = !open;
    setOpen(next);
    if (next) {
      setNotes(null);
      try {
        const r = await fetchShared('/api/notifications?limit=20');
        setNotes(r.ok ? (r.data as Note[]) : []);
      } catch {
        setNotes([]);
      }
    }
  };

  const openNote = async (n: Note) => {
    if (!n.read) {
      await fetch(`/api/notifications/${n.id}/read`, { method: 'POST', credentials: 'include' }).catch(() => {});
      refreshCount(true);
    }
    setOpen(false);
    if (n.link) router.push(n.link);
  };

  const readAll = async () => {
    await fetch('/api/notifications/read-all', { method: 'POST', credentials: 'include' }).catch(() => {});
    setNotes(ns => (ns ?? []).map(n => ({ ...n, read: true })));
    refreshCount(true);
  };

  return (
    <div ref={box} className="relative">
      <button
        onClick={toggle}
        aria-label={count ? `Notifications, ${count} unread` : 'Notifications'}
        aria-expanded={open}
        className="relative rounded p-1 text-[#17261F]/55 hover:text-[#17261F] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]"
      >
        <Bell size={20} />
        {count > 0 && (
          <span className={`absolute -right-1.5 -top-1.5 min-w-[18px] rounded-full px-1 text-center text-[11px] font-bold leading-[18px] text-white ${urgent ? 'bg-[#C8321E]' : 'bg-[#17261F]'}`}>
            {count > 99 ? '99+' : count}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-50 mt-2 w-[min(92vw,360px)] overflow-hidden rounded-xl border border-[#17261F]/15 bg-white text-[#17261F] shadow-xl" role="dialog" aria-label="Notifications">
          <div className="flex items-center justify-between border-b border-[#17261F]/10 px-4 py-3">
            <p className="font-semibold">Notifications</p>
            {count > 0 && (
              <button onClick={readAll} className="flex items-center gap-1 text-xs font-semibold text-[#17261F]/70 hover:text-[#17261F]">
                <CheckCheck size={14} /> Mark all read
              </button>
            )}
          </div>
          <ul className="max-h-[60vh] overflow-y-auto">
            {notes === null ? (
              <li className="px-4 py-6 text-center text-sm text-[#17261F]/55">Loading…</li>
            ) : notes.length === 0 ? (
              <li className="px-4 py-6 text-center text-sm text-[#17261F]/55">You&rsquo;re all caught up.</li>
            ) : (
              notes.map(n => (
                <li key={n.id} className="border-b border-[#17261F]/8 last:border-b-0">
                  <button onClick={() => openNote(n)} className={`flex w-full gap-3 px-4 py-3 text-left hover:bg-[#F6F9F4] ${n.read ? '' : 'bg-[#F2B705]/8'}`}>
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read ? 'bg-transparent' : n.priority === 'high' || n.priority === 'urgent' ? 'bg-[#C8321E]' : 'bg-[#17261F]'}`} aria-hidden="true" />
                    <span className="min-w-0">
                      <span className={`block text-sm ${n.read ? '' : 'font-semibold'}`}>{n.title}</span>
                      {n.body && <span className="mt-0.5 block line-clamp-2 text-xs text-[#17261F]/65">{n.body}</span>}
                      <span className="mt-0.5 block text-[11px] text-[#17261F]/50">{dateTime(n.created_at)}{!n.read && <span className="sr-only"> (unread)</span>}</span>
                    </span>
                  </button>
                </li>
              ))
            )}
          </ul>
          <button onClick={() => { setOpen(false); router.push('/notifications'); }}
            className="block w-full border-t border-[#17261F]/10 px-4 py-2.5 text-center text-sm font-semibold hover:bg-[#F6F9F4] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[#17261F]">
            View all notifications
          </button>
        </div>
      )}
    </div>
  );
}
