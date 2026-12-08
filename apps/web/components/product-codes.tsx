'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { Ban, CheckCircle2, Download, History, Pencil, Power, Printer, ScanLine } from 'lucide-react';
import { send } from '@/lib/accounts';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { BatchInfo, CodeCheck, CodeDetail, ProductCode, barcodeHint, checkCode, kindLabel, kindWord } from '@/lib/codes';
import { COST_FORMAT, COST_REQUIRED, shortDate, todayIST } from '@/lib/inventory';
import { actionLabel } from '@/lib/staff';
import { qty as unitQty } from '@/lib/units';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { BarcodeScanner } from '@/components/barcode-scanner';
import { CodeImage, PrintLabels, downloadCode } from '@/components/code-labels';
import { ErrorBox, Skeleton } from '@/components/accounts-ui';

type BatchChoice = 'none' | 'existing' | 'new';

const radioCls = (on: boolean) =>
  `flex cursor-pointer flex-col rounded-lg border px-3 py-2 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent ${on ? 'border-ink bg-mist' : 'border-ink/20'}`;

/** Download buttons for one code (SVG and PNG). */
export function DownloadButtons({ code, small }: { code: ProductCode; small?: boolean }) {
  const [error, setError] = useState('');
  const go = (f: 'svg' | 'png') => downloadCode(code, f).catch(e => setError(e instanceof Error ? e.message : 'Could not download'));
  const cls = `${SECONDARY_BTN} ${small ? 'px-2.5 py-1.5 text-xs' : 'py-2 text-sm'}`;
  return (
    <>
      <button type="button" onClick={() => go('png')} className={cls} title="Download as PNG image"><Download size={small ? 13 : 16} /> PNG</button>
      <button type="button" onClick={() => go('svg')} className={cls} title="Download as SVG (sharp at any size)"><Download size={small ? 13 : 16} /> SVG</button>
      {error && <span role="alert" className="text-xs text-danger-strong">{error}</span>}
    </>
  );
}

/** What the check found for a code being added: a duplicate on this product, or another product's code (named, linked). */
export function CodeClashNotice({ clash, code, kind, productName, addHref }: {
  clash: CodeCheck | null; code: string; kind: 'barcode' | 'qr'; productName?: string;
  /** Add product form: where to add the code to the product that already has it */
  addHref?: string;
}) {
  if (!clash || clash.free || !clash.owner) return null;
  const what = clash.existing?.kind === 'qr' ? 'QR code' : 'barcode';
  const adding = kindWord(kind);
  if (clash.same_product) {
    return (
      <p role="alert" className="mt-1 rounded-md bg-warn-soft px-3 py-2 text-sm text-warn-strong">
        <b>Duplicate:</b> {code.trim()} is already one of {productName ?? clash.owner.name}&rsquo;s {what}s. Scan or type a different {adding} to add another one.
      </p>
    );
  }
  return (
    <div role="alert" className="mt-1 space-y-2 rounded-md bg-danger-soft px-3 py-2 text-sm text-danger-ink">
      <p>
        {code.trim()} is already registered to <Link href={`/products/${clash.owner.id}`} className="font-semibold underline">{clash.owner.name}</Link> ({clash.owner.product_ref}) as its {what}. A code can belong to one product only.
      </p>
      {addHref && (
        <p>
          You are adding a <b>new</b> product here. To give {clash.owner.name} more QR codes or barcodes, add them on its page:{' '}
          <Link href={addHref} className="font-semibold underline">Add a {adding} to {clash.owner.name}</Link>
        </p>
      )}
    </div>
  );
}

/**
 * Add a QR code or a barcode to a product. Batch is optional:
 *   No batch          the code identifies the product (default)
 *   Existing batch    the code identifies that batch of the product
 *   New batch         records a delivery (goods received: quantity, dates, cost) as a new batch with this code
 * The code is scanned (camera or USB scanner), typed, or generated. The success screen appears only after the server
 * has saved it, and shows the saved code; on an error nothing is saved and the dialog stays open to retry.
 */
