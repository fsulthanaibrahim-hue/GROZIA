'use client';

import { useEffect, useState } from 'react';
import { KeyRound, Plus, Search, ShieldCheck, UserCheck, UserCog, UserX } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { send } from '@/lib/accounts';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { useCurrentUser } from '@/lib/user-context';
import { PAGE_LABEL, ROLES, StaffDetail, StaffMember, StaffRole, actionLabel, passwordProblem } from '@/lib/staff';
import { FOCUS, INPUT, Modal, PRIMARY_BTN, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { EmptyState, PageHeader } from '@/components/ui';
import { Pagination } from '@/components/pagination';
import { Notice, useNotice } from '@/components/notice';

type Paged = { active_by_role: Record<string, number> };
type Dialog = { kind: 'add' } | { kind: 'edit' | 'reset' | 'deactivate' | 'view'; member: StaffMember } | null;

/** Staff Management (Owner only; the API refuses everyone else). */
export default function StaffPage() {
  const me = useCurrentUser();
  const { notice, show } = useNotice();
  const [search, setSearch] = useState('');
  const [role, setRole] = useState('');
  const [status, setStatus] = useState<'all' | 'active' | 'inactive'>('all');
  const [dialog, setDialog] = useState<Dialog>(null);
  const term = useDebounced(search.trim(), 250);
  const list = usePagedList<StaffMember, Paged>(`${term}|${role}|${status}`, (page, size) =>
    `/api/staff?${new URLSearchParams({ search: term, status, page: String(page), page_size: String(size), ...(role ? { role } : {}) })}`);
  const rows = list.items;
  const counts = list.data?.active_by_role ?? {};

  const activate = async (m: StaffMember) => {
    if (!window.confirm(`Activate ${m.email}? They will be able to sign in again.`)) return;
    const r = await send(`/api/staff/${m.id}/activate`, 'POST', {});
    if (r.ok) { show('success', `${m.email} can sign in again.`); list.reload(); } else show('error', r.error);
  };
  const done = (msg: string) => { setDialog(null); show('success', msg); list.reload(); };

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-6 text-[#17261F] sm:px-8 sm:py-8">
      <div className="mx-auto max-w-6xl">
        <PageHeader icon={UserCog} title="Staff Management"
          description="Accounts, roles and page access. Accounts are deactivated, never deleted, so their history stays linked. Every change is recorded in the Audit Logs."
          actions={<button onClick={() => setDialog({ kind: 'add' })} className={PRIMARY_BTN}><Plus size={18} /> Add staff member</button>} />
        <Notice notice={notice} />

        <dl className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          {ROLES.map(r => (
            <div key={r} className={`${CARD} px-4 py-3`}>
              <dt className="text-xs font-medium text-[#17261F]/60">Active {r === 'Store Manager' ? 'managers' : `${r.toLowerCase()}s`}</dt>
              <dd className="font-display text-2xl font-extrabold tabular-nums">{counts[r] ?? 0}</dd>
            </div>
          ))}
        </dl>

        <div className={`${CARD} overflow-hidden`}>
          <div className="flex flex-wrap items-end gap-3 border-b border-[#17261F]/10 p-4">
            <label className="flex min-w-[220px] flex-1 items-center gap-2 rounded-lg border border-[#17261F]/20 px-3 py-2 focus-within:ring-2 focus-within:ring-[#F2B705]">
              <Search size={17} className="text-[#17261F]/45" />
              <span className="sr-only">Search staff</span>
              <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Name or email" className="w-full bg-transparent outline-none" />
            </label>
            <label className="text-sm font-semibold text-[#17261F]/70">Role
              <select value={role} onChange={e => setRole(e.target.value)} className={`mt-1 block rounded-md border border-[#17261F]/20 bg-white px-2.5 py-2 ${FOCUS}`}>
                <option value="">All roles</option>{ROLES.map(r => <option key={r}>{r}</option>)}
              </select>
            </label>
            <label className="text-sm font-semibold text-[#17261F]/70">Status
              <select value={status} onChange={e => setStatus(e.target.value as typeof status)} className={`mt-1 block rounded-md border border-[#17261F]/20 bg-white px-2.5 py-2 ${FOCUS}`}>
                <option value="all">All</option><option value="active">Active</option><option value="inactive">Deactivated</option>
              </select>
            </label>
          </div>
          {list.error ? <div className="p-4"><ErrorBox message={list.error} onRetry={list.reload} /></div>
            : rows === null ? <div className="p-4"><Skeleton rows={4} h="h-12" /></div>
            : rows.length === 0 ? <EmptyState icon={UserCog} title="No staff match these filters" />
            : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[820px] text-left text-sm">
                  <thead className="bg-[#F6F9F4] text-xs uppercase tracking-wide text-[#17261F]/55">
                    <tr><th className="px-4 py-2.5 font-semibold">Staff member</th><th className="px-4 py-2.5 font-semibold">Role</th>
                      <th className="px-4 py-2.5 font-semibold">Pages</th><th className="px-4 py-2.5 font-semibold">Last sign-in</th>
                      <th className="px-4 py-2.5 text-right font-semibold">Actions</th></tr>
                  </thead>
                  <tbody>
                    {rows.map(m => {
                      const self = m.email === me?.email;
                      return (
                        <tr key={m.id} className={`border-t border-[#17261F]/8 align-top ${m.is_active ? '' : 'bg-[#F6F6F4] text-[#17261F]/60'}`}>
                          <td className="px-4 py-3">
                            <button onClick={() => setDialog({ kind: 'view', member: m })} className={`text-left font-semibold underline-offset-2 hover:underline ${FOCUS}`}>
                              {m.full_name || m.email}
                            </button>
                            {self && <span className="ml-1.5 text-xs text-[#17261F]/55">(you)</span>}
                            <p className="text-xs text-[#17261F]/55">{m.email}</p>
                            {!m.is_active && <p className="mt-0.5 text-xs text-[#B42318]">Deactivated{m.deactivation_reason ? `: ${m.deactivation_reason}` : ''}</p>}
                          </td>
                          <td className="px-4 py-3">{m.role}</td>
                          <td className="px-4 py-3 text-xs">{m.pages.map(p => PAGE_LABEL[p] ?? p).join(', ') || '—'}</td>
                          <td className="px-4 py-3 text-xs tabular-nums">{m.last_login_at ? dateTime(m.last_login_at) : 'Never'}</td>
                          <td className="px-4 py-3">
                            <div className="flex flex-wrap justify-end gap-1.5">
                              <button onClick={() => setDialog({ kind: 'edit', member: m })} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}>Edit</button>
                              <button onClick={() => setDialog({ kind: 'reset', member: m })} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><KeyRound size={13} /> Password</button>
                              {m.is_active ? (
                                <button disabled={self} title={self ? 'You cannot deactivate your own account' : undefined} onClick={() => setDialog({ kind: 'deactivate', member: m })}
                                  className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs text-[#B42318]`}><UserX size={13} /> Deactivate</button>
                              ) : (
                                <button onClick={() => activate(m)} className={`${SECONDARY_BTN} px-2.5 py-1.5 text-xs`}><UserCheck size={13} /> Activate</button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Staff" />}
        </div>
        <p className="mt-3 flex items-center gap-1.5 text-xs text-[#17261F]/55"><ShieldCheck size={14} /> Staff Management, Audit Logs and business settings are always Owner-only, whatever pages are ticked. At least one active Owner always remains.</p>
      </div>

      {dialog?.kind === 'add' && <AddStaff onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.kind === 'edit' && <EditStaff member={dialog.member} self={dialog.member.email === me?.email} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.kind === 'reset' && <ResetPassword member={dialog.member} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.kind === 'deactivate' && <Deactivate member={dialog.member} onClose={() => setDialog(null)} onDone={done} />}
      {dialog?.kind === 'view' && <Activity member={dialog.member} onClose={() => setDialog(null)} />}
    </div>
  );
}

function Field({ id, label, error, children, hint }: { id: string; label: string; error?: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">{label}</label>
      {children}
      {hint && !error && <p className="mt-1 text-xs text-[#17261F]/55">{hint}</p>}
      {error && <p id={`${id}-err`} role="alert" className="mt-1 text-xs font-medium text-[#9E2414]">{error}</p>}
    </div>
  );
}

function PageTicks({ pages, value, onChange }: { pages: string[]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <fieldset>
      <legend className="mb-1 text-sm font-semibold">Pages they can open</legend>
      <div className="flex flex-wrap gap-2">
        {pages.map(p => {
          const on = value.includes(p);
          return (
            <label key={p} className={`flex cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-sm has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-[#F2B705] ${on ? 'border-[#17261F] bg-[#17261F] text-[#EAEFE7]' : 'border-[#17261F]/20 hover:bg-[#F6F9F4]'}`}>
              <input type="checkbox" className="sr-only" checked={on} onChange={() => onChange(on ? value.filter(x => x !== p) : [...value, p].sort())} />
              {PAGE_LABEL[p] ?? p}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

function useRoles() {
  const [roles, setRoles] = useState<{ roles: { role: StaffRole; default_pages: string[] }[]; pages: string[] } | null>(null);
  useEffect(() => { getJSON<typeof roles>('/api/staff/roles').then(r => r && setRoles(r)).catch(() => {}); }, []);
  return roles;
}

function AddStaff({ onClose, onDone }: { onClose: () => void; onDone: (m: string) => void }) {
  const roles = useRoles();
  const [f, setF] = useState({ full_name: '', email: '', role: 'Cashier' as StaffRole, password: '' });
  const [pages, setPages] = useState<string[] | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const shownPages = pages ?? roles?.roles.find(r => r.role === f.role)?.default_pages ?? [];
  const submit = async () => {
    const e: Record<string, string> = {};
    if (!f.full_name.trim()) e.full_name = 'Enter their name.';
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email.trim())) e.email = 'Enter a valid email address.';
    const pw = passwordProblem(f.password, f.email);
    if (pw) e.password = pw;
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    setError('');
    const r = await send<StaffMember>('/api/staff', 'POST', { ...f, email: f.email.trim(), pages: shownPages });
    setBusy(false);
    if (r.ok) onDone(`${r.data.email} added as ${r.data.role}. Give them the password privately; they can sign in now.`); else setError(r.error);
  };
  return (
    <Modal title="Add staff member" size="lg" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Adding…' : 'Add staff member'}</button></>}>
      <div className="grid gap-4 px-6 py-5 sm:grid-cols-2">
        <Field id="s-name" label="Full name" error={errors.full_name}>
          <input id="s-name" value={f.full_name} maxLength={120} onChange={e => setF({ ...f, full_name: e.target.value })} className={INPUT} />
        </Field>
        <Field id="s-email" label="Email (sign-in)" error={errors.email}>
          <input id="s-email" type="email" autoComplete="off" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} className={INPUT} />
        </Field>
        <Field id="s-role" label="Role">
          <select id="s-role" value={f.role} onChange={e => { setF({ ...f, role: e.target.value as StaffRole }); setPages(null); }} className={INPUT}>
            {ROLES.map(r => <option key={r}>{r}</option>)}
          </select>
        </Field>
        <Field id="s-pw" label="Starting password" error={errors.password} hint="At least 8 characters with letters and numbers. Share it privately.">
          <input id="s-pw" type="password" autoComplete="new-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} className={INPUT} />
        </Field>
        <div className="sm:col-span-2">{roles && <PageTicks pages={roles.pages} value={shownPages} onChange={setPages} />}</div>
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 sm:col-span-2">{error}</p>}
      </div>
    </Modal>
  );
}

function EditStaff({ member, self, onClose, onDone }: { member: StaffMember; self: boolean; onClose: () => void; onDone: (m: string) => void }) {
  const roles = useRoles();
  const [name, setName] = useState(member.full_name ?? '');
  const [role, setRole] = useState<StaffRole>(member.role);
  const [pages, setPages] = useState<string[]>(member.pages);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const roleChanged = role !== member.role;
  const save = async () => {
    setBusy(true);
    setError('');
    const body: Record<string, string> = {};
    if (name.trim() !== (member.full_name ?? '')) body.full_name = name;
    if (roleChanged) body.role = role;
    if (Object.keys(body).length) {
      const r = await send(`/api/staff/${member.id}`, 'PATCH', body);
      if (!r.ok) { setBusy(false); setError(r.error); return; }
    }
    if (!roleChanged && JSON.stringify(pages) !== JSON.stringify(member.pages)) {  // a new role starts with its own pages
      const r = await send(`/api/users/${member.id}/pages`, 'PUT', { pages });
      if (!r.ok) { setBusy(false); setError(r.error); return; }
    }
    setBusy(false);
    onDone(`${member.email} updated.${roleChanged ? ' They need to sign in again with the new role.' : ''}`);
  };
  return (
    <Modal title={`Edit ${member.full_name || member.email}`} size="lg" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={save} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : 'Save changes'}</button></>}>
      <div className="grid gap-4 px-6 py-5 sm:grid-cols-2">
        <Field id="e-name" label="Full name"><input id="e-name" value={name} maxLength={120} onChange={e => setName(e.target.value)} className={INPUT} /></Field>
        <Field id="e-role" label="Role" hint={self ? 'You cannot change your own role.' : roleChanged ? 'Changing the role signs them out and gives them that role’s usual pages.' : undefined}>
          <select id="e-role" value={role} disabled={self} onChange={e => setRole(e.target.value as StaffRole)} className={INPUT}>
            {ROLES.map(r => <option key={r}>{r}</option>)}
          </select>
        </Field>
        <p className="text-xs text-[#17261F]/55 sm:col-span-2">Sign-in email: <b>{member.email}</b> (it is on their bills and history, so it cannot change once the account has been used).</p>
        {!roleChanged && roles && <div className="sm:col-span-2"><PageTicks pages={roles.pages} value={pages} onChange={setPages} /></div>}
        {error && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800 sm:col-span-2">{error}</p>}
      </div>
    </Modal>
  );
}

function ResetPassword({ member, onClose, onDone }: { member: StaffMember; onClose: () => void; onDone: (m: string) => void }) {
  const [pw, setPw] = useState('');
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    const p = passwordProblem(pw, member.email);
    setProblem(p);
    if (p) return;
    setBusy(true);
    const r = await send<{ message: string }>(`/api/staff/${member.id}/reset-password`, 'POST', { new_password: pw });
    setBusy(false);
    if (r.ok) onDone(r.data.message); else setProblem(r.error);
  };
  return (
    <Modal title="Reset password" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Cancel</button>
      <button onClick={submit} disabled={busy} className={`flex-1 ${PRIMARY_BTN}`}>{busy ? 'Saving…' : 'Set new password'}</button></>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p>New password for <b>{member.email}</b>. Their open sessions are signed out; give them the new password privately.</p>
        <Field id="r-pw" label="New password" error={problem}>
          <input id="r-pw" type="password" autoComplete="new-password" autoFocus value={pw} onChange={e => setPw(e.target.value)} className={INPUT} />
        </Field>
      </div>
    </Modal>
  );
}

function Deactivate({ member, onClose, onDone }: { member: StaffMember; onClose: () => void; onDone: (m: string) => void }) {
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async () => {
    setBusy(true);
    const r = await send(`/api/staff/${member.id}/deactivate`, 'POST', { reason: reason.trim() });
    setBusy(false);
    if (r.ok) onDone(`${member.email} is deactivated and signed out.`); else setError(r.error);
  };
  return (
    <Modal title="Deactivate account?" onClose={onClose} footer={<>
      <button onClick={onClose} className={`flex-1 ${SECONDARY_BTN}`}>Keep active</button>
      <button onClick={submit} disabled={busy || reason.trim().length < 3}
        className={`flex flex-1 items-center justify-center gap-2 rounded-md bg-[#B42318] px-4 py-2.5 font-semibold text-white hover:bg-[#8F1C13] disabled:opacity-50 ${FOCUS}`}>
        {busy ? 'Deactivating…' : 'Deactivate'}</button></>}>
      <div className="space-y-3 px-6 py-5 text-sm">
        <p><b>{member.email}</b> ({member.role}) will be signed out and unable to sign in. Their bills and history stay. You can activate them again later.</p>
        <Field id="d-reason" label="Reason" error={error}>
          <input id="d-reason" autoFocus value={reason} maxLength={300} onChange={e => setReason(e.target.value)} placeholder="For example: left the job" className={INPUT} />
        </Field>
      </div>
    </Modal>
  );
}

function Activity({ member, onClose }: { member: StaffMember; onClose: () => void }) {
  const [d, setD] = useState<StaffDetail | null>(null);
  const [error, setError] = useState('');
  useEffect(() => { getJSON<StaffDetail>(`/api/staff/${member.id}`).then(x => x && setD(x)).catch(e => setError(e.message)); }, [member.id]);
  const list = (rows: StaffDetail['activity'], empty: string) => rows.length === 0 ? <p className="text-sm text-[#17261F]/55">{empty}</p> : (
    <ul className="divide-y divide-[#17261F]/8 rounded-lg border border-[#17261F]/10 text-sm">
      {rows.map(a => (
        <li key={a.id} className="px-3 py-2">
          <p className="font-semibold">{actionLabel(a.action)} <span className="font-normal text-[#17261F]/55">· {a.at ? dateTime(a.at) : ''}{a.by !== member.email ? ` · by ${a.by}` : ''}</span></p>
          {(a.details || a.reason) && <p className="text-xs text-[#17261F]/65">{a.details}{a.reason ? ` · ${a.reason}` : ''}</p>}
        </li>
      ))}
    </ul>
  );
  return (
    <Modal title={member.full_name || member.email} size="lg" onClose={onClose}>
      <div className="space-y-5 px-6 py-5">
        {error && <ErrorBox message={error} />}
        {!d ? <Skeleton rows={3} h="h-10" /> : (
          <>
            <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
              {[['Role', d.role], ['Status', d.is_active ? 'Active' : 'Deactivated'], ['Bills made', String(d.bills)], ['Shifts', String(d.shifts)],
                ['Email', d.email], ['Added', d.created_at ? dateTime(d.created_at) : 'Before records'], ['Last sign-in', d.last_login_at ? dateTime(d.last_login_at) : 'Never']].map(([k, v]) => (
                <div key={k}><dt className="text-xs text-[#17261F]/55">{k}</dt><dd className="break-words font-semibold">{v}</dd></div>
              ))}
            </dl>
            <section><h3 className="mb-2 font-display font-semibold">Changes to this account</h3>{list(d.account_changes, 'No changes recorded.')}</section>
            <section><h3 className="mb-2 font-display font-semibold">Recent activity</h3>{list(d.activity, 'No activity recorded yet.')}</section>
          </>
        )}
      </div>
    </Modal>
  );
}

