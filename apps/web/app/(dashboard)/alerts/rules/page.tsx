'use client';

import { useCallback, useEffect, useState } from 'react';
import { Lock, Pencil, Plus, Trash2 } from 'lucide-react';
import { dateTime, errorMessage, getJSON, inr } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { usePagedList } from '@/lib/pagination';
import { Pagination } from '@/components/pagination';
import { useCurrentUser } from '@/lib/user-context';
import { AlertRule, PRIORITY, Priority, REASONS } from '@/lib/returns';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { Notice, useNotice } from '@/components/notice';
import { PriorityBadge } from '@/components/returns';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';

type Trigger = { event: string; label: string; alert_type: string; conditions: Record<string, string>; roles?: string[] | null };
const ROLES = ['Owner', 'Store Manager', 'Accountant', 'Cashier'] as const;

export default function AlertRulesPage() {
  const isOwner = useCurrentUser()?.role === 'Owner';
  const { notice, show } = useNotice();
  const [triggers, setTriggers] = useState<Trigger[]>([]);
  const [error, setError] = useState('');
  const [editing, setEditing] = useState<AlertRule | 'new' | null>(null);
  const [deleting, setDeleting] = useState<AlertRule | null>(null);

  const list = usePagedList<AlertRule>('', (page, size) => `/api/alert-rules?page=${page}&page_size=${size}`);
  const rules = list.items;
  const { reload } = list;
  const load = useCallback(async () => {
    reload();
    try {
      const t = await getJSON<Trigger[]>('/api/alert-rules/triggers');
      if (t) setTriggers(t);
      setError('');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load rules.');
    }
  }, [reload]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- loading server data into state
    load();
  }, [load]);

  const toggle = async (r: AlertRule) => {
    const res = await send(`/api/alert-rules/${r.id}`, 'PUT', { ...ruleBody(r), is_active: !r.is_active });
    if (res.ok) { show('success', `“${r.name}” turned ${r.is_active ? 'off' : 'on'}.`); load(); } else show('error', res.error);
  };

  const remove = async (r: AlertRule) => {
    const res = await fetch(`/api/alert-rules/${r.id}`, { method: 'DELETE', credentials: 'include' });
    setDeleting(null);
    if (res.ok) { show('success', `“${r.name}” deleted.`); load(); } else show('error', await errorMessage(res, 'Could not delete the rule.'));
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="max-w-2xl text-sm text-ink/65">
          Rules decide which events raise an alert, how urgent it is and who receives it. If several rules match one event,
          a single alert is raised with the highest priority, sent to everyone they name.
          {!isOwner && ' Only the Owner can change rules.'}
        </p>
        {isOwner && <button onClick={() => setEditing('new')} className={PRIMARY_BTN}><Plus size={18} /> New rule</button>}
      </div>
      <Notice notice={notice} />
      {(error || list.error) && <ErrorBox message={error || list.error} onRetry={load} />}
      {rules === null ? <Skeleton rows={2} /> : (
        <ul className="space-y-3">
          {rules.map(r => (
            <li key={r.id} className={`${CARD} p-5 ${r.is_active ? '' : 'opacity-70'}`}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="font-display flex flex-wrap items-center gap-2 text-lg font-semibold">
                    {r.name}
                    {r.is_system && <span className="inline-flex items-center gap-1 rounded bg-ink/8 px-2 py-0.5 text-xs font-semibold text-ink/70"><Lock size={12} /> Default</span>}
                    <PriorityBadge priority={r.priority} />
                  </h3>
                  {r.description && <p className="mt-1 text-sm text-ink/70">{r.description}</p>}
                </div>
                {isOwner ? (
                  <div className="flex items-center gap-2">
                    <label className="flex items-center gap-2 text-sm font-semibold">
                      <input type="checkbox" role="switch" checked={r.is_active} onChange={() => toggle(r)} className="h-4 w-4 accent-ink" />
                      {r.is_active ? 'Active' : 'Off'}
                    </label>
                    <button onClick={() => setEditing(r)} aria-label={`Edit ${r.name}`} className={`rounded-md p-2 hover:bg-ink/5 ${FOCUS}`}><Pencil size={16} /></button>
                    {!r.is_system && r.alerts_raised === 0 && (
                      <button onClick={() => setDeleting(r)} aria-label={`Delete ${r.name}`} className={`rounded-md p-2 text-danger-strong hover:bg-danger/5 ${FOCUS}`}><Trash2 size={16} /></button>
                    )}
                  </div>
                ) : <span className="text-sm font-semibold">{r.is_active ? 'Active' : 'Off'}</span>}
              </div>
              <dl className="mt-3 grid gap-x-6 gap-y-1.5 text-sm sm:grid-cols-2 lg:grid-cols-3">
                <Item k="Trigger event" v={r.trigger_label} />
                <Item k="Alert type" v={r.alert_type === 'return_request' ? 'Product return' : r.alert_type} />
                <Item k="Recipients" v={r.recipient_roles.join(', ')} />
                <Item k="Conditions" v={conditionText(r)} />
                <Item k="Alerts raised" v={r.alerts_raised} />
                <Item k="Created / updated" v={`${dateTime(r.created_at)}${r.updated_at ? ` · ${dateTime(r.updated_at)}` : ''}`} />
              </dl>
            </li>
          ))}
        </ul>
      )}
      {list.data && list.data.total > 0 && (
        <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Rules" />
      )}

      {editing && <RuleModal rule={editing === 'new' ? null : editing} triggers={triggers} onClose={() => setEditing(null)}
        onSaved={(m) => { setEditing(null); show('success', m); load(); }} />}
      {deleting && (
        <Modal title="Delete this rule?" onClose={() => setDeleting(null)}
          footer={<>
            <button onClick={() => setDeleting(null)} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
            <button onClick={() => remove(deleting)} className={`flex-1 ${PRIMARY_BTN} bg-danger-fill text-white hover:bg-danger-hover`}>Delete</button>
          </>}>
          <p className="px-6 py-5 text-sm">“{deleting.name}” has never raised an alert. Deleting it cannot be undone.</p>
        </Modal>
      )}
    </div>
  );
}

