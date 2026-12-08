'use client';

import { useState, useSyncExternalStore } from 'react';
import { Check, Moon, Sun } from 'lucide-react';
import { THEME_EVENT, currentTheme, saveTheme, type Theme } from '@/lib/theme';

const subscribe = (cb: () => void) => {
  window.addEventListener(THEME_EVENT, cb);
  return () => window.removeEventListener(THEME_EVENT, cb);
};

/** The theme on screen. The server render reports Light; React swaps in the real value right after hydration
 *  without a mismatch warning (useSyncExternalStore). The page colours themselves never wait for this. */
export const useTheme = (): Theme => useSyncExternalStore(subscribe, currentTheme, () => 'light');

const OPTIONS: { key: Theme; label: string; text: string; icon: typeof Sun }[] = [
  { key: 'light', label: 'Light', text: 'Soft blue white with royal blue accents.', icon: Sun },
  { key: 'dark', label: 'Dark', text: 'Deep navy with soft blue accents.', icon: Moon },
];

/** Header button: one click flips between Light and Dark and saves it for the signed-in user only. */
export function ThemeToggle({ className = '' }: { className?: string }) {
  const theme = useTheme();
  const [error, setError] = useState('');
  const next: Theme = theme === 'dark' ? 'light' : 'dark';
  const Icon = theme === 'dark' ? Sun : Moon;
  return (
    <span className="relative inline-flex">
      <button type="button" onClick={async () => setError((await saveTheme(next)) ?? '')}
        aria-label={`Switch to ${next} theme`} title={error || `Switch to ${next} theme`}
        className={`inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink/70 transition-colors hover:bg-ink/6 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${className}`}>
        <Icon size={19} aria-hidden="true" />
      </button>
      {error && <span role="alert" className="sr-only">{error}</span>}
    </span>
  );
}

/** Settings: the same choice as two clear options. */
export function ThemeSettings() {
  const theme = useTheme();
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const choose = async (t: Theme) => {
    if (t === theme) return;
    setSaved('');
    const err = await saveTheme(t);
    setError(err ?? '');
    if (!err) setSaved(`${t === 'dark' ? 'Dark' : 'Light'} theme saved for your account.`);
  };
  return (
    <div>
      <p className="text-sm text-ink/65">Choose how GROZIA looks for you. This only changes your own account; other staff keep their own choice.</p>
      <div role="radiogroup" aria-label="Theme" className="mt-4 grid gap-3 sm:grid-cols-2">
        {OPTIONS.map(({ key, label, text, icon: Icon }) => {
          const on = theme === key;
          return (
            <button key={key} type="button" role="radio" aria-checked={on} onClick={() => choose(key)}
              className={`flex items-start gap-3 rounded-xl border p-4 text-left transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink ${on ? 'border-accent bg-mist ring-1 ring-accent' : 'border-line hover:border-accent/60'}`}>
              {/* a small preview of the theme itself, drawn in fixed colours on purpose */}
              <span aria-hidden="true" data-theme={key} className="flex h-12 w-16 shrink-0 flex-col gap-1 rounded-lg border border-line bg-canvas p-1.5">
                <span className="h-1.5 w-8 rounded bg-ink" />
                <span className="h-1.5 w-11 rounded bg-muted" />
                <span className="mt-auto h-2.5 w-6 rounded bg-primary" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-1.5 font-semibold"><Icon size={16} aria-hidden="true" /> {label}</span>
                <span className="mt-0.5 block text-sm text-ink/60">{text}</span>
              </span>
              {on && <Check size={18} className="mt-0.5 shrink-0" aria-hidden="true" />}
            </button>
          );
        })}
      </div>
      {error && <p role="alert" className="mt-3 text-sm font-medium text-danger-ink">{error}</p>}
      {saved && !error && <p role="status" className="mt-3 text-sm text-ink/65">{saved}</p>}
    </div>
  );
}
