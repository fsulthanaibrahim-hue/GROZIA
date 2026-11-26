'use client';

import { LayoutDashboard, LogOut, ShoppingCart, Package, Users, MessageSquare, Settings, Landmark, BellRing, Undo2, Menu, X, Sparkles } from 'lucide-react';
import { NotificationBell } from '@/components/notification-bell';
import { AssistantLauncher } from '@/components/assistant-launcher';
import { useState, useEffect, useRef } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import Link from 'next/link';
import { canAccessRoute } from '@/lib/permissions';
import { fetchShared, type Fetched } from '@/lib/billing';
import { UserContext } from '@/lib/user-context';
import { hardRedirect } from '@/lib/navigation';

const FOCUS_LIGHT = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#F2B705]';

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const [userEmail, setUserEmail] = useState('');
  const [userRole, setUserRole] = useState('');
  const [userPages, setUserPages] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  // Bumped to try loading again: the error screen retries by itself, so the app recovers when the API is back.
  const [loadAttempt, setLoadAttempt] = useState(0);
  const router = useRouter();
  const pathname = usePathname();
  // Phones (< 640 px): the sidebar is replaced by a menu button that opens the same links in a drawer.
  const [menuOpen, setMenuOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const drawerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    const failed = (message: string) => {
      if (cancelled) return;
      setLoadError(message);
      retryTimer = setTimeout(() => setLoadAttempt(a => a + 1), 3000);
    };
    const init = async () => {
      // The only /api/me call. Child pages read this data from UserContext.
      let res: Fetched | null = null;
      for (let attempt = 0; attempt < 2; attempt++) {
        try {
          res = await fetchShared('/api/me'); // shared, so React's double start in development makes one request
          // 500/502/504 from the proxy usually mean a dropped connection, not an API problem: try once more.
          if (![500, 502, 504].includes(res.status)) break;
        } catch {
          res = null; // network error: try once more
        }
        if (attempt === 0) await new Promise(r => setTimeout(r, 400));
      }
      if (cancelled) return;
      if (!res) {
        failed('Cannot reach the server. Check your connection; GROZIA will reconnect as soon as it is back.');
        return;
      }
      if (res.status === 401) {
        hardRedirect('/login');
        return;
      }
      if (!res.ok) {
        failed(
          res.status === 503
            ? 'The database is unavailable right now. GROZIA will reconnect as soon as it is back.'
            : 'The server is not responding. GROZIA will reconnect as soon as it is back.'
        );
        return;
      }
      const data = res.data as { email: string; role: string; pages?: string[] };
      setLoadError('');
      setUserEmail(data.email);
      setUserRole(data.role);
      setUserPages(data.pages ?? []);
      setLoading(false);
    };
    init();
    return () => { cancelled = true; clearTimeout(retryTimer); };
  }, [loadAttempt]);

  // The access_token cookie is HttpOnly, so only the server can delete it.
  const handleLogout = async () => {
    try {
      await fetch('/api/logout', { method: 'POST', credentials: 'include' });
    } finally {
      hardRedirect('/login');
    }
  };

  const links = [
    { href: '/dashboard', label: 'Dashboard', icon: LayoutDashboard, show: true },
    // Every role: the assistant itself only looks up what this user's pages allow.
    { href: '/assistant', label: 'AI Assistant', icon: Sparkles, show: true },
    { href: '/billing', label: 'Billing', icon: ShoppingCart, show: canAccessRoute(userPages, '/billing') },
    { href: '/returns', label: 'Returns', icon: Undo2, show: canAccessRoute(userPages, '/returns') },
    { href: '/alerts', label: 'Alerts', icon: BellRing, show: canAccessRoute(userPages, '/alerts') },
    { href: '/products', label: 'Inventory', icon: Package, show: canAccessRoute(userPages, '/products') },
    { href: '/customers', label: 'Customers', icon: Users, show: canAccessRoute(userPages, '/customers') },
    { href: '/accounts', label: 'Accounts', icon: Landmark, show: canAccessRoute(userPages, '/accounts') },
    { href: '/complaints', label: 'Complaints', icon: MessageSquare, show: canAccessRoute(userPages, '/complaints') },
    { href: '/settings', label: 'Settings', icon: Settings, show: canAccessRoute(userPages, '/settings') },
  ].filter(l => l.show);

  const isActive = (href: string) => (href === '/' ? pathname === '/' : pathname?.startsWith(href));

  // Close the drawer when the page changes; Escape closes it; focus moves into it and back to the button.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- navigating closes the menu
    setMenuOpen(false);
  }, [pathname]);
  useEffect(() => {
    if (!menuOpen) return;
    const button = menuButtonRef.current;
    drawerRef.current?.querySelector<HTMLElement>('a, button')?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setMenuOpen(false); };
    document.addEventListener('keydown', onKey);
    return () => { document.removeEventListener('keydown', onKey); button?.focus(); };
  }, [menuOpen]);

  const allowed = canAccessRoute(userPages, pathname ?? '');

  useEffect(() => {
    if (!loading && !allowed) router.replace('/403');
  }, [loading, allowed, router]);

  if (loadError) {
    return (
      <div className="flex h-dvh flex-col items-center justify-center gap-4 bg-[#EAEFE7] px-6 text-center text-[#17261F]">
        <p role="alert" className="text-lg font-medium">{loadError}</p>
        <p className="text-sm text-[#17261F]/60" aria-live="polite">Trying again automatically…</p>
        <button
          onClick={() => setLoadAttempt(a => a + 1)}
          className="rounded-md bg-[#17261F] px-5 py-2.5 font-semibold text-[#EAEFE7] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#F2B705]"
        >
          Try now
        </button>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex h-dvh items-center justify-center bg-[#EAEFE7] text-[#17261F]">
        <p className="text-lg font-medium">Loading...</p>
      </div>
    );
  }

  return (
    <div
      className="flex h-dvh overflow-hidden bg-[#EAEFE7] text-[#17261F]"
      style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800&family=Figtree:wght@400;500;600&display=swap');
        .font-display { font-family: 'Bricolage Grotesque', 'Figtree', system-ui, sans-serif; }
      `}</style>

      <aside className="hidden w-16 shrink-0 flex-col bg-[#17261F] text-[#EAEFE7]/75 sm:flex md:w-60 print:hidden">
        <div className="font-display flex h-16 items-center justify-center border-b border-white/10 text-2xl font-extrabold text-[#EAEFE7] md:justify-start md:px-6">
          <span className="md:hidden">G</span>
          <span className="hidden md:inline">Grozia</span>
        </div>

        <nav aria-label="Main" className="flex-1 space-y-1 p-2 md:p-3">
          {links.map(({ href, label, icon: Icon }) => {
            const active = isActive(href);
            return (
              <Link
                key={href}
                href={href}
                title={label}
                aria-current={active ? 'page' : undefined}
                className={`flex items-center justify-center gap-3 rounded-md border-l-4 py-2.5 transition-colors md:justify-start md:px-3 ${FOCUS_LIGHT} ${
                  active
                    ? 'border-[#F2B705] bg-white/10 font-semibold text-[#EAEFE7]'
                    : 'border-transparent hover:bg-white/5 hover:text-[#EAEFE7]'
                }`}
              >
                <Icon size={20} />
                <span className="hidden md:inline">{label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="border-t border-white/10 p-2 md:p-3">
          <button
            onClick={handleLogout}
            title="Log out"
            className={`flex w-full items-center justify-center gap-3 rounded-md border-l-4 border-transparent py-2.5 transition-colors hover:bg-white/5 hover:text-[#FF9C8A] md:justify-start md:px-3 ${FOCUS_LIGHT}`}
          >
            <LogOut size={20} />
            <span className="hidden md:inline">Log out</span>
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-16 shrink-0 items-center justify-between gap-3 border-b border-[#17261F]/15 bg-white px-4 sm:px-8 print:hidden">
          <div className="flex min-w-0 items-center gap-2">
            <button
              ref={menuButtonRef}
              onClick={() => setMenuOpen(true)}
              aria-label="Open menu"
              aria-expanded={menuOpen}
              aria-controls="mobile-menu"
              className="-ml-2 rounded-md p-2 text-[#17261F] hover:bg-[#17261F]/5 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F] sm:hidden"
            >
              <Menu size={22} />
            </button>
            <div className="font-display truncate text-lg font-semibold">ShopOps Copilot</div>
          </div>
          <div className="flex items-center gap-4 sm:gap-6">
            <NotificationBell />
            <div className="flex items-center gap-3">
              <div
                aria-hidden="true"
                className="flex h-8 w-8 items-center justify-center rounded-full bg-[#17261F] text-sm font-bold text-[#EAEFE7]"
              >
                {userEmail ? userEmail.charAt(0).toUpperCase() : 'U'}
              </div>
              <span className="hidden max-w-[14rem] truncate text-sm font-medium sm:inline">
                {userEmail}
              </span>
              {userRole && (
                <span className="rounded bg-[#F2B705]/30 px-2 py-0.5 text-xs font-semibold text-[#5C4500]">
                  {userRole}
                </span>
              )}
            </div>
          </div>
        </header>

        {menuOpen && (
          <div className="fixed inset-0 z-50 sm:hidden print:hidden">
            <button aria-label="Close menu" tabIndex={-1} onClick={() => setMenuOpen(false)} className="absolute inset-0 bg-[#17261F]/50" />
            <div
              id="mobile-menu"
              ref={drawerRef}
              role="dialog"
              aria-modal="true"
              aria-label="Menu"
              className="absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col bg-[#17261F] text-[#EAEFE7]/80 shadow-2xl"
            >
              <div className="flex h-16 items-center justify-between border-b border-white/10 px-5">
                <span className="font-display text-2xl font-extrabold text-[#EAEFE7]">Grozia</span>
                <button onClick={() => setMenuOpen(false)} aria-label="Close menu" className={`rounded-md p-2 hover:bg-white/10 ${FOCUS_LIGHT}`}>
                  <X size={22} />
                </button>
              </div>
              <nav aria-label="Main" className="flex-1 space-y-1 overflow-y-auto p-3">
                {links.map(({ href, label, icon: Icon }) => (
                  <Link
                    key={href}
                    href={href}
                    aria-current={isActive(href) ? 'page' : undefined}
                    onClick={() => setMenuOpen(false)}
                    className={`flex items-center gap-3 rounded-md border-l-4 px-3 py-3 ${FOCUS_LIGHT} ${
                      isActive(href) ? 'border-[#F2B705] bg-white/10 font-semibold text-[#EAEFE7]' : 'border-transparent hover:bg-white/5 hover:text-[#EAEFE7]'
                    }`}
                  >
                    <Icon size={20} /> {label}
                  </Link>
                ))}
              </nav>
              <div className="border-t border-white/10 p-3">
                <p className="truncate px-3 pb-2 text-xs text-[#EAEFE7]/60">{userEmail}</p>
                <button onClick={handleLogout} className={`flex w-full items-center gap-3 rounded-md px-3 py-3 hover:bg-white/5 hover:text-[#FF9C8A] ${FOCUS_LIGHT}`}>
                  <LogOut size={20} /> Log out
                </button>
              </div>
            </div>
          </div>
        )}

        <main className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain">
          <UserContext.Provider value={{ email: userEmail, role: userRole, pages: userPages }}>
            {allowed ? children : null}
          </UserContext.Provider>
        </main>
        {allowed && <AssistantLauncher />}
      </div>
    </div>
  );
}