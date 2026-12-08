'use client';

import { useCallback, useEffect, useRef, useState, useTransition } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { Bell, CheckCheck, Loader2 } from 'lucide-react';
import { dateTime, fetchShared } from '@/lib/billing';
import { hardRedirect } from '@/lib/navigation';

type Note = {
  id: number; kind: string; title: string; body: string | null; link: string | null; priority: string; created_at: string; read: boolean;
  module?: string; reference?: string | null; status_label?: string | null;
};
// GROZIA has no push channel, so a light background check is needed to learn about notifications from other users.
const CHECK_EVERY_MS = 120_000;  // while someone is using the page (visible tab, recent input)
const IDLE_AFTER_MS = 5 * 60_000; // no mouse/keyboard/touch/scroll for this long: stop checking until they are back
const DEDUPE_MS = 2_000;          // calls this close together (e.g. React dev double-mount) share one request
const ACTION_SETTLE_MS = 250;     // several 'grozia:notifications' events in a row (one user action) -> one request
const SHARED_KEY = 'grozia:unread'; // the latest count, shared by every open GROZIA tab (one request for all of them)
const FRESH_MS = CHECK_EVERY_MS / 2; // a result another tab got this recently is used instead of asking again

type Shared = { t: number; count: number; urgent: number };
const readShared = (): Shared | null => {
  try { const v = JSON.parse(localStorage.getItem(SHARED_KEY) || 'null'); return v && typeof v.t === 'number' ? v : null; } catch { return null; }
};
const writeShared = (v: Shared) => { try { localStorage.setItem(SHARED_KEY, JSON.stringify(v)); } catch { /* private mode: fine */ } };

/**
 * Header bell - the only place that asks for the unread count (it lives in the dashboard layout, so moving between
 * pages does not remount it). The count is fetched on load, right after the user's own actions (window event
 * 'grozia:notifications', bursts merged into one request), and otherwise every 2 minutes - but only while the tab is
 * visible AND the user has been active in the last 5 minutes. Open tabs share one result (localStorage), so a second
 * tab does not ask again. When the count changes it announces 'grozia:notifications-changed' so open lists refresh.
 */
