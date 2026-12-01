'use client';

import { useEffect, useRef, useState } from 'react';
import { Printer } from 'lucide-react';
import { inr } from '@/lib/billing';
import { JS_FORMAT, ProductCode } from '@/lib/codes';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';

/** SVG markup of a code: a barcode (JsBarcode) or a QR code (qrcode), drawn in the browser from the code itself. */
export async function codeSvg(code: Pick<ProductCode, 'code' | 'symbology'>, height = 60): Promise<string> {
  if (code.symbology === 'qr') {
    const QR = await import('qrcode');
    return QR.toString(code.code, { type: 'svg', margin: 1, errorCorrectionLevel: 'M', width: 160 });
  }
  const JsBarcode = (await import('jsbarcode')).default;
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  JsBarcode(svg, code.code, { format: JS_FORMAT[code.symbology], height, margin: 4, fontSize: 14, displayValue: true });
  return svg.outerHTML;
}

/** Save a code as an image file: SVG (sharp at any size, for printers and designers) or PNG (for messages and documents). */
export async function downloadCode(code: Pick<ProductCode, 'code' | 'symbology'>, format: 'svg' | 'png'): Promise<void> {
  const svg = await codeSvg(code, 80);
  const safe = code.code.replace(/[^A-Za-z0-9-]+/g, '_').slice(0, 60) || 'code';
  const save = (blob: Blob, ext: string) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${safe}.${ext}`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  };
  if (format === 'svg') return save(new Blob([svg], { type: 'image/svg+xml' }), 'svg');
  const img = new Image();
  const src = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
  await new Promise<void>((ok, fail) => { img.onload = () => ok(); img.onerror = () => fail(new Error('Could not draw the code')); img.src = src; });
  const scale = 3;  // a crisp PNG
  const w = (img.naturalWidth || 200) * scale, h = (img.naturalHeight || 200) * scale;
  const canvas = Object.assign(document.createElement('canvas'), { width: w, height: h });
  const ctx = canvas.getContext('2d')!;
  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, w, h);
  ctx.drawImage(img, 0, 0, w, h);
  URL.revokeObjectURL(src);
  const blob = await new Promise<Blob | null>(ok => canvas.toBlob(ok, 'image/png'));
  if (!blob) throw new Error('Could not create the PNG');
  save(blob, 'png');
}

/** A code drawn on screen. */
export function CodeImage({ code, height = 48 }: { code: Pick<ProductCode, 'code' | 'symbology'>; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let alive = true;
    codeSvg(code, height).then(s => {
      if (!alive || !ref.current) return;
      ref.current.innerHTML = s;
      const svg = ref.current.querySelector('svg');  // scale the drawing to the fixed slot (no reflow, no overflow)
      if (svg) {
        if (!svg.getAttribute('viewBox') && svg.getAttribute('width') && svg.getAttribute('height')) {
          svg.setAttribute('viewBox', `0 0 ${parseFloat(svg.getAttribute('width')!)} ${parseFloat(svg.getAttribute('height')!)}`);
        }
        svg.setAttribute('width', '100%');
        svg.setAttribute('height', '100%');
      }
    }).catch(() => alive && setError('Cannot draw this code'));
    return () => { alive = false; };
  }, [code, height]);
  return error ? <span className="text-xs text-[#9E2414]">{error}</span>
    : <div ref={ref} aria-label={`${code.symbology === 'qr' ? 'QR code' : 'Barcode'} ${code.code}`} role="img"
        className={`shrink-0 overflow-hidden ${code.symbology === 'qr' ? 'h-20 w-20' : 'h-14 w-44'}`} />;
}

/** Print labels for one code: name, price and the code, as many copies as needed (a new window with only the labels). */
export function PrintLabels({ code, title, price, subtitle, onClose }: {
  code: ProductCode; title: string; price?: number; subtitle?: string; onClose: () => void;
}) {
  const [copies, setCopies] = useState('1');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const n = Math.max(1, Math.min(200, parseInt(copies, 10) || 1));
  const print = async () => {
    setBusy(true);
    setError('');
    try {
      const svg = await codeSvg(code, 50);
      const esc = (s: string) => s.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]!));
      const label = `<div class="l"><div class="t">${esc(title)}</div>${subtitle ? `<div class="s">${esc(subtitle)}</div>` : ''}`
        + `<div class="c">${svg}</div>${price !== undefined ? `<div class="p">${esc(inr(price))}</div>` : ''}</div>`;
      const w = window.open('', '_blank', 'width=720,height=640');
      if (!w) { setError('The browser blocked the print window. Allow pop-ups for GROZIA and try again.'); return; }
      w.document.write(`<!doctype html><html><head><title>Labels ${esc(code.code)}</title><style>
        @page { margin: 6mm } body { font-family: Arial, sans-serif; margin: 0 }
        .g { display: flex; flex-wrap: wrap; gap: 4mm } .l { width: 50mm; border: 1px dashed #bbb; padding: 2mm; text-align: center; break-inside: avoid }
        .t { font-weight: bold; font-size: 10pt } .s { font-size: 8pt; color: #444 } .p { font-weight: bold; font-size: 11pt }
        .c svg { max-width: 46mm; height: auto } @media print { .l { border-color: transparent } }
      </style></head><body><div class="g">${label.repeat(n)}</div><script>window.onload = () => { window.print(); }<\/script></body></html>`);
      w.document.close();
      onClose();
    } catch {
      setError('Could not draw this code for printing.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title="Print labels" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={print} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}><Printer size={17} /> {busy ? 'Preparing…' : `Print ${n} label${n === 1 ? '' : 's'}`}</button></>}>
      <div className="space-y-4 px-6 py-5">
        <div className="flex items-center gap-4 rounded-lg border border-[#17261F]/15 p-3">
          <CodeImage code={code} />
          <div className="text-sm"><p className="font-semibold">{title}</p>{subtitle && <p className="text-[#17261F]/60">{subtitle}</p>}<p className="text-xs text-[#17261F]/55">{code.symbology_label} · {code.code}</p></div>
        </div>
        <div className="max-w-[10rem]">
          <label htmlFor="label-copies" className="mb-1 block text-sm font-semibold">Number of labels</label>
          <input id="label-copies" inputMode="numeric" value={copies} onChange={e => setCopies(e.target.value.replace(/\D/g, '').slice(0, 3))} className={`${INPUT} ${FOCUS}`} />
        </div>
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      </div>
    </Modal>
  );
}
