'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { CheckCircle2, AlertCircle, X } from 'lucide-react';

export type NoticeState = { kind: 'success' | 'error'; text: string; id: number } | null;

/** A single success/error message that clears itself after a few seconds (errors stay until dismissed). */
export function useNotice() {
  const [notice, setNotice] = useState<NoticeState>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const show = useCallback((kind: 'success' | 'error', text: string) => {
    if (timer.current) clearTimeout(timer.current);
    setNotice({ kind, text, id: Date.now() });
    if (kind === 'success') timer.current = setTimeout(() => setNotice(null), 4000);
  }, []);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  return { notice, show, clear: () => setNotice(null) };
}

export function Notice({ notice, onClose }: { notice: NoticeState; onClose?: () => void }) {
  if (!notice) return <div aria-live="polite" className="sr-only" />;
  const ok = notice.kind === 'success';
  return (
    <div
      key={notice.id}
      role={ok ? 'status' : 'alert'}
      aria-live={ok ? 'polite' : 'assertive'}
      className={`mb-4 flex items-start gap-2 rounded-md border px-3 py-2.5 text-sm ${
        ok ? 'border-success/30 bg-success/10 text-success-strong' : 'border-danger/20 bg-danger-soft text-danger-ink'
      }`}
    >
      {ok ? <CheckCircle2 size={18} className="mt-px shrink-0" /> : <AlertCircle size={18} className="mt-px shrink-0" />}
      <span className="flex-1">{notice.text}</span>
      {onClose && (
        <button onClick={onClose} aria-label="Dismiss" className="rounded p-0.5 hover:bg-ink/5">
          <X size={16} />
        </button>
      )}
    </div>
  );
}
