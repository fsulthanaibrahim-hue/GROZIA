'use client';

import Link from 'next/link';
import {
  AlertTriangle, ArrowRight, Banknote, Bell, Clock, CreditCard, IndianRupee, PackageX, ReceiptText, Smartphone, Undo2,
} from 'lucide-react';
import { dateTime, inr, PAYMENT_LABEL, Bill } from '@/lib/billing';
import { qty as unitQty } from '@/lib/units';
import { duration, Shift } from '@/lib/shifts';
import { Card, EmptyState, FOCUS_RING, StatCard } from '@/components/ui';
import { RETURN_STATUS, ReturnStatus } from '@/lib/returns';

/** GET /api/cashier/today: the signed-in cashier's own records for today (IST). */
export type CashierDay = {
  date: string; bills: number; sales: number; refunds_paid: number; net_sales: number; cancelled_bills: number; split_bills: number;
  cash: number; upi: number; card: number; payment_counts: { cash: number; upi: number; card: number };
  returns: { requested_today: number; pending: number; refund_due: number; completed_today: number; refunded_today: number;
             cash_refunded_today: number; cancelled_today: number };
  shift: Shift | null; shift_required: boolean;
  recent_bills: { id: number; bill_number: string; created_at: string; total: number; payment_method: Bill['payment_method']; payment_status: string; customer: string | null }[];
  recent_returns: { id: number; number: string; created_at: string; status: string; product: string; quantity: number; refund_amount: number }[];
  notifications: { unread: number; items: { id: number; title: string; body: string | null; priority: string; kind: string; created_at: string }[] };
  low_stock: { count: number; items: { id: number; name: string; stock: number; reorder_level: number | null; unit: string }[] } | null;
};

const link = `inline-flex items-center gap-1 text-sm font-semibold text-[#1F7A4D] underline-offset-2 hover:underline ${FOCUS_RING}`;

