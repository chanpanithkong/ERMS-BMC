"use client";

// Building blocks shared by every page: config-driven form dialog, tables, tabs, server-side lists.
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Badge, Button, Card, cn, Input, Modal, PaginationBar, Select, Th, usePagination } from "@/components/ui";
import { ApiError, apiFetch, apiFetchPage, errorText, query, type FieldIssue, type PageMeta } from "@/lib/api";

// ------------------------------------------------------------------ small pieces
export function Notice({ tone = "danger", children }: { tone?: "danger" | "success" | "warning"; children: React.ReactNode }) {
  if (!children) return null;
  const tones = { danger: "border-danger/25 bg-danger-soft text-danger", success: "border-success/25 bg-success-soft text-success", warning: "border-warning/30 bg-warning-soft text-warning" };
  return <div role={tone === "danger" ? "alert" : "status"} className={cn("rounded-lg border px-3.5 py-2.5 text-sm khmer-safe", tones[tone])}>{children}</div>;
}

export function StatusBadge({ status }: { status: string }) {
  const tone = { SUBMITTED: "blue", BOOKED: "blue", CHECKED_OUT: "amber", RETURNED: "emerald", INVITED: "blue", QUEUED: "amber", SENT: "blue", DELIVERED: "emerald", REVIEW: "amber", UNDER_REVIEW: "amber", ASSIGNED: "blue", AWAITING_PARTS: "amber", VERIFIED: "emerald", OFFERED: "blue", ACCEPTED: "emerald", DECLINED: "rose", CONVERTED: "emerald", URGENT: "rose", HIGH: "amber", NORMAL: "slate", LOW: "slate", VALID: "emerald", ALLOCATED: "emerald", BILLED: "emerald", AVAILABLE: "emerald", COMPLETED: "emerald", EXECUTED: "emerald", GOOD: "emerald", OCCUPIED: "blue", RESERVED: "blue", SCHEDULED: "blue", IN_PROGRESS: "blue", PENDING_APPROVAL: "amber", AWAITING_SIGNATURE: "amber", UNDER_MAINTENANCE: "amber", FAIR: "amber", DAMAGED: "rose", MISSING: "rose", CANCELLED: "rose", ACTIVE: "emerald", APPROVED: "emerald", CLEAN: "emerald", RESOLVED: "emerald", PROSPECT: "blue", CONFIDENTIAL: "blue", PENDING: "amber", OPEN: "amber", DRAFT: "amber", ROUTED: "amber", NOT_SCANNED: "amber", FLAGGED: "rose", REJECTED: "rose", RESTRICTED: "rose", DENIED: "rose",
    READY: "emerald", WORKING: "blue", PREPARED: "blue", PAID: "emerald", ISSUED: "blue", PARTIALLY_PAID: "amber", OVERDUE: "rose", REVERSED: "rose", HELD: "emerald", PARTIALLY_HELD: "amber", IN_SETTLEMENT: "blue", DISPUTED: "rose", APPLIED: "emerald", POSTED: "emerald", REVIEWED: "emerald", COMMITTED: "emerald", PARTIAL: "amber" } as const;
  const { ts } = useAuth();
  return <Badge dot tone={tone[status as keyof typeof tone] ?? "slate"}><span>{ts(status)}</span></Badge>;
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { key: T; label: string }[]; value: T; onChange: (t: T) => void }) {
  const { tr } = useAuth();
  return (
    <div role="tablist" className="flex flex-wrap gap-1 border-b border-border">
      {tabs.map((t) => (
        <button key={t.key} type="button" role="tab" aria-selected={value === t.key} onClick={() => onChange(t.key)}
          className={cn("-mb-px cursor-pointer border-b-2 px-3 py-2 text-sm font-medium transition-colors khmer-safe", value === t.key ? "border-primary text-primary" : "border-transparent text-muted-foreground hover:text-foreground")}>
          {tr(t.label)}
        </button>
      ))}
    </div>
  );
}