export function NotificationBell() {
  const router = useRouter();
  const pathname = usePathname();
  // Opening a notification: the list stays open on that item ("Opening…") until the new page has arrived, then the
  // page change closes it. One at a time, so a second click cannot start a second navigation.
  const [navigating, startNavigation] = useTransition();
  const [openingId, setOpeningId] = useState<number | null>(null);
  const [count, setCount] = useState(0);
  const [urgent, setUrgent] = useState(0);
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState<Note[] | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const lastCheck = useRef(0);
  const inFlight = useRef(false);
  const lastCount = useRef<number | null>(null);
  // Set by the effect below: (re)starts the timer for the regular check, one interval from now.
  const scheduleNext = useRef<() => void>(() => {});

  const apply = useCallback((d: { count: number; urgent: number }) => {
    setCount(d.count);
    setUrgent(d.urgent);
    if (lastCount.current !== null && lastCount.current !== d.count) window.dispatchEvent(new Event('grozia:notifications-changed'));
    lastCount.current = d.count;
  }, []);

  /** `force`: the user just changed something, so always ask; otherwise use a fresh result from any tab if there is one. */
  const refreshCount = useCallback(async (force = false) => {
    const now = Date.now();
    scheduleNext.current();  // the regular check is always one interval after the latest one, whatever triggered it
    if (inFlight.current || (!force && now - lastCheck.current < DEDUPE_MS)) return;
    const shared = readShared();
    if (!force && shared && now - shared.t < FRESH_MS) {  // another tab asked moments ago (tabs fire together)
      lastCheck.current = shared.t;
      apply(shared);
      return;
    }
    inFlight.current = true;
    lastCheck.current = now;
    try {
      const r = await fetchShared('/api/notifications/unread-count');
      if (r.status === 401) {
        // Signed out or the session expired: stop checking and go to the login page (as every other request does).
        hardRedirect('/login');
        return;
      }
      if (r.ok) {
        const d = r.data as { count: number; urgent: number };
        writeShared({ t: Date.now(), count: d.count, urgent: d.urgent });
        apply(d);
      }
    } catch {
      /* offline or API restarting: the next check will catch up */
    } finally {
      inFlight.current = false;
    }
  }, [apply]);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let active = true;
    let lastInput = Date.now();
    const idle = () => Date.now() - lastInput > IDLE_AFTER_MS;
    const schedule = () => {
      clearTimeout(timer);
      if (!active) return;  // unmounted: never reschedule
      timer = setTimeout(() => {
        // Hidden tab or nobody at the screen: no request. Activity or returning to the tab checks again (if stale).
        if (document.visibilityState === 'visible' && !idle()) refreshCount();
      }, CHECK_EVERY_MS);
    };
    scheduleNext.current = schedule;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading an external system (the server's unread count)
    refreshCount();
    const stale = () => Date.now() - lastCheck.current > CHECK_EVERY_MS;
    const onVisible = () => { if (document.visibilityState === 'visible' && stale()) refreshCount(); };
    const onInput = () => {
      const wasIdle = idle();
      lastInput = Date.now();
      if (wasIdle && stale()) refreshCount();  // back at the screen after a break: catch up once, then the timer resumes
    };
    const onOtherTab = (e: StorageEvent) => {  // another tab fetched the count: show it here too, no request
      if (e.key !== SHARED_KEY || !e.newValue) return;
      try { const v = JSON.parse(e.newValue) as Shared; lastCheck.current = v.t; apply(v); schedule(); } catch { /* ignore */ }
    };
    let settle: ReturnType<typeof setTimeout> | undefined;
    const onAction = () => {  // e.g. an alert was opened or a notification read; a burst of events -> one request
      clearTimeout(settle);
      settle = setTimeout(() => refreshCount(true), ACTION_SETTLE_MS);
    };
    const inputs = ['pointerdown', 'keydown', 'wheel', 'touchstart'] as const;
    inputs.forEach(ev => window.addEventListener(ev, onInput, { passive: true }));
    document.addEventListener('visibilitychange', onVisible);
    window.addEventListener('storage', onOtherTab);
    window.addEventListener('grozia:notifications', onAction);
    return () => {
      active = false;
      scheduleNext.current = () => {};
      clearTimeout(timer);
      clearTimeout(settle);
      inputs.forEach(ev => window.removeEventListener(ev, onInput));
      document.removeEventListener('visibilitychange', onVisible);
      window.removeEventListener('storage', onOtherTab);
      window.removeEventListener('grozia:notifications', onAction);
    };
  }, [refreshCount, apply]);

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

  // Any page change (a notification link, the sidebar, the browser back button) closes the list.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- navigating closes the dropdown
    setOpen(false);
    setOpeningId(null);
  }, [pathname]);
  // A navigation that ended without a page change (rare) must not leave the item stuck on "Opening…".
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- clearing the pending marker when the transition ends
    if (!navigating) setOpeningId(null);
  }, [navigating]);

  /** Mark read, then open the notification's page in the main content area (the server picks a page this user can
   *  open, or none). Without a page the list stays open and the item just shows as read. */
  const openNote = (n: Note) => {
    if (openingId !== null || navigating) return;
    if (!n.read) {  // in the background: navigation does not wait for it
      setNotes(ns => (ns ?? []).map(x => (x.id === n.id ? { ...x, read: true } : x)));
      fetch(`/api/notifications/${n.id}/read`, { method: 'POST', credentials: 'include', keepalive: true })
        .catch(() => {}).finally(() => refreshCount(true));
    }
    if (!n.link) return;                       // nothing this user can open: stays in the list, now read
    if (n.link === pathname) { setOpen(false); return; }  // already on that page
    setOpeningId(n.id);
    startNavigation(() => router.push(n.link!));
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
        className="relative rounded p-1 text-ink/55 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
      >
        <Bell size={20} />
        {count > 0 && (
          <span className={`absolute -right-1.5 -top-1.5 min-w-[18px] rounded-full px-1 text-center text-[11px] font-bold leading-[18px] ${urgent ? 'bg-danger-fill text-white' : 'bg-primary text-on-primary'}`}>
            {count > 99 ? '99+' : count}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-50 mt-2 w-[min(92vw,360px)] overflow-hidden rounded-xl border border-ink/15 bg-surface text-ink shadow-xl" role="dialog" aria-label="Notifications">
          <div className="flex items-center justify-between border-b border-ink/10 px-4 py-3">
            <p className="font-semibold">Notifications</p>
            {count > 0 && (
              <button onClick={readAll} className="flex items-center gap-1 text-xs font-semibold text-ink/70 hover:text-ink">
                <CheckCheck size={14} /> Mark all read
              </button>
            )}
          </div>
          <ul className="max-h-[60vh] overflow-y-auto">
            {notes === null ? (
              <li className="px-4 py-6 text-center text-sm text-ink/55">Loading…</li>
            ) : notes.length === 0 ? (
              <li className="px-4 py-6 text-center text-sm text-ink/55">You&rsquo;re all caught up.</li>
            ) : (
              notes.map(n => (
                <li key={n.id} className="border-b border-ink/8 last:border-b-0">
                  <button onClick={() => openNote(n)} disabled={openingId !== null && openingId !== n.id} aria-busy={openingId === n.id}
                    className={`flex w-full gap-3 px-4 py-3 text-left hover:bg-mist disabled:opacity-60 ${n.read ? '' : 'bg-accent/8'}`}>
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read ? 'bg-transparent' : n.priority === 'high' || n.priority === 'urgent' ? 'bg-danger' : 'bg-inverse'}`} aria-hidden="true" />
                    <span className="min-w-0">
                      <span className={`block text-sm ${n.read ? '' : 'font-semibold'}`}>{n.title}</span>
                      {n.body && <span className="mt-0.5 block line-clamp-2 text-xs text-ink/65">{n.body}</span>}
                      <span className="mt-0.5 block text-[11px] text-ink/50">
                        {n.module && <>{n.module} · </>}{n.reference && <>{n.reference} · </>}{dateTime(n.created_at)}
                        {n.status_label && <> · <span className="font-semibold text-ink/70">Now: {n.status_label}</span></>}
                        {!n.read && <span className="sr-only"> (unread)</span>}
                      </span>
                      {!n.link && <span className="mt-0.5 block text-[11px] italic text-ink/45">Nothing to open for your role</span>}
                      {openingId === n.id && (
                        <span role="status" className="mt-1 flex items-center gap-1.5 text-[11px] font-semibold text-success">
                          <Loader2 size={12} className="animate-spin" aria-hidden="true" /> Opening…
                        </span>
                      )}
                    </span>
                  </button>
                </li>
              ))
            )}
          </ul>
          <button onClick={() => { setOpen(false); router.push('/notifications'); }}
            className="block w-full border-t border-ink/10 px-4 py-2.5 text-center text-sm font-semibold hover:bg-mist focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-ink">
            View all notifications
          </button>
        </div>
      )}
    </div>
  );
}
