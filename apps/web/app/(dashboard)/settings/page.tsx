'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { AIStatusCard } from '@/components/ai-status';
import { Bot, Clock, CreditCard, Mail, ReceiptText, Save, Settings, ShieldCheck, Store, SunMoon } from 'lucide-react';
import { ThemeSettings } from '@/components/theme-switch';
import { EmailSettings } from '@/components/email-settings';
import { useCurrentUser } from '@/lib/user-context';
import { dateTime, getJSON } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { PAGE_LABEL } from '@/lib/staff';
import { FOCUS, INPUT, PRIMARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { PageHeader } from '@/components/ui';
import { INDIAN_STATES } from '@/lib/customers';

type Day = { closed?: boolean; open?: string | null; close?: string | null };
type AllSettings = {
  profile: { name: string; tagline: string; logo_url: string; address: string; city: string; state: string; country: string;
             postal_code: string; phone: string; email: string; gstin: string; registration: string };
  hours: { days?: Record<string, Day>; holidays?: { date: string; label: string }[] };
  tax: { gst_registered: boolean; default_gst_rate: number | null; show_tax_breakup: boolean; prices_include_gst: true };
  invoice: { footer: string; terms: string; number_format: string };
  payments: { cash: boolean; upi: boolean; card: boolean; split: boolean; gateway: null };
  updated_at: string | null;
};
type Section = 'profile' | 'hours' | 'tax' | 'invoice' | 'payments';
const DAYS: [string, string][] = [['mon', 'Monday'], ['tue', 'Tuesday'], ['wed', 'Wednesday'], ['thu', 'Thursday'], ['fri', 'Friday'], ['sat', 'Saturday'], ['sun', 'Sunday']];
const TABS: { key: string; label: string; icon: typeof Store }[] = [
  { key: 'profile', label: 'Business profile', icon: Store }, { key: 'hours', label: 'Business hours', icon: Clock },
  { key: 'tax', label: 'Tax & invoices', icon: ReceiptText }, { key: 'payments', label: 'Payments', icon: CreditCard },
  { key: 'permissions', label: 'Permissions', icon: ShieldCheck }, { key: 'email', label: 'Email', icon: Mail },
  { key: 'ai', label: 'AI assistant', icon: Bot }, { key: 'appearance', label: 'Appearance', icon: SunMoon },
];

export default function SettingsPage() {
  const user = useCurrentUser();
  const isOwner = user?.role === 'Owner';
  const [tab, setTab] = useState('profile');
  useEffect(() => {  // /settings?tab=email (linked from a return's customer emails)
    const t = new URLSearchParams(window.location.search).get('tab');
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read once after mount (the server render has no URL)
    if (t && TABS.some(x => x.key === t)) setTab(t);
  }, []);
  const [s, setS] = useState<AllSettings | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    if (!isOwner) return;
    getJSON<AllSettings>('/api/settings').then(x => x && setS(x)).catch(e => setError(e.message));
  }, [isOwner]);

  if (!isOwner) {
    return (
      <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
        <div className="mx-auto max-w-3xl">
          <PageHeader icon={Settings} title="Settings" description="Your own preferences. Business settings, staff and permissions are managed by the Owner." />
          <section className={`${CARD} mb-5 px-6 py-5`}><h2 className="font-display mb-1 text-lg font-semibold">Appearance</h2><ThemeSettings /></section>
          <section className={`${CARD} px-6 py-5`}><h2 className="font-display mb-2 text-lg font-semibold">AI assistant</h2><AIStatusCard canRecheck={false} /></section>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-full bg-canvas px-4 pb-12 pt-6 text-ink sm:px-6 lg:px-8 lg:pt-8">
      <div className="mx-auto max-w-5xl">
        <PageHeader icon={Settings} title="Settings"
          description={<>Business details, hours, tax display, payment methods and permissions. Every change is recorded in the Audit Logs{s?.updated_at ? ` (last change ${dateTime(s.updated_at)})` : ''}.</>} />
        <div role="tablist" aria-label="Settings sections" className="mb-5 flex flex-wrap gap-2">
          {TABS.map(({ key, label, icon: Icon }) => (
            <button key={key} role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
              className={`flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-sm font-semibold ${FOCUS} ${tab === key ? 'border-primary bg-primary text-on-primary' : 'border-ink/15 bg-surface text-ink/75 hover:border-ink/35'}`}>
              <Icon size={15} aria-hidden="true" /> {label}
            </button>
          ))}
        </div>
        {error && <ErrorBox message={error} />}
        {tab === 'ai' ? <section className={`${CARD} px-6 py-5`}><AIStatusCard canRecheck /></section>
          : tab === 'appearance' ? <section className={`${CARD} px-6 py-5`}><h2 className="font-display mb-1 text-lg font-semibold">Appearance</h2><ThemeSettings /></section>
          : tab === 'permissions' ? <Permissions />
          : tab === 'email' ? <EmailSettings />
          : !s ? <Skeleton rows={3} h="h-16" />
          : tab === 'profile' ? <ProfileForm s={s} onSaved={setS} />
          : tab === 'hours' ? <HoursForm s={s} onSaved={setS} />
          : tab === 'tax' ? <TaxForm s={s} onSaved={setS} />
          : <PaymentsForm s={s} onSaved={setS} />}
      </div>
    </div>
  );
}

