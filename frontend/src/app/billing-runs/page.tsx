"use client";

import React, { useState } from "react";
import Link from "next/link";
import { CalendarCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { DataTable, Notice, StatusBadge, useData, useServerList } from "@/components/form";
import { Button, Input, PageHeader, Section, Select } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDate, fmtDateTime, today } from "@/lib/format";

interface Candidate { id: string; agreement_id: string; agreement_no: string; tenant: string; currency: string; due_date: string; period_start: string; period_end: string; total: string; lines: { description: string; amount: string; prorated: boolean }[] }
interface Preview { id: string; period_start: string; candidates: Candidate[]; excluded: { agreement_no: string; code: string }[]; warnings: { agreement_no: string; code: string }[]; totals: Record<string, string>; count: number }
interface Result { created: { id: string; invoice_no: string; total: string; currency: string }[]; failed: { agreement_id: string; code: string; message: string }[] }
interface Run { id: string; period_start: string; status: string; invoice_count: number; totals: Record<string, string>; created_by_name: string; created_at: string }

export default function BillingRunPage() {
  const { tr, pick } = useAuth();
  const properties = useData<{ id: string; code: string; name_en: string; name_km: string | null; company_id: string }[]>("/properties?page_size=200");
  const history = useServerList<Run>("/billing-runs", {}, 10);
  const [month, setMonth] = useState(today().slice(0, 7));
  const [property, setProperty] = useState("");
  const [kind, setKind] = useState("RENT");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [out, setOut] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const company = (properties.data?.find((p) => p.id === property) ?? properties.data?.[0])?.company_id;
  const run = async (f: () => Promise<void>) => { setBusy(true); setError(""); try { await f(); } catch (e) { setError(errorText(e)); } setBusy(false); };
  const look = () => run(async () => { setResult(null); setOut(new Set()); setPreview(await apiSend<Preview>("POST", "/billing-runs", { period: `${month}-01`, company_id: company, property_id: property || null, kind })); });
  const commit = () => run(async () => { setResult(await apiSend<Result>("POST", `/billing-runs/${preview!.id}/commit`, { exclude_agreements: [...out] })); setPreview(null); history.reload(); });
  const chosen = preview?.candidates.filter((c) => !out.has(c.agreement_id)) ?? [];
  const totals = chosen.reduce<Record<string, number>>((t, c) => ({ ...t, [c.currency]: (t[c.currency] ?? 0) + Number(c.total) }), {});
  return (
    <div className="space-y-5">
      <PageHeader title="Billing Run" subtitle="Create the invoices of a month. Nothing is ever billed twice." icon={CalendarCheck} />
      <Section title="Step 1: Look at what will be billed">
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Month")}<Input type="month" value={month} onChange={(e) => { setMonth(e.target.value); setPreview(null); }} /></label>
          <label className="min-w-56 text-xs font-medium text-muted-foreground khmer-safe">{tr("Property")}<Select aria-label={tr("Property")} value={property} onChange={(e) => { setProperty(e.target.value); setPreview(null); }}><option value="">All properties</option>{properties.data?.map((p) => <option key={p.id} value={p.id}>{`${p.code} · ${pick(p.name_en, p.name_km)}`}</option>)}</Select></label>
          <label className="min-w-44 text-xs font-medium text-muted-foreground khmer-safe">{tr("Bill")}<Select aria-label={tr("Bill")} value={kind} onChange={(e) => { setKind(e.target.value); setPreview(null); }}><option value="RENT">Rent and utilities</option><option value="UTILITY">Only utilities</option></Select></label>
          <Button disabled={busy || !company || !month} onClick={look}>{tr("Preview")}</Button>
        </div>
      </Section>
      <Notice>{error}</Notice>
      {preview && <Section title="Step 2: Check and create" description="Untick an agreement to leave it out this time." actions={<Button disabled={busy || !chosen.length} onClick={commit}>{tr(chosen.length === 1 ? "Create 1 invoice" : "Create {n} invoices", { n: chosen.length })}</Button>}>
        <div className="mb-3 space-y-2">
          <p className="text-sm khmer-safe">{tr("Total")}: {Object.entries(totals).map(([c, v]) => <Money key={c} v={v.toFixed(2)} c={c} className="mr-4 font-semibold" />)}</p>
          {preview.warnings.map((w, i) => <Notice key={i} tone="warning">{w.agreement_no} {tr(w.code)}</Notice>)}
        </div>
        <DataTable<Candidate> rows={preview.candidates} size={25} columns={[
          { label: "Bill", cell: (c) => <input type="checkbox" aria-label={`${tr("Bill")} ${c.agreement_no}`} checked={!out.has(c.agreement_id)} onChange={(e) => { const s = new Set(out); if (e.target.checked) s.delete(c.agreement_id); else s.add(c.agreement_id); setOut(s); }} /> },
          { label: "Agreement", cell: (c) => <div className="font-medium">{c.tenant}<div className="font-mono text-xs font-normal text-muted-foreground">{c.agreement_no}</div></div> },
          { label: "Period", cell: (c) => <span className="text-xs tabular-nums">{fmtDate(c.period_start)} → {fmtDate(c.period_end)}</span> },
          { label: "Lines", cell: (c) => <ul className="text-xs">{c.lines.map((l, i) => <li key={i}>{l.description}: <Money v={l.amount} />{l.prorated && <span className="text-muted-foreground"> ({tr("part of the period")})</span>}</li>)}</ul> },
          { label: "Due date", cell: (c) => fmtDate(c.due_date) }, { label: "Total", align: "right", cell: (c) => <Money v={c.total} c={c.currency} /> },
        ]} />
        {!!preview.excluded.length && <details className="mt-3 text-sm"><summary className="cursor-pointer khmer-safe">{tr("Left out")}: {preview.excluded.length}</summary><ul className="mt-1 list-disc pl-6 text-muted-foreground">{preview.excluded.map((x, i) => <li key={i}>{x.agreement_no}: {tr(x.code)}</li>)}</ul></details>}
      </Section>}
      {result && <Section title="Result"><div className="space-y-2">
        <Notice tone="success">{tr("{n} invoices created.", { n: result.created.length })}</Notice>
        {result.failed.map((f) => <Notice key={f.agreement_id}>{f.code}: {f.message}</Notice>)}
        <DataTable rows={result.created} columns={[{ label: "Number", cell: (i) => <Link className="text-primary hover:underline" href={`/invoices/${i.id}`}>{i.invoice_no}</Link> }, { label: "Total", align: "right", cell: (i) => <Money v={i.total} c={i.currency} /> }]} />
      </div></Section>}
      <Section title="Earlier runs"><DataTable<Run> rows={history.rows} server={history} columns={[
        { label: "Month", cell: (r) => r.period_start.slice(0, 7) }, { label: "Invoices", align: "right", cell: (r) => r.invoice_count }, { label: "Total", align: "right", cell: (r) => Object.entries(r.totals).map(([c, v]) => <Money key={c} v={v} c={c} className="ml-3" />) }, { label: "User", cell: (r) => r.created_by_name }, { label: "Time", cell: (r) => fmtDateTime(r.created_at) }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> },
      ]} /></Section>
    </div>
  );
}