export function Details({ items }: { items: [label: string, value: React.ReactNode][] }) {
  const { tr } = useAuth();
  return (
    <dl className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,11rem),1fr))] gap-x-6 gap-y-3">
      {items.map(([label, value]) => (
        <div key={label} className="min-w-0">
          <dt className="text-xs text-muted-foreground khmer-safe">{tr(label)}</dt>
          <dd className="mt-0.5 text-sm break-words khmer-safe">{value === null || value === undefined || value === "" ? "—" : value}</dd>
        </div>
      ))}
    </dl>
  );
}

export interface AddressPart { house_no?: string | null; street?: string | null; village?: string | null; commune?: string | null; district?: string | null; province?: string | null }
export interface Address { en: AddressPart; km: AddressPart; postcode?: string | null }
const ADDRESS_PARTS: [keyof AddressPart, string][] = [
  ["house_no", "House no."], ["street", "Street"], ["village", "Village"], ["commune", "Commune / Sangkat"], ["district", "District / Khan"], ["province", "Province / City"],
];

export function useAddressText() {
  const { lang } = useAuth();
  return useCallback((a?: Partial<Address> | null) => {
    const text = (p?: AddressPart) => ADDRESS_PARTS.map(([k]) => p?.[k]).filter(Boolean).join(", ");
    const main = lang === "km" ? text(a?.km) || text(a?.en) : text(a?.en) || text(a?.km);
    return [main, a?.postcode].filter(Boolean).join(" ") || "—";
  }, [lang]);
}

// ------------------------------------------------------------------ data
/** Loads once and on reload(). */
export function useData<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!path) return;
    let live = true;
    apiFetch<T>(path).then((d) => { if (live) { setData(d); setError(""); } }).catch((e) => { if (live) setError(errorText(e)); });
    return () => { live = false; };
  }, [path, tick]);
  return { data, error, reload: useCallback(() => setTick((t) => t + 1), []) };
}

/** Server-side paging, sorting and filters. */
export function useServerList<T>(path: string, filters: Record<string, string | boolean | null | undefined>, defaultSize = 25) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(defaultSize);
  const [sort, setSort] = useState("");
  const [rows, setRows] = useState<T[] | null>(null);
  const [total, setTotal] = useState(0);
  const [meta, setMeta] = useState<PageMeta | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  const key = query(filters);
  const [seen, setSeen] = useState(key);
  if (seen !== key) { setSeen(key); setPage(1); } // new filters start at the first page
  useEffect(() => {
    let live = true;
    const timer = setTimeout(() => {
      apiFetchPage<T>(`${path}${query({ ...Object.fromEntries(new URLSearchParams(key)), sort, page, page_size: pageSize })}`)
        .then((r) => { if (live) { setRows(r.data); setTotal(r.meta.total); setMeta(r.meta); setError(""); } })
        .catch((e) => { if (live) { setRows([]); setError(errorText(e)); } });
    }, 200); // also debounces typing
    return () => { live = false; clearTimeout(timer); };
  }, [path, key, sort, page, pageSize, tick]);
  const sortKey = sort.replace("-", "") || null;
  return {
    rows, meta, error, total, page, setPage, pageSize, setPageSize, sortKey, sortDir: (sort.startsWith("-") ? "desc" : "asc") as "asc" | "desc",
    toggleSort: (k: string) => { setPage(1); setSort((s) => (s === k ? `-${k}` : s === `-${k}` ? "" : k)); },
    totalPages: Math.max(1, Math.ceil(total / pageSize)), reload: useCallback(() => setTick((t) => t + 1), []),
  };
}

export interface Column<T> { label: string; cell: (r: T) => React.ReactNode; sort?: string; align?: "right" }
type Server = Omit<ReturnType<typeof useServerList>, "rows">;

