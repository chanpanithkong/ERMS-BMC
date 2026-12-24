"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, Download, FileBarChart, Play } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { choices, CURRENCIES, METHODS, type Payer, TenantPicker } from "@/components/finance";
import { DataTable, FilterBar, Notice, type Option, StatusBadge, Tabs, useData } from "@/components/form";
import { useProperties } from "@/components/pickers";
import { type Bi, type ReportColumn, type ReportRow, ReportTable, type ReportTotal } from "@/components/report";
import { Button, Input, PageHeader, Section, Select } from "@/components/ui";
import { apiSend, downloadFile, errorText, exportFile } from "@/lib/api";
import { fmtDate, fmtDateTime, today } from "@/lib/format";

interface Entry { code: string; name_en: string; name_km: string; group: string; filters: string[]; period: "month" | "ahead" | "day"; formats: string[] }
interface Result { code: string; name: Bi; company: Bi; currency: string; period: [string, string] | null; as_of: string | null; year: number | null; period_status: string | null; generated_at: string; generated_by: string; columns: ReportColumn[]; rows: ReportRow[]; totals: ReportTotal[]; notes: Bi[]; row_count: number; truncated: boolean }
interface MadeFile { id: string; report_code: string; file_name: string; status: string; row_count: number | null; created_at: string }
interface Named { id: string; code: string; name_en: string; name_km: string | null }
type Filters = Record<string, string>;

const GROUPS: [string, string][] = [["PORTFOLIO", "Properties and units"], ["TENANTS", "Tenants and agreements"], ["RENT", "Rental income"], ["DEPOSITS", "Deposits"], ["UTILITIES", "Utilities"], ["EXPENSES", "Expenses"], ["FINANCE", "Finance and control"]];
const STATUS: Record<string, Option[]> = { "RPT-02": choices("AVAILABLE", "RESERVED", "OCCUPIED", "UNDER_MAINTENANCE", "UNAVAILABLE", "RETIRED"), "RPT-09": choices("ACTIVE", "INACTIVE", "FLAGGED"), "RPT-27": choices("PENDING", "APPROVED", "PAID", "REJECTED") };

const shift = (day: string, days: number) => { const d = new Date(`${day}T12:00:00Z`); d.setUTCDate(d.getUTCDate() + days); return d.toISOString().slice(0, 10); };
const monthEnd = (day: string) => { const [y, m] = day.split("-").map(Number); return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10); };
function defaults(r: Entry): Filters {
  const now = today();
  if (!r.filters.includes("period") || r.filters.includes("year")) return {};
  return r.period === "ahead" ? { date_from: now, date_to: shift(now, 30) } : r.period === "day" ? { date_from: now, date_to: now } : { date_from: `${now.slice(0, 8)}01`, date_to: monthEnd(now) };
}

function One({ label, children }: { label: string; children: React.ReactNode }) {
  const { tr } = useAuth();
  return <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr(label)}{children}</label>;
}

