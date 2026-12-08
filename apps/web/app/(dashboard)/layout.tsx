'use client';

import {
  LayoutDashboard, LogOut, ShoppingCart, Package, Users, MessageSquare, Settings, Landmark, BellRing, Bell, Clock, Undo2, Sparkles,
  PanelLeftClose, PanelLeftOpen, UserCog, ScrollText, Truck, PackageX, ShoppingBasket,
} from 'lucide-react';
import { LogoMark } from '@/components/ui';
import { ThemeToggle } from '@/components/theme-switch';
import { applyTheme, parseTheme } from '@/lib/theme';
import { FloatingAssistant } from '@/components/floating-assistant';
import { NotificationBell } from '@/components/notification-bell';
import { useState, useEffect, useRef } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import Link from 'next/link';
import { canAccessRoute } from '@/lib/permissions';
import { fetchShared, type Fetched } from '@/lib/billing';
import { UserContext } from '@/lib/user-context';
import { hardRedirect } from '@/lib/navigation';

const FOCUS_LIGHT = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white';
const SIDEBAR_KEY = 'grozia:sidebar-collapsed';
// Phones: the panel icon that opens the menu drawer.
// Sidebar toggle (ChatGPT / Claude style panel icon) on the dark sidebar.
const SIDE_BTN = `inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-white/70 transition-colors hover:bg-white/10 hover:text-white ${FOCUS_LIGHT}`;
const PANEL_BTN = '-ml-2 inline-flex h-9 w-9 items-center justify-center rounded-lg text-ink/70 transition-colors hover:bg-ink/6 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink';
// The one Inventory entry in the sections below. Its modules (Godown, Store, Batches & Expiry, Transfer History) are
// the tab row inside the Inventory pages.
const INVENTORY = 'inventory';
// Sidebar sections; a section shows only when this user can open at least one of its pages.
const GROUPS = [
  { name: 'Overview', hrefs: ['/dashboard', '/assistant'] },
  { name: 'Store', hrefs: ['/billing', '/returns', INVENTORY, '/customers'] },
  { name: 'Management', hrefs: ['/alerts', '/accounts', '/shift', '/purchases', '/vendors', '/damage', '/complaints', '/settings'] },
];
// The Cashier's sidebar, in this order: Dashboard, AI Assistant, Billing, Customers, Returns, Inventory, My Shift,
// Notifications. Each link still needs its page (the API checks the same pages), so nothing appears that cannot open.
// The Owner's sidebar: the business areas, then administration (Staff Management and Audit Logs are Owner-only).
const OWNER_GROUPS = [
  { name: 'Overview', hrefs: ['/dashboard', '/assistant'] },
  { name: 'Store', hrefs: ['/billing', INVENTORY, '/customers', '/returns'] },
  { name: 'Business', hrefs: ['/alerts', '/accounts', '/shift', '/purchases', '/vendors', '/damage', '/complaints'] },
  { name: 'Administration', hrefs: ['/staff', '/settings', '/audit'] },
];
const CASHIER_GROUPS = [
  { name: 'Overview', hrefs: ['/dashboard', '/assistant'] },
  { name: 'Till', hrefs: ['/billing', '/customers', '/returns', INVENTORY] },
  { name: 'My work', hrefs: ['/shift', '/notifications'] },
];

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
  // Tablet/desktop: the sidebar can be collapsed to icons; the choice is remembered on this device.
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reading the saved preference after mount
    try { setCollapsed(localStorage.getItem(SIDEBAR_KEY) === '1'); } catch { /* storage blocked: default */ }
  }, []);
  const openSidebarRef = useRef<HTMLButtonElement>(null);
  const closeSidebarRef = useRef<HTMLButtonElement>(null);
  const toggleCollapsed = () => {
    const next = !collapsed;
    setCollapsed(next);
    try { localStorage.setItem(SIDEBAR_KEY, next ? '1' : '0'); } catch { /* ignore */ }
    // the clicked button disappears, so keep keyboard focus on its counterpart
    requestAnimationFrame(() => (next ? openSidebarRef : closeSidebarRef).current?.focus());
  };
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
        // A 500 with no JSON body comes from the web server's /api proxy itself: the API (port 8000) is not running
        // or is restarting. A JSON error comes from the API.
        const apiDown = [500, 502, 504].includes(res.status) && res.error.startsWith('Request failed');
        failed(
          res.status === 503
            ? 'The database is unavailable right now. GROZIA will reconnect as soon as it is back.'
            : apiDown
              ? 'The GROZIA API is not running or is restarting. GROZIA will reconnect as soon as it is back.'
              : 'The server is not responding. GROZIA will reconnect as soon as it is back.'
        );
        return;
      }
      const data = res.data as { email: string; role: string; pages?: string[]; theme?: string };
      applyTheme(parseTheme(data.theme)); // the account's saved theme (normally already on <html> from the cookie)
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

  // Inventory: one sidebar entry. It opens the Inventory overview, or for an Accountant (read-only, no Inventory page)
  // the Godown valuation; its modules are the tabs inside those pages. Every page in it keeps its own permission check.
  const inventoryHref = canAccessRoute(userPages, '/products') ? '/products'
    : canAccessRoute(userPages, '/products/godown', userRole) ? '/products/godown' : null;

  const links = [
    { href: '/dashboard', key: undefined as string | undefined, label: 'Dashboard', icon: LayoutDashboard, show: true },
    // Every role: the assistant itself only looks up what this user's pages allow.
    { href: '/assistant', label: 'AI Assistant', icon: Sparkles, show: true },
    { href: '/billing', label: 'Billing', icon: ShoppingCart, show: canAccessRoute(userPages, '/billing') },
    { href: '/returns', label: 'Returns', icon: Undo2, show: canAccessRoute(userPages, '/returns') },
    { href: '/alerts', label: 'Alerts', icon: BellRing, show: canAccessRoute(userPages, '/alerts') },
    { href: inventoryHref ?? INVENTORY, key: INVENTORY, label: 'Inventory', icon: Package, show: inventoryHref !== null },
    { href: '/customers', label: 'Customers', icon: Users, show: canAccessRoute(userPages, '/customers') },
    { href: '/accounts', label: 'Accounts', icon: Landmark, show: canAccessRoute(userPages, '/accounts') },
    { href: '/purchases', label: 'Purchases', icon: ShoppingBasket, show: canAccessRoute(userPages, '/purchases', userRole) },
    { href: '/vendors', label: 'Vendors', icon: Truck, show: canAccessRoute(userPages, '/vendors', userRole) },
    { href: '/damage', label: 'Damage & Loss', icon: PackageX, show: canAccessRoute(userPages, '/damage', userRole) },
    { href: '/complaints', label: 'Complaints', icon: MessageSquare, show: canAccessRoute(userPages, '/complaints') },
    { href: '/staff', label: 'Staff Management', icon: UserCog, show: canAccessRoute(userPages, '/staff', userRole) },
    { href: '/settings', label: 'Settings', icon: Settings, show: canAccessRoute(userPages, '/settings') },
    { href: '/audit', label: 'Audit Logs', icon: ScrollText, show: canAccessRoute(userPages, '/audit', userRole) },
    // Cashier only (other roles keep their sidebar): the shift at the till, and the notifications page
    { href: '/shift', label: userRole === 'Cashier' ? 'My Shift' : 'Shifts', icon: Clock, show: canAccessRoute(userPages, '/shift') },
    { href: '/notifications', label: 'Notifications', icon: Bell, show: userRole === 'Cashier' },
  ].filter(l => l.show);

  const isActive = (href: string) => (href === inventoryHref
    ? (pathname === '/products' || !!pathname?.startsWith('/products/'))
    : href === '/' ? pathname === '/' : pathname?.startsWith(href));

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

  const allowed = canAccessRoute(userPages, pathname ?? '', userRole);

  useEffect(() => {
    if (!loading && !allowed) router.replace('/403');
  }, [loading, allowed, router]);

  if (loadError) {
    return (
      <div className="flex h-dvh flex-col items-center justify-center gap-4 bg-canvas px-6 text-center text-ink">
        <p role="alert" className="text-lg font-medium">{loadError}</p>
        <p className="text-sm text-ink/60" aria-live="polite">Trying again automatically…</p>
        <button
          onClick={() => setLoadAttempt(a => a + 1)}
          className="rounded-md bg-primary px-5 py-2.5 font-semibold text-on-primary hover:bg-primary-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >
          Try now
        </button>
      </div>
    );
  }

  if (loading) {
    return (
      <div className="flex h-dvh flex-col items-center justify-center gap-4 bg-canvas text-ink" aria-busy="true">
        <LogoMark size={52} className="animate-pulse" />
        <p className="font-display text-lg font-semibold">Loading GROZIA…</p>
      </div>
    );
  }

  const groups = (userRole === 'Cashier' ? CASHIER_GROUPS : userRole === 'Owner' ? OWNER_GROUPS : GROUPS)
    .map(g => ({ ...g, items: g.hrefs.map(h => links.find(l => (l.key ?? l.href) === h)).filter((l): l is (typeof links)[number] => !!l) }))
    .filter(g => g.items.length > 0);
  const current = links.find(l => isActive(l.href));
  const initial = userEmail ? userEmail.charAt(0).toUpperCase() : 'U';

  const navLinks = (compact: boolean, onNavigate?: () => void) => (
    <>
      {groups.map(g => (
        <div key={g.name} className="mb-5 last:mb-0">
          {!compact && <p className="px-3 pb-2 text-[10.5px] font-bold uppercase tracking-[0.14em] text-white/35">{g.name}</p>}
          <ul className="space-y-0.5">
            {g.items.map(({ href, label, icon: Icon }) => {
              const active = isActive(href);
              return (
                <li key={href}>
                  <Link href={href} title={compact ? label : undefined} aria-current={active ? 'page' : undefined} onClick={onNavigate}
                    className={`group relative flex items-center gap-3 rounded-lg py-2 text-[14.5px] transition-colors duration-150 ${compact ? 'justify-center' : 'px-3'} ${FOCUS_LIGHT} ${
                      active ? 'bg-primary font-semibold text-white shadow-[0_6px_16px_-8px_rgb(37_99_235/0.7)]' : 'text-white/65 hover:bg-white/[0.06] hover:text-white'}`}>
                    {active && <span aria-hidden="true" className="absolute bottom-1.5 left-0 top-1.5 w-[3px] rounded-r-full bg-highlight" />}
                    <Icon size={18} strokeWidth={active ? 2.2 : 1.9} className={active ? 'text-white' : 'text-white/55 transition-colors group-hover:text-white'} aria-hidden="true" />
                    {compact ? <span className="sr-only">{label}</span> : <span>{label}</span>}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </>
  );

  const userCard = (compact: boolean) => (
    <div className={`rounded-xl bg-white/[0.05] ring-1 ring-inset ring-white/[0.06] ${compact ? 'p-1.5' : 'p-3'}`}>
      <div className={`flex items-center gap-3 ${compact ? 'justify-center' : ''}`}>
        <span aria-hidden="true" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-white text-sm font-bold text-secondary ring-2 ring-white/10">{initial}</span>
        {!compact && (
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-white">{userRole || 'Signed in'}</p>
            <p className="truncate text-xs text-white/55">{userEmail}</p>
          </div>
        )}
      </div>
      <button onClick={handleLogout} title="Log out"
        className={`mt-2 flex w-full items-center gap-2 rounded-lg py-2 text-sm text-white/75 transition-colors hover:bg-white/8 hover:text-white ${compact ? 'justify-center' : 'px-2'} ${FOCUS_LIGHT}`}>
        <LogOut size={17} aria-hidden="true" /> {compact ? <span className="sr-only">Log out</span> : 'Log out'}
      </button>
    </div>
  );

  return (
    <div className="flex h-dvh overflow-hidden bg-canvas text-ink">
      {/* Sidebar (tablet and up). Its own panel icon (top) collapses it to a slim strip at the left edge holding the
          icon that reopens it; the content takes the space. The inner column keeps its width while the outer one
          animates, so nothing squashes; the hidden column is inert (not focusable). */}
      <aside aria-label="Sidebar" data-theme="dark"
        className={`relative hidden shrink-0 overflow-hidden border-r border-sidebar-line bg-sidebar text-white transition-[width] duration-300 ease-in-out motion-reduce:transition-none sm:block print:hidden ${collapsed ? 'sm:w-14' : 'sm:w-[76px] md:w-64'}`}>
        {collapsed && (
          <div className="absolute inset-y-0 left-0 flex w-14 flex-col items-center">
            <div className="flex h-16 items-center">
              <button ref={openSidebarRef} onClick={toggleCollapsed} title="Open sidebar" aria-label="Open sidebar"
                aria-expanded={false} aria-controls="app-sidebar" className={SIDE_BTN}>
                <PanelLeftOpen size={20} aria-hidden="true" />
              </button>
            </div>
            <Link href="/dashboard" aria-label="GROZIA home" className={`mt-3 rounded-lg ${FOCUS_LIGHT}`}><LogoMark size={30} /></Link>
          </div>
        )}
        <div id="app-sidebar" inert={collapsed || undefined}
          className={`flex h-full w-[76px] shrink-0 flex-col transition-opacity duration-200 motion-reduce:transition-none md:w-64 ${collapsed ? 'pointer-events-none opacity-0' : 'opacity-100'}`}>
        <div className="flex flex-col items-center gap-2 border-b border-white/[0.07] py-3 md:h-16 md:flex-row md:justify-between md:py-0 md:pl-5 md:pr-3">
          <span className="flex items-center gap-2.5">
            <LogoMark size={34} />
            <span className="hidden md:block">
              <span className="font-display block text-xl font-extrabold leading-none tracking-tight text-white">GROZIA</span>
              <span className="block text-[11px] font-medium text-white/50">Supermarket suite</span>
            </span>
          </span>
          <button ref={closeSidebarRef} onClick={toggleCollapsed} title="Close sidebar" aria-label="Close sidebar"
            aria-expanded={true} aria-controls="app-sidebar" className={SIDE_BTN}>
            <PanelLeftClose size={20} aria-hidden="true" />
          </button>
        </div>

        <nav aria-label="Main" className="flex-1 overflow-y-auto px-2.5 py-4 md:px-3">
          <div className="md:hidden">{navLinks(true)}</div>
          <div className="hidden md:block">{navLinks(false)}</div>
        </nav>

        <div className="border-t border-white/[0.07] p-2 md:p-3">
          <div className="md:hidden">{userCard(true)}</div>
          <div className="hidden md:block">{userCard(false)}</div>
        </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        {/* relative z-30: the blur makes the header its own stacking layer, so it must sit above <main> or the
            notification dropdown (which hangs below the header) is painted underneath the page content */}
        <header className="relative z-30 flex h-16 shrink-0 items-center justify-between gap-3 border-b border-ink/8 bg-surface/80 px-4 shadow-[0_1px_0_rgba(0,0,0,0.02)] backdrop-blur-md backdrop-saturate-150 sm:px-6 lg:px-8 print:hidden">
          <div className="flex min-w-0 items-center gap-2">
            {/* phones: opens the menu drawer */}
            <button ref={menuButtonRef} onClick={() => setMenuOpen(true)} title="Open sidebar" aria-label="Open sidebar"
              aria-expanded={menuOpen} aria-controls="mobile-menu" className={`${PANEL_BTN} sm:hidden`}>
              <PanelLeftOpen size={20} aria-hidden="true" />
            </button>
            <LogoMark size={28} className="sm:hidden" />
            <p className="font-display truncate text-lg font-semibold tracking-tight">{current?.label ?? 'GROZIA'}</p>
          </div>
          <div className="flex items-center gap-3 sm:gap-5">
            <ThemeToggle />
            <NotificationBell />
            <div className="flex items-center gap-2.5">
              <span aria-hidden="true" className="flex h-9 w-9 items-center justify-center rounded-full bg-primary text-sm font-bold text-on-primary ring-2 ring-ink/15">{initial}</span>
              <span className="hidden min-w-0 flex-col leading-tight sm:flex">
                <span className="max-w-[14rem] truncate text-sm font-semibold">{userEmail}</span>
                {userRole && <span className="text-xs font-semibold text-ink/60">{userRole}</span>}
              </span>
              {userRole && <span className="rounded-full bg-mist px-2 py-0.5 text-xs font-semibold text-ink/70 sm:hidden">{userRole}</span>}
            </div>
          </div>
        </header>

        {menuOpen && (
          <div className="fixed inset-0 z-50 sm:hidden print:hidden">
            <button aria-label="Close menu" tabIndex={-1} onClick={() => setMenuOpen(false)} className="animate-fade absolute inset-0 bg-black/55 backdrop-blur-[2px]" />
            <div
              id="mobile-menu"
              ref={drawerRef}
              role="dialog"
              aria-modal="true"
              aria-label="Menu"
              data-theme="dark"
              className="animate-rise absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col bg-sidebar text-white shadow-[var(--shadow-pop)]"
            >
              <div className="flex h-16 items-center justify-between border-b border-white/[0.07] px-4">
                <span className="flex items-center gap-2.5">
                  <LogoMark size={32} />
                  <span className="font-display text-xl font-extrabold text-white">GROZIA</span>
                </span>
                <button onClick={() => setMenuOpen(false)} title="Close sidebar" aria-label="Close sidebar" className={SIDE_BTN}>
                  <PanelLeftClose size={20} aria-hidden="true" />
                </button>
              </div>
              <nav aria-label="Main" className="flex-1 overflow-y-auto px-3 py-4">
                {navLinks(false, () => setMenuOpen(false))}
              </nav>
              <div className="border-t border-white/[0.07] p-3">{userCard(false)}</div>
            </div>
          </div>
        )}

        {/* scroll padding: focusing or scrolling to a control stops above the AI Assistant robot */}
        <main className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain scroll-pb-[var(--assistant-clearance)]">
          <UserContext.Provider value={{ email: userEmail, role: userRole, pages: userPages }}>
            {allowed ? children : null}
          </UserContext.Provider>
          {/* every page ends with room for the robot, so its last row or button can always be scrolled clear of it */}
          {allowed && <div aria-hidden="true" className="h-[var(--assistant-clearance)] print:hidden" />}
        </main>
        {/* the AI Assistant button on every signed-in page (once, here; never on the login page) */}
        {allowed && <FloatingAssistant />}
      </div>
    </div>
  );
}