/** Pass `server` (from useServerList) for server paging; without it the rows are paged and sorted here. */
export function DataTable<T extends { id?: string }>({ columns, rows, server, onRow, size = 10 }: { columns: Column<T>[]; rows: T[] | null; server?: Server; onRow?: (r: T) => void; size?: number }) {
  const { t } = useAuth();
  const local = usePagination(rows ?? [], size);
  const p = server ? { ...server, totalItems: server.total } : local;
  const shown = server ? rows ?? [] : local.pagedItems;
  return (
    <div>
      {server?.error && <div className="mb-3"><Notice>{server.error}</Notice></div>}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="border-b border-border text-xs font-semibold text-muted-foreground uppercase">
              {columns.map((c, i) => <Th key={i} sortKey={c.sort} pager={p} align={c.align}>{c.label}</Th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {shown.map((r, i) => (
              <tr key={r.id ?? i} onClick={onRow && (() => onRow(r))} className={cn("hover:bg-muted/40", onRow && "cursor-pointer")}>
                {columns.map((c, j) => <td key={j} className={cn("px-2 py-2.5 khmer-safe", c.align === "right" && "text-right")}>{c.cell(r)}</td>)}
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={columns.length} className="py-10 text-center text-muted-foreground khmer-safe">{rows === null ? t.common.loading : t.common.empty}</td></tr>}
          </tbody>
        </table>
      </div>
      {(server || (rows?.length ?? 0) > size) && (
        <PaginationBar page={p.page} totalPages={p.totalPages} totalItems={p.totalItems} pageSize={p.pageSize} onPageChange={p.setPage} onPageSizeChange={p.setPageSize} />
      )}
    </div>
  );
}

// ------------------------------------------------------------------ form dialog
export interface Option { value: string; label: string }
export interface Field {
  key: string;
  label: string;
  type?: "text" | "email" | "password" | "number" | "date" | "datetime-local" | "select" | "textarea" | "checkbox" | "address" | "file" | "list";
  options?: Option[] | ((v: Values) => Option[]);
  required?: boolean;
  placeholder?: string;
  hint?: string;
  wide?: boolean;
  disabled?: boolean;
  /** Show only while this returns true; a hidden field is not sent. */
  when?: (v: Values) => boolean;
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type Values = Record<string, any>;
interface Match { tenant_id: string | null; tenant_code: string | null; name_en: string | null; name_km: string | null; status: string | null; in_scope: boolean; reasons: string[] }

const label = "text-xs font-medium text-muted-foreground khmer-safe";

function AddressInput({ value, onChange }: { value?: Address; onChange: (a: Address) => void }) {
  const { tr } = useAuth();
  const [side, setSide] = useState<"en" | "km">("en");
  const a: Address = { en: value?.en ?? {}, km: value?.km ?? {}, postcode: value?.postcode ?? null };
  return (
    <div className="mt-1 rounded-lg border border-border p-3">
      <div className="mb-2 flex gap-1">
        {(["en", "km"] as const).map((s) => <Button key={s} type="button" size="sm" variant={side === s ? "primary" : "outline"} onClick={() => setSide(s)}>{s === "en" ? "English" : "ខ្មែរ"}</Button>)}
      </div>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
        {ADDRESS_PARTS.map(([k, l]) => (
          <label key={k} className={label}>{tr(l)}
            <Input value={a[side][k] ?? ""} onChange={(e) => onChange({ ...a, [side]: { ...a[side], [k]: e.target.value || null } })} />
          </label>
        ))}
        <label className={label}>{tr("Postcode")}<Input value={a.postcode ?? ""} onChange={(e) => onChange({ ...a, postcode: e.target.value || null })} /></label>
      </div>
    </div>
  );
}

export function FieldInput({ f, value, onChange, values = {} }: { f: Field; value: Values[string]; onChange: (v: unknown) => void; values?: Values }) {
  const { tr } = useAuth();
  if (f.type === "select") {
    return (
      <Select aria-label={tr(f.label)} value={value ?? ""} disabled={f.disabled} required={f.required} onChange={(e) => onChange(e.target.value)}>
        {(!f.required || !value) && <option value="">{f.required ? "Select..." : "—"}</option>}
        {(typeof f.options === "function" ? f.options(values) : f.options)?.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </Select>
    );
  }
  if (f.type === "textarea") {
    return <textarea rows={4} aria-label={tr(f.label)} required={f.required} disabled={f.disabled} value={value ?? ""} onChange={(e) => onChange(e.target.value)} className="w-full rounded-lg border border-input bg-card px-3 py-2 text-sm text-foreground shadow-sm focus-visible:border-ring focus-visible:outline-none khmer-safe" />;
  }
  if (f.type === "address") return <AddressInput value={value} onChange={onChange} />;
  if (f.type === "file") return <Input type="file" aria-label={tr(f.label)} required={f.required} accept=".pdf,.jpg,.jpeg,.png,.docx,.xlsx" onChange={(e) => onChange(e.target.files?.[0] ?? null)} />;
  const number = f.type === "number";
  return (
    <Input aria-label={tr(f.label)} type={number || f.type === "list" ? "text" : f.type ?? "text"} inputMode={number ? "decimal" : undefined} pattern={number ? "-?[0-9]*[.]?[0-9]*" : undefined}
      autoComplete={f.type === "password" ? "new-password" : "off"} required={f.required} disabled={f.disabled} placeholder={f.placeholder} value={value ?? ""} onChange={(e) => onChange(e.target.value)} />
  );
}

/** Empty text becomes null, lists become arrays, hidden and disabled fields are left out. */
function clean(fields: Field[], values: Values): Values {
  const out: Values = {};
  for (const f of fields) {
    if (f.disabled || (f.when && !f.when(values))) continue;
    const v = values[f.key];
    if (f.type === "checkbox") out[f.key] = Boolean(v);
    else if (f.type === "list") out[f.key] = Array.isArray(v) ? v : String(v ?? "").split(",").map((x) => x.trim()).filter(Boolean);
    else if (f.type === "address") out[f.key] = v ?? { en: {}, km: {} };
    else out[f.key] = v === "" || v === undefined ? null : v;
  }
  return out;
}

export function FormModal({ open, onClose, title, fields, initial, onSubmit, submitLabel = "Save", danger, note, maxWidth }: {
  open: boolean; onClose: () => void; title: string; fields: Field[]; initial?: Values; onSubmit: (v: Values) => Promise<unknown>;
  submitLabel?: string; danger?: boolean; note?: React.ReactNode; maxWidth?: string;
}) {
  if (!open) return null;
  return <Modal open onClose={onClose} title={title} maxWidth={maxWidth}><FormBody {...{ fields, initial, onSubmit, onClose, submitLabel, danger, note }} /></Modal>;
}

function FormBody({ fields, initial, onSubmit, onClose, submitLabel, danger, note }: {
  fields: Field[]; initial?: Values; onSubmit: (v: Values) => Promise<unknown>; onClose: () => void; submitLabel: string; danger?: boolean; note?: React.ReactNode;
}) {
  const { tr, lang, can, pick } = useAuth();
  const [values, setValues] = useState<Values>(() => Object.fromEntries(Object.entries(initial ?? {}).map(([k, v]) => [k, Array.isArray(v) ? v.join(", ") : v])));
  const [error, setError] = useState("");
  const [issues, setIssues] = useState<FieldIssue[]>([]);
  const [matches, setMatches] = useState<Match[] | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const shown = fields.filter((f) => !f.when || f.when(values));
  const problem = useRef<HTMLDivElement | null>(null);
  useEffect(() => { if (error) problem.current?.scrollIntoView({ block: "start", behavior: "smooth" }); }, [error, matches]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    setIssues([]);
    try {
      await onSubmit({ ...clean(fields, values), ...(matches ? { confirm_duplicate: true, duplicate_reason: reason } : {}) });
      onClose();
    } catch (ex) {
      if (ex instanceof ApiError && ex.code === "POSSIBLE_DUPLICATE") setMatches((ex.details as { matches: Match[] }).matches);
      if (ex instanceof ApiError && Array.isArray(ex.details)) setIssues(ex.details);
      setError(errorText(ex));
      setBusy(false);
    }
  };
  const set = (k: string, v: unknown) => { setValues((old) => ({ ...old, [k]: v })); setMatches(null); };
  const known = new Set(shown.map((f) => f.key));

  return (
    <form onSubmit={submit} className="space-y-4">
      {note && <p className="text-sm text-muted-foreground khmer-safe">{typeof note === "string" ? tr(note) : note}</p>}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {shown.map((f) => {
          const issue = issues.find((i) => i.field === f.key || i.field.startsWith(f.key + "."));
          const wide = f.wide || f.type === "textarea" || f.type === "address";
          if (f.type === "checkbox") {
            return <label key={f.key} className="flex items-center gap-2 text-sm khmer-safe sm:col-span-2"><input type="checkbox" checked={Boolean(values[f.key])} disabled={f.disabled} onChange={(e) => set(f.key, e.target.checked)} /> {tr(f.label)}</label>;
          }
          return (
            <div key={f.key} className={cn(label, wide && "sm:col-span-2")}>
              <span>{tr(f.label)}{f.required && <span className="text-danger"> *</span>}</span>
              <FieldInput f={f} values={values} value={values[f.key]} onChange={(v) => set(f.key, v)} />
              {f.hint && <span className="mt-1 block font-normal">{tr(f.hint)}</span>}
              {issue && <span className="mt-1 block text-danger">{lang === "km" && issue.message_km ? issue.message_km : issue.message_en}</span>}
            </div>
          );
        })}
      </div>
      <div ref={problem}><Notice>{error}</Notice></div>
      {issues.filter((i) => !known.has(i.field.split(".")[0])).map((i) => <Notice key={i.field}>{i.field}: {i.message_en}</Notice>)}
      {matches && (
        <div className="space-y-3 rounded-lg border border-warning/40 bg-warning-soft/50 p-3">
          <p className="flex items-center gap-2 text-sm font-semibold khmer-safe"><AlertTriangle className="size-4 text-warning" /> {tr("Possible matches")}</p>
          <ul className="space-y-1 text-sm">
            {matches.map((m, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2 khmer-safe">
                {m.in_scope ? <a className="text-primary underline" href={`/tenants/${m.tenant_id}`} target="_blank" rel="noreferrer">{m.tenant_code} · {pick(m.name_en, m.name_km)}</a> : <span>{tr("A tenant of another branch")}</span>}
                {m.reasons.map((r) => <Badge key={r} tone="amber">{r}</Badge>)}
              </li>
            ))}
          </ul>
          {can("tenants", "approve") ? (
            <label className={label}>{tr("Reason to keep both records")}<Input required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
          ) : <p className="text-sm khmer-safe">{tr("Ask a Property Manager to confirm if this is really a different tenant.")}</p>}
        </div>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onClose}>{tr("Cancel")}</Button>
        <Button type="submit" variant={danger ? "danger" : "primary"} disabled={busy || (matches !== null && !can("tenants", "approve"))}>{tr(matches ? "Keep both and save" : submitLabel)}</Button>
      </div>
    </form>
  );
}

export const REASON: Field[] = [{ key: "reason", label: "Reason", type: "textarea", required: true }];

/** Holds which dialog is open: `const [dialog, open, close] = useDialog()`, then `open({ title, fields, onSubmit })`. */
export type DialogSpec = Omit<React.ComponentProps<typeof FormModal>, "open" | "onClose">;
export function useDialog(): [React.ReactNode, (spec: DialogSpec) => void] {
  const [spec, setSpec] = useState<DialogSpec | null>(null);
  const close = useCallback(() => setSpec(null), []);
  return [spec && <FormModal key={spec.title} open onClose={close} {...spec} />, setSpec];
}

export function FilterBar({ children }: { children: React.ReactNode }) {
  return <div className="mb-4 grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-4">{children}</div>;
}

export function ListCard({ children }: { children: React.ReactNode }) {
  return <Card className="p-4">{children}</Card>;
}

export function useOptions<T>(rows: T[] | null | undefined, value: (r: T) => string, text: (r: T) => string) {
  // The two accessors are inline functions; the rows decide when the options change.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  return useMemo(() => (rows ?? []).map((r) => ({ value: value(r), label: text(r) })), [rows]);
}