function Item({ k, v }: { k: string; v: React.ReactNode }) {
  return <div><dt className="text-xs text-ink/55">{k}</dt><dd className="font-medium">{v}</dd></div>;
}

function conditionText(r: AlertRule) {
  const c = r.conditions ?? {};
  const parts: string[] = [];
  if (c.min_refund_amount) parts.push(`refund ≥ ${inr(c.min_refund_amount)}`);
  if (c.reasons?.length) parts.push(`reason is ${c.reasons.map(x => REASONS[x] ?? x).join(' / ')}`);
  return parts.length ? parts.join(' and ') : 'Every request';
}

const ruleBody = (r: AlertRule) => ({
  name: r.name, description: r.description, trigger_event: r.trigger_event, priority: r.priority,
  recipient_roles: r.recipient_roles, conditions: r.conditions ?? {}, is_active: r.is_active,
});

function RuleModal({ rule, triggers, onClose, onSaved }: { rule: AlertRule | null; triggers: Trigger[]; onClose: () => void; onSaved: (m: string) => void }) {
  const [name, setName] = useState(rule?.name ?? '');
  const [description, setDescription] = useState(rule?.description ?? '');
  const [trigger, setTrigger] = useState(rule?.trigger_event ?? triggers[0]?.event ?? '');
  const [priority, setPriority] = useState<Priority>(rule?.priority ?? 'normal');
  const [roles, setRoles] = useState<string[]>(rule?.recipient_roles ?? ['Store Manager', 'Owner']);
  const [minAmount, setMinAmount] = useState(rule?.conditions?.min_refund_amount ? String(rule.conditions.min_refund_amount) : '');
  const [reasons, setReasons] = useState<string[]>(rule?.conditions?.reasons ?? []);
  const [active, setActive] = useState(rule?.is_active ?? true);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const t = triggers.find(x => x.event === trigger);

  const save = async () => {
    if (name.trim().length < 3) return setError('Give the rule a name (at least 3 characters).');
    if (roles.length === 0) return setError('Choose at least one recipient role.');
    const amt = minAmount.trim() ? Number(minAmount) : null;
    if (amt !== null && (!Number.isFinite(amt) || amt < 0)) return setError('Minimum refund must be a positive amount.');
    const conditions: Record<string, unknown> = {};
    if (t?.conditions.min_refund_amount && amt) conditions.min_refund_amount = amt;
    if (t?.conditions.reasons && reasons.length) conditions.reasons = reasons;
    setBusy(true);
    const body = { name: name.trim(), description: description.trim() || null, trigger_event: trigger, priority, recipient_roles: roles, conditions, is_active: active };
    const res = rule ? await send(`/api/alert-rules/${rule.id}`, 'PUT', body) : await send('/api/alert-rules', 'POST', body);
    setBusy(false);
    if (res.ok) onSaved(rule ? 'Rule saved.' : 'Rule created.'); else setError(res.error);
  };

  const toggleIn = (list: string[], v: string) => (list.includes(v) ? list.filter(x => x !== v) : [...list, v]);

  return (
    <Modal title={rule ? 'Edit alert rule' : 'New alert rule'} size="lg" onClose={() => !busy && onClose()}
      footer={<>
        <button onClick={onClose} disabled={busy} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
        <button onClick={save} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : 'Save rule'}</button>
      </>}>
      <div className="grid gap-4 px-6 py-5 text-sm sm:grid-cols-2">
        <label className="font-semibold sm:col-span-2">Name<input value={name} maxLength={120} onChange={e => setName(e.target.value)} className={`mt-1.5 ${INPUT}`} /></label>
        <label className="font-semibold sm:col-span-2">Description<textarea rows={2} maxLength={500} value={description} onChange={e => setDescription(e.target.value)} className={`mt-1.5 ${INPUT}`} /></label>
        <label className="font-semibold">Trigger event
          <select value={trigger} disabled={rule?.is_system} onChange={e => setTrigger(e.target.value)} className={`mt-1.5 ${INPUT}`}>
            {triggers.map(x => <option key={x.event} value={x.event}>{x.label}</option>)}
          </select>
          {rule?.is_system && <span className="mt-1 block text-xs font-normal text-ink/55">The default rule&rsquo;s trigger is fixed.</span>}
        </label>
        <label className="font-semibold">Priority
          <select value={priority} onChange={e => setPriority(e.target.value as Priority)} className={`mt-1.5 ${INPUT}`}>
            {Object.entries(PRIORITY).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}
          </select>
        </label>
        <fieldset className="sm:col-span-2">
          <legend className="mb-1.5 font-semibold">Recipients</legend>
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {ROLES.filter(r => !t?.roles || t.roles.includes(r)).map(r => (
              <label key={r} className="flex items-center gap-2">
                <input type="checkbox" checked={roles.includes(r)} onChange={() => setRoles(toggleIn(roles, r))} className="h-4 w-4 accent-ink" /> {r}
              </label>
            ))}
          </div>
          <p className="mt-1 text-xs text-ink/55">Only roles that can act on this alert are offered (the Owner and Store Manager approve returns). Deactivated users,
            users without the Alerts page and the cashier who raised it are never recipients.</p>
        </fieldset>
        {t?.conditions.min_refund_amount && (
          <label className="font-semibold">Only when refund is at least (₹)
            <input inputMode="decimal" value={minAmount} placeholder="Any amount" onChange={e => setMinAmount(e.target.value.replace(/[^\d.]/g, ''))} className={`mt-1.5 ${INPUT} tabular-nums`} />
          </label>
        )}
        {t?.conditions.reasons && (
          <fieldset className="sm:col-span-2">
            <legend className="mb-1.5 font-semibold">Only for these reasons <span className="font-normal text-ink/55">(none ticked = any reason)</span></legend>
            <div className="flex flex-wrap gap-x-5 gap-y-2">
              {Object.entries(REASONS).map(([k, v]) => (
                <label key={k} className="flex items-center gap-2">
                  <input type="checkbox" checked={reasons.includes(k)} onChange={() => setReasons(toggleIn(reasons, k))} className="h-4 w-4 accent-ink" /> {v}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <label className="flex items-center gap-2 font-semibold sm:col-span-2">
          <input type="checkbox" checked={active} onChange={e => setActive(e.target.checked)} className="h-4 w-4 accent-ink" /> Rule is active
        </label>
        {error && <p role="alert" className="text-danger-ink sm:col-span-2">{error}</p>}
      </div>
    </Modal>
  );
}
