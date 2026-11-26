/**
 * Navigate with a full page load instead of client-side routing. Used on purpose when the session starts or ends
 * (/login, /dashboard after signing in) or access is refused (/403): a fresh load drops every cached response and all
 * in-memory state of the previous session, and lets proxy.ts check the new session cookie.
 */
export function hardRedirect(path: '/login' | '/403' | '/dashboard'): void {
  window.location.assign(new URL(path, window.location.origin));
}
