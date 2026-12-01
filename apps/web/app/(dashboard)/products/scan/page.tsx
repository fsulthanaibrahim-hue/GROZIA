'use client';

import { useRef, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { ArrowLeft, Camera, Loader2, ScanLine } from 'lucide-react';
import { errorMessage } from '@/lib/billing';
import { Lookup } from '@/lib/codes';
import { FOCUS, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { BarcodeScanner } from '@/components/barcode-scanner';
import { PageHeader } from '@/components/ui';
import { CARD } from '@/components/accounts-ui';
import { hardRedirect } from '@/lib/navigation';

/** Scan a barcode / QR code (USB scanner or camera): GROZIA looks it up and opens that product (and batch). */
export default function ScanPage() {
  const router = useRouter();
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [camera, setCamera] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const lookup = async (raw: string) => {
    const c = raw.trim();
    if (!c || busy) return;
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`/api/codes/lookup?code=${encodeURIComponent(c)}`, { credentials: 'include' });
      if (res.status === 401) { hardRedirect('/login'); return; }
      if (!res.ok) { setError(await errorMessage(res, 'Could not look up the code.')); return; }
      const d: Lookup = await res.json();
      setCamera(false);
      const q = new URLSearchParams();  // the product page opens with this code's details (and its batch highlighted)
      if (d.code) q.set('code', String(d.code.id));
      if (d.batch) q.set('batch', String(d.batch.id));
      router.push(`/products/${d.product.id}${q.size ? `?${q}` : ''}`);
    } catch {
      setError('Could not reach the server.');
    } finally {
      setBusy(false);
      setCode('');
      input.current?.focus();
    }
  };

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-6 text-[#17261F] sm:px-8 sm:py-8">
      <div className="mx-auto max-w-2xl">
        <Link href="/products" className={`mb-3 inline-flex items-center gap-1.5 text-sm font-semibold text-[#17261F]/70 hover:text-[#17261F] ${FOCUS}`}><ArrowLeft size={16} /> Inventory</Link>
        <PageHeader icon={ScanLine} title="Scan a code" description="Scan any registered barcode or QR code to open its product. A batch code opens that exact batch." />
        <form onSubmit={e => { e.preventDefault(); lookup(code); }} className={`${CARD} space-y-4 p-5`}>
          <label htmlFor="scan-code" className="block text-sm font-semibold">Barcode, QR code or product ID</label>
          <div className="flex gap-2">
            <input id="scan-code" ref={input} autoFocus value={code} onChange={e => setCode(e.target.value)} autoComplete="off"
              placeholder="Scan with a USB scanner (it presses Enter) or type" aria-describedby={error ? 'scan-err' : undefined}
              className="min-w-0 flex-1 rounded-md border border-[#17261F]/25 px-3.5 py-3 text-lg outline-none focus:border-[#17261F] focus:ring-2 focus:ring-[#F2B705]" />
            <button type="submit" disabled={busy || !code.trim()} className={PRIMARY_BTN}>{busy ? <Loader2 size={18} className="animate-spin" /> : 'Open'}</button>
          </div>
          <button type="button" onClick={() => setCamera(true)} className={`w-full ${SECONDARY_BTN}`}><Camera size={18} /> Use the camera</button>
          {error && <p id="scan-err" role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
          <p className="text-xs text-[#17261F]/55">Only codes registered in GROZIA open a product: other QR codes (links, Wi-Fi, payments) are not guessed.</p>
        </form>
      </div>
      {camera && <BarcodeScanner onCode={c => lookup(c)} busy={busy} message={error ? { tone: 'error', text: error } : null} onClose={() => setCamera(false)} />}
    </div>
  );
}