export function CashierDashboard({ day }: { day: CashierDay }) {
  const r = day.returns;
  const s = day.shift;
  const methods = [
    { key: 'cash' as const, label: 'Cash', icon: Banknote, amount: day.cash },
    { key: 'upi' as const, label: 'UPI', icon: Smartphone, amount: day.upi },
    { key: 'card' as const, label: 'Card', icon: CreditCard, amount: day.card },
  ];
  const total = day.cash + day.upi + day.card;
  return (
    <>
      {!s && day.shift_required && (
        <div role="alert" className="animate-rise mb-6 flex flex-wrap items-center gap-4 rounded-2xl bg-[#FFF6DD] p-5 ring-1 ring-[#F2B705]/40">
          <AlertTriangle size={22} className="shrink-0 text-[#8A5A00]" aria-hidden="true" />
          <div className="min-w-0 flex-1">
            <p className="font-display text-lg font-semibold">Your shift has not started</p>
            <p className="text-[#17261F]/70">Clock in with the opening cash before you start billing.</p>
          </div>
          <Link href="/shift" className={`inline-flex min-h-[40px] items-center gap-2 rounded-xl bg-[#17261F] px-4 text-sm font-semibold text-white hover:bg-[#25392F] ${FOCUS_RING}`}>
            <Clock size={17} /> Open My Shift
          </Link>
        </div>
      )}

      <section aria-labelledby="today-h" className="animate-rise mb-6">
        <h2 id="today-h" className="font-display mb-3 text-xl font-semibold">Your day</h2>
        <dl className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
          <StatCard label="Today's sales" value={inr(day.sales)} icon={IndianRupee} tone="good"
            hint={day.refunds_paid ? `${inr(day.refunds_paid)} refunded · net ${inr(day.net_sales)}` : 'Paid bills you made today'} />
          <StatCard label="Bills generated" value={day.bills} icon={ReceiptText} href="/billing/history"
            hint={day.cancelled_bills ? `${day.cancelled_bills} cancelled (not counted)` : 'Paid bills, today'} />
          <StatCard label="Returns requested" value={r.requested_today} icon={Undo2} href="/returns" tone={r.pending ? 'warn' : 'neutral'}
            hint={r.pending ? `${r.pending} waiting for approval` : r.refund_due ? `${r.refund_due} approved: pay the refund` : 'Submitted today'} />
          <StatCard label="Shift status" value={s ? 'Active' : 'Not started'} icon={Clock} href="/shift" tone={s ? 'good' : day.shift_required ? 'warn' : 'neutral'}
            hint={s ? `Since ${new Date(s.opened_at).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' })} · ${duration(s.duration_minutes)}` : 'Clock in from My Shift'} />
        </dl>
      </section>

      <div className="mb-6 grid gap-5 lg:grid-cols-2">
        <Card title="Payment methods today">
          {total === 0 ? <p className="text-sm text-[#17261F]/60">No payments collected yet today.</p> : (
            <ul className="space-y-3">
              {methods.map(({ key, label, icon: Icon, amount }) => (
                <li key={key}>
                  <div className="flex items-center justify-between text-sm">
                    <span className="flex items-center gap-2 font-semibold"><Icon size={16} aria-hidden="true" /> {label}
                      <span className="font-normal text-[#17261F]/55">{day.payment_counts[key]} bill{day.payment_counts[key] === 1 ? '' : 's'}</span></span>
                    <span className="font-semibold tabular-nums">{inr(amount)}</span>
                  </div>
                  <div className="mt-1 h-2 overflow-hidden rounded-full bg-[#EAEFE7]" aria-hidden="true">
                    <div className="h-full rounded-full bg-[#1F7A4D]" style={{ width: `${Math.round((amount / total) * 100)}%` }} />
                  </div>
                </li>
              ))}
            </ul>
          )}
          {day.split_bills > 0 && <p className="mt-3 text-xs text-[#17261F]/55">{day.split_bills} split bill{day.split_bills === 1 ? '' : 's'}: each part is counted under its own method.</p>}
          {r.cash_refunded_today > 0 && <p className="mt-1 text-xs text-[#17261F]/55">{inr(r.cash_refunded_today)} paid back in cash as refunds.</p>}
        </Card>

        <Card title="Current shift" actions={<Link href="/shift" className={link}>My Shift <ArrowRight size={14} /></Link>}>
          {s?.live ? (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm">
              <dt className="text-[#17261F]/60">Started</dt><dd className="text-right font-semibold">{dateTime(s.opened_at)}</dd>
              <dt className="text-[#17261F]/60">Opening cash</dt><dd className="text-right font-semibold tabular-nums">{inr(s.opening_cash)}</dd>
              <dt className="text-[#17261F]/60">Bills in shift</dt><dd className="text-right font-semibold tabular-nums">{s.live.bills}</dd>
              <dt className="text-[#17261F]/60">Cash refunds</dt><dd className="text-right font-semibold tabular-nums">{inr(s.live.cash_refunds)}</dd>
              <dt className="text-[#17261F]/60">Expected cash</dt><dd className="font-display text-right text-lg font-extrabold tabular-nums">{inr(s.live.expected_cash)}</dd>
            </dl>
          ) : <p className="text-sm text-[#17261F]/60">No shift is open.</p>}
        </Card>
      </div>

      <div className="mb-6 grid gap-5 lg:grid-cols-2">
        <Card title="Recent bills" padded={false} actions={<Link href="/billing/history" className={link}>All bills <ArrowRight size={14} /></Link>}>
          {day.recent_bills.length === 0 ? <EmptyState compact icon={ReceiptText} title="No bills yet" /> : (
            <ul className="divide-y divide-[#17261F]/8">
              {day.recent_bills.map(b => (
                <li key={b.id} className="flex items-center justify-between gap-3 px-5 py-2.5 text-sm">
                  <span className="min-w-0">
                    <span className="font-semibold tabular-nums">{b.bill_number}</span>
                    <span className="block truncate text-xs text-[#17261F]/55">{dateTime(b.created_at)}{b.customer ? ` · ${b.customer}` : ''} · {PAYMENT_LABEL[b.payment_method]}</span>
                  </span>
                  {b.payment_status === 'cancelled'
                    ? <span className="rounded-full bg-[#FDECEA] px-2 py-0.5 text-xs font-semibold text-[#B42318]">Cancelled</span>
                    : <span className="font-semibold tabular-nums">{inr(b.total)}</span>}
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Recent return requests" padded={false} actions={<Link href="/returns" className={link}>All returns <ArrowRight size={14} /></Link>}>
          {day.recent_returns.length === 0 ? <EmptyState compact icon={Undo2} title="No return requests" /> : (
            <ul className="divide-y divide-[#17261F]/8">
              {day.recent_returns.map(x => (
                <li key={x.id}>
                  <Link href={`/returns/${x.id}`} className={`flex items-center justify-between gap-3 px-5 py-2.5 text-sm hover:bg-[#F6F9F4] ${FOCUS_RING}`}>
                    <span className="min-w-0">
                      <span className="font-semibold">{x.number}</span>
                      <span className="block truncate text-xs text-[#17261F]/55">{x.quantity} × {x.product} · {inr(x.refund_amount)}</span>
                    </span>
                    <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${RETURN_STATUS[x.status as ReturnStatus]?.cls ?? ''}`}>{RETURN_STATUS[x.status as ReturnStatus]?.label ?? x.status}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="mb-6 grid gap-5 lg:grid-cols-2">
        <Card title={`Notifications${day.notifications.unread ? ` (${day.notifications.unread} unread)` : ''}`} padded={false}
          actions={<Link href="/notifications" className={link}>Open <ArrowRight size={14} /></Link>}>
          {day.notifications.items.length === 0 ? <EmptyState compact icon={Bell} title="You're all caught up" /> : (
            <ul className="divide-y divide-[#17261F]/8">
              {day.notifications.items.map(n => (
                <li key={n.id} className="px-5 py-2.5 text-sm">
                  <p className="flex items-center gap-2 font-semibold">
                    {(n.priority === 'high' || n.priority === 'urgent') && <span className="h-2 w-2 shrink-0 rounded-full bg-[#C8321E]" aria-label="Important" />}
                    {n.title}
                  </p>
                  {n.body && <p className="line-clamp-2 text-xs text-[#17261F]/60">{n.body}</p>}
                </li>
              ))}
            </ul>
          )}
        </Card>
        {day.low_stock && (
          <Card title={`Low stock${day.low_stock.count ? ` (${day.low_stock.count})` : ''}`} padded={false}
            actions={<Link href="/products" className={link}>Inventory <ArrowRight size={14} /></Link>}>
            {day.low_stock.items.length === 0 ? <EmptyState compact icon={PackageX} title="Nothing is low on stock" /> : (
              <ul className="divide-y divide-[#17261F]/8">
                {day.low_stock.items.map(p => (
                  <li key={p.id} className="flex items-center justify-between gap-3 px-5 py-2.5 text-sm">
                    <span className="font-semibold">{p.name}</span>
                    <span className={`tabular-nums ${p.stock <= 0 ? 'font-semibold text-[#B42318]' : 'text-[#8A5A00]'}`}>
                      {p.stock <= 0 ? 'Out of stock' : `${unitQty(p.stock, p.unit)} left`}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        )}
      </div>
    </>
  );
}
