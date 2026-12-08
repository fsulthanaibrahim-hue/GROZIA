import { ShieldAlert } from 'lucide-react';
import Link from 'next/link';

export default function ForbiddenPage() {
  return (
    <div
      className="flex min-h-screen flex-col items-center justify-center bg-canvas px-4 text-ink"
      style={{ fontFamily: "'Figtree', system-ui, sans-serif" }}
    >

      <div className="text-center">
        <div className="mx-auto mb-6 flex h-24 w-24 items-center justify-center rounded-full bg-danger-soft">
          <ShieldAlert className="h-12 w-12 text-danger-strong" strokeWidth={1.5} />
        </div>
        
        <h1 className="font-display text-6xl font-extrabold tracking-tight sm:text-8xl">
          403
        </h1>
        
        <h2 className="font-display mt-2 text-2xl font-bold sm:text-3xl">
          Access Denied
        </h2>
        
        <p className="mt-4 max-w-md text-ink/60">
          You do not have the required permissions to view this page. Please contact your shop Owner if you believe this is a mistake.
        </p>

        <Link
          href="/dashboard"
          className="mt-8 inline-block rounded-md bg-primary px-6 py-3 font-semibold text-on-primary transition-colors hover:bg-primary-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ink"
        >
          Back to Dashboard
        </Link>
      </div>
    </div>
  );
}