function Run({ r, start }: { r: Entry; start: Filters }) {
  const { tr, ts, pick, lang, activeBranchId } = useAuth();
  const router = useRouter();
  const has = (k: string) => r.filters.includes(k);
  const [f, setF] = useState<Filters>({ ...defaults(r), ...start });
  const [tenant, setTenant] = useState<Payer | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const properties = useProperties();
  const types = useData<Named[]>(has("unit_type") ? "/unit-types" : null);
  const cats = useData<Named[]>(has("category") && r.code === "RPT-35" ? "/expense-categories" : null);
  const accounts = useData<Named[]>(has("account") ? "/accounting/accounts" : null);
  const utilities = useData<Named[]>(has("utility") ? "/utilities/types" : null);
  const set = (k: string, v: string) => setF((old) => ({ ...old, [k]: v }));
  const body = useMemo(() => Object.fromEntries(Object.entries({ ...f, tenant_id: tenant?.id ?? f.tenant_id, branch_id: f.property_id ? "" : activeBranchId ?? "" }).filter(([, v]) => v)), [f, tenant, activeBranchId]);

  const run = useCallback(async (what: object) => {
    setBusy(true); setError(""); setNote("");
    try { setResult(await apiSend<Result>("POST", `/reports/${r.code}`, what)); } catch (e) { setResult(null); setError(errorText(e)); }
    setBusy(false);
  }, [r.code]);
  // Opened with everything it needs: show it at once. Later changes wait for the button.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (r.code !== "RPT-15" || body.tenant_id) void run(body); }, [run]);

  const save = async (format: string) => {
    setBusy(true); setError(""); setNote("");
    try { if (!(await exportFile(`/reports/${r.code}/export`, { ...body, format, language: lang.toUpperCase() }, `${r.code}-${today()}.${format.toLowerCase()}`))) setNote("The file is large and is being made. You get a notification when it is ready."); } catch (e) { setError(errorText(e)); }
    setBusy(false);
  };
  const pickOne = (key: string, label: string, options: Option[]) => <One label={label}><Select aria-label={tr(label)} value={f[key] ?? ""} onChange={(e) => set(key, e.target.value)}><option value="">All</option>{options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select></One>;
  const named = (rows: Named[] | null) => (rows ?? []).map((x) => ({ value: x.id, label: `${x.code} · ${pick(x.name_en, x.name_km)}` }));
  const input = (key: string, label: string, type = "date") => <One label={label}><Input type={type === "date" ? "date" : "text"} inputMode={type === "date" ? undefined : "decimal"} aria-label={tr(label)} value={f[key] ?? ""} onChange={(e) => set(key, e.target.value)} /></One>;

  return <div className="space-y-5">
    <PageHeader title={pick(r.name_en, r.name_km)} subtitle={r.code} icon={FileBarChart} action={<Button variant="outline" onClick={() => router.push("/reports")}><ArrowLeft className="size-4" /> {tr("All reports")}</Button>} />
    <Section title="Filters" actions={<div className="flex flex-wrap gap-2"><Button size="sm" disabled={busy} onClick={() => void run(body)}><Play className="size-3.5" /> {tr("Show")}</Button>{r.formats.map((x) => <Button key={x} size="sm" variant="outline" disabled={busy} onClick={() => void save(x)}><Download className="size-3.5" /> {x}</Button>)}</div>}>
      <FilterBar>
        {has("year") && input("year", "Year", "number")}{has("period") && <>{input("date_from", "From")}{input("date_to", "To")}</>}{has("as_of") && input("as_of", "As at")}{has("days") && input("days", r.code === "RPT-29" ? "At least days since the end" : "Days ahead", "number")}
        {(has("property") || properties.rows.length > 1) && !["RPT-45", "RPT-46", "RPT-41", "RPT-48"].includes(r.code) && pickOne("property_id", "Property", properties.options)}
        {has("unit_type") && pickOne("unit_type_id", "Unit type", named(types.data))}{cats.data && pickOne("category_id", "Category", named(cats.data))}{has("account") && pickOne("account_id", "Account", named(accounts.data))}{has("utility") && pickOne("utility_id", "Utility", named(utilities.data))}
        {has("status") && pickOne("status", "Status", STATUS[r.code] ?? [])}{has("method") && pickOne("method", "Method", METHODS)}{has("price") && input("max_price", "Highest price", "number")}{has("size") && input("min_size", "Smallest size in m²", "number")}
        <One label="Show in currency"><Select aria-label={tr("Show in currency")} value={f.currency ?? ""} onChange={(e) => set("currency", e.target.value)}><option value="">As recorded</option>{CURRENCIES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select></One>
      </FilterBar>
      {has("tenant") && !(f.tenant_id && !tenant) && <div className="max-w-md"><TenantPicker value={tenant} onChange={setTenant} path={r.code === "RPT-11" ? "/tenants" : undefined} /></div>}
    </Section>
    <Notice>{error}</Notice>{note && <Notice tone="success">{tr(note)}</Notice>}
    {busy && !result && <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading...")}</p>}
    {result && <Section title={pick(result.name.en, result.name.km)}>
      <p className="mb-3 text-xs text-muted-foreground khmer-safe">{[pick(result.company.en, result.company.km), result.period && `${fmtDate(result.period[0])} - ${fmtDate(result.period[1])}`, result.as_of && `${tr("As at")} ${fmtDate(result.as_of)}`, result.year, result.currency, result.period_status && `${tr("Accounting period")}: ${ts(result.period_status)}`, `${fmtDateTime(result.generated_at)}, ${result.generated_by}`].filter(Boolean).join(" · ")}</p>
      {result.truncated && <div className="mb-3"><Notice tone="warning">{tr("Only the first {n} of {total} rows are shown. The file has all of them.", { n: result.rows.length, total: result.row_count })}</Notice></div>}
      <ReportTable columns={result.columns} rows={result.rows} totals={result.totals} currency={result.currency} />
      <ul className="mt-4 space-y-1 text-xs text-muted-foreground khmer-safe">{result.notes.map((n) => <li key={n.en}>{pick(n.en, n.km)}</li>)}</ul>
    </Section>}
  </div>;
}

function Files() {
  const { tr } = useAuth();
  const list = useData<MadeFile[]>("/reports/files");
  const [error, setError] = useState("");
  return <Section title="Large files" description="Files that were made in the background. They are kept for 7 days."><Notice>{list.error || error}</Notice>
    <DataTable<MadeFile> rows={list.data} columns={[{ label: "File", cell: (f) => f.file_name }, { label: "Rows", align: "right", cell: (f) => f.row_count }, { label: "Made", cell: (f) => fmtDateTime(f.created_at) }, { label: "Status", cell: (f) => <StatusBadge status={f.status} /> },
      { label: "Actions", align: "right", cell: (f) => f.status === "READY" && <Button size="sm" variant="outline" onClick={() => downloadFile(`/reports/files/${f.id}`, f.file_name).catch((e) => setError(errorText(e)))}><Download className="size-3.5" /> {tr("Download")}</Button> }]} /></Section>;
}

function Catalogue({ rows, first }: { rows: Entry[]; first: string }) {
  const { tr, pick, can } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState(first);
  const [q, setQ] = useState("");
  const hit = (r: Entry) => `${r.code} ${r.name_en} ${r.name_km}`.toLowerCase().includes(q.toLowerCase());
  return <div className="space-y-5">
    <PageHeader title="Reports" subtitle="Every report states where its figures come from" icon={FileBarChart} />
    {can("reports", "export") && <Tabs value={tab} onChange={setTab} tabs={[{ key: "reports", label: "Reports" }, { key: "files", label: "Large files" }]} />}
    {tab === "files" ? <Files /> : <>
      <div className="max-w-md"><Input aria-label={tr("Search")} placeholder="Search a report..." value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">{GROUPS.map(([key, name]) => { const mine = rows.filter((r) => r.group === key && hit(r)); return !!mine.length && <Section key={key} title={name}><ul className="divide-y divide-border">{mine.map((r) => <li key={r.code}><button type="button" onClick={() => router.push(`/reports?code=${r.code}`)} className="flex w-full cursor-pointer items-center gap-3 px-1 py-2 text-left text-sm hover:bg-muted khmer-safe"><span className="w-14 font-mono text-xs text-muted-foreground">{r.code}</span>{pick(r.name_en, r.name_km)}</button></li>)}</ul></Section>; })}</div>
    </>}
  </div>;
}

function Reports() {
  const params = useSearchParams();
  const { data, error } = useData<Entry[]>("/reports");
  const { tr } = useAuth();
  if (error || !data) return error ? <Notice>{error}</Notice> : null;
  const code = params.get("code");
  if (!code) return <Catalogue rows={data} first={params.get("tab") ?? "reports"} />;
  const r = data.find((x) => x.code === code);
  const { code: _, ...start } = Object.fromEntries(params);
  return r ? <Run key={params.toString()} r={r} start={start} /> : <Notice>{tr("You do not have access to this report")}</Notice>;
}

export default function ReportsPage() {
  return <Suspense fallback={null}><Reports /></Suspense>;
}
