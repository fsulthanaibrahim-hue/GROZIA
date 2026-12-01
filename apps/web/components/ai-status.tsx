'use client';

import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, CheckCircle2, CircleDashed, KeyRound, Loader2, PlugZap, RefreshCw, Timer } from 'lucide-react';
import { fetchShared } from '@/lib/billing';
import { FOCUS } from '@/components/billing';

/**
 * The one AI status every screen shows (Settings, Dashboard analysis, AI Assistant, Accounts). It comes from
 * GET /api/ai/status, which checks the key with Anthropic (no tokens used) and never returns the key itself.
 */

export type AIStatusCode = 'NOT_CONFIGURED' | 'CONFIGURED' | 'CONNECTED' | 'INVALID_KEY' | 'SERVICE_ERROR' | 'RATE_LIMITED';
export type AIStatus = {
  status: AIStatusCode; label: string; message: string; detail: string | null; enabled: boolean; connected: boolean;
  provider: string; model: string; admin_help: string | null; checked_at: string | null;
  analysis_note: string | null; chat_note: string | null;
};

const LOOK: Record<AIStatusCode, { icon: typeof CheckCircle2; className: string }> = {
  CONNECTED: { icon: CheckCircle2, className: 'bg-[#1baf7a]/12 text-[#0E6B48]' },
  CONFIGURED: { icon: CircleDashed, className: 'bg-[#17261F]/8 text-[#17261F]/75' },
  NOT_CONFIGURED: { icon: KeyRound, className: 'bg-[#17261F]/8 text-[#17261F]/75' },
  INVALID_KEY: { icon: AlertTriangle, className: 'bg-[#C8321E]/12 text-[#9E2414]' },
  SERVICE_ERROR: { icon: PlugZap, className: 'bg-[#F2B705]/25 text-[#6B4E00]' },
  RATE_LIMITED: { icon: Timer, className: 'bg-[#F2B705]/25 text-[#6B4E00]' },
};

export function useAIStatus() {
  const [status, setStatus] = useState<AIStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async (verify = false) => {
    setChecking(verify);
    try {
      // fetchShared: one request when several components on a page ask at the same time
      const r = verify
        ? await fetch('/api/ai/status?verify=true', { credentials: 'include', cache: 'no-store' }).then(async x => ({ ok: x.ok, data: await x.json() }))
        : await fetchShared('/api/ai/status');
      if (r.ok) { setStatus(r.data as AIStatus); setError(''); } else setError('Could not read the AI status.');
    } catch {
      setError('Could not reach the server to read the AI status.');
    } finally {
      setChecking(false);
    }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
  useEffect(() => { load(); }, [load]);
  return { status, checking, error, recheck: () => load(true) };
}

export function AIStatusPill({ status }: { status: AIStatus }) {
  const look = LOOK[status.status];
  const Icon = look.icon;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded px-2 py-0.5 text-xs font-semibold ${look.className}`}>
      <Icon size={13} aria-hidden="true" /> {status.label}
    </span>
  );
}

const OFFLINE = {
  chat: 'AI chat is temporarily unavailable. I can still answer common questions from your store records.',
  analysis: 'AI analysis is temporarily unavailable. The figures shown come from your store records.',
};

/**
 * Inside a feature (analysis, chat): nothing when AI works; otherwise one plain sentence. No status codes, key names
 * or setup steps here: the Owner sees those in Settings.
 */
export function AIStatusNotice({ context, message, className = '' }: { context: 'analysis' | 'chat'; message?: string; className?: string }) {
  const { status } = useAIStatus();
  if (!status || status.enabled) return null;
  return (
    <p role="status" className={`rounded-md bg-[#F2B705]/15 px-3 py-2 text-sm text-[#17261F]/85 ${className}`}>
      {message ?? OFFLINE[context]}
    </p>
  );
}

/** Settings: the full status with a check button (the Owner can force a new check with Anthropic). */
export function AIStatusCard({ canRecheck }: { canRecheck: boolean }) {
  const { status, checking, error, recheck } = useAIStatus();
  if (!status) return <p className="mt-1 text-sm text-[#17261F]/60">{error || 'Checking status…'}</p>;
  return (
    <div className="mt-1 space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <AIStatusPill status={status} />
        <span className="text-[#17261F]/60">{status.provider} · {status.model}</span>
      </div>
      <p className="text-[#17261F]/80">{status.message}{status.detail ? ` ${status.detail}` : ''}</p>
      {status.connected && <p className="text-[#17261F]/65">AI Business Insights, the Dashboard analysis and the AI Assistant use Claude through the server; the key never reaches the browser.</p>}
      {!status.enabled && <p className="text-[#17261F]/65">{status.chat_note} {status.analysis_note}</p>}
      {status.admin_help && <p className="rounded-md bg-[#EAEFE7] px-3 py-2 text-xs text-[#17261F]/80">{status.admin_help}</p>}
      <div className="flex flex-wrap items-center gap-3 text-xs text-[#17261F]/55">
        {status.checked_at && <span>Last checked {new Date(status.checked_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</span>}
        {canRecheck && status.status !== 'NOT_CONFIGURED' && (
          <button onClick={recheck} disabled={checking}
            className={`inline-flex items-center gap-1.5 rounded-md border border-[#17261F]/20 px-2.5 py-1 font-semibold text-[#17261F] hover:bg-[#EAEFE7] disabled:opacity-60 ${FOCUS}`}>
            {checking ? <Loader2 size={13} className="animate-spin" /> : <RefreshCw size={13} />} Check connection
          </button>
        )}
      </div>
      {error && <p role="alert" className="text-xs text-red-800">{error}</p>}
    </div>
  );
}