function useSave(onSaved: (s: AllSettings) => void) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const save = async (section: Section, body: unknown) => {
    setBusy(true);
    setMsg(null);
    const r = await send<AllSettings>(`/api/settings/${section}`, 'PUT', body);
    setBusy(false);
    if (r.ok) { onSaved(r.data); setMsg({ ok: true, text: 'Saved.' }); } else setMsg({ ok: false, text: r.error });
    return r.ok;
  };
  const feedback = msg && (
    <p role={msg.ok ? 'status' : 'alert'} className={`rounded-md px-3 py-2 text-sm ${msg.ok ? 'bg-success-soft text-success-strong' : 'border border-danger/20 bg-danger-soft text-danger-ink'}`}>{msg.text}</p>
  );
  return { busy, save, feedback };
}

function Panel({ title, text, children, footer }: { title: string; text?: string; children: React.ReactNode; footer: React.ReactNode }) {
  return (
    <section className={CARD}>
      <div className="border-b border-ink/10 px-6 py-4">
        <h2 className="font-display text-lg font-semibold">{title}</h2>
        {text && <p className="mt-0.5 text-sm text-ink/60">{text}</p>}
      </div>
      <div className="px-6 py-5">{children}</div>
      <div className="flex flex-wrap items-center justify-end gap-3 border-t border-ink/10 px-6 py-3">{footer}</div>
    </section>
  );
}

function Input({ id, label, value, onChange, ...rest }: { id: string; label: string; value: string; onChange: (v: string) => void } & Omit<React.InputHTMLAttributes<HTMLInputElement>, 'onChange' | 'value' | 'id'>) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">{label}</label>
      <input id={id} value={value} onChange={e => onChange(e.target.value)} className={INPUT} {...rest} />
    </div>
  );
}

