'use client';

/**
 * Settings > Email (Owner): the SMTP setup the API is using, a connection check, a real test email and the history of
 * every customer email (failed ones can be retried). The settings live only in the API environment
 * (services/api/.env); the password is never sent to the browser.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { CheckCircle2, History, Mail, PlugZap, RotateCw, Send, XCircle } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { EMAIL_RE } from '@/lib/customers';
import { FOCUS, INPUT, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';

type Outcome = { ok?: boolean; sent?: boolean; to?: string; result: string; label: string; error: string | null; at: string | null; by?: string };
type Status = {
  configured: boolean; missing: string[]; from: string | null; host: string | null; port: number; security: string;
  username: string | null; password_set: boolean; from_name: string; timeout: number; problems: string[];
  state: 'not_configured' | 'complete'; state_label: string; last_check: Outcome | null; last_test: Outcome | null;
};
type Check = { ok: boolean; result: string; label: string; steps: { step: string; ok: boolean; detail: string }[]; error: string | null; status: Status };
type TestResult = { sent: boolean; label: string; message: string; status: Status };
type HistoryItem = {
  id: number; kind: string; label: string; recipient: string | null; status: string; status_label: string; attempts: number;
  retry_count: number; error: string | null; created_at: string; last_attempt_at: string | null; sent_at: string | null;
  return_id: number; return_number: string; product: string; can_retry: boolean;
  customer_id: number | null; customer_name: string | null; recipient_is_shop_account: boolean;
};
type HistoryPage = { items: HistoryItem[]; total: number; page: number; pages: number; counts: Record<string, number> };

const NOT_SET = <span className="italic text-ink/45">Not set</span>;
const GOOD = new Set(['complete', 'verified', 'sent']);
const TONE: Record<string, string> = {
  sent: 'bg-success-soft text-success-strong', failed: 'bg-danger-soft text-danger-ink', skipped: 'bg-warn-soft text-warn-strong',
  pending: 'bg-mist text-ink/75', sending: 'bg-mist text-ink/75',
};

function Badge({ good, children }: { good: boolean; children: React.ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${good ? 'bg-success-soft text-success-strong' : 'bg-danger-soft text-danger-ink'}`}>
      {good ? <CheckCircle2 size={13} /> : <XCircle size={13} />} {children}
    </span>
  );
}

function LastResult({ title, o, empty }: { title: string; o: Outcome | null; empty: string }) {
  return (
    <div className="rounded-lg border border-ink/12 px-3.5 py-2.5 text-sm">
      <p className="text-xs text-ink/55">{title}</p>
      {!o ? <p className="mt-0.5 text-ink/60">{empty}</p> : (
        <>
          <p className="mt-0.5 flex flex-wrap items-center gap-2"><Badge good={GOOD.has(o.result)}>{o.label}</Badge>
            <span className="text-ink/60">{o.at ? dateTime(o.at) : ''}{o.to ? ` · to ${o.to}` : ''}</span></p>
          {o.error && <p className="mt-1 break-words text-danger-ink">{o.error}</p>}
        </>
      )}
    </div>
  );
}

export function EmailSettings() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState('');
  const [check, setCheck] = useState<Check | null>(null);
  const [checking, setChecking] = useState(false);
  const [to, setTo] = useState('');
  const [sendMsg, setSendMsg] = useState<{ ok: boolean; label?: string; text: string } | null>(null);
  const [sending, setSending] = useState(false);
  const inFlight = useRef(false);

  const load = useCallback(() => {
    getJSON<Status>('/api/settings/email').then(s => s && setStatus(s)).catch(e => setError(e.message));
  }, []);
  useEffect(() => { load(); }, [load]);

  const runCheck = async () => {
    setChecking(true);
    setCheck(null);
    const r = await send<Check>('/api/settings/email/check', 'POST', {});
    setChecking(false);
    if (r.ok) { setCheck(r.data); setStatus(r.data.status); } else setError(r.error);
  };

  const sendTest = async () => {
    if (inFlight.current) return;
    const addr = to.trim();
    if (!EMAIL_RE.test(addr)) { setSendMsg({ ok: false, text: 'Enter a valid email address, like name@example.com.' }); return; }
    inFlight.current = true;
    setSending(true);
    setSendMsg(null);
    const r = await send<TestResult>('/api/settings/email/test', 'POST', { to: addr });
    inFlight.current = false;
    setSending(false);
    if (!r.ok) { setSendMsg({ ok: false, text: r.error }); return; }
    setStatus(r.data.status);
    setSendMsg({ ok: r.data.sent, label: r.data.label, text: r.data.message });
  };

  if (error) return <ErrorBox message={error} />;
  if (!status) return <Skeleton rows={3} h="h-16" />;
  const ready = status.state === 'complete';
  const rows: [string, React.ReactNode][] = [
    ['Mail server (SMTP_HOST)', status.host ?? NOT_SET],
    ['Port (SMTP_PORT)', String(status.port)],
    ['Encryption (SMTP_USE_TLS / SMTP_USE_SSL)', status.security],
    ['Login (SMTP_USERNAME)', status.username ?? NOT_SET],
    ['Password (SMTP_PASSWORD)', status.password_set ? 'Set (hidden)' : NOT_SET],
    ['Sender address (SMTP_FROM_EMAIL)', status.from ?? NOT_SET],
    ['Sender name (SMTP_FROM_NAME)', status.from_name],
  ];

  return (
    <div className="space-y-5">
      <section className={CARD} aria-label="Email settings">
        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-ink/10 px-6 py-4">
          <div>
            <h2 className="font-display flex items-center gap-2 text-lg font-semibold"><Mail size={18} /> Customer email (SMTP)</h2>
            <p className="mt-1 max-w-2xl text-sm text-ink/65">
              GROZIA emails customers about their returns and refunds through your mail server. The settings are kept on the
              server in <code className="rounded bg-mist px-1">services/api/.env</code> (never in the browser); change them there and restart the API.
            </p>
          </div>
          <span aria-label="Configuration status"><Badge good={ready}>{status.state_label}</Badge></span>
        </div>
        <div className="space-y-5 px-6 py-5">
          {!ready && (
            <div role="alert" className="rounded-lg border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">
              Customer emails cannot be sent until this is fixed (they are kept as Failed and can be retried):
              <ul className="mt-1 list-disc pl-5">{status.problems.map(p => <li key={p}>{p}</li>)}</ul>
            </div>
          )}

          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
            {rows.map(([k, v]) => (
              <div key={k}><dt className="text-xs text-ink/55">{k}</dt><dd className="break-words font-medium">{v}</dd></div>
            ))}
          </dl>

          <div className="grid gap-3 sm:grid-cols-2">
            <LastResult title="Last connection check" o={status.last_check} empty="Not checked yet." />
            <LastResult title="Last test email" o={status.last_test} empty="No test email sent yet." />
          </div>

          <div>
            <button onClick={runCheck} disabled={checking} className={SECONDARY_BTN}>
              <PlugZap size={16} /> {checking ? 'Checking…' : 'Test connection'}
            </button>
            <p className="mt-1 text-xs text-ink/55">Connects, negotiates TLS and logs in to the mail server. Nothing is sent, so this does not prove delivery.</p>
            {check && (
              <ol aria-label="Connection check" className="mt-3 space-y-1.5 text-sm">
                {check.steps.map((s, i) => (
                  <li key={i} className="flex items-start gap-2">
                    {s.ok ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-success-strong" /> : <XCircle size={16} className="mt-0.5 shrink-0 text-danger-strong" />}
                    <span className="break-words"><b>{s.step}:</b> {s.detail}</span>
                  </li>
                ))}
                <li><Badge good={check.ok}>{check.label}</Badge></li>
              </ol>
            )}
          </div>

          <div>
            <label htmlFor="email-test-to" className="mb-1.5 block text-sm font-semibold">Send a test email to</label>
            <div className="flex flex-wrap gap-2">
              <input id="email-test-to" type="email" value={to} onChange={e => setTo(e.target.value)} placeholder="you@example.com"
                maxLength={254} className={`${INPUT} max-w-sm`} />
              <button onClick={sendTest} disabled={sending || !status.configured} className={PRIMARY_BTN}>
                <Send size={16} /> {sending ? 'Sending…' : 'Send test email'}
              </button>
            </div>
            <p className="mt-1 text-xs text-ink/55">Use an inbox you can check. “Test Email Sent” means the mail server accepted it.</p>
            {sendMsg && (
              <div role={sendMsg.ok ? 'status' : 'alert'} aria-label="Test email result"
                className={`mt-2 rounded-md px-3 py-2 text-sm ${sendMsg.ok ? 'bg-success-soft text-success-strong' : 'border border-danger/20 bg-danger-soft text-danger-ink'}`}>
                {sendMsg.label && <p className="mb-1"><Badge good={sendMsg.ok}>{sendMsg.label}</Badge></p>}
                <p className="break-words">{sendMsg.text}</p>
              </div>
            )}
          </div>
        </div>
      </section>
      <EmailHistory />
    </div>
  );
}

/** Every customer email (newest first), filterable by status; failed ones can be retried here. */
function EmailHistory() {
  const [filter, setFilter] = useState('');
  const [page, setPage] = useState(1);
  const [data, setData] = useState<HistoryPage | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState<number | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const load = useCallback(() => {
    const q = new URLSearchParams({ page: String(page), page_size: '20', ...(filter ? { status: filter } : {}) });
    getJSON<HistoryPage>(`/api/settings/email/history?${q}`).then(d => { if (d) { setData(d); setError(''); } }).catch(e => setError(e.message));
  }, [filter, page]);
  useEffect(() => { load(); }, [load]);

  const retry = async (e: HistoryItem) => {
    if (busy !== null) return;
    setBusy(e.id);
    setMsg(null);
    const r = await send(`/api/returns/${e.return_id}/emails/${e.id}/retry`, 'POST', {});
    setBusy(null);
    setMsg(r.ok ? { ok: true, text: `Retried ${e.label.toLowerCase()} for ${e.return_number}.` } : { ok: false, text: r.error });
    load();
  };

  const FILTERS: [string, string][] = [['', 'All'], ['failed', 'Failed'], ['sent', 'Sent'], ['pending', 'Pending'], ['sending', 'Sending'], ['skipped', 'No address']];
  return (
    <section className={CARD} aria-label="Email history">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-ink/10 px-6 py-4">
        <h2 className="font-display flex items-center gap-2 text-lg font-semibold"><History size={18} /> Email history</h2>
        <div role="tablist" aria-label="Filter emails by status" className="flex flex-wrap gap-1.5">
          {FILTERS.map(([k, label]) => (
            <button key={k} role="tab" aria-selected={filter === k} onClick={() => { setFilter(k); setPage(1); }}
              className={`rounded-full border px-3 py-1 text-xs font-semibold ${FOCUS} ${filter === k ? 'border-primary bg-primary text-on-primary' : 'border-ink/15 bg-surface text-ink/75'}`}>
              {label}{k && data?.counts[k] ? ` (${data.counts[k]})` : ''}
            </button>
          ))}
        </div>
      </div>
      <div className="px-6 py-4">
        {error && <ErrorBox message={error} />}
        {msg && <p role={msg.ok ? 'status' : 'alert'} className={`mb-3 rounded-md px-3 py-2 text-sm ${msg.ok ? 'bg-success-soft text-success-strong' : 'border border-danger/20 bg-danger-soft text-danger-ink'}`}>{msg.text}</p>}
        {!data ? <Skeleton rows={3} h="h-12" /> : data.items.length === 0 ? (
          <p className="py-6 text-center text-sm text-ink/60">{filter ? 'No emails with this status.' : 'No customer emails yet.'}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-ink/55">
                <tr><th className="py-2 pr-3 font-medium">Email</th><th className="py-2 pr-3 font-medium">Recipient (customer)</th><th className="py-2 pr-3 font-medium">Status</th>
                  <th className="py-2 pr-3 font-medium">Attempts</th><th className="py-2 pr-3 font-medium">Last attempt</th><th className="py-2 pr-3 font-medium">Sent</th><th className="py-2 font-medium"><span className="sr-only">Actions</span></th></tr>
              </thead>
              <tbody className="divide-y divide-ink/8">
                {data.items.map(e => (
                  <tr key={e.id} className="align-top">
                    <td className="py-2.5 pr-3">
                      <p className="font-semibold">{e.label}</p>
                      <Link href={`/returns/${e.return_id}`} className="text-xs text-success underline-offset-2 hover:underline">{e.return_number}</Link>
                      <span className="text-xs text-ink/55"> · {e.product}</span>
                      {e.error && e.status !== 'sent' && <p className="mt-1 max-w-md break-words text-xs text-danger-ink">{e.error}</p>}
                    </td>
                    <td className="py-2.5 pr-3">
                      <p className="break-all">{e.recipient ?? <span className="italic text-ink/45">No address</span>}</p>
                      {e.customer_name && <p className="text-xs text-ink/55">{e.customer_name} · customer #{e.customer_id}</p>}
                      {e.recipient_is_shop_account && <p className="text-xs text-warn-strong">This is the shop’s own sending address, saved as this customer’s email.</p>}
                    </td>
                    <td className="py-2.5 pr-3"><span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONE[e.status]}`}>{e.status_label}</span></td>
                    <td className="py-2.5 pr-3 tabular-nums">{e.attempts}{e.retry_count > 0 ? ` (${e.retry_count} retr${e.retry_count === 1 ? 'y' : 'ies'})` : ''}</td>
                    <td className="whitespace-nowrap py-2.5 pr-3">{e.last_attempt_at ? dateTime(e.last_attempt_at) : '—'}</td>
                    <td className="whitespace-nowrap py-2.5 pr-3">{e.sent_at ? dateTime(e.sent_at) : '—'}</td>
                    <td className="py-2.5 text-right">
                      {e.can_retry && (e.recipient
                        ? <button onClick={() => retry(e)} disabled={busy !== null} aria-label={`Retry ${e.label} for ${e.return_number}`} className={`${SECONDARY_BTN} py-1.5 text-xs`}>
                            <RotateCw size={13} /> {busy === e.id ? 'Sending…' : 'Retry'}</button>
                        : <Link href={`/returns/${e.return_id}`} className={`${SECONDARY_BTN} py-1.5 text-xs`}>Add address</Link>)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {data.pages > 1 && (
              <div className="mt-3 flex items-center justify-end gap-2 text-sm">
                <button disabled={page <= 1} onClick={() => setPage(p => p - 1)} className={`${SECONDARY_BTN} py-1 text-xs`}>Previous</button>
                <span>Page {page} of {data.pages}</span>
                <button disabled={page >= data.pages} onClick={() => setPage(p => p + 1)} className={`${SECONDARY_BTN} py-1 text-xs`}>Next</button>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
