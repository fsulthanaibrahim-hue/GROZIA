'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Sparkles } from 'lucide-react';
import { useCurrentUser } from '@/lib/user-context';
import { fetchShared } from '@/lib/billing';
import { CARD, ErrorBox, Skeleton, Stat } from '@/components/accounts-ui';
import { AssistantChat } from '@/components/assistant-chat';
import { ASSISTANT_API, ASSISTANT_FOOTNOTE, ASSISTANT_GREETING, ASSISTANT_PLACEHOLDER } from '@/lib/assistant';
import { ExpiryBadge, InventoryTabs } from '@/components/inventory-ui';
import { ExpiryStatus, shortDate } from '@/lib/inventory';
import { HeadingIcon } from '@/components/ui';

import { qty } from '@/lib/units';
/**
 * AI Inventory Assistant (Inventory > AI Inventory Assistant): the store's stock situation at a glance and the chat.
 * Every figure comes from GET /api/inventory/insights/summary (the same stock and batch records the chat answers from).
 * Read-only: stock is recorded on the Products tab, batches on Expiry & batches.
 */

type Expiry = { status: ExpiryStatus; date: string | null };
type BatchRow = { product: string; batch_number: string; expires_on: string; days: number; units: number; unit: string };
type Summary = {
  overview: { total_products: number; low_stock: number; out_of_stock: number; expired: number; expiring_soon: number };
  attention: { product_id: number; product: string; stock: number | null; reorder_level: number | null; unit: string; expiry: Expiry; actions: string[] }[];
  attention_total: number;
  reorder: { items: { product: string; stock: number | null; suggested_quantity: number; unit: string; reason: string }[]; not_enough_history: string[]; message: string | null };
  expiry: { expired: BatchRow[]; today: BatchRow[]; next_7_days: BatchRow[]; expired_total: number; today_total: number; next_7_days_total: number };
};

const OFFLINE_NOTE = 'AI chat is temporarily unavailable. You can still view your inventory information.';
const TH = 'px-4 py-2.5 font-medium';
const TD = 'px-4 py-3';
const TR = 'border-b border-[#17261F]/8 align-top last:border-b-0';

