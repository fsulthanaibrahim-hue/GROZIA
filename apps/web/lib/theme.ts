/**
 * Light / Dark theme. One source of truth per person: the account's saved choice (users.ui_theme, via
 * PUT /api/me/theme). The API mirrors it into the grozia_theme cookie at login and on /api/me, and removes it at
 * logout; the root layout reads that cookie on the server and renders <html data-theme="...">, so the first paint is
 * already right (no flash, no hydration mismatch). All colours are CSS variables in app/globals.css that switch on
 * that attribute; pages never choose colours themselves.
 *
 * Imported by the server root layout, so nothing here may touch the browser at import time.
 */
export type Theme = 'light' | 'dark';
export const THEME_COOKIE = 'grozia_theme';
export const THEMES: readonly Theme[] = ['light', 'dark'];
/** Fired on window whenever the theme on screen changes (see useTheme in components/theme-switch). */
export const THEME_EVENT = 'grozia:theme';

/** Anything that is not exactly "dark" (missing, tampered, signed out) is Light, the default. */
export const parseTheme = (value: string | null | undefined): Theme => (value === 'dark' ? 'dark' : 'light');

export const currentTheme = (): Theme => parseTheme(document.documentElement.dataset.theme);

/** Switch the page now (no reload). Saving is separate: see saveTheme. */
export function applyTheme(theme: Theme) {
  const root = document.documentElement;
  if (root.dataset.theme === theme) return;
  root.dataset.theme = theme;
  window.dispatchEvent(new Event(THEME_EVENT));
}

/** Switch at once and save to the signed-in account. On failure the previous theme comes back and the reason is
 *  returned, so the control can say it was not saved. */
export async function saveTheme(theme: Theme): Promise<string | null> {
  const before = currentTheme();
  applyTheme(theme);
  try {
    const r = await fetch('/api/me/theme', {
      method: 'PUT', credentials: 'include', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ theme }),
    });
    if (r.ok) return null;
    applyTheme(before);
    return r.status === 401 ? 'Your session has ended. Sign in again to change the theme.' : 'The theme could not be saved. Please try again.';
  } catch {
    applyTheme(before);
    return 'Cannot reach the server, so the theme was not saved.';
  }
}
