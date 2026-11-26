'use client';

import { useState, useEffect } from 'react';
import { Package, AlertTriangle, DollarSign, Users, TrendingUp, TrendingDown, Receipt } from 'lucide-react';
import Link from 'next/link';
import { useCurrentUser } from '@/lib/user-context';
import { fetchShared, inr } from '@/lib/billing';
import { AIInsights } from '@/components/ai-insights';
import { hardRedirect } from '@/lib/navigation';

const FOCUS = 'focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]';

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12"
      style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800&family=Figtree:wght@400;500;600&display=swap');
        .font-display { font-family: 'Bricolage Grotesque', 'Figtree', system-ui, sans-serif; }
      `}</style>
      <div className="mx-auto max-w-5xl">{children}</div>
    </div>
  );
}

function Header({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <header className="mb-8">
      <h1 className="font-display text-4xl font-extrabold tracking-tight sm:text-5xl">{title}</h1>
      <p className="mt-2 text-[#17261F]/65">{subtitle}</p>
    </header>
  );
}

type Stat = { label: string; value: React.ReactNode; icon: React.ReactNode };

function StatStrip({ stats }: { stats: Stat[] }) {
  if (stats.length === 0) return null;
  const cols = stats.length >= 3 ? 'md:grid-cols-3' : stats.length === 2 ? 'md:grid-cols-2' : 'md:grid-cols-1';
  return (
    <dl
      className={`mb-6 grid overflow-hidden rounded-lg border border-[#17261F]/15 bg-white divide-y divide-[#17261F]/15 md:divide-x md:divide-y-0 ${cols}`}
    >
      {stats.map(s => (
        <div key={s.label} className="px-6 py-6">
          <dt className="flex items-center gap-2 text-sm font-medium text-[#17261F]/65">
            {s.icon}
            {s.label}
          </dt>
          <dd className="font-display mt-2 text-5xl font-extrabold tabular-nums">{s.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Callout({
  title,
  children,
  barClass,
  action,
}: {
  title: string;
  children: React.ReactNode;
  barClass: string;
  action?: React.ReactNode;
}) {
  return (
    <div className={`rounded-lg border border-[#17261F]/15 border-l-4 bg-white p-6 ${barClass}`}>
      <h2 className="font-display text-xl font-semibold">{title}</h2>
      <p className="mt-1 max-w-xl text-[#17261F]/70">{children}</p>
      {action && <div className="mt-5">{action}</div>}
    </div>
  );
}

const primaryLink = `inline-block rounded-md bg-[#17261F] px-5 py-2.5 font-semibold text-[#EAEFE7] transition-colors hover:bg-[#25392F] ${FOCUS}`;

type ComplaintData = { id: number; category: string; status: string };
type Product = { id: number; name: string };
type CreditCustomer = { id: number; credit_limit: number };
type AccountsOverview = {
  today: { gross_sales: number; transactions: number };
  week_to_date: { net_profit: number };
  cash_verification: { status: string; difference: number } | null;
  products_without_cost: number;
};
type SalesStats = {
  sales_today: number; bills_today: number;
  sales_last_7_days: number; bills_last_7_days: number;
  sales_previous_7_days: number; bills_previous_7_days: number;
};

/** Real week-over-week sales from saved bills (IST days). */
function SalesPanel({ sales }: { sales: SalesStats }) {
  const prev = sales.sales_previous_7_days;
  const change = prev > 0 ? ((sales.sales_last_7_days - prev) / prev) * 100 : null;
  const down = change !== null && change < 0;
  return (
    <div className="mb-6 rounded-lg bg-[#17261F] p-6 text-[#EAEFE7] sm:p-8">
      <p className="text-sm text-[#EAEFE7]/70">Sales · last 7 days</p>
      <p className="font-display mt-1 text-4xl font-extrabold tabular-nums">{inr(sales.sales_last_7_days)}</p>
      <p className="mt-2 flex flex-wrap items-center gap-2 text-[#EAEFE7]/80">
        {change === null ? (
          <span>No sales in the 7 days before to compare with.</span>
        ) : (
          <>
            {down ? <TrendingDown size={18} className="text-[#FF9C8A]" /> : <TrendingUp size={18} className="text-[#8FD6A5]" />}
            <span className={down ? 'text-[#FF9C8A]' : 'text-[#8FD6A5]'}>
              {down ? '' : '+'}{change.toFixed(1)}%
            </span>
            <span>vs the 7 days before ({inr(prev)})</span>
          </>
        )}
      </p>
      <p className="mt-4 flex items-center gap-2 text-sm text-[#EAEFE7]/70">
        <Receipt size={16} /> Today: {inr(sales.sales_today)} from {sales.bills_today} {sales.bills_today === 1 ? 'bill' : 'bills'}
      </p>
    </div>
  );
}

export default function DashboardPage() {
  // role and pages come from the layout, so this page does not call /api/me again.
  const user = useCurrentUser();
  const role = user?.role ?? 'User';
  const pages = user?.pages ?? [];

  const [loading, setLoading] = useState(true);
  const [products, setProducts] = useState<Product[]>([]);
  const [rawComplaints, setRawComplaints] = useState<ComplaintData[]>([]);
  const [customers, setCustomers] = useState<CreditCustomer[]>([]);
  const [sales, setSales] = useState<SalesStats | null>(null);
  const [accounts, setAccounts] = useState<AccountsOverview | null>(null);

  const has = (page: string) => pages.includes(page);

  const openComplaints = rawComplaints.filter(c => c.status === 'open').length;
  const availabilityComplaints = rawComplaints.filter(c => c.category === 'availability').length;

  useEffect(() => {
    const init = async () => {
      try {
        // Only request data for pages assigned to this user.
        // eslint-disable-next-line @typescript-eslint/no-explicit-any -- same untyped JSON as before (r.json())
        const get = async (path: string): Promise<any> => {
          const r = await fetchShared(path); // shared, so React's double start in development makes one request
          if (r.status === 401) {
            hardRedirect('/login');
            return [];
          }
          return r.ok ? r.data : [];
        };

        const canSeeSales = role === 'Owner' || role === 'Store Manager';
        const [prod, comp, cust, stats, acct] = await Promise.all([
          has('products') ? get('/api/products') : Promise.resolve([]),
          has('complaints') ? get('/api/complaints') : Promise.resolve([]),
          has('customers') ? get('/api/customers') : Promise.resolve([]),
          canSeeSales ? get('/api/dashboard/stats') : Promise.resolve(null),
          has('accounts') && role === 'Accountant' ? get('/api/accounts/overview') : Promise.resolve(null),
        ]);

        setProducts(prod);
        setRawComplaints(comp);
        setCustomers(cust);
        if (stats && !Array.isArray(stats)) setSales(stats);
        if (acct && !Array.isArray(acct)) setAccounts(acct);
      } catch (e) {
        console.error('Dashboard fetch error:', e);
      } finally {
        setLoading(false);
      }
    };
    init();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const iconClass = 'text-[#17261F]/45';
  const alertIcon = <AlertTriangle size={18} className="text-[#C8321E]" />;

  if (loading) {
    return (
      <Shell>
        <div className="flex h-64 items-center justify-center">
          <p className="text-lg font-medium text-[#17261F]/65 animate-pulse">Loading dashboard data...</p>
        </div>
      </Shell>
    );
  }

  if (role === 'Owner') {
    const stats: Stat[] = [];
    if (has('products')) stats.push({ label: 'Products', value: products.length, icon: <Package size={18} className={iconClass} /> });
    if (has('complaints')) stats.push({ label: 'Open complaints', value: openComplaints, icon: alertIcon });
    if (has('customers')) stats.push({ label: 'Credit customers', value: customers.length, icon: <Users size={18} className={iconClass} /> });

    return (
      <Shell>
        <Header title="Good to see you, Owner" subtitle="Here is your shop's full overview." />
        {sales && <SalesPanel sales={sales} />}
        <StatStrip stats={stats} />
        {has('complaints') && availabilityComplaints > 0 && (
          <Callout
            title="Customers reported missing stock"
            barClass="border-l-[#D9822B]"
            action={<Link href="/complaints" className={primaryLink}>Review complaints</Link>}
          >
            {availabilityComplaints} {availabilityComplaints === 1 ? 'complaint is' : 'complaints are'} about items being unavailable.
          </Callout>
        )}
        <AIInsights />
      </Shell>
    );
  }

  if (role === 'Store Manager') {
    const stats: Stat[] = [];
    if (has('products')) stats.push({ label: 'Total products', value: products.length, icon: <Package size={18} className={iconClass} /> });
    if (has('complaints')) stats.push({ label: 'Open complaints', value: openComplaints, icon: alertIcon });

    return (
      <Shell>
        <Header title="Good to see you, Store Manager" subtitle="Here is your stock and complaint overview." />
        {sales && <SalesPanel sales={sales} />}
        <StatStrip stats={stats} />
        {has('complaints') && availabilityComplaints > 0 && (
          <Callout
            title="Out-of-stock alert"
            barClass="border-l-[#D9822B]"
            action={<Link href="/complaints" className={primaryLink}>Review complaints</Link>}
          >
            {availabilityComplaints} {availabilityComplaints === 1 ? 'customer' : 'customers'} complained about missing stock.
          </Callout>
        )}
        <AIInsights />
      </Shell>
    );
  }

  if (role === 'Accountant') {
    const totalCredit = customers.reduce((sum, c) => sum + (Number(c.credit_limit) || 0), 0);
    const stats: Stat[] = [];
    if (accounts) {
      stats.push({ label: "Today's sales", value: inr(accounts.today.gross_sales), icon: <DollarSign size={18} className={iconClass} /> });
      stats.push({ label: 'Bills today', value: accounts.today.transactions, icon: <Package size={18} className={iconClass} /> });
      stats.push({
        label: accounts.week_to_date.net_profit < 0 ? 'Net loss this week' : 'Net profit this week',
        value: `${accounts.week_to_date.net_profit < 0 ? '−' : ''}${inr(Math.abs(accounts.week_to_date.net_profit))}`,
        icon: <DollarSign size={18} className={iconClass} />,
      });
    } else if (has('customers')) {
      stats.push({ label: 'Credit customers', value: customers.length, icon: <Users size={18} className={iconClass} /> });
      stats.push({
        label: 'Total credit',
        value: inr(totalCredit),
        icon: <DollarSign size={18} className={iconClass} />,
      });
    }

    return (
      <Shell>
        <Header title="Good to see you, Accountant" subtitle="Here is your financial overview." />
        <StatStrip stats={stats} />
        {accounts ? (
          <Callout
            title={accounts.cash_verification ? `Today's cash: ${accounts.cash_verification.status}` : "Today's cash is not verified yet"}
            barClass={accounts.cash_verification ? 'border-l-[#3E8E5A]' : 'border-l-[#D9822B]'}
            action={<Link href={accounts.cash_verification ? '/accounts/sales' : '/accounts/cash'} className={primaryLink}>{accounts.cash_verification ? 'Open accounts' : 'Verify cash'}</Link>}
          >
            {accounts.products_without_cost > 0
              ? `${accounts.products_without_cost} product(s) have no purchase cost, so profit figures are incomplete until it is set in Inventory.`
              : 'Sales, profit and loss, cash and reports are in Accounts.'}
          </Callout>
        ) : (
          <Callout
            title="Financial overview"
            barClass="border-l-[#17261F]"
            action={has('customers') ? <Link href="/customers" className={primaryLink}>Go to customers</Link> : undefined}
          >
            Manage your customers and invoices.
          </Callout>
        )}
        {has('accounts') && <AIInsights />}
      </Shell>
    );
  }

  if (role === 'Cashier') {
    const stats: Stat[] = [];
    if (has('products')) stats.push({ label: 'Products', value: products.length, icon: <Package size={18} className={iconClass} /> });
    if (has('customers')) stats.push({ label: 'Credit customers', value: customers.length, icon: <Users size={18} className={iconClass} /> });

    return (
      <Shell>
        <Header title="Good to see you, Cashier" subtitle="Bill customers, look up prices and purchase history." />
        <StatStrip stats={stats} />
        {has('billing') ? (
          <Callout
            title="Start billing"
            barClass="border-l-[#F2B705]"
            action={<Link href="/billing" className={primaryLink}>Open billing</Link>}
          >
            Ring up items, enter the customer&rsquo;s mobile number and their history comes up automatically.
          </Callout>
        ) : (
          <Callout
            title="Quick lookup"
            barClass="border-l-[#17261F]"
            action={has('products') ? <Link href="/products" className={primaryLink}>Check prices</Link> : undefined}
          >
            Find product prices and customer credit limits.
          </Callout>
        )}
      </Shell>
    );
  }

  return (
    <Shell>
      <p className="text-[#17261F]/65">User role not recognized.</p>
    </Shell>
  );
}