export default function InventoryAssistantPage() {
  const user = useCurrentUser();
  const allowed = !!user && user.role !== 'Cashier';
  const [data, setData] = useState<Summary | null>(null);
  const [error, setError] = useState('');
  const [tick, setTick] = useState(0);

  useEffect(() => {
    if (!allowed) return;
    const ctrl = new AbortController();
    fetchShared('/api/inventory/insights/summary', ctrl.signal)
      .then(r => {
        if (!r.ok) throw new Error(r.error || 'Could not load your inventory information.');
        setData(r.data as Summary);
        setError('');
      })
      .catch(e => { if ((e as Error).name !== 'AbortError') setError((e as Error).message); });
    return () => ctrl.abort();
  }, [allowed, tick]);

  if (user && !allowed) {
    return (
      <Shell>
        <p className={`${CARD} px-5 py-8 text-center text-[#17261F]/70`}>The AI Inventory Assistant is available to the Owner and Store Manager.</p>
      </Shell>
    );
  }

  return (
    <Shell>
      <h1 className="font-display mb-6 flex items-center gap-3 text-3xl font-extrabold tracking-tight sm:text-4xl">
        <HeadingIcon icon={Sparkles} /> AI Inventory Assistant
      </h1>

      {error && <div className="mb-6"><ErrorBox message={error} onRetry={() => setTick(t => t + 1)} /></div>}
      {!data && !error && <Skeleton rows={3} h="h-28" />}
      {data && (
        <div className="space-y-6">
          <Overview o={data.overview} />
          <Attention rows={data.attention} total={data.attention_total} />
          <Reorder r={data.reorder} />
          <ExpiryInfo e={data.expiry} />
        </div>
      )}

      <section aria-labelledby="inventory-chat-title" className="mt-6">
        <h2 id="inventory-chat-title" className="font-display mb-3 text-xl font-semibold">Chat with AI Assistant</h2>
        <AssistantChat api={ASSISTANT_API} infoPath={`${ASSISTANT_API}/info`} page="inventory" title="GROZIA AI Assistant"
          fallbackGreeting={ASSISTANT_GREETING} placeholder={ASSISTANT_PLACEHOLDER} footnote={ASSISTANT_FOOTNOTE} offlineNote={OFFLINE_NOTE} />
      </section>
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  const user = useCurrentUser();
  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-8 text-[#17261F] sm:px-8 sm:py-12" style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}>
      <div className="mx-auto max-w-6xl">
        <InventoryTabs showAssistant={!!user && user.role !== 'Cashier'} />
        {children}
      </div>
    </div>
  );
}

function Section({ id, title, children }: { id: string; title: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby={id} className={CARD}>
      <h2 id={id} className="font-display border-b border-[#17261F]/10 px-5 py-3.5 text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="px-5 py-6 text-sm text-[#17261F]/65">{children}</p>;
}

function More({ shown, total, href, what }: { shown: number; total: number; href: string; what: string }) {
  if (total <= shown) return null;
  return <p className="border-t border-[#17261F]/10 px-5 py-2.5 text-xs text-[#17261F]/60">Showing {shown} of {total}. <Link href={href} className="font-semibold underline underline-offset-2">See all {what}</Link></p>;
}

function Table({ head, children }: { head: string[]; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead><tr className="border-b border-[#17261F]/10 text-xs text-[#17261F]/60">{head.map(h => <th key={h} scope="col" className={TH}>{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

const count = (n: number | null, unit?: string) => (n === null ? 'Not counted' : qty(n, unit));

/* 1. Stock overview */
function Overview({ o }: { o: Summary['overview'] }) {
  return (
    <section aria-labelledby="overview-h">
      <h2 id="overview-h" className="font-display mb-3 text-xl font-semibold">Stock Overview</h2>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <Stat label="Total Products" value={o.total_products} />
        <Stat label="Low Stock" value={o.low_stock} tone={o.low_stock ? 'bad' : undefined} />
        <Stat label="Out of Stock" value={o.out_of_stock} tone={o.out_of_stock ? 'bad' : undefined} />
        <Stat label="Expired Products" value={o.expired} tone={o.expired ? 'bad' : undefined} />
        <Stat label="Expiring Soon" value={o.expiring_soon} hint="Within 7 days" />
      </dl>
    </section>
  );
}

/* 2. Products that need attention */
function Attention({ rows, total }: { rows: Summary['attention']; total: number }) {
  return (
    <Section id="attention-h" title="Products That Need Attention">
      {rows.length === 0 ? <Empty>Nothing needs attention right now: stock and expiry dates are fine.</Empty> : (
        <>
          <Table head={['Product', 'Available Stock', 'Reorder Level', 'Expiry Status', 'Recommended Action']}>
            {rows.map(r => (
              <tr key={r.product_id} className={TR}>
                <td className={`${TD} font-semibold`}>{r.product}</td>
                <td className={`${TD} tabular-nums`}>{count(r.stock, r.unit)}</td>
                <td className={`${TD} tabular-nums`}>{r.reorder_level ? qty(r.reorder_level, r.unit) : '—'}</td>
                <td className={TD}><ExpiryBadge status={r.expiry.status} date={r.expiry.date} /></td>
                <td className={TD}>{r.actions.map(a => <span key={a} className="block">{a}</span>)}</td>
              </tr>
            ))}
          </Table>
          <More shown={rows.length} total={total} href="/products" what="products" />
        </>
      )}
    </Section>
  );
}

/* 3. Reorder suggestions: quantities only where sales history allows */
function Reorder({ r }: { r: Summary['reorder'] }) {
  if (r.items.length === 0 && !r.message) return null;  // nothing to reorder
  return (
    <Section id="reorder-h" title="Reorder Suggestions">
      {r.items.length > 0 && (
        <Table head={['Product', 'Current Stock', 'Suggested Order Quantity', 'Reason']}>
          {r.items.map(i => (
            <tr key={i.product} className={TR}>
              <td className={`${TD} font-semibold`}>{i.product}</td>
              <td className={`${TD} tabular-nums`}>{count(i.stock, i.unit)}</td>
              <td className={`${TD} font-semibold tabular-nums`}>{qty(i.suggested_quantity, i.unit)}</td>
              <td className={`${TD} text-[#17261F]/75`}>{i.reason}</td>
            </tr>
          ))}
        </Table>
      )}
      {r.message && <Empty>{r.message}</Empty>}
      {!r.message && r.not_enough_history.length > 0 && (
        <p className="border-t border-[#17261F]/10 px-5 py-2.5 text-xs text-[#17261F]/60">
          Not enough sales history yet for: {r.not_enough_history.join(', ')}.
        </p>
      )}
    </Section>
  );
}

/* 4. Expiry information (batches with units left; stock without an expiry date is never shown as expired) */
function ExpiryInfo({ e }: { e: Summary['expiry'] }) {
  const groups: [string, BatchRow[], number, string][] = [
    ['Expired', e.expired, e.expired_total, 'No expired stock.'],
    ['Expiring today', e.today, e.today_total, 'Nothing expires today.'],
    ['Expiring within 7 days', e.next_7_days, e.next_7_days_total, 'Nothing expires in the next 7 days.'],
  ];
  return (
    <Section id="expiry-h" title="Expiry Information">
      <div className="divide-y divide-[#17261F]/10">
        {groups.map(([title, rows, total, none]) => (
          <div key={title}>
            <h3 className="px-5 pt-3.5 text-sm font-semibold">{title} <span className="font-normal text-[#17261F]/55">({total})</span></h3>
            {rows.length === 0 ? <p className="px-5 pb-3.5 pt-1 text-sm text-[#17261F]/60">{none}</p> : (
              <>
                <Table head={['Product', 'Batch', 'Expiry Date', 'Quantity Left']}>
                  {rows.map(b => (
                    <tr key={`${b.product}-${b.batch_number}-${b.expires_on}`} className={TR}>
                      <td className={`${TD} font-semibold`}>{b.product}</td>
                      <td className={TD}>{b.batch_number}</td>
                      <td className={`${TD} whitespace-nowrap tabular-nums`}>{shortDate(b.expires_on)}
                        <span className="ml-1.5 text-xs text-[#17261F]/55">{b.days < 0 ? `${-b.days} day${b.days === -1 ? '' : 's'} ago` : b.days === 0 ? 'today' : `in ${b.days} day${b.days === 1 ? '' : 's'}`}</span>
                      </td>
                      <td className={`${TD} tabular-nums`}>{qty(b.units, b.unit)}</td>
                    </tr>
                  ))}
                </Table>
                <More shown={rows.length} total={total} href="/products/batches" what="batches" />
              </>
            )}
          </div>
        ))}
      </div>
    </Section>
  );
}