function ProfileForm({ s, onSaved }: { s: AllSettings; onSaved: (x: AllSettings) => void }) {
  const [p, setP] = useState(s.profile);
  const { busy, save, feedback } = useSave(onSaved);
  const set = (k: keyof AllSettings['profile']) => (v: string) => setP({ ...p, [k]: v });
  const india = p.country.trim().toLowerCase() === 'india';
  return (
    <Panel title="Business profile" text="Printed on receipts, invoices and reports. Empty lines are left off." footer={<>{feedback}
      <button onClick={() => save('profile', p)} disabled={busy} className={PRIMARY_BTN}><Save size={16} /> {busy ? 'Saving…' : 'Save profile'}</button></>}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Input id="p-name" label="Business name" value={p.name} onChange={set('name')} maxLength={80} />
        <Input id="p-tag" label="Tagline" value={p.tagline} onChange={set('tagline')} maxLength={80} />
        <div className="sm:col-span-2"><Input id="p-addr" label="Address (building, street)" value={p.address} onChange={set('address')} maxLength={200} /></div>
        <Input id="p-city" label="Place / city" value={p.city} onChange={set('city')} maxLength={80} />
        <div>
          <label htmlFor="p-state" className="mb-1 block text-sm font-semibold">State</label>
          {india ? (
            <select id="p-state" value={p.state} onChange={e => set('state')(e.target.value)} className={INPUT}>
              <option value="">Choose a state</option>{INDIAN_STATES.map(x => <option key={x}>{x}</option>)}
            </select>
          ) : <input id="p-state" value={p.state} onChange={e => set('state')(e.target.value)} className={INPUT} maxLength={80} />}
        </div>
        <Input id="p-country" label="Country" value={p.country} onChange={set('country')} maxLength={80} />
        <Input id="p-pin" label={india ? 'PIN code' : 'Postal code'} value={p.postal_code} onChange={set('postal_code')} maxLength={10} inputMode={india ? 'numeric' : undefined} />
        <Input id="p-phone" label="Phone" value={p.phone} onChange={set('phone')} maxLength={20} inputMode="tel" />
        <Input id="p-email" label="Email" value={p.email} onChange={set('email')} maxLength={254} type="email" />
        <Input id="p-gstin" label="GSTIN" value={p.gstin} onChange={v => set('gstin')(v.toUpperCase())} maxLength={15} placeholder="32ABCDE1234F1Z5" />
        <Input id="p-reg" label="Registration (e.g. FSSAI licence)" value={p.registration} onChange={set('registration')} maxLength={120} />
        <div className="sm:col-span-2"><Input id="p-logo" label="Logo image address (https://…)" value={p.logo_url} onChange={set('logo_url')} maxLength={2048} /></div>
      </div>
    </Panel>
  );
}

