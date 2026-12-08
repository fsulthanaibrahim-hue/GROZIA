'use client';

import { useEffect, useRef, useState } from 'react';
import { CameraOff, ScanLine } from 'lucide-react';
import { Modal, SECONDARY_BTN } from '@/components/billing';

/**
 * Camera scanner for product barcodes (EAN/UPC, Code 128 ...) and QR codes. Decoding runs in the browser (the native
 * BarcodeDetector where the browser has it, otherwise the ZXing library); nothing is uploaded. The decoded text is
 * handed to onCode, and the caller asks the API what it identifies (GET /api/billing/products/scan): a QR code is
 * never assumed to be a product. Without a camera (or permission) the modal says so and manual search still works.
 */
export function BarcodeScanner({ onCode, onClose, busy, message }: {
  onCode: (code: string) => void;
  onClose: () => void;
  busy?: boolean;
  /** The outcome of the last scan (e.g. "Added Milk 1L" / "No product has the code ..."). */
  message?: { tone: 'ok' | 'error'; text: string } | null;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState<'starting' | 'scanning' | 'unavailable'>('starting');
  const [reason, setReason] = useState('');
  const onCodeRef = useRef(onCode);
  useEffect(() => { onCodeRef.current = onCode; }, [onCode]);
  // the same code seen again within 2.5 s is one scan (the camera sees it on many frames)
  const last = useRef<{ code: string; at: number } | null>(null);

  useEffect(() => {
    let stopped = false;
    let stop: (() => void) | null = null;
    // @zxing/library 0.23.0 bug: its NotFoundException does not extend ReaderException, so MultiFormatReader prints
    // "non-ReaderException from reader" for EVERY camera frame without a barcode (a normal miss, many per second).
    // While this scanner is open, drop exactly those warnings when the error is an ordinary miss (not found, checksum,
    // format); every other warning still reaches the console. The original console.warn is restored on close.
    const warn = console.warn;
    console.warn = (...args: unknown[]) => {
      const ex = args[1] as { kind?: string; name?: string } | undefined;
      const miss = /NotFound|Checksum|Format/.test(`${ex?.kind ?? ''} ${(ex?.constructor as { kind?: string } | undefined)?.kind ?? ''} ${ex?.name ?? ''}`);
      if (typeof args[0] === 'string' && args[0].startsWith('MultiFormatReader: non-ReaderException') && miss) return;
      warn.apply(console, args);
    };
    const hit = (code: string) => {
      const now = Date.now();
      if (!code || (last.current && last.current.code === code && now - last.current.at < 2500)) return;
      last.current = { code, at: now };
      onCodeRef.current(code);
    };
    const fail = (why: string) => { if (!stopped) { setState('unavailable'); setReason(why); } };

    (async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        fail('This browser cannot use a camera here. Camera scanning needs a secure (https or localhost) page.');
        return;
      }
      const video = videoRef.current!;
      type Detector = { detect: (v: HTMLVideoElement) => Promise<{ rawValue: string }[]> };
      const Native = (window as unknown as { BarcodeDetector?: new (o: { formats: string[] }) => Detector }).BarcodeDetector;
      try {
        if (Native) {
          const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: 'environment' } }, audio: false });
          if (stopped) { stream.getTracks().forEach(t => t.stop()); return; }
          video.srcObject = stream;
          await video.play();
          const detector = new Native({ formats: ['ean_13', 'ean_8', 'upc_a', 'upc_e', 'code_128', 'code_39', 'itf', 'qr_code', 'data_matrix'] });
          let timer: ReturnType<typeof setTimeout>;
          const tick = async () => {
            if (stopped) return;
            try {
              const found = await detector.detect(video);
              if (found[0]?.rawValue) hit(found[0].rawValue.trim());
            } catch { /* a frame that could not be read */ }
            timer = setTimeout(tick, 200);
          };
          tick();
          stop = () => { clearTimeout(timer); stream.getTracks().forEach(t => t.stop()); };
        } else {
          const { BrowserMultiFormatReader } = await import('@zxing/browser');
          const { BarcodeFormat, DecodeHintType } = await import('@zxing/library');
          // only the formats a shop uses (fewer readers per frame: faster, fewer false attempts)
          const hints = new Map([[DecodeHintType.POSSIBLE_FORMATS, [BarcodeFormat.EAN_13, BarcodeFormat.EAN_8, BarcodeFormat.UPC_A,
            BarcodeFormat.UPC_E, BarcodeFormat.CODE_128, BarcodeFormat.CODE_39, BarcodeFormat.ITF, BarcodeFormat.QR_CODE, BarcodeFormat.DATA_MATRIX]]]);
          const reader = new BrowserMultiFormatReader(hints, { delayBetweenScanAttempts: 150, delayBetweenScanSuccess: 600 });
          let reported = false;
          const controls = await reader.decodeFromConstraints({ video: { facingMode: { ideal: 'environment' } }, audio: false }, video,
            (result, error) => {
              if (result) { hit(result.getText().trim()); return; }
              // A frame without a readable code is a normal miss (NotFound / Checksum / Format): never an error. Anything
              // else is noted once, without stopping the scanner or the bill.
              // the library's own error kind (class names are shortened in a production build, so not error.name)
              const kind = (error?.constructor as { kind?: string } | undefined)?.kind ?? (error as { name?: string } | undefined)?.name ?? '';
              if (error && !reported && !/NotFound|Checksum|Format/.test(kind)) { reported = true; console.warn('Barcode scanner:', kind || error); }
            });
          if (stopped) { controls.stop(); return; }
          stop = () => controls.stop();
        }
        if (!stopped) setState('scanning');
      } catch (e) {
        const name = e instanceof DOMException ? e.name : '';
        fail(name === 'NotAllowedError' ? 'Camera permission was refused. Allow the camera for this site, or search by name or barcode instead.'
          : name === 'NotFoundError' || name === 'OverconstrainedError' ? 'No camera was found on this device. Use a barcode scanner or search instead.'
          : 'The camera could not be started. Search by name or barcode instead.');
      }
    })();
    return () => { stopped = true; stop?.(); console.warn = warn; };
  }, []);

  return (
    <Modal title="Scan a barcode or QR code" onClose={onClose}
      footer={<button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Done</button>}>
      <div className="space-y-3 px-6 py-5">
        <div className="relative aspect-[4/3] overflow-hidden rounded-lg bg-inverse">
          <video ref={videoRef} muted playsInline aria-label="Camera preview" className={`h-full w-full object-cover ${state === 'unavailable' ? 'hidden' : ''}`} />
          {state === 'scanning' && (
            <div aria-hidden="true" className="pointer-events-none absolute inset-x-8 top-1/2 h-0.5 -translate-y-1/2 bg-white shadow-[0_0_12px_rgb(255_255_255/0.8)]" />
          )}
          {state !== 'scanning' && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-6 text-center text-white">
              {state === 'starting' ? <><ScanLine size={30} className="animate-pulse" /> <p>Starting the camera…</p></>
                : <><CameraOff size={30} /> <p>{reason}</p></>}
            </div>
          )}
        </div>
        <p aria-live="polite" className={`min-h-[2.5rem] rounded-md px-3 py-2 text-sm ${
          busy ? 'bg-mist text-ink/70'
            : message?.tone === 'error' ? 'bg-danger-soft text-danger-ink' : message?.tone === 'ok' ? 'bg-success-soft text-success-strong' : 'bg-mist text-ink/60'}`}>
          {busy ? 'Looking up the product…' : message?.text ?? 'Hold the code steady inside the frame. Each product found is added to the bill.'}
        </p>
      </div>
    </Modal>
  );
}
