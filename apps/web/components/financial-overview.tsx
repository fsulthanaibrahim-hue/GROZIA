'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { fetchShared, inr } from '@/lib/billing';
import { Pnl } from '@/lib/accounts';
import { ErrorBox, Range, RangePicker, Skeleton, rangeFor } from '@/components/accounts-ui';
import { FOCUS } from '@/components/billing';
import { StatCard } from '@/components/ui';
import { Banknote, CreditCard, IndianRupee, PackageOpen, Receipt, Smartphone, TrendingDown, TrendingUp, Undo2, Wallet } from 'lucide-react';

type PnlResponse = { date_from: string; date_to: string; totals: Pnl & { cash_sales: number; upi_sales: number; card_sales: number; uncosted_lines: number; cogs_complete: boolean; refund_count: number } };

/**
 * Accountant dashboard: the period's money in one place (GET /api/accounts/pnl, the same figures as Profit & loss).
 * No outstanding/credit figure: GROZIA records no amounts owed by customers, so none is shown.
 */
export function FinancialOverview() {
  const [range, setRange] = useState<Range>(rangeFor('today'));
  const [data, setData] = useState<PnlResponse | null>(null);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);
  const invalid = range.to < range.from;

  useEffect(() => {
    if (invalid) return;
    const ctrl = new AbortController();
    fetchShared(`/api/accounts/pnl?${new URLSearchParams({ date_from: range.from, date_to: range.to })}`, ctrl.signal)
      .then(r => { if (!r.ok) throw new Error(r.error || 'Could not load the figures.'); setData(r.data as PnlResponse); setError(''); })
      .catch(e => { if ((e as Error).name !== 'AbortError') setError((e as Error).message); });
    return () => ctrl.abort();
  }, [range.from, range.to, invalid, tick]);

  const t = data?.totals;
  const ICON = { 'Total sales': IndianRupee, 'Cash sales': Banknote, 'UPI sales': Smartphone, 'Card sales': CreditCard, Refunds: Undo2,
    Expenses: Wallet, 'Cost of goods sold': PackageOpen, 'Gross profit': Receipt } as const;
  const tile = (label: string, value: number, opts: { tone?: 'good' | 'bad'; hint?: string; signed?: boolean } = {}) => (
    <StatCard key={label} label={label} value={`${opts.signed && value < 0 ? '−' : ''}${inr(Math.abs(value))}`} hint={opts.hint} tone={opts.tone ?? 'neutral'}
      icon={ICON[label as keyof typeof ICON] ?? (value < 0 ? TrendingDown : TrendingUp)} />
  );
  return (
    <section aria-labelledby="fin-h" className="mb-6">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <h2 id="fin-h" className="font-display text-xl font-semibold">Financial overview</h2>
        <RangePicker value={range} onChange={setRange} />
      </div>
      {error && <ErrorBox message={error} onRetry={() => setTick(x => x + 1)} />}
      {!t && !error && <Skeleton rows={2} h="h-20" />}
      {t && (
        <>
          <dl className="grid grid-cols-2 gap-3 sm:gap-4 md:grid-cols-3 xl:grid-cols-5">
            {tile('Total sales', t.gross_sales, { hint: `${t.transactions} bill${t.transactions === 1 ? '' : 's'}` })}
            {tile('Cash sales', t.cash_sales)}
            {tile('UPI sales', t.upi_sales)}
            {tile('Card sales', t.card_sales)}
            {tile('Refunds', t.refunds, { hint: `${t.refund_count} paid` })}
            {tile('Expenses', t.operating_expenses)}
            {tile('Cost of goods sold', t.cogs, { hint: t.cogs_complete ? undefined : 'Incomplete: some items have no purchase cost' })}
            {tile('Gross profit', t.gross_profit, { signed: true })}
            {tile(t.net_profit < 0 ? 'Net loss' : 'Net profit', t.net_profit, { tone: t.net_profit < 0 ? 'bad' : t.net_profit > 0 ? 'good' : undefined, signed: true,
              hint: t.profit_margin !== null ? `${t.profit_margin}% margin` : undefined })}
          </dl>
          {!t.cogs_complete && (
            <p className="mt-3 text-sm text-warn-strong">
              {t.uncosted_lines} sold line{t.uncosted_lines === 1 ? '' : 's'} had no purchase cost, so profit is shown higher than it really is.{' '}
              <Link href={`/accounts/profit-loss`} className={`font-semibold underline underline-offset-2 ${FOCUS}`}>See which products</Link>
            </p>
          )}
        </>
      )}
    </section>
  );
}
