'use client';

import { useEffect, useRef } from 'react';
import { X } from 'lucide-react';
import { FOCUS } from '@/components/billing';

/**
 * A form shown in the page itself (not a pop-up): a card placed where the page puts it, at its natural height, so
 * the browser's own scrolling reaches every field and button (no small box that scrolls on its own). It scrolls into
 * view when it opens and Escape closes it. Same props as Modal, so a form can be shown either way.
 */
export function InlinePanel({ title, onClose, children, footer, dismissible = true }: {
  title: string;
  onClose: () => void;
  children: React.ReactNode;
  footer?: React.ReactNode;
  dismissible?: boolean;
  /** accepted for Modal compatibility; the panel always takes the page's width */
  size?: 'md' | 'lg' | 'xl';
}) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    // bring the form into view (the page header stays visible above it)
    ref.current?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  }, []);
  useEffect(() => {
    if (!dismissible) return;
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose, dismissible]);

  return (
    <section ref={ref} role="region" aria-label={title}
      className="animate-rise mb-6 scroll-mt-4 rounded-2xl border border-ink/10 bg-surface text-ink shadow-[var(--shadow-raise)]">
      <div className="flex items-center justify-between gap-4 border-b border-ink/8 px-6 py-4">
        <h2 className="font-display text-xl font-bold tracking-tight">{title}</h2>
        {dismissible && (
          <button type="button" onClick={onClose} aria-label={`Close ${title}`} className={`-mr-1.5 rounded-lg p-1.5 text-ink/50 transition hover:bg-mist hover:text-ink ${FOCUS}`}>
            <X size={20} />
          </button>
        )}
      </div>
      <div>{children}</div>
      {footer && <div className="flex flex-wrap gap-3 rounded-b-2xl border-t border-ink/8 bg-mist/70 px-6 py-4">{footer}</div>}
    </section>
  );
}
