'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { BellRing } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { FOCUS } from '@/components/billing';
import { HeadingIcon } from '@/components/ui';

export default function AlertsLayout({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const user = useCurrentUser();
  const tabs = [
    { href: '/alerts', label: 'Alerts', active: path === '/alerts' || /^\/alerts\/\d+/.test(path) },
    { href: '/alerts/actions', label: 'Action history', active: path.startsWith('/alerts/actions') },
    // Only the Owner can change rules; the Manager sees them read-only.
    { href: '/alerts/rules', label: 'Alert rules', active: path.startsWith('/alerts/rules') },
  ];
  return (
    <div className="min-h-full bg-canvas text-ink" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-7xl px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <header className="mb-4">
          <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
            <HeadingIcon icon={BellRing} /> Alerts &amp; approvals
          </h1>
          <p className="mt-1 text-sm text-ink/65">
            Requests that need a {user?.role === 'Owner' ? 'manager or owner' : 'manager'} decision. Nothing is refunded until it is approved here.
          </p>
        </header>
        <nav aria-label="Alerts sections" className="mb-5 flex w-fit max-w-full gap-0.5 overflow-x-auto rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]">
          {tabs.map(t => (
            <Link key={t.href} href={t.href} aria-current={t.active ? 'page' : undefined}
              className={`shrink-0 whitespace-nowrap rounded-lg px-3.5 py-2 text-sm font-semibold transition ${FOCUS} ${t.active ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`}>
              {t.label}
            </Link>
          ))}
        </nav>
        {children}
      </div>
    </div>
  );
}
