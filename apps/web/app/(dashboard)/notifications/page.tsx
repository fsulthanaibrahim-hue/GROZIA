'use client';

import { useEffect, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { Bell, CheckCheck, BellOff, Loader2, Megaphone } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { useCurrentUser } from '@/lib/user-context';
import { INPUT, PRIMARY_BTN } from '@/components/billing';
import { usePagedList } from '@/lib/pagination';
import { FOCUS, SECONDARY_BTN } from '@/components/billing';
import { Pagination } from '@/components/pagination';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { HeadingIcon, EmptyState } from '@/components/ui';

type Note = {
  id: number; kind: string; title: string; body: string | null; link: string | null; priority: string; created_at: string; read: boolean;
  module?: string; reference?: string | null; status_label?: string | null;
};

/** Every notification for the signed-in user (the header bell shows only the latest few). */
export default function NotificationsPage() {
  const router = useRouter();
  const me = useCurrentUser();
  // the Owner / Store Manager (who review returns) can message the cashiers; the API checks the same rule
  const canMessage = (me?.role === 'Owner' || me?.role === 'Store Manager') && (me?.pages ?? []).includes('alerts');
  const [composing, setComposing] = useState(false);
  const [unreadOnly, setUnreadOnly] = useState(false);
  const list = usePagedList<Note>(String(unreadOnly), (page, size) =>
    `/api/notifications?unread_only=${unreadOnly}&page=${page}&page_size=${size}`);
  const notes = list.items;

  const changed = () => {
    list.reload();
    window.dispatchEvent(new Event('grozia:notifications')); // keep the bell's count in step
  };

  // One click at a time; the clicked row shows "Opening…" until the new page arrives.
  const [navigating, startNavigation] = useTransition();
  const [openingId, setOpeningId] = useState<number | null>(null);
  const open = (n: Note) => {
    if (navigating) return;
    if (!n.read) {  // in the background: navigation does not wait for it
      fetch(`/api/notifications/${n.id}/read`, { method: 'POST', credentials: 'include', keepalive: true }).catch(() => {}).finally(changed);
    }
    if (!n.link) return;  // a page this user can open is chosen by the server; none -> just marked read
    setOpeningId(n.id);
    startNavigation(() => router.push(n.link!));
  };

  const readAll = async () => {
    await fetch('/api/notifications/read-all', { method: 'POST', credentials: 'include' }).catch(() => {});
    changed();
  };

  return (
    <div className="min-h-full bg-canvas text-ink" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-4xl px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
            <HeadingIcon icon={Bell} /> Notifications
          </h1>
          <div className="flex flex-wrap gap-2">
            {canMessage && (
              <button onClick={() => setComposing(c => !c)} aria-expanded={composing} className={`${SECONDARY_BTN} px-3 py-2 text-sm`}>
                <Megaphone size={16} /> Message staff
              </button>
            )}
            <button onClick={readAll} className={`${SECONDARY_BTN} px-3 py-2 text-sm`}><CheckCheck size={16} /> Mark all read</button>
          </div>
        </header>
        {composing && <Composer onDone={() => setComposing(false)} />}
        <EmailPreference />

        <div role="group" aria-label="Show" className="mb-4 flex gap-2">
          {([[false, 'All'], [true, 'Unread']] as const).map(([v, label]) => (
            <button key={label} aria-pressed={unreadOnly === v} onClick={() => setUnreadOnly(v)}
              className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${unreadOnly === v ? 'border-primary bg-primary text-on-primary' : 'border-ink/15 bg-surface text-ink/75 hover:border-ink/35'}`}>
              {label}
            </button>
          ))}
        </div>

        {list.error && <ErrorBox message={list.error} onRetry={list.reload} />}
        <section className={`${CARD} overflow-hidden`} aria-label="Notifications">
          {notes === null ? <div className="p-4"><Skeleton rows={4} h="h-12" /></div> : notes.length === 0 ? (
            <EmptyState icon={unreadOnly ? CheckCheck : BellOff} title={unreadOnly ? 'You are all caught up' : 'No notifications yet'}
              text={unreadOnly ? 'Every notification has been read.' : 'Updates about returns, shifts, low stock and messages from your manager appear here.'} />
          ) : (
            <ul className="divide-y divide-ink/8">
              {notes.map(n => (
                <li key={n.id}>
                  <button onClick={() => open(n)} disabled={navigating && openingId !== n.id} aria-busy={navigating && openingId === n.id}
                    className={`flex w-full gap-3 px-5 py-3.5 text-left hover:bg-mist disabled:opacity-60 ${FOCUS} ${n.read ? '' : 'bg-accent/8'}`}>
                    <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${n.read ? 'bg-transparent' : n.priority === 'high' || n.priority === 'urgent' ? 'bg-danger' : 'bg-inverse'}`} aria-hidden="true" />
                    <span className="min-w-0 flex-1">
                      <span className={`block ${n.read ? '' : 'font-semibold'}`}>{n.title}</span>
                      {n.body && <span className="mt-0.5 block text-sm text-ink/65">{n.body}</span>}
                      <span className="mt-0.5 block text-xs text-ink/50">
                        {n.module && <>{n.module} · </>}{n.reference && <>{n.reference} · </>}{dateTime(n.created_at)}
                        {n.status_label && <> · <span className="font-semibold text-ink/70">Now: {n.status_label}</span></>}
                        {!n.read && <span className="sr-only"> (unread)</span>}
                      </span>
                      {!n.link && <span className="mt-0.5 block text-xs italic text-ink/45">Nothing to open for your role</span>}
                      {navigating && openingId === n.id && (
                        <span role="status" className="mt-1 flex items-center gap-1.5 text-xs font-semibold text-success">
                          <Loader2 size={13} className="animate-spin" aria-hidden="true" /> Opening…
                        </span>
                      )}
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


/** A short message from the Owner / Store Manager to every cashier or one staff member (one notification each). */
function Composer({ onDone }: { onDone: () => void }) {
  const [people, setPeople] = useState<{ id: number; email: string; role: string }[]>([]);
  const [to, setTo] = useState('cashiers');
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [important, setImportant] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    getJSON<{ id: number; email: string; role: string }[]>('/api/notifications/recipients').then(r => r && setPeople(r)).catch(() => {});
  }, []);
  const sendIt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (title.trim().length < 3) { setResult({ ok: false, text: 'Write a title of at least 3 characters.' }); return; }
    setBusy(true);
    const r = await send<{ sent: number }>('/api/notifications/messages', 'POST',
      { to: to === 'cashiers' ? 'cashiers' : Number(to), title: title.trim(), body: body.trim() || null, important });
    setBusy(false);
    if (!r.ok) { setResult({ ok: false, text: r.error }); return; }
    setResult({ ok: true, text: `Sent to ${r.data.sent} ${r.data.sent === 1 ? 'person' : 'people'}.` });
    setTitle('');
    setBody('');
  };
  return (
    <form onSubmit={sendIt} className={`${CARD} mb-5 space-y-3 p-5`} aria-label="Message staff">
      <div className="grid gap-3 sm:grid-cols-[200px_minmax(0,1fr)]">
        <div>
          <label htmlFor="msg-to" className="mb-1 block text-sm font-semibold">To</label>
          <select id="msg-to" value={to} onChange={e => setTo(e.target.value)} className={INPUT}>
            <option value="cashiers">All cashiers</option>
            {people.map(p => <option key={p.id} value={p.id}>{p.email} ({p.role})</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="msg-title" className="mb-1 block text-sm font-semibold">Title</label>
          <input id="msg-title" value={title} maxLength={120} onChange={e => setTitle(e.target.value)} placeholder="For example: Count the drawer at 6 pm" className={INPUT} />
        </div>
      </div>
      <div>
        <label htmlFor="msg-body" className="mb-1 block text-sm font-semibold">Message <span className="font-normal text-ink/55">(optional)</span></label>
        <textarea id="msg-body" rows={2} maxLength={480} value={body} onChange={e => setBody(e.target.value)} className={INPUT} />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={important} onChange={e => setImportant(e.target.checked)} className="h-4 w-4 accent-ink" /> Mark as important</label>
        <div className="flex gap-2">
          <button type="button" onClick={onDone} className={`${SECONDARY_BTN} px-3 py-2 text-sm`}>Close</button>
          <button type="submit" disabled={busy} className={`${PRIMARY_BTN} px-3 py-2 text-sm`}>{busy ? 'Sending…' : 'Send'}</button>
        </div>
      </div>
      {result && <p role={result.ok ? 'status' : 'alert'} className={`rounded-md px-3 py-2 text-sm ${result.ok ? 'bg-success-soft text-success-strong' : 'border border-danger/20 bg-danger-soft text-danger-ink'}`}>{result.text}</p>}
    </form>
  );
}

type Prefs = { email_expiry_alerts: boolean; eligible_for_expiry_alerts: boolean; email: string; smtp_configured: boolean };

/** Your own choice to also receive product expiry alerts by email (Owners and Store Managers with Inventory only). */
function EmailPreference() {
  const [p, setP] = useState<Prefs | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<Prefs>('/api/notifications/preferences', ctrl.signal).then(d => d && setP(d)).catch(() => {});
    return () => ctrl.abort();
  }, []);
  if (!p?.eligible_for_expiry_alerts) return null;
  const toggle = async (on: boolean) => {
    const before = p;
    setP({ ...p, email_expiry_alerts: on });   // show the choice at once; put it back if saving fails
    setBusy(true);
    setError('');
    const r = await send<Prefs>('/api/notifications/preferences', 'PUT', { email_expiry_alerts: on });
    setBusy(false);
    if (r.ok) setP(r.data);
    else { setP(before); setError(`${r.error} Your setting was not changed.`); }
  };
  return (
    <div className={`${CARD} mb-4 flex flex-wrap items-center gap-3 px-4 py-3 text-sm`}>
      <label className="flex items-center gap-2 font-semibold">
        <input type="checkbox" checked={p.email_expiry_alerts} disabled={busy} onChange={e => toggle(e.target.checked)} className="h-4 w-4 accent-ink" />
        Also email me product expiry alerts
      </label>
      <span className="text-xs text-ink/60">Sent to {p.email}, once per alert (2 days before, the day before, on the day, and when expired).
        {!p.smtp_configured && ' Email is not set up on the server yet, so nothing can be sent.'}</span>
      {error && <span role="alert" className="w-full text-xs text-danger-strong">{error}</span>}
    </div>
  );
}
