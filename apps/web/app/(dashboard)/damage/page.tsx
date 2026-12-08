'use client';

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { AlertTriangle, Check, Eye, HandCoins, PackageX, Plus, Search, Trash2, X } from 'lucide-react';
import { dateTime, getJSON, inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { useDebounced, usePagedList } from '@/lib/pagination';
import {
  DAMAGE_REASONS, Damage, DamageProduct, DamageTotals, RECOVERY_STYLE, RECOVERY_TYPES, RecoveryType, paise, rupees,
} from '@/lib/vendors';
import { qty } from '@/lib/units';
import { Pagination } from '@/components/pagination';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { EmptyState, PageHeader } from '@/components/ui';
import { Notice, useNotice } from '@/components/notice';
import { ProductThumb } from '@/components/product-image';

type Extra = { totals: DamageTotals; can_report: boolean; can_decide: boolean; can_receive_replacement: boolean; can_record_compensation: boolean };
type VendorOpt = { id: number; company_name: string };
const STATUS_STYLE = { pending: 'bg-warn-soft text-warn-strong', approved: 'bg-success-soft text-success-strong', rejected: 'bg-mist text-ink/70' };
const STATUS_LABEL = { pending: 'Waiting for approval', approved: 'Approved', rejected: 'Rejected' };
const ERR = 'rounded-xl border border-danger/20 bg-danger-soft px-3.5 py-2.5 text-sm text-danger-ink';
const WARN = 'rounded-xl border border-warn-strong/20 bg-warn-soft px-3.5 py-2.5 text-sm text-warn-strong';
const money = (n: number | null | undefined) => (n == null ? '—' : inr(n));
const newId = () => (typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`.replace('.', ''));

/** Damage & Loss: stock damaged after it was accepted into the shop. A Store Manager or the Owner reports it; only the
 * Owner's approval removes it from stock (once) and writes its purchase cost off. Vendor replacement / compensation is
 * recorded when it actually arrives. Every saved figure comes from the API (app/services/damage.py). */
export default function DamagePage() {
  const [status, setStatus] = useState('');
  const params = useSearchParams();   // links such as the vendor profile's "Damage & Loss" open a filtered list
  const [recovery, setRecovery] = useState(() => {
    const want = params.get('recovery') ?? '';
    return ['open', 'own_loss', 'vendor_replacement', 'vendor_compensation'].includes(want) ? want : '';
  });
  const [missing, setMissing] = useState(false);
  const [reporting, setReporting] = useState(false);
  const [deciding, setDeciding] = useState<{ d: Damage; approve: boolean } | null>(null);
  const [recovering, setRecovering] = useState<Damage | null>(null);
  const [viewing, setViewing] = useState<number | null>(null);
  const { notice, show } = useNotice();
  const key = `${status}|${recovery}|${missing}`;
  const list = usePagedList<Damage, Extra>(key, (page, size) =>
    `/api/damage?page=${page}&page_size=${size}${status ? `&status=${status}` : ''}${recovery ? `&recovery=${recovery}` : ''}${missing ? '&missing_cost=true' : ''}`);
  const x = list.data;
  const t = x?.totals;
  const canRecover = (d: Damage) => d.status === 'approved' && d.recovery_type !== 'own_loss' && d.written_off && d.recovery_status !== 'recovered'
    && (x?.can_receive_replacement || x?.can_record_compensation);
  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-6xl space-y-4">
        <PageHeader icon={PackageX} title="Damage & Loss"
          description="Stock damaged after it was accepted into the shop, valued at its actual purchase cost. Nothing leaves stock until the Owner approves."
          actions={x?.can_report ? <button onClick={() => setReporting(true)} className={PRIMARY_BTN}><Plus size={18} /> Report damage</button> : undefined} />
        <Notice notice={notice} />
        {t && <Totals t={t} />}
        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-2">
            {([['', 'All'], ['pending', 'Waiting for approval'], ['approved', 'Approved'], ['rejected', 'Rejected']] as const).map(([k, l]) => (
              <button key={k} aria-pressed={status === k} onClick={() => setStatus(k)}
                className={`rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${status === k ? 'border-primary bg-primary text-on-primary' : 'border-ink/15 bg-surface text-ink/75'}`}>{l}</button>
            ))}
          </div>
          <label className="ml-auto text-sm"><span className="sr-only">Recovery</span>
            <select value={recovery} onChange={e => setRecovery(e.target.value)} className={`${INPUT} py-1.5`}>
              <option value="">All recovery types</option><option value="open">Vendor claims</option>
              {RECOVERY_TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select></label>
          <label className="flex items-center gap-2 text-sm font-semibold"><input type="checkbox" checked={missing} onChange={e => setMissing(e.target.checked)} /> Missing cost only</label>
        </div>
        {list.error && <ErrorBox message={list.error} />}
        {list.items === null ? <Skeleton rows={3} h="h-16" /> : list.items.length === 0 ? (
          <div className={CARD}><EmptyState icon={PackageX} title="No damage reports" /></div>
        ) : (
          <ul className={`${CARD} divide-y divide-ink/8`}>{list.items.map(d => (
            <li key={d.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
              <ProductThumb src={d.product.image_url} name={d.product.name} size={40} />
              <div className="min-w-0 flex-1 text-sm">
                <p className="font-semibold">{d.ref} · {d.product.name} × {qty(d.quantity, d.product.unit)} <span className="font-normal text-ink/60">({d.location}{d.batch ? `, batch ${d.batch.batch_number}` : ', no batch'})</span></p>
                <p className="text-xs text-ink/60">{d.reason_label}{d.description ? `: ${d.description}` : ''} · reported by {d.reported_by} {dateTime(d.reported_at)}</p>
                <p className="text-xs text-ink/60">
                  {d.unit_cost != null ? <>Cost {inr(d.unit_cost)}/unit ({d.cost_source === 'batch' ? 'batch cost' : 'product purchase cost'})</> : <b className="text-warn-strong">Missing cost</b>}
                  {d.unit_price != null && <> · selling {inr(d.unit_price)}/unit (potential sales {money(d.potential_sales_value)})</>}
                  {d.vendor && <> · {d.recovery_type_label} from <Link href={`/vendors/${d.vendor.id}`} className="underline">{d.vendor.company_name}</Link></>}
                </p>
                {d.decided_by && <p className="text-xs text-ink/60">{d.status === 'approved' ? 'Approved' : 'Rejected'} by {d.decided_by}{d.decision_note ? `: ${d.decision_note}` : ''}</p>}
              </div>
              <div className="text-right text-sm tabular-nums">
                {d.cost_value != null ? <p className="font-semibold">{inr(d.cost_value)}</p> : <p className="text-xs font-semibold text-warn-strong">Missing cost</p>}
                {d.recovered > 0 && <p className="text-xs text-success-strong">− {inr(d.recovered)} recovered</p>}
                {d.net_loss != null && d.recovered > 0 && <p className="text-xs">Net loss {inr(d.net_loss)}</p>}
                {d.pending_recovery != null && d.pending_recovery > 0 && <p className="text-xs text-warn-strong">{inr(d.pending_recovery)} pending</p>}
              </div>
              <div className="flex flex-col items-end gap-1">
                <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${STATUS_STYLE[d.status]}`}>{STATUS_LABEL[d.status]}</span>
                {d.status !== 'rejected' && <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${RECOVERY_STYLE[d.recovery_status]}`}>{d.recovery_status_label}</span>}
              </div>
              <span className="flex flex-wrap gap-1.5">
                <button onClick={() => setViewing(d.id)} aria-label={`Details of ${d.ref}`} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><Eye size={14} /></button>
                {x?.can_decide && d.status === 'pending' && <>
                  <button onClick={() => setDeciding({ d, approve: true })} className={`${PRIMARY_BTN} px-3 py-1.5 text-xs`}><Check size={14} /> Approve</button>
                  <button onClick={() => setDeciding({ d, approve: false })} className={`${SECONDARY_BTN} px-3 py-1.5 text-xs text-danger-strong`}><X size={14} /> Reject</button>
                </>}
                {canRecover(d) && <button onClick={() => setRecovering(d)} className={`${SECONDARY_BTN} px-3 py-1.5 text-xs`}><HandCoins size={14} /> Record recovery</button>}
              </span>
            </li>))}</ul>
        )}
        {x && <Pagination page={list.page} pages={x.pages} onPage={list.setPage} busy={list.loading} label="Reports" />}
      </div>
      {reporting && <ReportDamage onClose={() => setReporting(false)} onSaved={(items, created) => {
        setReporting(false);
        show('success', created ? `✓ ${items.map(i => i.ref).join(', ')} reported: the Owner has been asked to approve. Stock is unchanged until then.`
          : 'This submission was already saved; nothing was added twice.');
        list.reload();
      }} />}
      {deciding && <Decide {...deciding} onClose={() => setDeciding(null)} onSaved={d => {
        setDeciding(null);
        show('success', d.status === 'approved' ? `✓ ${d.ref} approved: ${qty(d.quantity, d.product.unit)} removed from the ${d.location} and ${money(d.cost_value)} written off.`
          : `${d.ref} rejected; stock unchanged.`);
        list.reload();
      }} />}
      {recovering && x && <RecordRecovery d={recovering} canGoods={x.can_receive_replacement} canMoney={x.can_record_compensation}
        onClose={() => setRecovering(null)} onSaved={d => { setRecovering(null); show('success', `✓ Recovery recorded for ${d.ref}. Net loss now ${money(d.net_loss)}.`); list.reload(); }} />}
      {viewing != null && <Details id={viewing} onClose={() => setViewing(null)} />}
    </div>
  );
}

function Totals({ t }: { t: DamageTotals }) {
  const main: [string, string, string?][] = [
    ['Damage cost (approved)', inr(t.damage_cost_total), 'Quantity × actual purchase cost'],
    ['Confirmed recovery', inr(t.confirmed_recovery_total), 'Replacement goods and compensation received'],
    ['Net loss', inr(t.net_loss_total), 'Damage cost − confirmed recovery'],
    ['Pending recovery', inr(t.pending_recovery_total), 'Expected from vendors; not counted as received'],
  ];
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {main.map(([l, v, h]) => (
          <div key={l} className={`${CARD} p-4`}><p className="text-sm text-ink/65">{l}</p><p className="font-display mt-1 text-2xl font-extrabold tabular-nums">{v}</p>
            {h && <p className="mt-1 text-xs text-ink/55">{h}</p>}</div>
        ))}
      </div>
      <p className="text-sm text-ink/70">
        This month: damage cost {inr(t.damage_cost_this_month)}, recovered {inr(t.recovery_this_month)}, net loss <b>{inr(t.net_loss_this_month)}</b> ·
        {' '}{t.pending} waiting for approval · potential sales value of approved damage {inr(t.potential_sales_value_total)} (information only, not a loss)
        {t.pending_recovery_unknown > 0 && <> · {t.pending_recovery_unknown} vendor claim(s) with no expected amount</>}
      </p>
      {(t.approved_missing_cost > 0 || t.pending_missing_cost > 0) && (
        <p className={`${WARN} flex items-start gap-2`}><AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <span><b>Missing cost:</b> {t.approved_missing_cost > 0 && <>{t.approved_missing_cost} approved report(s) are not written off yet; </>}
            {t.pending_missing_cost > 0 && <>{t.pending_missing_cost} waiting report(s) cannot be approved yet; </>}
            record the verified purchase cost of the batch (Inventory → batch → Record cost) or the product. Nothing is valued at zero or at the selling price.</span></p>
      )}
      <p className={`text-xs ${t.ledger_matches ? 'text-success-strong' : 'text-danger-strong'}`}>
        {t.ledger_matches ? `✓ Matches the Inventory Write-offs ledger (${inr(t.ledger_net_loss)}), which the Profit & Loss report uses.`
          : `The Inventory Write-offs ledger shows ${inr(t.ledger_net_loss)} for damage, not ${inr(t.net_loss_total)}: please tell the administrator.`}
      </p>
    </div>
  );
}

// --------------------------------------------------------------------------------------------- report damage (several lines)

type Line = {
  key: string; term: string; product: DamageProduct | null; location: 'store' | 'godown'; batch: string; quantity: string; reason: string;
  description: string; recovery: RecoveryType; vendor: string; expectedQty: string; expectedAmount: string;
};
const blank = (): Line => ({ key: newId(), term: '', product: null, location: 'store', batch: '', quantity: '', reason: 'accidental_breakage', description: '',
  recovery: 'own_loss', vendor: '', expectedQty: '', expectedAmount: '' });

/** What a line would cost, with the API's rules: the chosen batch's cost, or the product's purchase cost for units in no batch. */
function preview(l: Line, all: Line[]) {
  const p = l.product;
  if (!p) return null;
  const loc = p.locations[l.location];
  const b = l.batch && l.batch !== 'none' ? loc.batches.find(x => String(x.id) === l.batch) ?? null : null;
  const n = /^\d+$/.test(l.quantity) ? Number(l.quantity) : 0;
  const unitCost = l.batch === 'none' ? loc.unbatched.unit_cost : b ? b.unit_cost : null;
  // units already claimed by earlier lines of this form on the same batch / loose stock
  const before = all.slice(0, all.indexOf(l)).filter(o => o.product?.id === p.id && o.location === l.location && o.batch === l.batch)
    .reduce((s, o) => s + (/^\d+$/.test(o.quantity) ? Number(o.quantity) : 0), 0);
  const available = (l.batch === 'none' ? loc.unbatched.available : b ? b.available : 0) - before;
  const cost = unitCost != null && n ? rupees(paise(unitCost) * n) : null;
  const potential = n ? rupees(paise(p.selling_price) * n) : null;
  const expected = l.recovery === 'vendor_replacement' && unitCost != null ? rupees(paise(unitCost) * (Number(l.expectedQty) || n))
    : l.recovery === 'vendor_compensation' && l.expectedAmount ? Number(l.expectedAmount) : null;
  return { loc, b, n, unitCost, available, cost, potential, expected };
}

function lineError(l: Line, all: Line[]): string | null {
  const v = preview(l, all);
  if (!l.product || !v) return 'Choose the product.';
  if (!v.loc.counted) return `${l.product.name}'s ${l.location === 'store' ? 'Store' : 'Godown'} stock was never counted: count it first.`;
  if (!l.batch) return v.loc.batches.length ? 'Choose the batch the damaged units came from (each batch has its own cost).' : 'Choose where the units are.';
  if (!/^\d+$/.test(l.quantity) || v.n < 1) return 'Enter the damaged quantity in whole units.';
  if (v.n > v.available) return `Insufficient stock: only ${Math.max(v.available, 0)} unit(s) available here${v.available < (v.b?.remaining_quantity ?? 0) ? ' (others are already reported or on another line)' : ''}.`;
  if (l.recovery !== 'own_loss' && !l.vendor) return 'Choose the vendor responsible.';
  if (l.recovery === 'vendor_replacement' && l.expectedQty && (!/^\d+$/.test(l.expectedQty) || Number(l.expectedQty) < 1 || Number(l.expectedQty) > v.n))
    return 'Expected replacement must be between 1 and the damaged quantity.';
  if (l.recovery === 'vendor_compensation' && l.expectedAmount && !/^\d+(\.\d{1,2})?$/.test(l.expectedAmount)) return 'Enter the expected compensation in rupees (up to 2 decimals).';
  return null;
}

function ReportDamage({ onClose, onSaved }: { onClose: () => void; onSaved: (items: Damage[], created: boolean) => void }) {
  const [lines, setLines] = useState<Line[]>([blank()]);
  const [vendors, setVendors] = useState<VendorOpt[]>([]);
  const [requestId] = useState(newId);   // one id per form: pressing Send twice saves it once
  const [error, setError] = useState('');
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<{ items: VendorOpt[] }>('/api/vendors?page=1&page_size=100', ctrl.signal).then(d => d && setVendors(d.items)).catch(() => {});
    return () => ctrl.abort();
  }, []);
  const set = (key: string, patch: Partial<Line>) => setLines(ls => ls.map(l => (l.key === key ? { ...l, ...patch } : l)));
  const views = lines.map(l => preview(l, lines));
  const total = (pick: (v: NonNullable<ReturnType<typeof preview>>) => number | null) =>
    rupees(views.reduce((s, v) => s + (v && pick(v) != null ? paise(pick(v) as number) : 0), 0));
  const missingCost = views.filter((v, i) => v && lines[i].batch && v.unitCost == null).length;
  const submit = async () => {
    setTried(true);
    setError('');
    const bad = lines.map(l => lineError(l, lines)).findIndex(e => e);
    if (bad >= 0) return setError(`Line ${bad + 1}: ${lineError(lines[bad], lines)}`);
    setBusy(true);
    const r = await send<{ created: boolean; items: Damage[] }>('/api/damage/batch', 'POST', {
      client_request_id: requestId,
      items: lines.map(l => ({
        product_id: l.product!.id, batch_id: l.batch === 'none' ? null : Number(l.batch), location: l.location, quantity: Number(l.quantity),
        reason: l.reason, description: l.description.trim() || null, recovery_type: l.recovery,
        vendor_id: l.recovery === 'own_loss' ? null : Number(l.vendor),
        expected_quantity: l.recovery === 'vendor_replacement' && l.expectedQty ? Number(l.expectedQty) : null,
        expected_amount: l.recovery === 'vendor_compensation' && l.expectedAmount ? l.expectedAmount : null,
      })),
    });
    setBusy(false);
    if (!r.ok) return setError(`${r.error} Nothing was saved.`);
    onSaved(r.data.items, r.data.created);
  };
  return (
    <Modal title="Report damaged stock" size="lg" onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Sending…' : `Send ${lines.length > 1 ? `${lines.length} lines ` : ''}to the Owner`}</button></>}>
      <div className="space-y-4 px-6 py-5">
        {lines.map((l, i) => (
          <LineEditor key={l.key} n={i + 1} line={l} view={views[i]} vendors={vendors} error={tried ? lineError(l, lines) : null}
            onChange={patch => set(l.key, patch)} onRemove={lines.length > 1 ? () => setLines(ls => ls.filter(o => o.key !== l.key)) : undefined} />
        ))}
        <button onClick={() => setLines(ls => [...ls, blank()])} className={`${SECONDARY_BTN} w-full`}><Plus size={16} /> Add another product</button>
        <div className="rounded-xl bg-mist px-4 py-3 text-sm">
          <p className="flex justify-between"><span>Total damage cost</span><b className="tabular-nums">{inr(total(v => v.cost))}{missingCost ? ' + missing' : ''}</b></p>
          <p className="flex justify-between text-ink/70"><span>Expected vendor recovery (pending, not counted)</span><span className="tabular-nums">{inr(total(v => v.expected))}</span></p>
          <p className="flex justify-between text-ink/70"><span>Net loss if nothing is recovered</span><span className="tabular-nums">{inr(total(v => v.cost))}</span></p>
          <p className="flex justify-between text-ink/55"><span>Potential sales value (information only)</span><span className="tabular-nums">{inr(total(v => v.potential))}</span></p>
        </div>
        {missingCost > 0 && <p className={WARN}><b>Missing cost</b> on {missingCost} line(s): you can report it, but the Owner cannot approve it until the verified purchase cost is recorded.</p>}
        <p className="text-xs text-ink/60">Stock is not changed now: the Owner approves first. Quantities are whole units of the product&rsquo;s unit.</p>
        {error && <p role="alert" className={ERR}>{error}</p>}
      </div>
    </Modal>
  );
}

