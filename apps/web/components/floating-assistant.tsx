'use client';

import { useEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { BotMessageSquare, X } from 'lucide-react';
import { AssistantChat } from '@/components/assistant-chat';
import { ASSISTANT_API, ASSISTANT_FOOTNOTE, ASSISTANT_GREETING, ASSISTANT_PLACEHOLDER, type AssistantPage } from '@/lib/assistant';

const OFFLINE_NOTE = 'AI chat is temporarily unavailable. Please try again later. Common questions are still answered from your store records.';

/** Which part of GROZIA the person is on, sent with each question so answers and suggestions fit the page. */
function pageFor(path: string | null): AssistantPage {
  const p = path ?? '';
  const first: [string, AssistantPage][] = [
    ['/billing', 'billing'], ['/returns', 'returns'], ['/products', 'inventory'], ['/customers', 'customers'], ['/accounts', 'accounts'],
    ['/alerts', 'alerts'], ['/complaints', 'complaints'], ['/notifications', 'notifications'], ['/settings', 'settings'], ['/assistant', 'assistant'],
  ];
  return first.find(([prefix]) => p === prefix || p.startsWith(prefix + '/'))?.[1] ?? 'dashboard';
}

/**
 * The GROZIA AI Assistant on every signed-in page (rendered once, by the dashboard layout): a small round button in the
 * bottom-right corner opens a compact chat window above it. Same chat, same API and same permissions as the AI Assistant
 * page - nothing new on the server. The chat is created on first open (no requests before that) and then kept, hidden,
 * so closing and reopening keeps the conversation. The page underneath never changes.
 */
export function FloatingAssistant() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [started, setStarted] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const windowRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const button = buttonRef.current;
    const t = setTimeout(() => windowRef.current?.querySelector<HTMLTextAreaElement>('textarea')?.focus(), 60);
    const onKey = (e: KeyboardEvent) => {
      // dialogs inside the chat (delete / clear) handle their own Escape
      if (e.key === 'Escape' && !document.querySelector('[aria-modal="true"]')) setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => { clearTimeout(t); document.removeEventListener('keydown', onKey); button?.focus(); };
  }, [open]);

  const toggle = () => { setStarted(true); setOpen(o => !o); };

  return (
    <div className="print:hidden">
      {started && (
        <div id="floating-assistant" ref={windowRef} role="dialog" aria-label="GROZIA AI Assistant" aria-hidden={!open}
          className={`fixed z-40 flex flex-col overflow-hidden rounded-2xl border border-[#17261F]/12 bg-white shadow-[0_24px_60px_-12px_rgb(23_38_31/0.35)]
            inset-x-2 top-[4.5rem] bottom-[5.25rem] sm:inset-x-auto sm:top-auto sm:right-5 sm:bottom-24 sm:h-[min(600px,calc(100dvh-8.5rem))] sm:w-[390px]
            origin-bottom-right transition duration-200 ease-out motion-reduce:transition-none
            ${open ? 'visible translate-y-0 scale-100 opacity-100' : 'pointer-events-none invisible translate-y-3 scale-95 opacity-0'}`}>
          <AssistantChat api={ASSISTANT_API} infoPath={`${ASSISTANT_API}/info`} page={pageFor(pathname)} variant="panel" title="GROZIA AI Assistant"
            fallbackGreeting={ASSISTANT_GREETING} placeholder={ASSISTANT_PLACEHOLDER} footnote={ASSISTANT_FOOTNOTE} offlineNote={OFFLINE_NOTE}
            onClose={() => setOpen(false)} />
        </div>
      )}

      <div className="group fixed bottom-4 right-4 z-40 sm:bottom-5 sm:right-5">
        <button ref={buttonRef} onClick={toggle} aria-label={open ? 'Close GROZIA AI chat' : 'Chat with GROZIA AI'} aria-expanded={open}
          aria-controls={started ? 'floating-assistant' : undefined}
          className="flex h-14 w-14 items-center justify-center rounded-full bg-[#F2B705] text-[#17261F] shadow-[0_10px_24px_-6px_rgb(184_134_11/0.55)] ring-4 ring-white/70 transition duration-200 hover:scale-105 hover:bg-[#E5AB00] active:scale-95 active:bg-[#D19C00] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F] motion-reduce:transition-none">
          {open ? <X size={24} aria-hidden="true" /> : <BotMessageSquare size={26} aria-hidden="true" />}
        </button>
        {!open && (
          <span role="tooltip" className="pointer-events-none absolute bottom-1/2 right-[4.25rem] translate-y-1/2 whitespace-nowrap rounded-lg bg-[#17261F] px-3 py-1.5 text-xs font-semibold text-white opacity-0 shadow-lg transition group-hover:opacity-100 group-focus-within:opacity-100">
            Chat with GROZIA AI
          </span>
        )}
      </div>
    </div>
  );
}