function HoursForm({ s, onSaved }: { s: AllSettings; onSaved: (x: AllSettings) => void }) {
  const [days, setDays] = useState<Record<string, Day>>(() => Object.fromEntries(DAYS.map(([k]) => [k, s.hours.days?.[k] ?? { closed: false, open: '08:00', close: '21:00' }])));
  const [holidays, setHolidays] = useState(s.hours.holidays ?? []);
  const [hDate, setHDate] = useState('');
  const [hLabel, setHLabel] = useState('');
  const { busy, save, feedback } = useSave(onSaved);
  const setDay = (k: string, patch: Day) => setDays(d => ({ ...d, [k]: { ...d[k], ...patch } }));
  const body = { days: Object.fromEntries(Object.entries(days).map(([k, d]) => [k, d.closed ? { closed: true } : { closed: false, open: d.open, close: d.close }])), holidays };
  return (
    <Panel title="Business hours" text={s.hours.days ? 'Shown to staff; nothing is blocked outside these hours.' : 'Not saved yet: these are suggestions until you save.'}
      footer={<>{feedback}<button onClick={() => save('hours', body)} disabled={busy} className={PRIMARY_BTN}><Save size={16} /> {busy ? 'Saving…' : 'Save hours'}</button></>}>
      <table className="w-full text-sm">
        <tbody>
          {DAYS.map(([k, label]) => (
            <tr key={k} className="border-b border-ink/8 last:border-b-0">
              <th scope="row" className="py-2 pr-3 text-left font-semibold">{label}</th>
              <td className="py-2 pr-3"><label className="flex items-center gap-2"><input type="checkbox" checked={!!days[k].closed} onChange={e => setDay(k, { closed: e.target.checked })} className="h-4 w-4 accent-ink" /> Closed</label></td>
              <td className="py-2">
                {!days[k].closed && (
                  <span className="flex items-center gap-2">
                    <input type="time" aria-label={`${label} opens`} value={days[k].open ?? ''} onChange={e => setDay(k, { open: e.target.value })} className={`rounded-lg border border-ink/18 px-2 py-1 ${FOCUS}`} />
                    to
                    <input type="time" aria-label={`${label} closes`} value={days[k].close ?? ''} onChange={e => setDay(k, { close: e.target.value })} className={`rounded-lg border border-ink/18 px-2 py-1 ${FOCUS}`} />
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <h3 className="font-display mb-2 mt-5 font-semibold">Holidays and closed days</h3>
      <ul className="mb-3 space-y-1 text-sm">
        {holidays.length === 0 && <li className="text-ink/55">None added.</li>}
        {holidays.map(h => (
          <li key={h.date} className="flex items-center justify-between rounded-md bg-mist px-3 py-1.5">
            <span><b>{new Date(`${h.date}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}</b> · {h.label}</span>
            <button onClick={() => setHolidays(holidays.filter(x => x.date !== h.date))} className={`text-xs font-semibold text-danger-strong ${FOCUS}`}>Remove</button>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-sm font-semibold">Date<input type="date" value={hDate} onChange={e => setHDate(e.target.value)} className={`mt-1 block rounded-lg border border-ink/18 px-2 py-1.5 ${FOCUS}`} /></label>
        <label className="flex-1 text-sm font-semibold">Label<input value={hLabel} maxLength={80} onChange={e => setHLabel(e.target.value)} placeholder="For example: Onam" className={`mt-1 block w-full rounded-lg border border-ink/18 px-2 py-1.5 ${FOCUS}`} /></label>
        <button disabled={!hDate || !hLabel.trim() || holidays.some(h => h.date === hDate)}
          onClick={() => { setHolidays([...holidays, { date: hDate, label: hLabel.trim() }].sort((a, b) => a.date.localeCompare(b.date))); setHDate(''); setHLabel(''); }}
          className={`rounded-lg border border-ink/18 px-3 py-1.5 text-sm font-semibold hover:bg-mist disabled:opacity-40 ${FOCUS}`}>Add</button>
      </div>
    </Panel>
  );
}

function TaxForm({ s, onSaved }: { s: AllSettings; onSaved: (x: AllSettings) => void }) {
  const [tax, setTax] = useState(s.tax);
  const [inv, setInv] = useState(s.invoice);
  const t = useSave(onSaved);
  const i = useSave(onSaved);
  return (
    <div className="space-y-5">
      <Panel title="Tax and GST" text="Prices in GROZIA include GST. Each bill keeps the GST rate and tax of every line as sold, so saving here never changes an existing invoice."
        footer={<>{t.feedback}<button onClick={() => t.save('tax', { gst_registered: tax.gst_registered, default_gst_rate: tax.default_gst_rate, show_tax_breakup: tax.show_tax_breakup })} disabled={t.busy} className={PRIMARY_BTN}><Save size={16} /> Save tax settings</button></>}>
        <div className="space-y-4 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={tax.gst_registered} onChange={e => setTax({ ...tax, gst_registered: e.target.checked })} className="h-4 w-4 accent-ink" /> The business is GST-registered</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={tax.show_tax_breakup} onChange={e => setTax({ ...tax, show_tax_breakup: e.target.checked })} className="h-4 w-4 accent-ink" /> Print the GST breakup (CGST / SGST by rate) on receipts and invoices</label>
          <div className="max-w-xs">
            <label htmlFor="t-rate" className="mb-1 block font-semibold">GST slab suggested for new products</label>
            <select id="t-rate" value={tax.default_gst_rate ?? ''} onChange={e => setTax({ ...tax, default_gst_rate: e.target.value === '' ? null : Number(e.target.value) })} className={INPUT}>
              <option value="">No suggestion</option>{[0, 0.25, 3, 5, 12, 18, 28].map(r => <option key={r} value={r}>{r}%</option>)}
            </select>
          </div>
          <p className="rounded-md bg-mist px-3 py-2 text-ink/70">Pricing: <b>GST-inclusive</b> (fixed: the till and every saved bill work this way).</p>
        </div>
      </Panel>
      <Panel title="Invoices and receipts" text={`Bill numbers: ${s.invoice.number_format}. They cannot be edited, so numbers are never duplicated.`}
        footer={<>{i.feedback}<button onClick={() => i.save('invoice', { footer: inv.footer, terms: inv.terms })} disabled={i.busy} className={PRIMARY_BTN}><Save size={16} /> Save invoice text</button></>}>
        <div className="space-y-4">
          <Input id="i-footer" label="Receipt footer" value={inv.footer} onChange={v => setInv({ ...inv, footer: v })} maxLength={160} />
          <div>
            <label htmlFor="i-terms" className="mb-1 block text-sm font-semibold">Terms and conditions</label>
            <textarea id="i-terms" rows={3} maxLength={600} value={inv.terms} onChange={e => setInv({ ...inv, terms: e.target.value })} className={INPUT} placeholder="For example: Unopened items can be returned within 7 days with the bill." />
          </div>
        </div>
      </Panel>
    </div>
  );
}

function PaymentsForm({ s, onSaved }: { s: AllSettings; onSaved: (x: AllSettings) => void }) {
  const [p, setP] = useState({ cash: s.payments.cash, upi: s.payments.upi, card: s.payments.card, split: s.payments.split });
  const { busy, save, feedback } = useSave(onSaved);
  return (
    <Panel title="Payment methods" text="What the till offers. The server refuses a turned-off method at checkout."
      footer={<>{feedback}<button onClick={() => save('payments', p)} disabled={busy} className={PRIMARY_BTN}><Save size={16} /> Save payment methods</button></>}>
      <div className="grid gap-3 sm:grid-cols-2">
        {([['cash', 'Cash'], ['upi', 'UPI'], ['card', 'Card'], ['split', 'Split payment (two or more methods on one bill)']] as const).map(([k, label]) => (
          <label key={k} className="flex items-center gap-2 rounded-lg border border-ink/15 px-3 py-2.5 text-sm">
            <input type="checkbox" checked={p[k]} onChange={e => setP({ ...p, [k]: e.target.checked })} className="h-4 w-4 accent-ink" /> {label}
          </label>
        ))}
      </div>
      <p className="mt-4 rounded-md bg-warn-soft px-3 py-2 text-sm text-warn-strong">No payment gateway is connected. Card and UPI payments are confirmed by the cashier on the card machine or UPI app and recorded with their reference.</p>
    </Panel>
  );
}

function Permissions() {
  const [r, setR] = useState<{ roles: { role: string; default_pages: string[] }[]; pages: string[]; owner_only: string[] } | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { getJSON<typeof r>('/api/staff/roles').then(x => x && setR(x)).catch(e => setError(e.message)); }, []);
  if (error) return <ErrorBox message={error} />;
  if (!r) return <Skeleton rows={2} h="h-24" />;
  return (
    <section className={CARD}>
      <div className="border-b border-ink/10 px-6 py-4">
        <h2 className="font-display text-lg font-semibold">Role permissions</h2>
        <p className="mt-0.5 text-sm text-ink/60">The usual pages of each role (a new account starts with these). Change one person’s pages in <Link href="/staff" className="font-semibold underline">Staff Management</Link>. The server checks every request.</p>
      </div>
      <div className="overflow-x-auto px-6 py-4">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead><tr className="text-xs text-ink/55"><th className="py-2 font-medium">Page</th>{r.roles.map(x => <th key={x.role} className="py-2 text-center font-medium">{x.role}</th>)}</tr></thead>
          <tbody>
            {r.pages.map(p => (
              <tr key={p} className="border-t border-ink/8">
                <td className="py-2 font-medium">{PAGE_LABEL[p] ?? p}</td>
                {r.roles.map(x => <td key={x.role} className="py-2 text-center">{x.default_pages.includes(p) ? <span aria-label="Yes" className="font-bold text-success">✓</span> : <span aria-label="No" className="text-ink/30">—</span>}</td>)}
              </tr>
            ))}
            <tr className="border-t border-ink/8 bg-mist">
              <td className="py-2 font-medium">{r.owner_only.join(', ')}</td>
              {r.roles.map(x => <td key={x.role} className="py-2 text-center">{x.role === 'Owner' ? <span className="font-bold text-success">✓ always</span> : <span className="text-ink/45">never</span>}</td>)}
            </tr>
          </tbody>
        </table>
        <p className="mt-3 text-xs text-ink/55">Fixed safeguards: cashiers never approve their own returns, change stock, or set credit limits; return approvals are for the Owner and Store Manager; at least one active Owner always remains.</p>
      </div>
    </section>
  );
}
