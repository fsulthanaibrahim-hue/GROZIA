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
          const reader = new BrowserMultiFormatReader();
          const controls = await reader.decodeFromConstraints({ video: { facingMode: { ideal: 'environment' } }, audio: false }, video,
            result => { if (result) hit(result.getText().trim()); });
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
    return () => { stopped = true; stop?.(); };
  }, []);

  return (
    <Modal title="Scan a barcode or QR code" onClose={onClose}
      footer={<button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Done</button>}>
      <div className="space-y-3 px-6 py-5">
        <div className="relative aspect-[4/3] overflow-hidden rounded-lg bg-[#17261F]">
          <video ref={videoRef} muted playsInline aria-label="Camera preview" className={`h-full w-full object-cover ${state === 'unavailable' ? 'hidden' : ''}`} />
          {state === 'scanning' && (
            <div aria-hidden="true" className="pointer-events-none absolute inset-x-8 top-1/2 h-0.5 -translate-y-1/2 bg-[#F2B705] shadow-[0_0_12px_#F2B705]" />
          )}
          {state !== 'scanning' && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 p-6 text-center text-white">
              {state === 'starting' ? <><ScanLine size={30} className="animate-pulse" /> <p>Starting the camera…</p></>
                : <><CameraOff size={30} /> <p>{reason}</p></>}
            </div>
          )}
        </div>
        <p aria-live="polite" className={`min-h-[2.5rem] rounded-md px-3 py-2 text-sm ${
          busy ? 'bg-[#F6F9F4] text-[#17261F]/70'
            : message?.tone === 'error' ? 'bg-red-50 text-red-800' : message?.tone === 'ok' ? 'bg-[#E3F2E8] text-[#1F5A34]' : 'bg-[#F6F9F4] text-[#17261F]/60'}`}>
          {busy ? 'Looking up the product…' : message?.text ?? 'Hold the code steady inside the frame. Each product found is added to the bill.'}
        </p>
      </div>
    </Modal>
  );
}
