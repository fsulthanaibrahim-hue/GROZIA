'use client';

import { useState, useEffect } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import {
  AlertTriangle, ArrowRight, CalendarDays, CheckCircle2, Clock, IndianRupee, Landmark, MessageSquareWarning,
  Package, PackageX, ReceiptText, ShoppingCart, TrendingDown, TrendingUp, Users,
} from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { OperationsPanel } from '@/components/operations';
import { fetchShared, inr } from '@/lib/billing';
import { AIInsights } from '@/components/ai-insights';
import { FinancialOverview } from '@/components/financial-overview';
import { BarChart, SERIES } from '@/components/charts';
import { Card, FOCUS_RING, StatCard } from '@/components/ui';
import { hardRedirect } from '@/lib/navigation';
import { CashierDashboard, CashierDay } from '@/components/cashier-dashboard';
import { ErrorBox } from '@/components/accounts-ui';

/*
 * Dashboard: a welcome banner, then each role's own real figures (nothing here is sample data), then picture tiles to
 * the modules this person can open. Owner/Manager figures come from GET /api/dashboard/stats in one request.
 */

type AccountsOverview = {
  today: { gross_sales: number; transactions: number };
  week_to_date: { net_profit: number };
  cash_verification: { status: string; difference: number } | null;
  products_without_cost: number;
};
type SalesStats = {
  products_on_sale: number; total_customers: number; open_complaints: number; open_availability_complaints: number; low_stock: number;
  sales_today: number; bills_today: number;
  sales_last_7_days: number; bills_last_7_days: number;
  sales_previous_7_days: number; bills_previous_7_days: number;
  daily_last_7_days: { date: string; sales: number; bills: number }[];
};

const ROLE_LINE: Record<string, string> = {
  Owner: 'Your whole store at a glance: sales, stock, customers and performance.',
  'Store Manager': 'Keep shelves stocked, review returns and look after customers.',
  Cashier: 'Bill customers quickly and keep track of your day at the till.',
  Accountant: 'Sales, payments, cash and profit, straight from your store records.',
};

/** "owner@grozia.com" -> "Owner" (we only know the email). */
const nameFrom = (email: string) => {
  const local = (email.split('@')[0] || '').replace(/[._-]+/g, ' ').trim();
  return local ? local.replace(/\b\w/g, c => c.toUpperCase()) : 'there';
};

