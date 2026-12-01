'use client';

import Image from 'next/image';
import Link from 'next/link';
import { ArrowRight, Boxes, Landmark, ShoppingCart, Sparkles, Users } from 'lucide-react';
import { LogoMark } from '@/components/ui';

/** Public front page (signed-in users are sent straight to the dashboard by proxy.ts). Describes only real features. */
const FEATURES = [
  { icon: ShoppingCart, title: 'Fast billing', text: 'Search or scan products, GST worked out for you, cash, UPI or card, printed receipts.' },
  { icon: Boxes, title: 'Inventory & expiry', text: 'Live stock, reorder levels, batches and expiry dates, with expired and expiring stock flagged.' },
  { icon: Users, title: 'Customers', text: 'Purchase history for every customer, looked up from their mobile number at the till.' },
  { icon: Landmark, title: 'Accounts', text: 'Daily sales, cash verification, expenses and profit & loss from your own bills.' },
  { icon: Sparkles, title: 'AI assistant', text: 'Ask about stock, sales or returns in plain English and get answers from your records.' },
];

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-[#F6F9F4] text-[#17261F]">
      <header className="mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <span className="flex items-center gap-2.5">
          <LogoMark size={36} />
          <span className="font-display text-2xl font-extrabold tracking-tight">GROZIA</span>
        </span>
        <Link href="/login" className="rounded-xl bg-[#17261F] px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-[#25392F] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#17261F]">
          Sign in
        </Link>
      </header>

      <main>
        <section className="mx-auto max-w-6xl px-6 pb-12 pt-4">
          <div className="relative overflow-hidden rounded-3xl bg-[#17261F] text-white">
            <Image src="/images/hero-produce.webp" alt="" fill sizes="(max-width: 1280px) 100vw, 1150px" loading="eager" fetchPriority="high" className="object-cover" />
            <div aria-hidden="true" className="absolute inset-0 bg-gradient-to-r from-[#17261F] via-[#17261F]/85 to-[#17261F]/30" />
            <div className="relative max-w-2xl px-8 py-14 sm:px-12 sm:py-20">
              <p className="inline-flex rounded-full bg-[#F2B705] px-3 py-1 text-xs font-bold uppercase tracking-wide text-[#17261F]">Supermarket management</p>
              <h1 className="font-display mt-5 text-4xl font-extrabold leading-[1.05] tracking-tight sm:text-6xl">Welcome to GROZIA</h1>
              <p className="mt-5 text-lg text-white/85">
                Manage your supermarket smarter. Track sales, inventory, customers and business performance in one place.
              </p>
              <Link href="/login" className="mt-8 inline-flex min-h-[48px] items-center gap-2 rounded-xl bg-[#F2B705] px-6 font-semibold text-[#17261F] transition hover:bg-[#FFC928] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#F2B705]">
                Sign in to your store <ArrowRight size={18} aria-hidden="true" />
              </Link>
            </div>
          </div>
        </section>

        <section aria-labelledby="features-h" className="mx-auto max-w-6xl px-6 pb-16">
          <h2 id="features-h" className="font-display text-2xl font-extrabold tracking-tight sm:text-3xl">Everything the store runs on</h2>
          <ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <li key={title} className="rounded-2xl border border-[#17261F]/10 bg-white p-5 shadow-[var(--shadow-card)]">
                <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#E3F2E8] text-[#1F7A4D]"><Icon size={22} aria-hidden="true" /></span>
                <p className="font-display mt-4 text-lg font-semibold">{title}</p>
                <p className="mt-1 text-sm text-[#17261F]/65">{text}</p>
              </li>
            ))}
          </ul>
        </section>
      </main>

      <footer className="border-t border-[#17261F]/10 py-6 text-center text-sm text-[#17261F]/55">© 2026 GROZIA · Supermarket management</footer>
    </div>
  );
}
