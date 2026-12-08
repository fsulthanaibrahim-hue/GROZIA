'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Landmark, LayoutDashboard, ReceiptText, TrendingUp, Banknote, Wallet, FileBarChart, MessagesSquare, BookOpen, Scale, HandCoins } from 'lucide-react';
import { FOCUS } from '@/components/billing';
import { HeadingIcon } from '@/components/ui';

const SECTIONS = [
  { href: '/accounts/insights', label: 'Overview', icon: LayoutDashboard },
  { href: '/accounts/sales', label: 'Daily sales', icon: ReceiptText },
  { href: '/accounts/profit-loss', label: 'Profit & loss', icon: TrendingUp },
  { href: '/accounts/cash', label: 'Cash verification', icon: Banknote },
  { href: '/accounts/expenses', label: 'Expenses', icon: Wallet },
  { href: '/accounts/receivables', label: 'Receivables', icon: HandCoins },
  { href: '/accounts/reports', label: 'Reports', icon: FileBarChart },
  { href: '/accounts/ledger', label: 'Ledger', icon: BookOpen },
  { href: '/accounts/statements', label: 'Statements', icon: Scale },
  { href: '/accounts/chat', label: 'AI assistant', icon: MessagesSquare },
];

export default function AccountsLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="min-h-full bg-canvas text-ink" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-6xl px-4 pb-12 pt-6 sm:px-6 lg:px-8 lg:pt-8">
        <header className="mb-4">
          <h1 className="font-display flex items-center gap-3.5 text-2xl font-extrabold tracking-tight sm:text-[2rem] sm:leading-tight">
            <HeadingIcon icon={Landmark} /> Accounts
          </h1>
          <p className="mt-1 text-sm text-ink/65">Financial overview, sales, expenses, profit and cash management.</p>
        </header>
        <nav aria-label="Accounts sections" className="-mx-1 mb-5 overflow-x-auto px-1 pb-1">
          <ul className="inline-flex min-w-max gap-0.5 rounded-xl border border-ink/8 bg-surface p-1 shadow-[var(--shadow-card)]">
            {SECTIONS.map(({ href, label, icon: Icon }) => {
              const active = pathname?.startsWith(href);
              return (
                <li key={href}>
                  <Link href={href} aria-current={active ? 'page' : undefined}
                    className={`flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-semibold transition ${FOCUS} ${active ? 'bg-primary text-on-primary shadow-sm' : 'text-ink/65 hover:bg-mist hover:text-ink'}`}>
                    <Icon size={16} /> {label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>
        {children}
      </div>
    </div>
  );
}
