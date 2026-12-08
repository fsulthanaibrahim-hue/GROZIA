'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Check, Database, Eraser, Loader2, Menu, MessageSquarePlus, Pencil, Send, Square, Trash2, X,
} from 'lucide-react';
import { dateTime, errorMessage, getJSON } from '@/lib/billing';
import { ChatMessage, askAI } from '@/lib/ai';
import { FOCUS, Modal, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox } from '@/components/accounts-ui';
import { Answer } from '@/components/ai-insights';
import { RobotMascot } from '@/components/robot-mascot';
import type { ChatActivity } from '@/lib/robot';
import { AIStatusNotice } from '@/components/ai-status';
import { Pagination } from '@/components/pagination';
import type { Paged } from '@/lib/pagination';

/**
 * The one ChatGPT-style chat used by GROZIA's assistants: the universal GROZIA AI Assistant (/api/ai/assistant, on its
 * own page and in the panel on every page) and the Accounts assistant (/api/ai/finance).
 * Every figure comes from the backend (read-only lookups on the database, explained by Claude); conversations are stored
 * per user on the server and can be reopened, renamed, cleared and deleted.
 */

const MAX = 500;
const CONV_PAGE_SIZE = 20; // conversations per page in the history list (newest first)

export type ChatInfo = {
  configured: boolean; model: string; greeting: string; suggestions?: string[]; role?: string;
  setup_problem?: string | null; // why AI answers are off (from the API; the key itself is never sent)
};
type Conversation = { id: number; title: string; updated_at: string; messages: number };