export function AddCodeModal({ productId, productName, price, kind: fixedKind, batches = [], batch, stockKnown = true, onClose, onSaved }: {
  productId: number; productName: string; price?: number; kind?: 'barcode' | 'qr'; batches?: BatchInfo[]; batch?: BatchInfo | null;
  onClose: () => void; onSaved: (message: string) => void;
  /** false: the product's stock was never counted, so a new batch needs a starting count first */
  stockKnown?: boolean;
}) {
  const [kind, setKind] = useState<'barcode' | 'qr'>(fixedKind ?? 'qr');
  const [choice, setChoice] = useState<BatchChoice>(batch ? 'existing' : 'none');
  const [batchId, setBatchId] = useState(batch ? String(batch.id) : '');
  const [source, setSource] = useState<'enter' | 'generate'>('generate');
  const [code, setCode] = useState('');
  const [symbology, setSymbology] = useState('');
  const [label, setLabel] = useState('');
  const [scan, setScan] = useState(false);
  const [startAtZero, setStartAtZero] = useState(true);
  const [f, setF] = useState({ quantity: '', batch_number: '', manufactured_on: '', expires_on: '', unit_cost: '', supplier_reference: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState<ProductCode | null>(null);
  const [print, setPrint] = useState(false);
  // checked with the server as soon as a code is scanned / typed (the save applies the same rule)
  const [clash, setClash] = useState<CodeCheck | null>(null);
  const runCheck = (value: string) => { setClash(null); checkCode(value, kind, productId).then(setClash); };
  const hint = kind === 'barcode' && source === 'enter' && !symbology ? barcodeHint(code) : '';
  const open = batches.filter(b => b.remaining_quantity > 0);
  const name = kindLabel(kind);

  const save = async () => {
    setError('');
    if (source === 'enter' && !code.trim()) return setError(`Scan or type the ${kindWord(kind)}, or choose Generate.`);
    if (hint) return setError(hint);
    if (source === 'enter' && clash && !clash.free) return setError(clash.same_product ? 'This code is already on this product.' : `This code belongs to ${clash.owner?.name}.`);
    if (choice === 'existing' && !batchId) return setError('Choose the batch, or pick “No batch”.');
    setBusy(true);
    try {
      if (choice !== 'new') {
        const r = await send<ProductCode>(`/api/products/${productId}/codes`, 'POST', {
          kind, code: source === 'enter' ? code.trim() : null, generate: source === 'generate', label: label.trim() || null,
          symbology: kind === 'barcode' && symbology ? symbology : null, batch_id: choice === 'existing' ? Number(batchId) : null,
        });
        if (!r.ok) return setError(r.error);
        setSaved(r.data);
        return;
      }
      const qty = parseInt(f.quantity, 10);
      if (!qty || qty < 1) return setError('Enter the quantity received for the new batch.');
      // checked before anything is saved (the API refuses a receipt without a cost; a first count must not be left behind)
      if (!f.unit_cost.trim()) return setError(COST_REQUIRED);
      if (!/^\d+(\.\d{1,2})?$/.test(f.unit_cost.trim())) return setError(COST_FORMAT);
      if (f.manufactured_on && f.expires_on && f.expires_on <= f.manufactured_on) return setError('Expiry date must be later than manufacturing date.');
      if (!stockKnown) {
        if (!startAtZero) return setError('Count what is on the shelf first (Record stock), or tick “nothing on hand before this delivery”.');
        const c = await send(`/api/inventory/products/${productId}/stock`, 'POST', { kind: 'count', quantity: 0, reason: 'New stock: nothing on hand before this delivery' });
        if (!c.ok) return setError(c.error);
      }
      const r = await send<{ codes: ProductCode[] }>(`/api/inventory/products/${productId}/stock`, 'POST', {
        kind: 'received', quantity: qty, batch_number: f.batch_number.trim() || null,
        manufactured_on: f.manufactured_on || null, expires_on: f.expires_on || null,
        unit_cost: f.unit_cost.trim() ? Number(f.unit_cost) : null, supplier_reference: f.supplier_reference.trim() || null,
        batch_code_kind: kind, batch_code: source === 'enter' ? code.trim() : null, generate_batch_code: source === 'generate',
      });
      if (!r.ok) return setError(r.error);
      if (!r.data.codes?.[0]) return setError('The batch was saved, but its code could not be read back. Reload the page to check.');
      setSaved(r.data.codes[0]);
    } finally {
      setBusy(false);
    }
  };

  if (saved) {
    const b = saved.batch_id ? batches.find(x => x.id === saved.batch_id) : null;
    // a batch created in this dialog is not in the page's list yet: use the number typed (or its reference)
    const batchText = b?.batch_number ?? (choice === 'new' && f.batch_number.trim() ? f.batch_number.trim() : saved.batch_ref);
    return (
      <>
        <Modal title={`${name} added`} onClose={() => onSaved(`${name} ${saved.code} added successfully.`)}
          footer={<button onClick={() => onSaved(`${name} ${saved.code} added successfully.`)} className={`flex-1 ${PRIMARY_BTN}`}>Done</button>}>
          <div className="space-y-4 px-6 py-5 text-center" role="status">
            <p className="flex items-center justify-center gap-2 font-display text-xl font-extrabold text-success"><CheckCircle2 size={24} /> {name} Added Successfully!</p>
            <div className="flex justify-center"><CodeImage code={saved} height={64} /></div>
            <p className="text-sm"><b className="tabular-nums">{saved.code}</b> · {saved.symbology_label}{saved.label ? ` · ${saved.label}` : ''}</p>
            <p className="text-sm text-ink/65">Saved for <b>{productName}</b>{saved.batch_id ? `, batch ${batchText}` : ' (no batch)'}. Scanning it now opens this {saved.batch_id ? 'batch' : 'product'}.</p>
            <div className="flex flex-wrap justify-center gap-2">
              <button onClick={() => setPrint(true)} className={`${SECONDARY_BTN} py-2 text-sm`}><Printer size={16} /> Print</button>
              <DownloadButtons code={saved} />
            </div>
          </div>
        </Modal>
        {print && <PrintLabels code={saved} title={productName} price={price} onClose={() => setPrint(false)} />}
      </>
    );
  }

  return (
    <>
      <Modal title={`Add ${fixedKind ? kindWord(kind) : 'a code'} · ${productName}`} size="lg" onClose={onClose} footer={<>
        <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button onClick={save} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : `Save ${kindWord(kind)}`}</button></>}>
        <div className="space-y-4 px-6 py-5">
          {!fixedKind && (
            <fieldset><legend className="mb-1.5 text-sm font-semibold">Type of code</legend>
              <div className="grid gap-2 sm:grid-cols-2">
                {(['qr', 'barcode'] as const).map(k => (
                  <label key={k} className={radioCls(kind === k)}><input type="radio" name="kind" className="sr-only" checked={kind === k} onChange={() => { setKind(k); setClash(null); }} />
                    <span className="font-semibold">{kindLabel(k)}</span><span className="text-xs text-ink/60">{k === 'qr' ? 'GROZIA QR or one from the pack' : 'EAN-13, EAN-8, UPC-A or Code 128'}</span></label>
                ))}
              </div>
            </fieldset>
          )}
          <fieldset><legend className="mb-1.5 text-sm font-semibold">The {kindWord(kind)}</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className={radioCls(source === 'generate')}><input type="radio" name="source" className="sr-only" checked={source === 'generate'} onChange={() => setSource('generate')} />
                <span className="font-semibold">Generate a new one</span><span className="text-xs text-ink/60">{kind === 'qr' ? 'Unique GROZIA QR code (GRZ-QR-…)' : 'Unique in-store EAN-13 (starts 200)'}</span></label>
              <label className={radioCls(source === 'enter')}><input type="radio" name="source" className="sr-only" checked={source === 'enter'} onChange={() => setSource('enter')} />
                <span className="font-semibold">Register an existing one</span><span className="text-xs text-ink/60">Scan or type the code on the pack</span></label>
            </div>
          </fieldset>
          {source === 'enter' && (
            <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_auto_160px]">
              <div>
                <label htmlFor="code-value" className="mb-1 block text-sm font-semibold">{kind === 'qr' ? 'QR code text' : 'Barcode'}</label>
                <input id="code-value" value={code} autoFocus maxLength={200} onChange={e => { setCode(e.target.value); setClash(null); }}
                  onBlur={e => runCheck(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); runCheck(code); } }}
                  aria-invalid={!!hint || (!!clash && !clash.free) || undefined}
                  placeholder="Scan with a USB scanner, or type" className={INPUT} />
                {hint && <p role="alert" className="mt-1 text-xs font-medium text-danger-strong">{hint}</p>}
                <CodeClashNotice clash={clash} code={code} kind={kind} productName={productName} />
              </div>
              <button type="button" onClick={() => setScan(true)} className={`self-end ${SECONDARY_BTN}`}><ScanLine size={17} /> Camera</button>
              {kind === 'barcode' && (
                <div>
                  <label htmlFor="code-sym" className="mb-1 block text-sm font-semibold">Format</label>
                  <select id="code-sym" value={symbology} onChange={e => setSymbology(e.target.value)} className={INPUT}>
                    <option value="">Detect</option><option value="ean13">EAN-13</option><option value="ean8">EAN-8</option>
                    <option value="upca">UPC-A</option><option value="code128">Code 128</option>
                  </select>
                </div>
              )}
            </div>
          )}
          <div className="max-w-sm">
            <label htmlFor="code-label" className="mb-1 block text-sm font-semibold">Label <span className="font-normal text-ink/55">(optional)</span></label>
            <input id="code-label" value={label} maxLength={80} onChange={e => setLabel(e.target.value)} placeholder="For example: Shelf QR, Pack of 6" className={INPUT} />
          </div>
          {!batch && (
            <fieldset><legend className="mb-1.5 text-sm font-semibold">Batch <span className="font-normal text-ink/55">(optional)</span></legend>
              <div className="grid gap-2 sm:grid-cols-3">
                {([['none', 'No batch', 'The code identifies the product'], ['existing', 'Existing batch', open.length ? `${open.length} with stock` : 'None with stock'],
                   ['new', 'New batch', 'Receive a delivery with dates']] as const).map(([v, t, h]) => (
                  <label key={v} className={`${radioCls(choice === v)} ${v === 'existing' && !open.length ? 'pointer-events-none opacity-50' : ''}`}>
                    <input type="radio" name="batch-choice" className="sr-only" checked={choice === v} disabled={v === 'existing' && !open.length} onChange={() => setChoice(v)} />
                    <span className="font-semibold">{t}</span><span className="text-xs text-ink/60">{h}</span>
                  </label>
                ))}
              </div>
            </fieldset>
          )}
          {choice === 'existing' && !batch && (
            <div className="max-w-md">
              <label htmlFor="code-batch" className="mb-1 block text-sm font-semibold">Which batch</label>
              <select id="code-batch" value={batchId} onChange={e => setBatchId(e.target.value)} className={INPUT}>
                <option value="">Choose a batch</option>
                {open.map(b => <option key={b.id} value={b.id}>{b.batch_number} · {b.remaining_quantity} left{b.expires_on ? ` · expires ${shortDate(b.expires_on)}` : ''}</option>)}
              </select>
            </div>
          )}
          {choice === 'new' && (
            <div className="grid gap-3 rounded-lg bg-mist p-3 sm:grid-cols-3">
              {([['quantity', 'Quantity received', 'numeric'], ['batch_number', 'Batch number (optional)', undefined],
                 ['unit_cost', 'Purchase cost per unit ₹ (required)', 'decimal'], ['supplier_reference', 'Supplier reference (optional)', undefined]] as const).map(([k, l, m]) => (
                <div key={k}>
                  <label htmlFor={`b-${k}`} className="mb-1 block text-xs font-semibold">{l}</label>
                  <input id={`b-${k}`} inputMode={m} value={f[k]} aria-required={k === 'quantity' || k === 'unit_cost' || undefined}
                    onChange={e => setF({ ...f, [k]: e.target.value })} className={`${INPUT} py-2 text-sm`} />
                </div>
              ))}
              <div>
                <label htmlFor="b-mfg" className="mb-1 block text-xs font-semibold">Manufactured</label>
                <input id="b-mfg" type="date" max={todayIST()} value={f.manufactured_on} onChange={e => setF({ ...f, manufactured_on: e.target.value })} className={`${INPUT} py-2 text-sm`} />
              </div>
              <div>
                <label htmlFor="b-exp" className="mb-1 block text-xs font-semibold">Expires</label>
                <input id="b-exp" type="date" min={todayIST()} value={f.expires_on} onChange={e => setF({ ...f, expires_on: e.target.value })} className={`${INPUT} py-2 text-sm`} />
              </div>
              <p className="text-xs text-ink/60 sm:col-span-3">The units are added to stock now (goods received), as a new batch with this code.</p>
              {!stockKnown && (
                <label className="flex items-center gap-2 text-sm sm:col-span-3">
                  <input type="checkbox" checked={startAtZero} onChange={e => setStartAtZero(e.target.checked)} className="h-4 w-4 accent-ink" />
                  Nothing of this product was on hand before this delivery (its stock starts at 0)
                </label>
              )}
            </div>
          )}
          {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error} Nothing was saved; you can correct it and try again.</p>}
        </div>
      </Modal>
      {scan && <BarcodeScanner onClose={() => setScan(false)} onCode={c => { setCode(c); setScan(false); runCheck(c); }} />}
    </>
  );
}

