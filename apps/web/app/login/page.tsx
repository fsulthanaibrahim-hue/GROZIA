'use client';

import { useState } from 'react';

import Image from 'next/image';
import { CheckCircle2, Eye, EyeOff, Loader2 } from 'lucide-react';
import { LogoMark } from '@/components/ui';
import { hardRedirect } from '@/lib/navigation';

export default function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setIsLoading(true);

    let res: Response;
    try {
      // Credentials go in the request body, never the URL (URLs end up in logs and history).
      res = await fetch('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify({ email: email.trim(), password }),
      });
    } catch {
      setError('Cannot reach the server. Check your connection and try again.');
      setIsLoading(false);
      return;
    }

    if (res.ok) {
      // 👇 Force a hard reload. This destroys the old login state and fetches the dashboard fresh.
      hardRedirect('/dashboard');
      return;
    }

    // FastAPI sends {"detail": "..."}; a proxy error (API not running) sends plain text.
    let detail = '';
    try {
      const body = await res.json();
      if (typeof body?.detail === 'string') detail = body.detail;
    } catch {}

    if (res.status === 401) {
      setError(detail || 'Invalid email or password');
    } else if (res.status === 403) {  // a deactivated account (after the password matched)
      setError(detail || 'This account cannot sign in. Contact the Owner.');
    } else if (res.status === 422) {
      setError('Please enter a valid email and password.');
    } else if (res.status === 503) {
      setError(detail || 'The database is unavailable. Please try again shortly.');
    } else {
      setError('The login service is not responding. Please try again in a moment, or contact your administrator.');
    }
    setIsLoading(false);
  };

  const field = 'w-full rounded-xl border border-[#17261F]/20 bg-white px-4 py-3 text-base outline-none transition focus:border-[#1F7A4D] focus:ring-4 focus:ring-[#1F7A4D]/15';
  return (
    <div className="flex min-h-screen w-full bg-[#F6F9F4] text-[#17261F]">
      <aside className="relative hidden w-5/12 overflow-hidden bg-[#17261F] text-white md:block">
        <Image src="/images/login-market.webp" alt="" fill sizes="42vw" loading="eager" fetchPriority="high" className="object-cover" />
        <div aria-hidden="true" className="absolute inset-0 bg-gradient-to-t from-[#17261F] via-[#17261F]/75 to-[#17261F]/30" />
        <div className="relative flex h-full flex-col justify-between p-10 lg:p-12">
          <p className="flex items-center gap-3">
            <LogoMark size={40} />
            <span>
              <span className="font-display block text-2xl font-extrabold leading-none tracking-tight">GROZIA</span>
              <span className="text-xs text-white/65">Supermarket suite</span>
            </span>
          </p>
          <div className="max-w-md">
            <p className="font-display text-3xl font-extrabold leading-tight tracking-tight lg:text-4xl">Manage your supermarket smarter.</p>
            <p className="mt-3 text-white/80">Track sales, inventory, customers and business performance in one place.</p>
            <ul className="mt-6 space-y-2.5 text-sm text-white/85">
              {['Fast billing with GST and printed receipts', 'Stock, batches and expiry dates', 'Daily sales, cash and profit & loss'].map(t => (
                <li key={t} className="flex items-center gap-2.5"><CheckCircle2 size={17} className="shrink-0 text-[#F2B705]" aria-hidden="true" /> {t}</li>
              ))}
            </ul>
          </div>
        </div>
      </aside>

      <main className="flex flex-1 items-center justify-center px-6 py-12">
        <div className="w-full max-w-sm">
          <p className="mb-8 flex items-center gap-2.5 md:hidden">
            <LogoMark size={36} />
            <span className="font-display text-2xl font-extrabold tracking-tight">GROZIA</span>
          </p>
          <h1 className="font-display text-3xl font-extrabold tracking-tight">Welcome back</h1>
          <p className="mt-2 text-[#17261F]/65">Sign in with your shop account.</p>

          {error && (
            <div role="alert" className="mt-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              {error}
            </div>
          )}

          <form onSubmit={handleLogin} className="mt-8 space-y-5">
            <div>
              <label htmlFor="login-email" className="mb-2 block text-sm font-semibold">Email</label>
              <input
                id="login-email"
                type="email"
                autoComplete="username"
                value={email}
                placeholder="you@yourshop.com"
                onChange={(e) => setEmail(e.target.value)}
                className={field}
                required
              />
            </div>

            <div>
              <label htmlFor="login-password" className="mb-2 block text-sm font-semibold">Password</label>
              <div className="relative">
                <input
                  id="login-password"
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={`${field} pr-12`}
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((s) => !s)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                  className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-xl text-[#17261F]/50 hover:text-[#17261F] focus-visible:outline-2 focus-visible:outline-[#1F7A4D]"
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={isLoading}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#17261F] px-5 py-3.5 font-semibold text-white transition-colors hover:bg-[#25392F] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#F2B705] disabled:opacity-60"
            >
              {isLoading && <Loader2 size={18} className="animate-spin" aria-hidden="true" />}
              {isLoading ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}