async function call(path: string, method: 'POST' | 'PATCH' | 'DELETE', body?: unknown): Promise<unknown> {
  const res = await fetch(path, {
    method, credentials: 'include', headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new Error(await errorMessage(res, 'Something went wrong. Please try again.'));
  return res.status === 204 ? null : res.json();
}

export function AssistantChat({
  api, title, infoPath, page, variant = 'page', fallbackGreeting, fallbackSuggestions = [], placeholder, footnote, offlineNote, onClose, onActivity,
}: {
  api: string;                    // '/api/ai/assistant' or '/api/ai/finance'
  title: string;                  // header text when no named chat is open
  infoPath: string;               // e.g. '/api/ai/assistant/info'
  page?: string | null;           // current GROZIA page, sent with questions (universal assistant)
  variant?: 'page' | 'panel';     // full page with a sidebar, or the slide-over panel
  fallbackGreeting: string;
  fallbackSuggestions?: string[];
  placeholder: string;
  footnote: string;
  offlineNote?: string;           // the sentence shown when AI is unavailable (default: a general one)
  onClose?: () => void;           // panel: close button
  onActivity?: (a: ChatActivity) => void;  // what the chat is doing (the robot companion's body language)
}) {
  const [info, setInfo] = useState<ChatInfo | null>(null);
  const [convs, setConvs] = useState<Conversation[] | null>(null);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loadingChat, setLoadingChat] = useState(false);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [lastQuestion, setLastQuestion] = useState('');
  const [sidebar, setSidebar] = useState(false); // phones and the panel: the chat list opens as an overlay
  const [confirm, setConfirm] = useState<{ kind: 'delete' | 'clear'; conv: Conversation } | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const panel = variant === 'panel';

  // Visual only: typing = listening, waiting for the first words = thinking, words arriving = responding.
  const lastMsg = messages[messages.length - 1];
  const activity: ChatActivity = busy ? (lastMsg?.role === 'assistant' && lastMsg.content ? 'responding' : 'thinking')
    : question.trim() ? 'listening' : 'idle';
  useEffect(() => { onActivity?.(activity); }, [activity, onActivity]);

  // The history is paged on the server: every conversation stays reachable, newest first.
  const [convPage, setConvPage] = useState(1);
  const [convPages, setConvPages] = useState(1);
  const convPageRef = useRef(1);
  const loadList = useCallback(async (target?: number) => {
    const want = target ?? convPageRef.current;
    try {
      const d = await getJSON<Paged<Conversation>>(`${api}/conversations?page=${want}&page_size=${CONV_PAGE_SIZE}`);
      if (!d) return;
      convPageRef.current = d.page; // the server moves a page past the end (after a delete) back to the last one
      setConvPage(d.page);
      setConvPages(d.pages);
      setConvs(d.items);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [api]);

  useEffect(() => {
    loadList();
    return () => abortRef.current?.abort();
  }, [loadList]);

  // The greeting and suggestions depend on the user's access and the page they are on.
  useEffect(() => {
    const q = page ? `?page=${encodeURIComponent(page)}` : '';
    getJSON<ChatInfo>(`${infoPath}${q}`).then(i => i && setInfo(i)).catch(e => setError((e as Error).message));
  }, [infoPath, page]);

  // Newest message in view: scroll the message list only, never the page.
  useEffect(() => { const el = listRef.current; if (el) el.scrollTop = el.scrollHeight; }, [messages, status]);

  const open = async (c: Conversation) => {
    if (busy) return;
    setSidebar(false);
    setActiveId(c.id);
    setError('');
    setLoadingChat(true);
    try {
      const d = await getJSON<{ messages: ChatMessage[] }>(`${api}/conversations/${c.id}`);
      setMessages(d?.messages ?? []);
    } catch (e) {
      setError((e as Error).message);
      setMessages([]);
    } finally {
      setLoadingChat(false);
      inputRef.current?.focus();
    }
  };

  const newChat = async () => {
    if (busy) return;
    setSidebar(false);
    setError('');
    try {
      const c = (await call(`${api}/conversations`, 'POST')) as Conversation;
      setActiveId(c.id);
      setMessages([]);
      await loadList(1); // the new chat is the newest: show the first page
    } catch (e) {
      setError((e as Error).message);
    }
    inputRef.current?.focus();
  };

  // Typing and sending never depend on the AI being configured: the backend answers every question, and when AI is not
  // set up it says so (HTTP 503 with the reason), which is shown in the chat. busyRef blocks a double send at once,
  // before React has re-rendered with busy=true.
  const busyRef = useRef(false);
  const send = useCallback(async (raw: string) => {
    const text = raw.trim();
    if (!text || busyRef.current) return;
    if (text.length > MAX) { setError(`Please keep questions under ${MAX} characters.`); return; }
    busyRef.current = true;
    setError('');
    setQuestion('');
    setLastQuestion(text);
    setBusy(true);
    setStatus('Thinking…');
    const used: string[] = [];
    setMessages(m => [...m, { role: 'user', content: text }, { role: 'assistant', content: '' }]);
    const update = (fn: (a: ChatMessage) => ChatMessage) => setMessages(m => [...m.slice(0, -1), fn(m[m.length - 1])]);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      await askAI(text, activeId, {
        conversation: d => setActiveId(d.id),
        status: d => { used.push(d.text); setStatus(`${d.text}…`); update(a => ({ ...a, data_used: [...used] })); },
        text: d => { setStatus(''); update(a => ({ ...a, content: a.content + d.delta })); },
        reset: () => update(a => ({ ...a, content: '' })),
        done: d => update(a => ({ ...a, id: d.message_id, status: d.status, data_used: d.data_used })),
        error: d => update(a => ({ ...a, content: d.message, status: 'error' })),
      }, ctrl.signal, api, page ? { page } : {});
    } catch (e) {
      if ((e as Error).name === 'AbortError') {
        update(a => ({ ...a, content: a.content || 'Stopped.', status: a.content ? a.status : 'stopped' }));
      } else {
        // The request was refused or failed (AI not configured, rate limit, network): keep the question on screen with
        // the server's reason under it, and put the text back in the box so it can be sent again.
        const message = (e as Error).message || 'The assistant could not answer right now. Please try again.';
        update(a => (a.content ? a : { ...a, content: message, status: 'error' }));
        setQuestion(q => q || text);
      }
    } finally {
      busyRef.current = false;
      setBusy(false);
      setStatus('');
      loadList(1); // the chat just answered moves to the top of the list
      inputRef.current?.focus();
    }
  }, [activeId, loadList, api, page]);

  const rename = async (c: Conversation, t: string) => {
    const name = t.trim();
    if (!name || name === c.title) return;
    try {
      await call(`${api}/conversations/${c.id}`, 'PATCH', { title: name });
      await loadList();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const confirmAction = async () => {
    if (!confirm) return;
    const { kind, conv } = confirm;
    setConfirm(null);
    try {
      await call(`${api}/conversations/${conv.id}${kind === 'clear' ? '/messages' : ''}`, 'DELETE');
      if (conv.id === activeId) {
        setMessages([]);
        if (kind === 'delete') setActiveId(null);
      }
      await loadList();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const active = convs?.find(c => c.id === activeId) ?? null;
  const suggestions = info?.suggestions?.length ? info.suggestions : fallbackSuggestions;

  const history = (
    <aside
      className={panel
        ? `${sidebar ? 'flex' : 'hidden'} absolute inset-0 z-20 flex-col bg-surface`
        : `${CARD} ${sidebar ? 'fixed inset-x-4 top-24 bottom-4 z-40 flex' : 'hidden'} flex-col lg:static lg:flex lg:h-[calc(100dvh-15rem)] lg:min-h-[520px]`}
      aria-label="Conversations">
      <div className="flex items-center gap-2 border-b border-ink/10 p-3">
        <button onClick={newChat} disabled={busy}
          className={`flex flex-1 items-center justify-center gap-2 rounded-md bg-primary px-3 py-2.5 text-sm font-semibold text-on-primary hover:bg-primary-hover disabled:opacity-50 ${FOCUS}`}>
          <MessageSquarePlus size={16} /> New chat
        </button>
        <button onClick={() => setSidebar(false)} aria-label="Close conversations" className={`rounded-md p-2 ${panel ? '' : 'lg:hidden'} ${FOCUS}`}><X size={18} /></button>
      </div>
      <div className="flex-1 overflow-y-auto p-2">
        {convs === null ? (
          <div className="space-y-2 p-1">{[0, 1, 2].map(i => <div key={i} className="h-10 animate-pulse rounded bg-canvas" />)}</div>
        ) : convs.length === 0 ? (
          <p className="px-2 py-6 text-center text-sm text-ink/55">No conversations yet. Ask your first question.</p>
        ) : (
          <ul className="space-y-0.5">
            {convs.map(c => (
              <ConversationItem key={c.id} c={c} active={c.id === activeId} disabled={busy} alwaysShowActions={panel}
                onOpen={() => open(c)} onRename={t => rename(c, t)}
                onDelete={() => setConfirm({ kind: 'delete', conv: c })} />
            ))}
          </ul>
        )}
      </div>
      <Pagination page={convPage} pages={convPages} onPage={p => loadList(p)} label="Conversations" compact />
      <p className="border-t border-ink/10 px-3 py-2 text-[11px] text-ink/50">Only you can see your conversations.</p>
    </aside>
  );

  return (
    <div className={panel ? 'relative flex h-full min-h-0 flex-col' : 'relative grid gap-4 lg:grid-cols-[270px_minmax(0,1fr)]'}>
      {history}

      <section aria-label="Chat"
        className={panel ? 'flex min-h-0 flex-1 flex-col' : `${CARD} flex h-[calc(100dvh-13rem)] min-h-[480px] flex-col lg:h-[calc(100dvh-15rem)] lg:min-h-[520px]`}>
        <header className="flex items-center gap-1.5 border-b border-ink/10 px-3 py-2.5 sm:px-4">
          <button onClick={() => setSidebar(true)} aria-label="Show conversations" className={`rounded-md p-2 ${panel ? '' : 'lg:hidden'} ${FOCUS}`}><Menu size={18} /></button>
          {panel && <RobotMascot size={32} />}
          <h2 className="font-display min-w-0 flex-1 truncate text-base font-semibold">
            {active && active.title !== 'New chat' ? active.title : title}
          </h2>
          {panel && (
            <button onClick={newChat} disabled={busy} aria-label="New chat" title="New chat"
              className={`rounded-md p-2 text-ink/70 hover:bg-mist disabled:opacity-50 ${FOCUS}`}><MessageSquarePlus size={17} /></button>
          )}
          {active && messages.length > 0 && (
            <button onClick={() => setConfirm({ kind: 'clear', conv: active })} disabled={busy} aria-label="Clear chat" title="Clear chat"
              className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-sm font-semibold text-ink/70 hover:bg-mist disabled:opacity-50 ${FOCUS}`}>
              <Eraser size={15} /> {!panel && <span className="hidden sm:inline">Clear chat</span>}
            </button>
          )}
          {onClose && (
            <button onClick={onClose} aria-label="Close assistant" className={`rounded-md p-2 text-ink/70 hover:bg-mist ${FOCUS}`}><X size={18} /></button>
          )}
        </header>

        <div ref={listRef} className={`flex-1 space-y-4 overflow-y-auto py-4 ${panel ? 'px-3' : 'px-3 sm:px-6'}`} aria-live="polite">
          {loadingChat ? (
            <div className="flex h-full items-center justify-center text-sm text-ink/60"><Loader2 className="mr-2 animate-spin" size={16} /> Loading conversation…</div>
          ) : messages.length === 0 ? (
            <Welcome title={title} info={info} greeting={info?.greeting ?? fallbackGreeting} suggestions={suggestions} compact={panel} offlineNote={offlineNote} onPick={q => send(q)} />
          ) : messages.map((m, i) => m.role === 'user' ? (
            <div key={i} className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap break-words rounded-2xl rounded-br-sm bg-primary px-4 py-2.5 text-sm text-on-primary">{m.content}</div>
          ) : (
            <div key={i} className="flex gap-2.5">
              <RobotMascot size={28} className="mt-0.5" />
              <div className={`min-w-0 max-w-[92%] rounded-2xl rounded-tl-sm px-4 py-2.5 text-sm leading-relaxed ${m.status === 'error' ? 'bg-danger/8 text-danger-ink' : 'bg-mist'}`}>
                {m.content ? <Answer text={m.content} /> : (
                  <span className="inline-flex items-center gap-2 text-ink/60"><Loader2 size={14} className="animate-spin" /> {status || 'Thinking…'}</span>
                )}
                {m.content && busy && i === messages.length - 1 && status && <p className="mt-1 text-xs text-ink/55">{status}</p>}
                {!!m.data_used?.length && (
                  <p className="mt-2 flex flex-wrap items-center gap-1 text-[11px] text-ink/55"><Database size={11} /> {m.data_used.join(' · ')}</p>
                )}
              </div>
            </div>
          ))}
        </div>

        {error && (
          <div className="px-3 pb-2 sm:px-4">
            <ErrorBox message={error} onRetry={lastQuestion && !busy ? () => send(lastQuestion) : undefined} />
          </div>
        )}
        <form onSubmit={e => { e.preventDefault(); send(question); }} className="border-t border-ink/10 p-3">
          <div className="flex items-end gap-2">
            <label htmlFor={`chat-input-${variant}`} className="sr-only">{placeholder}</label>
            <textarea id={`chat-input-${variant}`} ref={inputRef} rows={1} maxLength={MAX} value={question}
              onChange={e => setQuestion(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(question); } }}
              placeholder={placeholder}
              className="max-h-40 min-h-[46px] flex-1 resize-none rounded-xl border border-ink/20 bg-field px-3.5 py-3 text-sm outline-none focus:border-ink focus:ring-4 focus:ring-ink/15 disabled:bg-mist disabled:opacity-70" />
            {busy ? (
              <button type="button" onClick={() => abortRef.current?.abort()} aria-label="Stop"
                className={`inline-flex h-[46px] items-center gap-2 rounded-xl border border-ink/25 px-4 font-semibold hover:bg-canvas ${FOCUS}`}>
                <Square size={14} /> {!panel && <span className="hidden sm:inline">Stop</span>}
              </button>
            ) : (
              <button type="submit" disabled={!question.trim()} aria-label="Send"
                className={`inline-flex h-[46px] items-center gap-2 rounded-xl bg-primary px-4 font-semibold text-on-primary hover:bg-primary-hover disabled:opacity-50 ${FOCUS}`}>
                <Send size={16} /> {!panel && <span className="hidden sm:inline">Send</span>}
              </button>
            )}
          </div>
          <p className="mt-1.5 flex justify-between gap-3 text-[11px] text-ink/50">
            <span>{footnote}</span>
            {question.length > MAX - 100 && <span className="shrink-0 tabular-nums">{question.length}/{MAX}</span>}
          </p>
        </form>
      </section>

      {sidebar && !panel && <div className="fixed inset-0 z-30 bg-ink/40 lg:hidden" onClick={() => setSidebar(false)} aria-hidden="true" />}

      {confirm && (
        <Modal title={confirm.kind === 'delete' ? 'Delete conversation?' : 'Clear this chat?'} onClose={() => setConfirm(null)}
          footer={<>
            <button onClick={() => setConfirm(null)} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
            <button onClick={confirmAction} className={`flex-1 rounded-md bg-danger-fill px-4 py-2.5 font-semibold text-white hover:bg-danger-hover ${FOCUS}`}>
              {confirm.kind === 'delete' ? 'Delete' : 'Clear'}
            </button>
          </>}>
          <p className="px-6 py-5 text-ink/80">
            {confirm.kind === 'delete'
              ? <>&ldquo;{confirm.conv.title}&rdquo; and its messages will be deleted. Your business records are not affected.</>
              : <>All messages in this chat will be removed and the assistant will forget its earlier context.</>}
          </p>
        </Modal>
      )}
    </div>
  );
}

/** The greeting from the server names what this user may ask about (it depends on their access and the page). Its
 *  opening "Hello! I'm ..." sentence and closing question repeat the welcome line above it, so only the middle shows. */
const greetingDetail = (greeting: string) =>
  greeting.replace(/^\s*Hello!\s*I'm[^.]*\.\s*/, '').replace(/\s*What would you like to know[^?]*\?\s*$/, '').trim();

function Welcome({ title, info, greeting, suggestions, compact, offlineNote, onPick }: {
  title: string; info: ChatInfo | null; greeting: string; suggestions: string[]; compact: boolean; offlineNote?: string; onPick: (q: string) => void;
}) {
  const detail = greetingDetail(greeting);
  return (
    <div className={`mx-auto flex max-w-xl flex-col items-center text-center ${compact ? 'py-4' : 'py-6 sm:py-10'}`}>
      <RobotMascot variant="figure" mode="welcome" size={compact ? 64 : 80} />
      <p className={`font-display mt-4 font-semibold ${compact ? 'text-base' : 'text-lg sm:text-xl'}`}>
        Hello! 👋 I&rsquo;m your {title}.<br />How can I help you today?
      </p>
      {detail && <p className={`mt-2 whitespace-pre-line text-ink/65 ${compact ? 'text-xs' : 'text-sm'}`}>{detail}</p>}
      {info && !info.configured && <AIStatusNotice context="chat" message={offlineNote} className="mt-3 text-left" />}
      <div className={`mt-6 grid w-full gap-2 ${compact ? '' : 'sm:grid-cols-2'}`}>
        {suggestions.map(s => (
          <button key={s} onClick={() => onPick(s)}
            className={`rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)] px-3.5 py-2.5 text-left text-sm hover:border-ink/40 hover:bg-mist disabled:opacity-50 ${FOCUS}`}>
            {s}
          </button>
        ))}
      </div>
    </div>
  );
}

function ConversationItem({ c, active, disabled, alwaysShowActions, onOpen, onRename, onDelete }: {
  c: Conversation; active: boolean; disabled: boolean; alwaysShowActions: boolean;
  onOpen: () => void; onRename: (t: string) => void; onDelete: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(c.title);
  if (editing) {
    return (
      <li>
        <form className="flex items-center gap-1 p-1" onSubmit={e => { e.preventDefault(); setEditing(false); onRename(title); }}>
          <label className="sr-only" htmlFor={`rename-${c.id}`}>Conversation name</label>
          <input id={`rename-${c.id}`} autoFocus maxLength={200} value={title} onChange={e => setTitle(e.target.value)}
            onKeyDown={e => { if (e.key === 'Escape') { e.stopPropagation(); setEditing(false); setTitle(c.title); } }}
            className="min-w-0 flex-1 rounded border border-ink/25 px-2 py-1.5 text-sm outline-none focus:border-ink focus:ring-4 focus:ring-ink/15" />
          <button type="submit" aria-label="Save name" className={`rounded p-1.5 hover:bg-canvas ${FOCUS}`}><Check size={15} /></button>
        </form>
      </li>
    );
  }
  const questions = Math.ceil(c.messages / 2);
  return (
    <li className={`group flex items-center rounded-md ${active ? 'bg-canvas' : 'hover:bg-mist'}`}>
      <button onClick={onOpen} disabled={disabled} aria-current={active ? 'true' : undefined}
        className={`min-w-0 flex-1 rounded-md px-2.5 py-2 text-left disabled:cursor-not-allowed ${FOCUS}`}>
        <span className={`block truncate text-sm ${active ? 'font-semibold' : ''}`}>{c.title}</span>
        <span className="block text-[11px] text-ink/50">{dateTime(c.updated_at)}{c.messages ? ` · ${questions} question${questions === 1 ? '' : 's'}` : ''}</span>
      </button>
      <div className={`flex shrink-0 pr-1 ${alwaysShowActions ? '' : 'opacity-100 lg:opacity-0 lg:focus-within:opacity-100 lg:group-hover:opacity-100'}`}>
        <button onClick={() => { setTitle(c.title); setEditing(true); }} disabled={disabled} aria-label={`Rename ${c.title}`}
          className={`rounded p-1.5 text-ink/60 hover:bg-surface hover:text-ink ${FOCUS}`}><Pencil size={14} /></button>
        <button onClick={onDelete} disabled={disabled} aria-label={`Delete ${c.title}`}
          className={`rounded p-1.5 text-ink/60 hover:bg-surface hover:text-danger ${FOCUS}`}><Trash2 size={14} /></button>
      </div>
    </li>
  );
}