/** Edit a code: label, batch link, and (Owner) which product it belongs to; or replace its value (the old record is kept). */
export function EditCodeModal({ code, productId, batches, canMove, regenerate = false, onClose, onSaved }: {
  code: ProductCode; productId: number; batches: BatchInfo[]; canMove: boolean; onClose: () => void; onSaved: (message: string) => void;
  /** open straight on "replace with a newly generated value" (the Regenerate button) */
  regenerate?: boolean;
}) {
  const [label, setLabel] = useState(code.label ?? '');
  const [batchId, setBatchId] = useState(code.batch_id ? String(code.batch_id) : '');
  const [move, setMove] = useState<{ id: number; name: string; product_ref: string } | null>(null);
  const [search, setSearch] = useState('');
  const [results, setResults] = useState<{ id: number; name: string; product_ref: string }[]>([]);
  const [replace, setReplace] = useState(regenerate);
  const [newCode, setNewCode] = useState('');
  const [generate, setGenerate] = useState(true);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const name = kindLabel(code.kind);

  useEffect(() => {
    if (!canMove || search.trim().length < 2) return;
    const ctrl = new AbortController();
    getJSON<{ items: { id: number; name: string; product_ref: string }[] }>(`/api/products?search=${encodeURIComponent(search.trim())}&page=1&page_size=10`, ctrl.signal)
      .then(d => d && setResults(d.items.filter(p => p.id !== productId)))
      .catch(() => {});
    return () => ctrl.abort();
  }, [search, canMove, productId]);

  const save = async () => {
    setError('');
    setBusy(true);
    try {
      if (replace) {
        if (!generate && !newCode.trim()) return setError('Scan or type the new code, or generate one.');
        if (reason.trim().length < 3) return setError('Say why the code is being replaced.');
        const r = await send<{ code: ProductCode }>(`/api/product-codes/${code.id}/replace`, 'POST',
          { code: generate ? null : newCode.trim(), generate, reason: reason.trim() });
        if (!r.ok) return setError(r.error);
        return onSaved(`✓ ${name} ${generate ? 'regenerated' : 'replaced'}: ${r.data.code.code} is saved. The old ${code.code} is kept, inactive, in the history.`);
      }
      const body: Record<string, unknown> = {};
      if ((label.trim() || null) !== (code.label ?? null)) body.label = label.trim() || null;
      if ((batchId ? Number(batchId) : null) !== code.batch_id && !move) body.batch_id = batchId ? Number(batchId) : null;
      if (move) body.product_id = move.id;
      if (!Object.keys(body).length) return onClose();
      const r = await send(`/api/product-codes/${code.id}`, 'PATCH', body);
      if (!r.ok) return setError(r.error);
      onSaved(move ? `${name} ${code.code} now belongs to ${move.name}.` : `${name} ${code.code} updated.`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal title={`${regenerate ? 'Regenerate' : 'Edit'} ${kindWord(code.kind)} ${code.code}`} size="lg" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={save} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : replace ? `Replace ${kindWord(code.kind)}` : 'Save changes'}</button></>}>
      <div className="space-y-4 px-6 py-5">
        <div className="flex items-center gap-4 rounded-lg border border-ink/12 p-3"><CodeImage code={code} /><p className="text-sm"><b>{code.code}</b><br />{code.symbology_label}{code.is_primary ? ' · primary barcode' : ''}</p></div>
        {!replace && (
          <>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="e-label" className="mb-1 block text-sm font-semibold">Label</label>
                <input id="e-label" value={label} maxLength={80} onChange={e => setLabel(e.target.value)} className={INPUT} placeholder="Optional" />
              </div>
              {!move && (
                <div>
                  <label htmlFor="e-batch" className="mb-1 block text-sm font-semibold">Batch</label>
                  <select id="e-batch" value={batchId} onChange={e => setBatchId(e.target.value)} disabled={code.is_primary} className={INPUT}>
                    <option value="">No batch (identifies the product)</option>
                    {batches.map(b => <option key={b.id} value={b.id}>{b.batch_number} · {b.remaining_quantity} left{b.expires_on ? ` · expires ${shortDate(b.expires_on)}` : ''}</option>)}
                  </select>
                  {code.is_primary && <p className="mt-1 text-xs text-ink/55">The primary barcode always identifies the product. Add another code for a batch.</p>}
                </div>
              )}
            </div>
            {canMove && (
              <div className="rounded-lg border border-ink/12 p-3">
                <p className="text-sm font-semibold">Move to another product <span className="font-normal text-ink/55">(Owner)</span></p>
                <p className="mb-2 text-xs text-ink/60">For a code registered to the wrong product. Past bills keep their own product and batch.</p>
                {move ? (
                  <p className="text-sm">Moves to <b>{move.name}</b> ({move.product_ref}) <button onClick={() => setMove(null)} className={`ml-2 text-xs font-semibold underline ${FOCUS}`}>undo</button></p>
                ) : (
                  <>
                    <label htmlFor="e-move" className="sr-only">Search the product</label>
                    <input id="e-move" value={search} onChange={e => setSearch(e.target.value)} placeholder="Search the product by name or ID" className={`${INPUT} py-2 text-sm`} />
                    {search.trim().length >= 2 && (
                      <ul className="mt-1 max-h-40 overflow-y-auto rounded-md border border-ink/12 text-sm">
                        {results.map(p => <li key={p.id}><button onClick={() => { setMove(p); setSearch(''); }} className={`w-full px-3 py-1.5 text-left hover:bg-mist ${FOCUS}`}>{p.name} <span className="text-ink/55">{p.product_ref}</span></button></li>)}
                        {!results.length && <li className="px-3 py-1.5 text-ink/55">No product matches.</li>}
                      </ul>
                    )}
                  </>
                )}
              </div>
            )}
          </>
        )}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={replace} onChange={e => setReplace(e.target.checked)} className="h-4 w-4 accent-ink" />
          Replace the code value (the current {kindWord(code.kind)} is disabled and kept in the history)
        </label>
        {replace && (
          <div className="space-y-3 rounded-lg bg-warn-soft p-3">
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={generate} onChange={e => setGenerate(e.target.checked)} className="h-4 w-4 accent-ink" /> Generate the new value</label>
            {!generate && <input aria-label="New code value" value={newCode} maxLength={200} onChange={e => setNewCode(e.target.value)} placeholder="Scan or type the new code" className={INPUT} />}
            <input aria-label="Reason for replacing" value={reason} maxLength={200} onChange={e => setReason(e.target.value)} placeholder="Reason, for example: label damaged" className={INPUT} />
          </div>
        )}
        {error && <p role="alert" className="rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}

/** View one code: the image, what it identifies (product, batch, stock, expiry) and its history; actions for staff. */
export function CodeViewModal({ codeId, onClose, onEdit, onChanged }: {
  codeId: number; onClose: () => void; onEdit?: (c: ProductCode) => void; onChanged: (message: string) => void;
}) {
  const [d, setD] = useState<CodeDetail | null>(null);
  const [error, setError] = useState('');
  const [print, setPrint] = useState(false);
  const [disable, setDisable] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { getJSON<CodeDetail>(`/api/product-codes/${codeId}`).then(x => x && setD(x)).catch(e => setError(e.message)); }, [codeId]);
  const activate = async () => {
    setBusy(true);
    const r = await send(`/api/product-codes/${codeId}/activate`, 'POST', {});
    setBusy(false);
    if (r.ok) onChanged('Code activated: it scans again.'); else setError(r.error);
  };
  if (disable && d) return <DisableCodeModal code={d.code} onClose={() => setDisable(false)} onSaved={onChanged} />;
  if (print && d) return <PrintLabels code={d.code} title={d.product.name} price={d.product.price} onClose={() => setPrint(false)} />;
  const c = d?.code;
  return (
    <Modal title={c ? `${kindLabel(c.kind)} ${c.code}` : 'Code'} size="lg" onClose={onClose}>
      <div className="space-y-5 px-6 py-5">
        {error && <ErrorBox message={error} />}
        {!d || !c ? <Skeleton rows={3} h="h-16" /> : (
          <>
            <div className="flex flex-wrap items-start gap-5">
              <div className="rounded-lg border border-ink/12 bg-surface p-3"><CodeImage code={c} height={64} /></div>
              <dl className="grid min-w-0 flex-1 grid-cols-2 gap-x-4 gap-y-2 text-sm">
                <div><dt className="text-ink/55">Status</dt><dd className={`font-semibold ${c.is_active ? 'text-success' : 'text-danger-strong'}`}>{c.is_active ? 'Active' : 'Inactive'}</dd></div>
                <div><dt className="text-ink/55">Format</dt><dd className="font-semibold">{c.symbology_label}{c.is_primary ? ' · primary' : ''}</dd></div>
                <div><dt className="text-ink/55">Product</dt><dd className="font-semibold"><Link href={`/products/${d.product.id}`} className="underline-offset-2 hover:underline">{d.product.name}</Link> <span className="font-normal text-ink/55">{d.product.product_ref}</span></dd></div>
                <div><dt className="text-ink/55">Stock</dt><dd className="font-semibold tabular-nums">{d.product.stock_quantity == null ? 'Not counted' : unitQty(d.product.stock_quantity, d.product.unit)} · {inr(d.product.price)}</dd></div>
                <div><dt className="text-ink/55">Batch</dt><dd className="font-semibold">{d.batch ? `${d.batch.batch_number} · ${d.batch.remaining_quantity} left` : 'None (identifies the product)'}</dd></div>
                <div><dt className="text-ink/55">Expiry</dt><dd className="font-semibold">{d.batch?.expires_on ? `${shortDate(d.batch.expires_on)} · ${d.batch.status_label}` : '—'}</dd></div>
                {c.label && <div><dt className="text-ink/55">Label</dt><dd className="font-semibold">{c.label}</dd></div>}
                {!c.is_active && <div className="col-span-2"><dt className="text-ink/55">Disabled</dt><dd className="text-danger-strong">{c.disabled_at ? dateTime(c.disabled_at) : ''}{c.disabled_by ? ` by ${c.disabled_by}` : ''}{c.disable_reason ? `: ${c.disable_reason}` : ''}</dd></div>}
              </dl>
            </div>
            <div className="flex flex-wrap gap-2">
              {c.is_active && <button onClick={() => setPrint(true)} className={`${SECONDARY_BTN} py-2 text-sm`}><Printer size={16} /> Print</button>}
              {c.is_active && <DownloadButtons code={c} />}
              {d.can_manage && c.is_active && onEdit && <button onClick={() => onEdit(c)} className={`${SECONDARY_BTN} py-2 text-sm`}><Pencil size={16} /> Edit</button>}
              {d.can_manage && c.is_active && <button onClick={() => setDisable(true)} className={`${SECONDARY_BTN} py-2 text-sm text-danger-strong`}><Ban size={16} /> Deactivate</button>}
              {d.can_manage && !c.is_active && <button onClick={activate} disabled={busy} className={`${SECONDARY_BTN} py-2 text-sm`}><Power size={16} /> Activate</button>}
            </div>
            <section>
              <h3 className="mb-2 flex items-center gap-2 font-display font-semibold"><History size={16} /> History</h3>
              {d.history.length === 0 ? <p className="text-sm text-ink/55">No history recorded.</p> : (
                <ol className="space-y-2 text-sm">
                  {d.history.map(h => (
                    <li key={h.id} className="rounded-md bg-mist px-3 py-2">
                      <p><b>{actionLabel(h.action.replace('PRODUCT_CODE_', 'CODE_'))}</b> <span className="text-ink/60">· {h.at ? dateTime(h.at) : ''} · {h.by}</span></p>
                      {h.old && <p className="text-xs text-ink/65">Before: {JSON.stringify(h.old)}</p>}
                      {h.new && <p className="text-xs text-ink/65">After: {JSON.stringify(h.new)}</p>}
                      {h.reason && <p className="text-xs text-ink/65">Reason: {h.reason}</p>}
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </>
        )}
      </div>
    </Modal>
  );
}

/** Deactivate a code with a reason (kept in the history; it stops scanning; it can be activated again). */
export function DisableCodeModal({ code, onClose, onSaved }: { code: ProductCode; onClose: () => void; onSaved: (m: string) => void }) {
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const save = async () => {
    setBusy(true);
    const r = await send(`/api/product-codes/${code.id}/disable`, 'POST', { reason: reason.trim() });
    setBusy(false);
    if (r.ok) onSaved(`Code ${code.code} deactivated. It no longer scans; its history is kept.`); else setError(r.error);
  };
  return (
    <Modal title="Deactivate this code?" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Keep it</button>
      <button onClick={save} disabled={busy || reason.trim().length < 3} className={`flex flex-1 items-center justify-center rounded-md bg-danger-hover px-4 py-2.5 font-semibold text-white hover:bg-danger-hover disabled:opacity-50 ${FOCUS}`}>{busy ? 'Deactivating…' : 'Deactivate'}</button></>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p><b>{code.symbology_label} {code.code}</b> will stop identifying this product. It stays in the history and can be activated again.</p>
        <label htmlFor="dis-reason" className="block font-semibold">Reason</label>
        <input id="dis-reason" autoFocus value={reason} maxLength={200} onChange={e => setReason(e.target.value)} placeholder="For example: old pack design" className={INPUT} />
        {error && <p role="alert" className="text-sm text-danger-ink">{error}</p>}
      </div>
    </Modal>
  );
}
