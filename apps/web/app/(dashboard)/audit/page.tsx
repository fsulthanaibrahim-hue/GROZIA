'use client';

import { Fragment, useEffect, useState } from 'react';
import { ChevronDown, Download, ScrollText, Search } from 'lucide-react';
import { dateTime, getJSON } from '@/lib/billing';
import { download } from '@/lib/accounts';
import { useDebounced, usePagedList } from '@/lib/pagination';
import { AuditEntry, MODULE_LABEL, actionLabel } from '@/lib/staff';
import { FOCUS, SECONDARY_BTN } from '@/components/billing';
import { CARD, ErrorBox, Skeleton } from '@/components/accounts-ui';
import { EmptyState, PageHeader } from '@/components/ui';
import { Pagination } from '@/components/pagination';

type Facets = { modules: string[]; actions: string[]; users: string[]; total: number };

const show = (v: unknown) => (v === null || v === undefined ? '' : typeof v === 'string' ? v : JSON.stringify(v, null, 1));

/** Audit Logs (Owner only): every recorded action, newest first. Read-only: entries can never be changed or deleted. */
export default function AuditPage() {
  const [facets, setFacets] = useState<Facets | null>(null);
  const [user, setUser] = useState('');
  const [module, setModule] = useState('');
  const [action, setAction] = useState('');
  const [from, setFrom] = useState('');
  const [to, setTo] = useState('');
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState<number | null>(null);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');
  const term = useDebounced(search.trim(), 300);
  const badRange = !!from && !!to && from > to;
  const filters: Record<string, string> = Object.fromEntries(Object.entries({ user, module, action, date_from: from, date_to: to, search: term }).filter(([, v]) => v));
  const list = usePagedList<AuditEntry>(badRange ? 'bad' : JSON.stringify(filters), (page, size) =>
    badRange ? null : `/api/audit-logs?${new URLSearchParams({ ...filters, page: String(page), page_size: String(size) })}`, 20);

  useEffect(() => { getJSON<Facets>('/api/audit-logs/facets').then(f => f && setFacets(f)).catch(() => {}); }, []);

  const exportCsv = async () => {
    setExporting(true);
    setExportError('');
    try { await download(`/api/audit-logs/export?${new URLSearchParams(filters)}`, 'grozia-audit-log.csv'); }
    catch (e) { setExportError(e instanceof Error ? e.message : 'Could not export.'); }
    finally { setExporting(false); }
  };
  const sel = `mt-1 block w-full rounded-md border border-[#17261F]/20 bg-white px-2.5 py-2 ${FOCUS}`;

  return (
    <div className="min-h-full bg-[#EAEFE7] px-4 py-6 text-[#17261F] sm:px-8 sm:py-8">
      <div className="mx-auto max-w-6xl">
        <PageHeader icon={ScrollText} title="Audit Logs"
          description={`Who did what, recorded by the server as it happens. Entries cannot be edited or deleted by anyone.${facets ? ` ${facets.total.toLocaleString('en-IN')} entries in all.` : ''}`}
          actions={<button onClick={exportCsv} disabled={exporting || badRange} className={SECONDARY_BTN}><Download size={17} /> {exporting ? 'Exporting…' : 'Export CSV'}</button>} />
        {exportError && <div className="mb-4"><ErrorBox message={exportError} /></div>}

        <div className={`${CARD} overflow-hidden`}>
          <div className="grid gap-3 border-b border-[#17261F]/10 p-4 text-sm sm:grid-cols-3 lg:grid-cols-6">
            <label className="font-semibold text-[#17261F]/70 lg:col-span-2">Search details
              <span className="mt-1 flex items-center gap-2 rounded-md border border-[#17261F]/20 bg-white px-2.5 py-2 focus-within:ring-2 focus-within:ring-[#F2B705]">
                <Search size={15} className="text-[#17261F]/45" />
                <input type="search" value={search} onChange={e => setSearch(e.target.value)} placeholder="Bill, product, email…" className="w-full bg-transparent font-normal outline-none" />
              </span>
            </label>
            <label className="font-semibold text-[#17261F]/70">Person
              <select value={user} onChange={e => setUser(e.target.value)} className={sel}>
                <option value="">Everyone</option>{facets?.users.map(u => <option key={u}>{u}</option>)}
              </select>
            </label>
            <label className="font-semibold text-[#17261F]/70">Module
              <select value={module} onChange={e => setModule(e.target.value)} className={sel}>
                <option value="">All modules</option>{facets?.modules.map(m => <option key={m} value={m}>{MODULE_LABEL[m] ?? m}</option>)}
              </select>
            </label>
            <label className="font-semibold text-[#17261F]/70">Action
              <select value={action} onChange={e => setAction(e.target.value)} className={sel}>
                <option value="">All actions</option>{facets?.actions.map(a => <option key={a} value={a}>{actionLabel(a)}</option>)}
              </select>
            </label>
            <div className="grid grid-cols-2 gap-2">
              <label className="font-semibold text-[#17261F]/70">From<input type="date" value={from} max={to || undefined} onChange={e => setFrom(e.target.value)} className={sel} /></label>
              <label className="font-semibold text-[#17261F]/70">To<input type="date" value={to} min={from || undefined} onChange={e => setTo(e.target.value)} className={sel} /></label>
            </div>
            {badRange && <p role="alert" className="text-sm text-red-800 sm:col-span-3 lg:col-span-6">The start date is after the end date.</p>}
          </div>

          {list.error ? <div className="p-4"><ErrorBox message={list.error} onRetry={list.reload} /></div>
            : list.items === null ? <div className="p-4"><Skeleton rows={5} h="h-10" /></div>
            : list.items.length === 0 ? <EmptyState icon={ScrollText} title="No entries match these filters" />
            : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[860px] text-left text-sm">
                  <thead className="bg-[#F6F9F4] text-xs uppercase tracking-wide text-[#17261F]/55">
                    <tr><th className="px-4 py-2.5 font-semibold">When</th><th className="px-4 py-2.5 font-semibold">Who</th>
                      <th className="px-4 py-2.5 font-semibold">Module</th><th className="px-4 py-2.5 font-semibold">Action</th>
                      <th className="px-4 py-2.5 font-semibold">Details</th><th className="px-2 py-2.5"><span className="sr-only">More</span></th></tr>
                  </thead>
                  <tbody>
                    {list.items.map(a => {
                      const more = a.old !== null || a.new !== null || !!a.reason || !!a.entity_type;
                      return (
                        <Fragment key={a.id}>
                          <tr className="border-t border-[#17261F]/8 align-top">
                            <td className="whitespace-nowrap px-4 py-2.5 tabular-nums">{a.at ? dateTime(a.at) : '—'}</td>
                            <td className="px-4 py-2.5"><span className="font-semibold">{a.user}</span>{a.role && <span className="block text-xs text-[#17261F]/55">{a.role}</span>}</td>
                            <td className="px-4 py-2.5">{MODULE_LABEL[a.module] ?? a.module}</td>
                            <td className="px-4 py-2.5 font-medium">{actionLabel(a.action)}</td>
                            <td className="max-w-md px-4 py-2.5 text-[#17261F]/75"><span className="line-clamp-2 break-words">{a.details || '—'}</span></td>
                            <td className="px-2 py-2.5">
                              {more && (
                                <button onClick={() => setOpen(o => (o === a.id ? null : a.id))} aria-expanded={open === a.id} aria-label="Show the change"
                                  className={`rounded p-1 text-[#17261F]/55 hover:bg-[#EAEFE7] ${FOCUS}`}>
                                  <ChevronDown size={16} className={open === a.id ? 'rotate-180' : ''} />
                                </button>
                              )}
                            </td>
                          </tr>
                          {open === a.id && (
                            <tr className="bg-[#F6F9F4]">
                              <td colSpan={6} className="px-4 py-3 text-xs">
                                <dl className="grid gap-3 sm:grid-cols-2">
                                  {a.entity_type && <div><dt className="font-semibold">Record</dt><dd>{a.entity_type} {a.entity_id}</dd></div>}
                                  {a.reason && <div><dt className="font-semibold">Reason</dt><dd>{a.reason}</dd></div>}
                                  {a.old !== null && <div><dt className="font-semibold">Before</dt><dd><pre className="whitespace-pre-wrap break-words font-mono">{show(a.old)}</pre></dd></div>}
                                  {a.new !== null && <div><dt className="font-semibold">After</dt><dd><pre className="whitespace-pre-wrap break-words font-mono">{show(a.new)}</pre></dd></div>}
                                </dl>
                              </td>
                            </tr>
                          )}
                        </Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          {list.data && <Pagination page={list.page} pages={list.data.pages} onPage={list.setPage} busy={list.loading} label="Entries" />}
        </div>
      </div>
    </div>
  );
}