function Hero({ email, role, pages }: { email: string; role: string; pages: string[] }) {
  const today = new Date().toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'Asia/Kolkata' });
  const actions = [
    { page: 'billing', href: '/billing', label: 'New bill', icon: ShoppingCart, primary: true },
    { page: 'products', href: '/products', label: 'Inventory', icon: Package },
    { page: 'accounts', href: '/accounts', label: 'Accounts', icon: Landmark, primary: role === 'Accountant' },
    { page: 'customers', href: '/customers', label: 'Customers', icon: Users },
  ].filter(a => pages.includes(a.page)).slice(0, 3);
  return (
    <section aria-labelledby="welcome-h" className="animate-rise relative mb-6 overflow-hidden rounded-3xl bg-inverse text-white shadow-[var(--shadow-card)]">
      <Image src="/images/hero-produce.webp" alt="" fill sizes="(max-width: 1280px) 100vw, 1200px" loading="eager" fetchPriority="high"
        className="object-cover object-center" />
      {/* dark wash keeps the text readable over the produce photo (dark in both themes) */}
      <div aria-hidden="true" className="absolute inset-0 bg-gradient-to-r from-inverse via-inverse/88 to-inverse/35" />
      <div className="relative px-6 py-8 sm:px-10 sm:py-9">
        <p className="flex flex-wrap items-center gap-2 text-sm text-white/75">
          <CalendarDays size={15} aria-hidden="true" /> {today}
          {role && <span className="rounded-full bg-white px-2.5 py-0.5 text-xs font-bold text-secondary">{role}</span>}
        </p>
        <h1 id="welcome-h" className="font-display mt-3 max-w-2xl text-3xl font-extrabold leading-[1.1] tracking-tight sm:text-[2.6rem]">
          Welcome back, {nameFrom(email)}
        </h1>
        <p className="mt-3 max-w-xl text-white/80 sm:text-lg">
          Manage your supermarket smarter with GROZIA. {ROLE_LINE[role] ?? 'Everything you need for the store, in one place.'}
        </p>
        {actions.length > 0 && (
          <div className="mt-6 flex flex-wrap gap-2.5">
            {actions.map(({ href, label, icon: Icon, primary }) => (
              <Link key={href} href={href}
                className={`inline-flex min-h-[44px] items-center gap-2 rounded-xl px-4 font-semibold transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-white ${
                  primary ? 'bg-primary text-on-primary shadow-sm hover:bg-primary-hover' : 'bg-white/12 text-white ring-1 ring-white/25 hover:bg-white/20'}`}>
                <Icon size={18} aria-hidden="true" /> {label}
              </Link>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

/** Picture tiles to the modules this person can open (pages they cannot open are never shown). */
function ModuleTiles({ pages }: { pages: string[] }) {
  const tiles = [
    { page: 'billing', href: '/billing', title: 'Billing', text: 'Scan, bill and print in seconds.', img: '/images/tile-checkout.webp' },
    { page: 'products', href: '/products', title: 'Inventory', text: 'Stock, batches and expiry dates.', img: '/images/tile-warehouse.webp' },
    { page: 'customers', href: '/customers', title: 'Customers', text: 'Purchase history and regulars.', img: '/images/tile-bags.webp' },
    { page: 'accounts', href: '/accounts', title: 'Accounts', text: 'Sales, cash and profit & loss.', img: '/images/tile-aisle.webp' },
  ].filter(t => pages.includes(t.page));
  if (tiles.length === 0) return null;
  return (
    <section aria-labelledby="modules-h" className="mt-8">
      <h2 id="modules-h" className="font-display mb-3 text-lg font-semibold tracking-tight">Go to</h2>
      <ul className={`grid gap-4 sm:grid-cols-2 ${tiles.length >= 4 ? 'lg:grid-cols-4' : tiles.length === 3 ? 'lg:grid-cols-3' : ''}`}>
        {tiles.map((t, i) => (
          <li key={t.href}>
            <Link href={t.href} className={`group block overflow-hidden rounded-2xl border border-ink/8 bg-surface shadow-[var(--shadow-card)] transition duration-200 hover:-translate-y-0.5 hover:border-ink/18 hover:shadow-[var(--shadow-raise)] ${FOCUS_RING}`}>
              <div className="relative aspect-[16/9] overflow-hidden bg-success-soft">
                <Image src={t.img} alt="" fill sizes="(max-width: 640px) 100vw, (max-width: 1024px) 50vw, 300px" loading={i === 0 ? 'eager' : 'lazy'}
                  className="object-cover transition duration-300 group-hover:scale-[1.03]" />
              </div>
              <div className="flex items-center justify-between gap-2 p-4">
                <div>
                  <p className="font-display text-lg font-semibold">{t.title}</p>
                  <p className="text-sm text-ink/60">{t.text}</p>
                </div>
                <ArrowRight size={18} className="shrink-0 text-success transition group-hover:translate-x-0.5" aria-hidden="true" />
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Notice({ tone, title, children, action }: { tone: 'warn' | 'good' | 'info'; title: string; children: React.ReactNode; action?: React.ReactNode }) {
  const look = { warn: ['bg-warn-soft ring-accent/40', 'text-warn-strong', AlertTriangle], good: ['bg-success-soft ring-success/25', 'text-success', CheckCircle2],
    info: ['bg-surface ring-ink/10', 'text-ink/60', Clock] } as const;
  const [box, icon, Icon] = look[tone];
  return (
    <div className={`mb-6 flex flex-wrap items-start gap-4 rounded-2xl p-5 ring-1 ${box}`}>
      <Icon size={22} className={`mt-0.5 shrink-0 ${icon}`} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <p className="font-display text-lg font-semibold">{title}</p>
        <p className="mt-0.5 text-ink/70">{children}</p>
      </div>
      {action}
    </div>
  );
}

const actionLink = `inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-primary px-4 text-sm font-semibold text-on-primary transition hover:bg-primary-hover ${FOCUS_RING}`;

/** Owner and Store Manager: real week figures, a 7-day chart (with its table) and store counts. */
function StoreOverview({ s, showCustomers }: { s: SalesStats; showCustomers: boolean }) {
  const prev = s.sales_previous_7_days;
  const change = prev > 0 ? ((s.sales_last_7_days - prev) / prev) * 100 : null;
  const down = change !== null && change < 0;
  const days = s.daily_last_7_days ?? [];
  const label = (iso: string) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', timeZone: 'UTC' });
  return (
    <>
      {/* sales first, then the store: two rows that always fill (no empty slots) */}
      <dl className="animate-rise mb-3 grid grid-cols-2 gap-3 sm:mb-4 sm:gap-4 lg:grid-cols-4">
        <StatCard label="Today's sales" value={inr(s.sales_today)} icon={IndianRupee} tone="good" hint={`${s.bills_today} bill${s.bills_today === 1 ? '' : 's'}`} />
        <StatCard label="Last 7 days" value={inr(s.sales_last_7_days)} icon={down ? TrendingDown : TrendingUp} tone={change === null ? 'neutral' : down ? 'bad' : 'good'}
          hint={change === null ? 'No sales the week before to compare' : `${down ? '' : '+'}${change.toFixed(1)}% vs the 7 days before`} />
        <StatCard label="Bills this week" value={s.bills_last_7_days} icon={ReceiptText} />
        <StatCard label="Low stock" value={s.low_stock} icon={PackageX} tone={s.low_stock ? 'warn' : 'neutral'} hint="At or below reorder level" href="/products/assistant" />
      </dl>
      <dl className={`animate-rise mb-6 grid grid-cols-2 gap-3 sm:gap-4 ${showCustomers ? 'lg:grid-cols-3' : ''}`}>
        <StatCard label="Products on sale" value={s.products_on_sale} icon={Package} href="/products" />
        {showCustomers && <StatCard label="Customers" value={s.total_customers} icon={Users} href="/customers" />}
        <StatCard label="Open complaints" value={s.open_complaints} icon={MessageSquareWarning} tone={s.open_complaints ? 'bad' : 'neutral'} href="/complaints" />
      </dl>
      {days.length > 0 && (
        <Card title="Sales in the last 7 days" className="mb-6" actions={<span className="text-sm text-ink/60">Total {inr(s.sales_last_7_days)}</span>}>
          {days.every(d => d.sales === 0)
            ? <p className="py-6 text-center text-sm text-ink/60">No sales in the last 7 days yet.</p>
            : <BarChart ariaLabel="Sales per day for the last 7 days" format={inr} height={220}
                groups={days.map(d => ({ label: label(d.date), values: [d.sales] }))} series={[{ name: 'Sales', color: SERIES[0] }]} />}
          <details className="mt-3 text-sm">
            <summary className={`cursor-pointer font-semibold text-ink/70 ${FOCUS_RING}`}>Show as a table</summary>
            <table className="mt-2 w-full text-left tabular-nums">
              <thead><tr className="text-xs text-ink/55"><th className="py-1.5 font-medium">Day</th><th className="py-1.5 text-right font-medium">Bills</th><th className="py-1.5 text-right font-medium">Sales</th></tr></thead>
              <tbody>{days.map(d => (
                <tr key={d.date} className="border-t border-ink/8"><td className="py-1.5">{label(d.date)}</td><td className="py-1.5 text-right">{d.bills}</td><td className="py-1.5 text-right">{inr(d.sales)}</td></tr>
              ))}</tbody>
            </table>
          </details>
        </Card>
      )}
    </>
  );
}

export default function DashboardPage() {
  // role and pages come from the layout, so this page does not call /api/me again.
  const user = useCurrentUser();
  const role = user?.role ?? 'User';
  const pages = user?.pages ?? [];
  const email = user?.email ?? '';

  const [loading, setLoading] = useState(true);
  const [sales, setSales] = useState<SalesStats | null>(null);
  const [accounts, setAccounts] = useState<AccountsOverview | null>(null);
  const [cashierDay, setCashierDay] = useState<CashierDay | null>(null);
  const [cashierError, setCashierError] = useState('');
  const [attempt, setAttempt] = useState(0);

  const has = (page: string) => pages.includes(page);
  // from the stats request: the dashboard does not download every complaint just to count these
  const availabilityComplaints = sales?.open_availability_complaints ?? 0;

  useEffect(() => {
    const init = async () => {
      try {
        // Only request data for pages assigned to this user.
        const get = async (path: string): Promise<unknown> => {
          const r = await fetchShared(path); // shared, so React's double start in development makes one request
          if (r.status === 401) {
            hardRedirect('/login');
            return null;
          }
          return r.ok ? r.data : null;
        };
        const canSeeSales = role === 'Owner' || role === 'Store Manager';
        const [stats, acct, day] = await Promise.all([
          canSeeSales ? get('/api/dashboard/stats') : Promise.resolve(null),
          has('accounts') && role === 'Accountant' ? get('/api/accounts/overview') : Promise.resolve(null),
          role === 'Cashier' && has('billing') ? get('/api/cashier/today') : Promise.resolve(null),
        ]);
        if (stats && !Array.isArray(stats)) setSales(stats as SalesStats);
        if (acct && !Array.isArray(acct)) setAccounts(acct as AccountsOverview);
        if (day && !Array.isArray(day)) setCashierDay(day as CashierDay);
        else if (role === 'Cashier' && has('billing')) setCashierError('Your figures for today could not be loaded.');
      } catch {
        if (role === 'Cashier') setCashierError('Could not reach the server to load your figures.');
      } finally {
        setLoading(false);
      }
    };
    init();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [attempt]);

  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-6xl">
        <Hero email={email} role={role} pages={pages} />

        {loading ? (
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4" aria-busy="true" aria-label="Loading your figures">
            {Array.from({ length: 4 }, (_, i) => <div key={i} className="h-28 skeleton rounded-2xl ring-1 ring-ink/5" />)}
          </div>
        ) : (
          <>
            {(role === 'Owner' || role === 'Store Manager') && (
              <>
                {has('products') && <OperationsPanel canAlerts={has('alerts')} />}
                {sales && <StoreOverview s={sales} showCustomers={role === 'Owner' && has('customers')} />}
                {has('complaints') && availabilityComplaints > 0 && (
                  <Notice tone="warn" title="Customers reported missing stock"
                    action={<Link href="/complaints" className={actionLink}>Review complaints</Link>}>
                    {availabilityComplaints} open {availabilityComplaints === 1 ? 'complaint is' : 'complaints are'} about items being unavailable.
                  </Notice>
                )}
                {(role === 'Store Manager' || has('accounts')) && <AIInsights />}
              </>
            )}

            {role === 'Accountant' && (
              <>
                {has('accounts') && <FinancialOverview />}
                {accounts && (
                  <Notice tone={accounts.cash_verification ? 'good' : 'warn'}
                    title={accounts.cash_verification ? `Today's cash is verified: ${accounts.cash_verification.status}` : "Today's cash is not verified yet"}
                    action={<Link href={accounts.cash_verification ? '/accounts/sales' : '/accounts/cash'} className={actionLink}>{accounts.cash_verification ? 'Open accounts' : 'Verify cash'}</Link>}>
                    {accounts.products_without_cost > 0
                      ? `${accounts.products_without_cost} product(s) have no purchase cost, so profit figures are incomplete until it is set in Inventory.`
                      : 'Sales, profit and loss, cash and reports are in Accounts.'}
                  </Notice>
                )}
                {has('accounts') && <AIInsights />}
              </>
            )}

            {role === 'Cashier' && cashierDay && <CashierDashboard day={cashierDay} />}
            {role === 'Cashier' && !cashierDay && cashierError && (
              <ErrorBox message={cashierError} onRetry={() => { setCashierError(''); setLoading(true); setAttempt(a => a + 1); }} />
            )}

            {!['Owner', 'Store Manager', 'Accountant', 'Cashier'].includes(role) && (
              <p className="text-ink/65">User role not recognized.</p>
            )}
          </>
        )}

        <ModuleTiles pages={pages} />
      </div>
    </div>
  );
}
