'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { Landmark, LayoutDashboard, ReceiptText, TrendingUp, Banknote, Wallet, FileBarChart, MessagesSquare, BookOpen, Scale } from 'lucide-react';
import { FOCUS } from '@/components/billing';
import { HeadingIcon } from '@/components/ui';

const SECTIONS = [
  { href: '/accounts/insights', label: 'Overview', icon: LayoutDashboard },
  { href: '/accounts/sales', label: 'Daily sales', icon: ReceiptText },
  { href: '/accounts/profit-loss', label: 'Profit & loss', icon: TrendingUp },
  { href: '/accounts/cash', label: 'Cash verification', icon: Banknote },
  { href: '/accounts/expenses', label: 'Expenses', icon: Wallet },
  { href: '/accounts/reports', label: 'Reports', icon: FileBarChart },
  { href: '/accounts/ledger', label: 'Ledger', icon: BookOpen },
  { href: '/accounts/statements', label: 'Statements', icon: Scale },
  { href: '/accounts/chat', label: 'AI assistant', icon: MessagesSquare },
];

export default function AccountsLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="min-h-full bg-[#EAEFE7] text-[#17261F]" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-6xl px-4 pb-10 pt-6 sm:px-6 lg:px-8">
        <header className="mb-4">
          <h1 className="font-display flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
            <HeadingIcon icon={Landmark} /> Accounts
          </h1>
          <p className="mt-1 text-sm text-[#17261F]/65">Financial overview, sales, expenses, profit and cash management.</p>
        </header>
        <nav aria-label="Accounts sections" className="mb-6 overflow-x-auto">
          <ul className="inline-flex min-w-max gap-1 rounded-lg border border-[#17261F]/15 bg-white p-1">
            {SECTIONS.map(({ href, label, icon: Icon }) => {
              const active = pathname?.startsWith(href);
              return (
                <li key={href}>
                  <Link href={href} aria-current={active ? 'page' : undefined}
                    className={`flex items-center gap-2 rounded-md px-3.5 py-2 text-sm font-semibold ${FOCUS} ${active ? 'bg-[#17261F] text-[#EAEFE7]' : 'text-[#17261F]/70 hover:bg-[#F6F9F4]'}`}>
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
