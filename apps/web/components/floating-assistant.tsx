'use client';

import { Component, useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react';
import dynamic from 'next/dynamic';
import { usePathname } from 'next/navigation';
import { RobotFigure } from '@/components/robot-figure';
import type { ChatActivity } from '@/lib/robot';
import { AssistantChat } from '@/components/assistant-chat';
import { ASSISTANT_API, ASSISTANT_FOOTNOTE, ASSISTANT_GREETING, ASSISTANT_PLACEHOLDER, type AssistantPage } from '@/lib/assistant';

/** The 2D robot: shown while the 3D one loads, and instead of it where WebGL is not available. */
const FlatRobot = () => (
  <div className="flex h-full justify-end"><RobotFigure mode="idle" className="h-full w-[52px]" /></div>
);

// The 3D robot (three.js) is loaded only in the browser, after the page itself, so it never slows the first paint.
const Robot3D = dynamic(() => import('@/components/robot-3d'), { ssr: false, loading: FlatRobot });

/**
 * Whether this browser can draw the 3D robot well: WebGL with hardware acceleration. Without WebGL (blocked GPU or driver,
 * policy) creating the renderer throws; with only a software renderer (SwiftShader, llvmpipe, Microsoft Basic Render -
 * no GPU acceleration) every frame blocks the page's main thread for ~70-100 ms and the whole app crawls. Both get the 2D
 * robot instead. Checked once per page load with a throwaway context.
 */
let gpu3D: boolean | null = null;
function canRender3D(): boolean {
  if (gpu3D !== null) return gpu3D;
  try {
    const canvas = document.createElement('canvas');
    const opts: WebGLContextAttributes = { failIfMajorPerformanceCaveat: true };
    const gl = (canvas.getContext('webgl2', opts) ?? canvas.getContext('webgl', opts)) as WebGLRenderingContext | null;
    if (!gl) return (gpu3D = false);
    const info = gl.getExtension('WEBGL_debug_renderer_info');
    const renderer = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : '';
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    gpu3D = !/swiftshader|llvmpipe|softpipe|software|basic render/i.test(renderer);
  } catch {
    gpu3D = false;
  }
  return gpu3D;
}
const subscribeNever = () => () => {};

/** If the 3D robot fails anyway (context lost at start, driver error), only the robot falls back - never the page. */
class Robot3DBoundary extends Component<{ children: ReactNode; fallback: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: unknown) { console.warn('GROZIA: the 3D robot could not start; showing the 2D robot.', error); }
  render() { return this.state.failed ? this.props.fallback : this.props.children; }
}

const REDUCED = '(prefers-reduced-motion: reduce)';
const subscribeReduced = (cb: () => void) => {
  const m = window.matchMedia(REDUCED);
  m.addEventListener('change', cb);
  return () => m.removeEventListener('change', cb);
};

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
 * The GROZIA AI Assistant on every signed-in page (rendered once, by the dashboard layout): the animated robot in the
 * bottom-right corner opens a compact chat window above it. Same chat, same API and same permissions as the AI Assistant
 * page - nothing new on the server. The chat is created on first open (no requests before that) and then kept, hidden,
 * so closing and reopening keeps the conversation. The page underneath never changes.
 */