function LineEditor({ n, line: l, view: v, vendors, error, onChange, onRemove }: {
  n: number; line: Line; view: ReturnType<typeof preview>; vendors: VendorOpt[]; error: string | null;
  onChange: (p: Partial<Line>) => void; onRemove?: () => void;
}) {
  const search = useDebounced(l.term.trim());
  const [found, setFound] = useState<{ id: number; name: string; barcode: string | null; stock_quantity: number | null; godown_quantity?: number }[]>([]);
  const [loadErr, setLoadErr] = useState('');
  useEffect(() => {
    if (l.product || search.length < 2) return;
    const ctrl = new AbortController();
    getJSON<{ items: typeof found }>(`/api/products?search=${encodeURIComponent(search)}&page=1&page_size=10`, ctrl.signal).then(d => d && setFound(d.items)).catch(() => {});
    return () => ctrl.abort();
  }, [search, l.product]);
  const choose = async (id: number) => {
    setLoadErr('');
    const p = await getJSON<DamageProduct>(`/api/damage/product/${id}`).catch(() => null);
    if (!p) return setLoadErr('Could not load the product. Try again.');
    const loc = p.locations.store.counted && p.locations.store.quantity ? 'store' : 'godown';
    onChange({ product: p, location: loc, batch: '' });
  };
  const loc = v?.loc;
  const options = useMemo(() => loc ? [
    ...loc.batches.map(b => ({ value: String(b.id), label: `${b.batch_number} · ${b.available} available${b.pending ? ` (${b.pending} reported)` : ''}${b.expires_on ? ` · exp ${b.expires_on}${b.expired ? ' (expired)' : ''}` : ''} · ${b.unit_cost != null ? `cost ${inr(b.unit_cost)}` : 'MISSING COST'}` })),
    ...(loc.unbatched.quantity > 0 ? [{ value: 'none', label: `Not in a batch · ${loc.unbatched.available} available · ${loc.unbatched.unit_cost != null ? `cost ${inr(loc.unbatched.unit_cost)} (product purchase cost)` : 'MISSING COST'}` }] : []),
  ] : [], [loc]);
  return (
    <fieldset className="space-y-3 rounded-xl border border-ink/12 p-4">
      <legend className="flex items-center gap-2 px-1 text-sm font-bold">Line {n}
        {onRemove && <button onClick={onRemove} aria-label={`Remove line ${n}`} className="text-danger-strong"><Trash2 size={14} /></button>}</legend>
      {!l.product ? (
        <div>
          <label className="relative block text-sm font-semibold">Product
            <Search size={16} className="pointer-events-none absolute bottom-3 left-3 text-ink/45" />
            <input value={l.term} onChange={e => onChange({ term: e.target.value })} placeholder="Search by name or barcode" className={`${INPUT} mt-1 pl-9`} autoFocus={n === 1} />
          </label>
          {found.length > 0 && <ul className="mt-2 divide-y divide-ink/8 rounded-lg border border-ink/12">{found.map(p => (
            <li key={p.id}><button onClick={() => choose(p.id)} className={`w-full px-3 py-2 text-left text-sm hover:bg-mist ${FOCUS}`}>{p.name}
              <span className="ml-2 text-xs text-ink/60">Store {p.stock_quantity ?? 'not counted'} · Godown {p.godown_quantity ?? 0}</span></button></li>))}</ul>}
          {loadErr && <p className="mt-1 text-xs text-danger-strong">{loadErr}</p>}
        </div>
      ) : (
        <div className="rounded-lg bg-mist px-3 py-2 text-sm">
          <p className="flex items-center justify-between"><b>{l.product.name}</b>
            <button onClick={() => onChange({ product: null, batch: '', term: '' })} className="text-xs font-semibold underline">Change</button></p>
          <p className="text-xs text-ink/65">{l.product.category} · {l.product.barcode ? `barcode ${l.product.barcode} · ` : ''}unit: {l.product.unit} ·
            selling price {inr(l.product.selling_price)} · purchase cost {l.product.purchase_cost != null ? inr(l.product.purchase_cost) : 'not recorded'}
            {l.product.gst_rate != null ? ` · GST ${l.product.gst_rate}%` : ''}</p>
          <p className="text-xs text-ink/65">Store {l.product.locations.store.counted ? l.product.locations.store.quantity : 'not counted'} · Godown {l.product.locations.godown.quantity ?? 0}</p>
        </div>
      )}
      {l.product && loc && (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="text-sm font-semibold">Location<select value={l.location} onChange={e => onChange({ location: e.target.value as Line['location'], batch: '' })} className={`${INPUT} mt-1`}>
              <option value="store">Store ({l.product.locations.store.counted ? l.product.locations.store.quantity : 'not counted'})</option>
              <option value="godown">Godown ({l.product.locations.godown.quantity ?? 0})</option></select></label>
            <label className="text-sm font-semibold">Batch<select value={l.batch} onChange={e => onChange({ batch: e.target.value })} className={`${INPUT} mt-1`}>
              <option value="">{options.length ? 'Choose the batch…' : 'No stock here'}</option>
              {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select></label>
            <label className="text-sm font-semibold">Damaged quantity <span className="font-normal text-ink/55">({l.product.unit})</span>
              <input inputMode="numeric" value={l.quantity} onChange={e => onChange({ quantity: e.target.value.replace(/\D/g, '') })} className={`${INPUT} mt-1`} /></label>
            <label className="text-sm font-semibold">Reason<select value={l.reason} onChange={e => onChange({ reason: e.target.value })} className={`${INPUT} mt-1`}>
              {DAMAGE_REASONS.map(([k, lb]) => <option key={k} value={k}>{lb}</option>)}</select></label>
            <label className="text-sm font-semibold">Recovery<select value={l.recovery} onChange={e => onChange({ recovery: e.target.value as RecoveryType })} className={`${INPUT} mt-1`}>
              {RECOVERY_TYPES.map(([k, lb]) => <option key={k} value={k}>{lb}</option>)}</select></label>
            {l.recovery !== 'own_loss' && (
              <label className="text-sm font-semibold">Vendor responsible<select value={l.vendor} onChange={e => onChange({ vendor: e.target.value })} className={`${INPUT} mt-1`}>
                <option value="">Choose…</option>{vendors.map(x => <option key={x.id} value={x.id}>{x.company_name}</option>)}</select></label>
            )}
            {l.recovery === 'vendor_replacement' && (
              <label className="text-sm font-semibold">Units to be replaced <span className="font-normal text-ink/55">(default: all damaged)</span>
                <input inputMode="numeric" value={l.expectedQty} onChange={e => onChange({ expectedQty: e.target.value.replace(/\D/g, '') })} className={`${INPUT} mt-1`} /></label>
            )}
            {l.recovery === 'vendor_compensation' && (
              <label className="text-sm font-semibold">Expected compensation (₹) <span className="font-normal text-ink/55">(optional)</span>
                <input inputMode="decimal" value={l.expectedAmount} onChange={e => onChange({ expectedAmount: e.target.value.replace(/[^\d.]/g, '') })} className={`${INPUT} mt-1`} /></label>
            )}
          </div>
          <label className="block text-sm font-semibold">What happened <span className="font-normal text-ink/55">(optional)</span>
            <textarea rows={2} maxLength={500} value={l.description} onChange={e => onChange({ description: e.target.value })} className={`${INPUT} mt-1`} /></label>
          {v && l.batch && (
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1 rounded-lg border border-ink/10 px-3 py-2 text-sm sm:grid-cols-4">
              <div><dt className="text-xs text-ink/60">Purchase cost / unit</dt><dd className="tabular-nums">{v.unitCost != null ? inr(v.unitCost) : <b className="text-warn-strong">Missing cost</b>}</dd></div>
              <div><dt className="text-xs text-ink/60">Damage cost</dt><dd className="font-semibold tabular-nums">{v.cost != null ? inr(v.cost) : '—'}</dd></div>
              <div><dt className="text-xs text-ink/60">Expected recovery</dt><dd className="tabular-nums">{v.expected != null ? `${inr(v.expected)} (pending)` : '—'}</dd></div>
              <div><dt className="text-xs text-ink/60">Potential sales value</dt><dd className="tabular-nums text-ink/70">{v.potential != null ? inr(v.potential) : '—'}</dd></div>
            </dl>
          )}
        </>
      )}
      {error && <p className="text-xs font-semibold text-danger-strong">{error}</p>}
    </fieldset>
  );
}

// ------------------------------------------------------------------------------------------------------- approve / reject

function Decide({ d, approve, onClose, onSaved }: { d: Damage; approve: boolean; onClose: () => void; onSaved: (d: Damage) => void }) {
  const [note, setNote] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const blocked = approve && d.cost_missing;
  const submit = async () => {
    if (!approve && note.trim().length < 3) return setError('Give the reason for rejecting it.');
    setBusy(true);
    const r = await send<Damage>(`/api/damage/${d.id}/${approve ? 'approve' : 'reject'}`, 'POST', { note: note.trim() || null });
    setBusy(false);
    if (!r.ok) return setError(r.error);
    onSaved(r.data);
  };
  return (
    <Modal title={`${approve ? 'Approve' : 'Reject'} ${d.ref}`} onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
      <button onClick={submit} disabled={busy || blocked} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : approve ? 'Approve write-off' : 'Reject report'}</button></>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p>{d.product.name} × {qty(d.quantity, d.product.unit)} in the {d.location}{d.batch ? ` (batch ${d.batch.batch_number})` : ' (not in a batch)'}: {d.reason_label}. {d.recovery_type_label}{d.vendor ? ` from ${d.vendor.company_name}` : ''}.</p>
        {approve && !blocked && <p>{qty(d.quantity, d.product.unit)} will be removed from the {d.location} now and <b>{money(d.cost_value)}</b> ({money(d.unit_cost)} × {d.quantity}, the {d.cost_source === 'batch' ? 'batch’s' : 'product’s'} purchase cost) written off as a loss. This cannot be undone.</p>}
        {blocked && <p className={WARN}><b>Missing cost:</b> no purchase cost is recorded for {d.batch ? `batch ${d.batch.batch_number}` : 'this product'}. Record the verified cost first (Inventory → batch → Record cost, or the product&rsquo;s purchase cost); it cannot be approved at zero.</p>}
        <label className="block font-semibold">{approve ? 'Note (optional)' : 'Reason'}<input value={note} maxLength={500} onChange={e => setNote(e.target.value)} className={`${INPUT} mt-1`} /></label>
        {error && <p role="alert" className={ERR}>{error}</p>}
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------------------------------------------------- recovery

function RecordRecovery({ d, canGoods, canMoney, onClose, onSaved }: { d: Damage; canGoods: boolean; canMoney: boolean; onClose: () => void; onSaved: (d: Damage) => void }) {
  const preferGoods = d.recovery_type === 'vendor_replacement' ? canGoods : !canMoney;
  const [kind, setKind] = useState<'replacement' | 'compensation'>(preferGoods ? 'replacement' : 'compensation');
  const left = d.quantity - d.replaced_quantity;
  const room = rupees(paise(d.cost_value ?? 0) - paise(d.recovered));
  const [units, setUnits] = useState(String(Math.min(left, (d.expected_quantity ?? d.quantity) - d.replaced_quantity) || ''));
  const [location, setLocation] = useState<'store' | 'godown'>('godown');
  const [batchNo, setBatchNo] = useState('');
  const [expires, setExpires] = useState('');
  const [amount, setAmount] = useState('');
  const [method, setMethod] = useState('bank');
  const [reference, setReference] = useState('');
  const [received, setReceived] = useState('');
  const [note, setNote] = useState('');
  const [requestId] = useState(newId);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const n = /^\d+$/.test(units) ? Number(units) : 0;
  const value = kind === 'replacement' ? (d.unit_cost != null ? rupees(paise(d.unit_cost) * n) : 0) : (/^\d+(\.\d{1,2})?$/.test(amount) ? Number(amount) : 0);
  const submit = async () => {
    setError('');
    if (kind === 'replacement' && (n < 1 || n > left)) return setError(`Enter the replacement units received (1 to ${left}).`);
    if (kind === 'compensation' && !(value > 0)) return setError('Enter the amount received in rupees (up to 2 decimals).');
    if (paise(value) > paise(room)) return setError(`Recovery cannot exceed the loss: at most ${inr(room)} more.`);
    setBusy(true);
    const body = kind === 'replacement'
      ? { kind, quantity: n, location, batch_number: batchNo.trim() || null, expires_on: expires || null }
      : { kind, amount, method };
    const r = await send<Damage>(`/api/damage/${d.id}/recoveries`, 'POST', { ...body, reference: reference.trim() || null, received_on: received || null,
      note: note.trim() || null, client_request_id: requestId });
    setBusy(false);
    if (!r.ok) return setError(r.error);
    onSaved(r.data);
  };
  return (
    <Modal title={`Record recovery for ${d.ref}`} onClose={() => !busy && onClose()} footer={<>
      <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Back</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : 'Record what was received'}</button></>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p>{d.product.name} × {d.quantity} written off at {money(d.cost_value)}; {inr(d.recovered)} recovered so far from {d.vendor?.company_name}. Record only what has actually arrived.</p>
        <div role="group" aria-label="What was received" className="flex gap-2">
          {canGoods && <button aria-pressed={kind === 'replacement'} onClick={() => setKind('replacement')} className={`rounded-full border px-3 py-1.5 font-semibold ${kind === 'replacement' ? 'border-primary bg-primary text-on-primary' : 'border-ink/15'}`}>Replacement goods</button>}
          {canMoney && <button aria-pressed={kind === 'compensation'} onClick={() => setKind('compensation')} className={`rounded-full border px-3 py-1.5 font-semibold ${kind === 'compensation' ? 'border-primary bg-primary text-on-primary' : 'border-ink/15'}`}>Compensation</button>}
        </div>
        {kind === 'replacement' ? (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="font-semibold">Units received <span className="font-normal text-ink/55">(up to {left})</span><input inputMode="numeric" value={units} onChange={e => setUnits(e.target.value.replace(/\D/g, ''))} className={`${INPUT} mt-1`} /></label>
            <label className="font-semibold">Put into<select value={location} onChange={e => setLocation(e.target.value as 'store' | 'godown')} className={`${INPUT} mt-1`}><option value="godown">Godown</option><option value="store">Store</option></select></label>
            <label className="font-semibold">Batch number <span className="font-normal text-ink/55">(optional)</span><input value={batchNo} maxLength={40} onChange={e => setBatchNo(e.target.value)} className={`${INPUT} mt-1`} /></label>
            <label className="font-semibold">Expiry date <span className="font-normal text-ink/55">(optional)</span><input type="date" value={expires} onChange={e => setExpires(e.target.value)} className={`${INPUT} mt-1`} /></label>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="font-semibold">Amount received (₹)<input inputMode="decimal" value={amount} onChange={e => setAmount(e.target.value.replace(/[^\d.]/g, ''))} className={`${INPUT} mt-1`} /></label>
            <label className="font-semibold">Received as<select value={method} onChange={e => setMethod(e.target.value)} className={`${INPUT} mt-1`}>
              <option value="bank">Bank transfer</option><option value="upi">UPI</option><option value="cash">Cash</option><option value="credit_note">Supplier credit note (reduces what we owe)</option></select></label>
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="font-semibold">Reference <span className="font-normal text-ink/55">(optional)</span><input value={reference} maxLength={80} onChange={e => setReference(e.target.value)} className={`${INPUT} mt-1`} /></label>
          <label className="font-semibold">Date received <span className="font-normal text-ink/55">(default today)</span><input type="date" value={received} onChange={e => setReceived(e.target.value)} className={`${INPUT} mt-1`} /></label>
        </div>
        <label className="block font-semibold">Note <span className="font-normal text-ink/55">(optional)</span><input value={note} maxLength={300} onChange={e => setNote(e.target.value)} className={`${INPUT} mt-1`} /></label>
        <p className="rounded-lg bg-mist px-3 py-2">Recovered value {inr(value)}{kind === 'replacement' && d.unit_cost != null ? ` (${n} × ${inr(d.unit_cost)}, the damaged units’ cost)` : ''} · net loss after this <b>{inr(rupees(paise(d.net_loss ?? 0) - paise(value)))}</b></p>
        {error && <p role="alert" className={ERR}>{error}</p>}
      </div>
    </Modal>
  );
}

function Details({ id, onClose }: { id: number; onClose: () => void }) {
  const [d, setD] = useState<Damage | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const ctrl = new AbortController();
    getJSON<Damage>(`/api/damage/${id}`, ctrl.signal).then(x => x && setD(x)).catch(() => setError('Could not load the report.'));
    return () => ctrl.abort();
  }, [id]);
  const rows: [string, string][] = d ? [
    ['Quantity', `${qty(d.quantity, d.product.unit)} from the ${d.location}${d.batch ? `, batch ${d.batch.batch_number}${d.batch.expires_on ? ` (exp ${d.batch.expires_on})` : ''}` : ', not in a batch'}`],
    ['Purchase cost / unit', d.unit_cost != null ? `${inr(d.unit_cost)} (${d.cost_source === 'batch' ? 'batch cost' : 'product purchase cost'})` : 'Missing cost'],
    ['Damage cost value', money(d.cost_value)],
    ['Selling price / unit', money(d.unit_price)], ['Potential sales value', `${money(d.potential_sales_value)} (information only)`],
    ['Recovery', `${d.recovery_type_label}${d.vendor ? ` — ${d.vendor.company_name}` : ''}${d.expected_quantity ? `, ${d.expected_quantity} unit(s) expected` : ''}${d.expected_amount != null ? `, ${inr(d.expected_amount)} expected` : ''}`],
    ['Confirmed recovery', inr(d.recovered)], ['Pending recovery', money(d.pending_recovery)], ['Net loss', money(d.net_loss)],
    ['Status', `${STATUS_LABEL[d.status]} · ${d.recovery_status_label}`],
  ] : [];
  return (
    <Modal title={d ? `${d.ref} · ${d.product.name}` : 'Damage report'} size="lg" onClose={onClose}>
      <div className="space-y-4 px-6 py-5 text-sm">
        {error && <p className={ERR}>{error}</p>}
        {!d && !error && <Skeleton rows={4} h="h-6" />}
        {d && <>
          <dl className="grid gap-x-6 gap-y-1.5 sm:grid-cols-2">{rows.map(([k, v]) => <div key={k}><dt className="text-xs text-ink/60">{k}</dt><dd className="tabular-nums">{v}</dd></div>)}</dl>
          <div>
            <p className="font-semibold">Recoveries received</p>
            {d.recoveries?.length ? <ul className="mt-1 divide-y divide-ink/8 rounded-lg border border-ink/10">{d.recoveries.map(x => (
              <li key={x.id} className="px-3 py-2">{x.received_on}: {x.kind === 'replacement' ? `${x.quantity} replacement unit(s) into the ${x.batch?.location} (batch ${x.batch?.batch_number})` : `${x.method_label}`} — <b>{inr(x.amount)}</b>
                {x.reference ? ` · ${x.reference}` : ''} <span className="text-xs text-ink/55">recorded by {x.recorded_by}</span></li>))}</ul>
              : <p className="text-ink/60">None recorded.</p>}
          </div>
        </>}
      </div>
    </Modal>
  );
}
