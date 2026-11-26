'use client';

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Maximize2, Sparkles } from 'lucide-react';
import { AssistantChat } from '@/components/assistant-chat';
import {
  ASSISTANT_API, ASSISTANT_FOOTNOTE, ASSISTANT_GREETING, ASSISTANT_PLACEHOLDER, assistantPageFor,
} from '@/lib/assistant';

// Pages that already show a full chat: no floating button there.
const HIDDEN_ON = ['/assistant', '/accounts/chat', '/products/assistant'];

/**
 * The GROZIA AI Assistant on every page: a button in the corner opens a side panel with the shared chat. The current
 * page is sent with each question (suggestions follow it); the chat stays open across pages once started.
 */
export function AssistantLauncher() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [started, setStarted] = useState(false); // mount the chat on first open, then keep it (and its conversation)
  const buttonRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const page = assistantPageFor(pathname);
  const hidden = HIDDEN_ON.some(p => pathname === p || pathname?.startsWith(p + '/'));

  useEffect(() => {
    if (!open) return;
    const button = buttonRef.current;
    panelRef.current?.querySelector<HTMLTextAreaElement>('textarea')?.focus();
    const onKey = (e: KeyboardEvent) => {
      // A confirmation dialog inside the chat handles its own Escape.
      if (e.key === 'Escape' && !document.querySelector('[aria-modal="true"]')) setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); button?.focus(); };
  }, [open]);

  if (hidden) return null;

  return (
    <>
      <button ref={buttonRef} onClick={() => { setStarted(true); setOpen(true); }} aria-label="Open GROZIA AI Assistant"
          aria-expanded={open} aria-controls="assistant-panel"
          className={`${open ? 'hidden' : 'inline-flex'} fixed bottom-5 right-5 z-40 items-center gap-2 rounded-full bg-[#17261F] px-4 py-3 font-semibold text-[#EAEFE7] shadow-lg shadow-[#17261F]/25 hover:bg-[#25392F] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#F2B705] print:hidden`}>
          <Sparkles size={18} className="text-[#F2B705]" aria-hidden="true" />
          <span className="hidden sm:inline">Ask GROZIA AI</span>
        </button>
      {started && (
        <div id="assistant-panel" ref={panelRef} role="dialog" aria-label="GROZIA AI Assistant"
          className={`${open ? 'flex' : 'hidden'} fixed inset-x-0 bottom-0 top-16 z-40 flex-col border-l border-[#17261F]/15 bg-white shadow-2xl sm:left-auto sm:w-[440px] print:hidden`}>
          <div className="min-h-0 flex-1">
            <AssistantChat api={ASSISTANT_API} infoPath={`${ASSISTANT_API}/info`} page={page} variant="panel" title="GROZIA AI Assistant"
              fallbackGreeting={ASSISTANT_GREETING} placeholder={ASSISTANT_PLACEHOLDER} footnote={ASSISTANT_FOOTNOTE}
              onClose={() => setOpen(false)} />
          </div>
          <Link href="/assistant" onClick={() => setOpen(false)}
            className="flex items-center justify-center gap-1.5 border-t border-[#17261F]/10 py-2 text-xs font-semibold text-[#17261F]/65 hover:bg-[#F6F9F4] hover:text-[#17261F] focus-visible:outline-2 focus-visible:outline-[#17261F]">
            <Maximize2 size={12} aria-hidden="true" /> Open the full assistant with all your conversations
          </Link>
        </div>
      )}
    </>
  );
}