export function FloatingAssistant() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [started, setStarted] = useState(false);
  const [hidden, setHidden] = useState(false);        // tab in the background: the robot stops rendering
  const [activity, setActivity] = useState<ChatActivity>('idle');   // listening / thinking / responding, from the chat
  const reduced = useSyncExternalStore(subscribeReduced, () => window.matchMedia(REDUCED).matches, () => false);
  const can3D = useSyncExternalStore(subscribeNever, canRender3D, () => false);
  const [hover, setHover] = useState(false);          // pointer or keyboard focus on the robot: it stops and looks up
  const buttonRef = useRef<HTMLButtonElement>(null);
  const hitRef = useRef<HTMLDivElement>(null);
  const windowRef = useRef<HTMLDivElement>(null);
  const onActivity = useCallback((a: ChatActivity) => setActivity(a), []);
  // the robot's current state, on the button as data-robot (for tests and debugging; no re-render)
  const onAction = useCallback((a: string) => buttonRef.current?.setAttribute('data-robot', a), []);
  // the clickable area follows the walking robot frame by frame (a style write, no re-render, no layout shift)
  const onMove = useCallback((dx: number) => { if (hitRef.current) hitRef.current.style.transform = `translateX(${dx.toFixed(1)}px)`; }, []);

  useEffect(() => {
    const onVisibility = () => setHidden(document.visibilityState === 'hidden');
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, []);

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
          className={`fixed z-40 flex flex-col overflow-hidden rounded-2xl border border-ink/12 bg-surface shadow-[var(--shadow-pop)]
            inset-x-2 top-[4.5rem] bottom-[5.25rem] sm:inset-x-auto sm:top-auto sm:right-5 sm:bottom-[6.5rem] sm:h-[min(600px,calc(100dvh-11rem))] sm:w-[390px]
            origin-bottom-right transition duration-200 ease-out motion-reduce:transition-none
            ${open ? 'visible translate-y-0 scale-100 opacity-100' : 'pointer-events-none invisible translate-y-3 scale-95 opacity-0'}`}>
          <AssistantChat api={ASSISTANT_API} infoPath={`${ASSISTANT_API}/info`} page={pageFor(pathname)} variant="panel" title="GROZIA AI Assistant"
            fallbackGreeting={ASSISTANT_GREETING} placeholder={ASSISTANT_PLACEHOLDER} footnote={ASSISTANT_FOOTNOTE} offlineNote={OFFLINE_NOTE}
            onClose={() => setOpen(false)} onActivity={onActivity} />
        </div>
      )}

      {/* The robot walks in a small strip in the bottom-right corner (150 x 68 px on phones, 220 x 84 px from tablet up),
          below the chat window, so they never overlap. The strip itself ignores the mouse - whatever is under it stays
          clickable - and only a robot-sized area that follows it opens the chat. No circle, background or badge: only
          the robot on a transparent canvas. Closed: it roams (walks, sometimes runs a few tiny steps, turns, looks
          around, waves). Pointing at it stops it, facing you. Opening: it waves. Open: it stays put, listens while you
          type, thinks while the answer is prepared, gestures while it streams in and nods when it is done. Clicking it
          again closes the chat (as does the chat's own X). */}
      <div className="pointer-events-none fixed bottom-2 right-2 z-40 h-[68px] w-[150px] sm:bottom-3 sm:right-4 sm:h-[84px] sm:w-[220px]">
        {can3D ? (
          <Robot3DBoundary fallback={<FlatRobot />}>
            <Robot3D open={open} activity={open ? activity : 'idle'} paused={hidden} reduced={reduced} hover={hover}
              fallback={<FlatRobot />} onAction={onAction} onMove={onMove} />
          </Robot3DBoundary>
        ) : <FlatRobot />}
        <div ref={hitRef} className="group pointer-events-auto absolute bottom-0 right-[6px] h-full w-10 sm:right-[4px] sm:w-11"
          onPointerEnter={() => setHover(true)} onPointerLeave={() => setHover(false)}>
          <button ref={buttonRef} onClick={toggle} aria-label={open ? 'Close AI Assistant' : 'Open AI Assistant'} aria-expanded={open}
            aria-controls={started ? 'floating-assistant' : undefined} onFocus={e => setHover(e.currentTarget.matches(':focus-visible'))} onBlur={() => setHover(false)}
            className="block h-full w-full cursor-pointer rounded-xl bg-transparent p-0 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink" />
          {!open && (
            <span role="tooltip" className="pointer-events-none absolute right-full top-1/2 mr-1 -translate-y-1/2 whitespace-nowrap rounded-lg bg-primary px-3 py-1.5 text-xs font-semibold text-on-primary opacity-0 shadow-lg transition group-hover:opacity-100 group-focus-within:opacity-100">
              Open AI Assistant
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
