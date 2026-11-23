'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Eye, EyeOff } from 'lucide-react';

export default function Login() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const router = useRouter();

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
      window.location.href = '/dashboard';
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
    } else if (res.status === 422) {
      setError('Please enter a valid email and password.');
    } else if (res.status === 503) {
      setError(detail || 'The database is unavailable. Please try again shortly.');
    } else {
      setError('The login service is not responding. Please try again in a moment, or contact your administrator.');
    }
    setIsLoading(false);
  };

  return (
    <div className="flex min-h-screen w-full bg-white text-slate-900">
      <aside className="hidden w-5/12 flex-col justify-between bg-[#14211F] p-12 text-white md:flex">
        <p className="text-2xl font-semibold tracking-tight">Grozia</p>
        <div className="max-w-sm">
          <p className="text-3xl font-semibold leading-snug tracking-tight">
            Stock, complaints and your AI Copilot in one place.
          </p>
          <p className="mt-4 text-base leading-relaxed text-slate-300">
            Sign in to see how your shop is doing this week.
          </p>
        </div>
      </aside>

      <main className="flex flex-1 items-center justify-center px-6 py-12">
        <div className="w-full max-w-sm">
          <h1 className="text-3xl font-semibold tracking-tight">Sign in</h1>
          <p className="mt-2 text-base text-slate-600">Use your shop account.</p>

          {error && (
            <div className="mt-6 rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
              {error}
            </div>
          )}

          <form onSubmit={handleLogin} className="mt-8 space-y-5">
            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">Email</label>
              <input
                type="email"
                value={email}
                placeholder="email"
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 text-base focus:border-teal-700 focus:outline focus:outline-2 focus:outline-teal-700"
                required
              />
            </div>

            <div>
              <label className="mb-2 block text-sm font-medium text-slate-700">Password</label>
              <div className="relative">
                <input
                  type={showPassword ? 'text' : 'password'}
                  value={password}
                  placeholder='password'
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-4 py-3 pr-12 text-base focus:border-teal-700 focus:outline focus:outline-2 focus:outline-teal-700"
                  required
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((s) => !s)}
                  className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-lg text-slate-500 hover:text-slate-800"
                >
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={isLoading}
              className="w-full rounded-lg bg-[#14211F] px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-[#1f332f] disabled:opacity-60"
            >
              {isLoading ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
        </div>
      </main>
    </div>
  );
}