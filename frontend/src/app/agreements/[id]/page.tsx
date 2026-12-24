"use client";

import React, { Suspense, use, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Check, Download, FileSignature, Pencil, Undo2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { BillsTable, LinesTable, useCodeText } from "@/components/agreement-parts";
import { type Agreement, type Bill, type Impact, type Line, type Options, TERM_TEXTS } from "@/components/agreement-types";
import { LeaseEndTab, UtilitiesTab } from "@/components/agreement-end";
import { DocumentsPanel } from "@/components/documents-panel";
import { DataTable, Details, type Field, Notice, REASON, StatusBadge, Tabs, useData, useDialog, useServerList, type Values } from "@/components/form";
import { Money } from "@/components/finance";
import { choices, CHARGE_FREQUENCIES, type Unit } from "@/components/unit-fields";
import { Badge, Button, cn, Modal, PageHeader, Section } from "@/components/ui";
import { apiFetch, apiSend, downloadFile, errorText } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtNumber, today } from "@/lib/format";

interface Schedule { currency: string; unit_codes: Record<string, string>; draft_lines: Line[]; preview: Bill[]; versions: { id: string; version_no: number; effective_from: string; approved_by: string | null; lines: (Line & { id: string })[] }[] }
const FLOW = ["DRAFT", "PENDING_APPROVAL", "APPROVED", "AWAITING_SIGNATURE", "SCHEDULED", "ACTIVE"];
const LANGUAGE: Field = { key: "language", label: "Language", type: "select", required: true, options: choices("EN", "KM", "BILINGUAL") };
const KINDS = ["CHARGE", "END_CHARGE", "END_DATE", "TO_MONTH_TO_MONTH", "PAYMENT_TERMS", "DEPOSIT", "LATE_FEE", "TEXTS", "ADD_UNIT", "REMOVE_UNIT"];
const filled = (v: Values, ...keys: string[]) => Object.fromEntries(keys.filter((k) => v[k] !== null && v[k] !== undefined).map((k) => [k, v[k]]));

/** The amendment form → the `changes` of the API. */
function changesOf(v: Values): Values {
  switch (v.kind) {
    case "CHARGE": return { charges: [filled(v, "unit_id", "charge_code", "amount", "frequency", "daily_rate")] };
    case "END_CHARGE": return { charges: [{ unit_id: v.unit_id, charge_code: v.charge_code, amount: null }] };
    case "END_DATE": return filled(v, "end_date");
    case "TO_MONTH_TO_MONTH": return { month_to_month: true };
    case "PAYMENT_TERMS": return filled(v, "due_day", "grace_days", "notice_days");
    case "DEPOSIT": return filled(v, "deposit_required");
    case "LATE_FEE": return { late_fee_rule: v.method ? { method: v.method, value: v.value, cap: v.cap } : null };
    case "TEXTS": return { terms: Object.fromEntries(TERM_TEXTS.map(([k]) => [k, v[k]])) };
    case "ADD_UNIT": return { add_units: [{ unit_id: v.new_unit_id }], charges: [{ unit_id: v.new_unit_id, charge_code: "RENT", amount: v.amount, frequency: v.frequency }] };
    default: return { remove_units: [v.unit_id] };
  }
}

function ScheduleTab({ id }: { id: string }) {
  const { tr } = useAuth();
  const { data: s, error } = useData<Schedule>(`/agreements/${id}/schedule`);
  if (!s) return <Notice>{error}</Notice>;
  const unitCode = (u: string | null) => (u ? s.unit_codes[u] ?? "" : tr("All units"));
  return (
    <div className="space-y-4">
      <Section title="Next 12 billing periods" description="Preview. Invoices follow with the billing module."><BillsTable bills={s.preview} unitCode={unitCode} currency={s.currency} /></Section>
      {s.versions.length === 0 && <Section title="Charges"><LinesTable lines={s.draft_lines} unitCode={unitCode} currency={s.currency} /></Section>}
      {s.versions.map((v, i) => (
        <Section key={v.id} title={tr("Schedule version {n}", { n: v.version_no })} description={`${tr("Effective from")} ${fmtDate(v.effective_from)} · ${tr("Approved by")} ${v.approved_by ?? "—"}`} actions={i === 0 && <Badge tone="emerald">Current</Badge>}>
          <LinesTable lines={v.lines} unitCode={unitCode} currency={s.currency} />
        </Section>
      ))}
    </div>
  );
}

interface Difference { id: string; charge_code: string; period_start: string; period_end: string; invoice_no: string | null; billed?: string; expected?: string; difference: string; currency: string }
/** Invoices of the agreement, and what a price change for the past still leaves open (BR-PRC-004). */
function BillingTab({ id }: { id: string }) {
  const { tr, can } = useAuth();
  const list = useServerList<{ id: string; invoice_no: string | null; invoice_type: string; status: string; due_date: string; period_start: string | null; period_end: string | null; total: string; outstanding: string; currency: string }>("/invoices", { agreement_id: id });
  const diff = useData<Difference[]>(`/agreements/${id}/billing-differences`);
  const [failure, setFailure] = useState("");
  return <div className="space-y-4">
    <Notice>{failure}</Notice>
    {!!diff.data?.length && <Section title="Billing differences" description="The price changed for periods that are already billed." actions={can("invoices", "create") && <Button size="sm" onClick={() => { setFailure(""); apiSend("POST", `/agreements/${id}/billing-differences`).then(() => { diff.reload(); list.reload(); }).catch((e) => setFailure(errorText(e))); }}>{tr("Create the correction")}</Button>}>
      <DataTable<Difference> rows={diff.data} columns={[{ label: "Invoice", cell: (d) => d.invoice_no ?? "—" }, { label: "Charge", cell: (d) => tr(d.charge_code) }, { label: "Period", cell: (d) => `${fmtDate(d.period_start)} → ${fmtDate(d.period_end)}` }, { label: "Difference", align: "right", cell: (d) => <Money v={d.difference} c={d.currency} /> }]} />
    </Section>}
    <Section title="Invoices"><DataTable rows={list.rows} server={list} columns={[
      { label: "Number", cell: (i) => <Link className="text-primary hover:underline" href={`/invoices/${i.id}`}>{i.invoice_no ?? tr("Draft")}</Link> }, { label: "Type", cell: (i) => tr(i.invoice_type) }, { label: "Period", cell: (i) => (i.period_start ? `${fmtDate(i.period_start)} → ${fmtDate(i.period_end)}` : "—") }, { label: "Due date", cell: (i) => fmtDate(i.due_date) },
      { label: "Total", align: "right", cell: (i) => <Money v={i.total} c={i.currency} /> }, { label: "Outstanding", align: "right", cell: (i) => <Money v={i.outstanding} c={i.currency} /> }, { label: "Status", cell: (i) => <StatusBadge status={i.status} /> },
    ]} /></Section>
  </div>;
}

function AgreementPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, ts, can, pick, user } = useAuth();
  const router = useRouter();
  const { data: a, error, reload } = useData<Agreement>(`/agreements/${id}`);
  const amendable = a !== null && ["SCHEDULED", "ACTIVE"].includes(a.status) && can("agreements", "update");
  const units = useData<Unit[]>(a && amendable ? `/units?property_id=${a.property_id}&page_size=200` : null);
  const options = useData<Options>(a && amendable && can("agreements", "create") ? `/agreements/options?property_id=${a.property_id}` : null);
  const [tab, setTab] = useState(useSearchParams().get("tab") ?? "overview");
  const [dialog, open] = useDialog();
  const [failure, setFailure] = useState("");
  const [msg, setMsg] = useState("");
  const [amend, setAmend] = useState<{ body: Values; impact: Impact; discount_pct: string; reasons: string[] } | null>(null);
  const [tick, setTick] = useState(0);
  const codeText = useCodeText();
  if (!a) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;

  const base = `/agreements/${id}`;
  const refresh = (text = "") => { setMsg(text); setFailure(""); setTick((n) => n + 1); reload(); };
  const run = (action: () => Promise<unknown>, text = "") => { setFailure(""); setMsg(""); action().then(() => refresh(text)).catch((e) => { setFailure(errorText(e)); reload(); }); };
  const post = (path: string, body: unknown = {}) => apiSend<Values>("POST", `${base}/${path}`, body);
  const update = can("agreements", "update");
  const approver = can("agreements", "approve");
  const c = a.current;
  const money = (x: string) => `${fmtNumber(x, 2)} ${a.currency}`;
  const own = a.unit_rows.map((u) => ({ value: u.unit_id, label: u.code }));
  const requested = (r: Values) => refresh(r.approval_request_id ? tr("The request was sent for approval.") : "");

  const decide = (approve: boolean) => open({
    title: approve ? "Approve request" : "Return for correction", submitLabel: approve ? "Approve" : "Return", danger: !approve, note: <b>{a.requests.find((r) => r.id === a.pending_request?.id)?.title}</b>, fields: [{ key: "comment", label: "Comment", type: "textarea", required: !approve }],
    onSubmit: async (v) => { const r = await post("approve", { ...v, decision: approve ? "APPROVE" : "RETURN" }); refresh(tr(r.outcome === "ROUTED" ? "The amount is above your limit. The request moved to the next approver." : "Decision saved.")); },
  });
  const sign = () => open({
    title: "Record the signature", note: "After this the terms cannot be changed, only amended.", initial: { method: "SIGNED_COPY", signed_on: today(), signatory: pick(a.tenant_en ?? "", a.tenant_km) },
    fields: [{ key: "method", label: "How it was signed", type: "select", required: true, options: choices("SIGNED_COPY", "ACKNOWLEDGEMENT") }, { key: "signed_on", label: "Signed on", type: "date", required: true }, { key: "signatory", label: "Signed by", required: true, wide: true },
      { key: "file", label: "Signed copy", type: "file", required: true, wide: true, when: (v) => v.method === "SIGNED_COPY" }],
    onSubmit: async ({ file, ...v }) => {
      let attachment: string | null = null;
      if (file) {
        const category = (await apiFetch<{ id: string; code: string }[]>("/documents/categories")).find((x) => x.code === "AGREEMENT");
        const form = new FormData();
        for (const [k, x] of Object.entries({ entity_type: "AGREEMENT", entity_id: id, category_id: category?.id ?? "", title: `${a.agreement_no} signed`, file })) form.append(k, x);
        attachment = (await apiFetch<{ id: string }>("/documents", { method: "POST", body: form })).id;
      }
      await post("sign", { ...v, attachment_id: attachment });
      refresh();
    },
  });
  const startAmend = () => {
    const is = (...kinds: string[]) => (v: Values) => kinds.includes(v.kind);
    const charges = (options.data?.charges ?? []).map((x) => ({ value: x.code, label: x.name_km ? pick(x.name_en, x.name_km) : tr(x.code) }));
    open({
      title: "New amendment", submitLabel: "Show the effect", maxWidth: "max-w-3xl",
      initial: { kind: "CHARGE", charge_code: "RENT", unit_id: own.length === 1 ? own[0].value : null, frequency: c.pricing.charges[0]?.frequency ?? "MONTHLY", effective_from: today(), end_date: c.end_date, due_day: String(c.due_day), grace_days: String(c.grace_days), notice_days: String(c.notice_days), deposit_required: c.deposit_required, ...c.late_fee_rule, ...c.terms },
      fields: [
        { key: "kind", label: "What changes", type: "select", required: true, wide: true, options: choices(...KINDS) },
        { key: "unit_id", label: "Unit", type: "select", options: own, when: is("CHARGE", "END_CHARGE", "REMOVE_UNIT") },
        { key: "new_unit_id", label: "New unit", type: "select", required: true, when: is("ADD_UNIT"), options: (units.data ?? []).filter((u) => !own.some((o) => o.value === u.id) && u.status !== "RETIRED").map((u) => ({ value: u.id, label: `${u.code} · ${fmtNumber(u.base_price, 2)} ${u.currency} · ${ts(u.status)}` })) },
        { key: "charge_code", label: "Charge", type: "select", required: true, options: charges, when: is("CHARGE", "END_CHARGE") },
        { key: "amount", label: "New amount", type: "number", required: true, when: is("CHARGE", "ADD_UNIT") },
        { key: "frequency", label: "Charged", type: "select", required: true, options: CHARGE_FREQUENCIES, when: is("CHARGE", "ADD_UNIT") },
        ...(c.proration_method === "DAILY_RATE" ? [{ key: "daily_rate", label: "Daily rate", type: "number" as const, when: is("CHARGE") }] : []),
        { key: "end_date", label: "New end date", type: "date", required: true, when: is("END_DATE") },
        { key: "due_day", label: "Due day of the month", type: "number", required: true, when: is("PAYMENT_TERMS") }, { key: "grace_days", label: "Grace period (days)", type: "number", required: true, when: is("PAYMENT_TERMS") }, { key: "notice_days", label: "Notice period (days)", type: "number", required: true, when: is("PAYMENT_TERMS") },
        { key: "deposit_required", label: "Deposit", type: "number", required: true, when: is("DEPOSIT") },
        { key: "method", label: "Late fee", type: "select", options: choices("FIXED", "PERCENT"), when: is("LATE_FEE") }, { key: "value", label: "Late fee value", type: "number", required: true, when: (v) => v.kind === "LATE_FEE" && Boolean(v.method) }, { key: "cap", label: "Late fee cap", type: "number", when: (v) => v.kind === "LATE_FEE" && Boolean(v.method) },
        ...TERM_TEXTS.map(([k, l]): Field => ({ key: k, label: l, type: "textarea", when: is("TEXTS") })),
        { key: "effective_from", label: "Effective from", type: "date", required: true },
        { key: "retroactive", label: "The change starts in the past, and this is intended", type: "checkbox", when: (v) => Boolean(v.effective_from) && v.effective_from < today() },
        ...REASON,
      ],
      onSubmit: async (v) => {
        const body = { changes: changesOf(v), effective_from: v.effective_from, reason: v.reason, retroactive: Boolean(v.retroactive) };
        const r = await apiSend<{ impact: Impact; discount_pct: string; reasons: string[] }>("POST", `${base}/amend?dry_run=true`, body);
        setAmend({ body, ...r });
      },
    });
  };

  const tabs = [{ key: "overview", label: "Overview" }, ...(can("rent_schedules") ? [{ key: "schedule", label: "Rental schedule" }] : []), { key: "versions", label: "Versions and amendments" }, ...(can("inspections") ? [{ key: "movein", label: "Move-in" }] : []),
    ...(can("invoices") ? [{ key: "billing", label: "Invoices" }] : []), ...(can("utilities") ? [{ key: "utilities", label: "Utilities" }] : []), ...(["ACTIVE", "RENEWED", "TERMINATED", "EXPIRED"].includes(a.status) ? [{ key: "end", label: "Renewal and end" }] : []), ...(can("documents") ? [{ key: "documents", label: "Documents" }] : []), { key: "history", label: "Approvals" }];
  const at = FLOW.indexOf(a.status);
  const early = ["DRAFT", "PENDING_APPROVAL"].includes(a.status);
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={a.agreement_no ?? tr("Draft agreement")} subtitle={`${pick(a.tenant_en ?? "—", a.tenant_km)} · ${a.property_code} · ${a.unit_rows.map((u) => u.code).join(", ")}`} icon={FileSignature} action={<>
        <StatusBadge status={a.status} />
        {a.pending_request?.can_decide && <><Button onClick={() => decide(true)}><Check className="size-4" /> {tr("Approve")}</Button><Button variant="outline" onClick={() => decide(false)}><Undo2 className="size-4" /> {tr(a.status === "PENDING_APPROVAL" ? "Return for correction" : "Reject")}</Button></>}
        {update && a.status === "DRAFT" && <><Button variant="outline" onClick={() => router.push(`/agreements/new?edit=${id}`)}><Pencil className="size-4" /> {tr("Edit")}</Button><Button onClick={() => open({ title: "Submit for approval", note: "The units are held from now on.", submitLabel: "Submit", fields: [{ key: "comment", label: "Comment", type: "textarea" }], onSubmit: async (v) => { await post("submit", v); refresh(); } })}>{tr("Submit for approval")}</Button></>}
        {update && ["APPROVED", "AWAITING_SIGNATURE"].includes(a.status) && <Button variant={a.status === "APPROVED" ? "primary" : "outline"} onClick={() => open({ title: "Prepare the document", submitLabel: "Prepare", note: "The PDF is stored with the documents of this agreement, ready to print and sign.", fields: [LANGUAGE], initial: { language: "BILINGUAL" }, onSubmit: async (v) => { await post("document", v); refresh(tr("The document is ready in the Documents tab.")); } })}>{tr("Prepare the document")}</Button>}
        {update && a.status === "AWAITING_SIGNATURE" && <Button onClick={sign}>{tr("Record the signature")}</Button>}
        {approver && a.status === "SCHEDULED" && <Button onClick={() => run(() => post("activate"), tr("The agreement is active."))}>{tr("Activate now")}</Button>}
        {update && ["APPROVED", "AWAITING_SIGNATURE", "SCHEDULED"].includes(a.status) && !a.pending_request && !(a.deposit_waived && a.advance_waived) && <Button variant="outline" onClick={() => open({ title: "Start without payment", note: "Ask the General Manager to let the agreement start before the money is received.", fields: [{ key: "deposit", label: "Without the deposit", type: "checkbox" }, { key: "advance", label: "Without the advance rent", type: "checkbox" }, ...REASON], onSubmit: async (v) => requested(await post("waiver", v)) })}>{tr("Start without payment")}</Button>}
        {amendable && !a.pending_request && <Button variant="outline" onClick={startAmend}>{tr("Amend")}</Button>}
        <Button variant="outline" onClick={() => open({ title: "Download as PDF", submitLabel: "Download", fields: [LANGUAGE], initial: { language: user?.preferred_lang === "km" ? "KM" : "EN" }, onSubmit: (v) => downloadFile(`${base}/document?language=${v.language}`, `${a.agreement_no ?? "agreement-draft"}-${v.language}.pdf`) })}><Download className="size-4" /> PDF</Button>
        {update && at >= 0 && a.status !== "ACTIVE" && (early || !a.pending_request) && <Button variant="outline" onClick={() => open({ title: "Cancel the agreement", danger: true, submitLabel: "Cancel the agreement", note: "The units become free again. This cannot be undone.", fields: REASON, onSubmit: async (v) => requested(await post("cancel", v)) })}>{tr("Cancel the agreement")}</Button>}
      </>} />

      {at >= 0 && <ol className="flex flex-wrap gap-2">{FLOW.map((s, i) => <li key={s} aria-current={i === at ? "step" : undefined} className={cn("rounded-full border px-3 py-1 text-xs khmer-safe", i < at ? "border-success/25 bg-success-soft text-success" : i === at ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground")}>{i + 1}. {ts(s)}</li>)}</ol>}
      <Notice>{failure}</Notice><Notice tone="success">{msg}</Notice>
      {a.activation_block && a.status === "SCHEDULED" && <Notice tone="warning">{codeText([a.activation_block])}</Notice>}
      {a.term_flag && <Notice tone="warning">{codeText([a.term_flag])}</Notice>}
      {a.pending_request && !a.pending_request.can_decide && <Notice tone="warning">{tr("Waiting for approval")}: {tr(a.pending_request.request_type)} · {a.requests.find((r) => r.id === a.pending_request!.id)?.approver_roles.map((x) => tr(x)).join(", ")}</Notice>}
      {a.status === "CANCELLED" && <Notice tone="warning">{tr("Cancelled")}: {a.cancel_reason}</Notice>}
      <Tabs tabs={tabs} value={tab} onChange={setTab} />

      {tab === "overview" && <div className="space-y-4">
        <Section title="Terms"><Details items={[
          ["Agreement type", tr(c.agreement_type)], ["Property", `${a.property_code} · ${pick(a.property_name_en, a.property_name_km)}`], ["Start date", fmtDate(c.start_date)], ["End date", c.end_date ? fmtDate(c.end_date) : tr("no fixed end")],
          ["Deposit", <>{money(c.deposit_required)}<div className="text-xs text-muted-foreground">{tr("Received")}: {money(a.deposit_received)}{a.deposit_waived && ` · ${tr("Waived")}`}</div></>],
          ["Advance rent", <>{money(c.advance_rent)}<div className="text-xs text-muted-foreground">{tr("Received")}: {money(a.advance_received)}{a.advance_waived && ` · ${tr("Waived")}`}</div></>],
          ["Due day of the month", c.due_day], ["Grace period (days)", c.grace_days], ["Notice period (days)", c.notice_days], ["Proration", tr(c.proration_method)], ["Billing periods", tr(c.billing_anchor)],
          ["Late fee", c.late_fee_rule ? `${fmtNumber(c.late_fee_rule.value, 2)}${c.late_fee_rule.method === "PERCENT" ? "%" : ` ${a.currency}`}` : tr("None")], ["Signed", c.signed_on ? `${fmtDate(c.signed_on)} · ${c.signatory}` : null], ["Prepared by", a.created_by], ["Internal notes (not printed)", a.internal_notes],
        ]} /></Section>
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
          <Section title="Tenants"><DataTable rows={a.parties} columns={[
            { label: "Tenant", cell: (p) => <Link className="text-primary hover:underline" href={`/tenants/${p.tenant_id}`}>{p.tenant_code} · {pick(p.name_en, p.name_km)}</Link> }, { label: "Role", cell: (p) => tr(p.role) }, { label: "Status", cell: (p) => <StatusBadge status={p.tenant_status ?? ""} /> },
          ]} /></Section>
          <Section title="Units"><DataTable rows={a.unit_rows} columns={[
            { label: "Code", cell: (u) => <Link className="text-primary hover:underline" href={`/units/${u.unit_id}`}>{u.code}</Link> }, { label: "Period", cell: (u) => <span className="text-xs tabular-nums">{fmtDate(u.occupancy_start)} → {u.occupancy_end ? fmtDate(u.occupancy_end) : tr("no fixed end")}</span> }, { label: "Status", cell: (u) => <StatusBadge status={u.unit_status} /> },
          ]} /></Section>
        </div>
        <Section title="Contract texts"><Details items={TERM_TEXTS.map(([k, l]): [string, React.ReactNode] => [l, c.terms[k]])} /></Section>
      </div>}
      {tab === "utilities" && <UtilitiesTab id={id} />}
      {tab === "end" && <LeaseEndTab key={a.status} a={a} onChange={reload} />}
      {tab === "schedule" && <ScheduleTab key={tick} id={id} />}
      {tab === "versions" && <div className="space-y-4">
        <Section title="Versions" description="A signed version never changes. Its fingerprint proves that.">
          <DataTable rows={a.versions} columns={[
            { label: "Version", cell: (v) => v.version_no }, { label: "Effective from", cell: (v) => fmtDate(v.effective_from) }, { label: "Status", cell: (v) => <StatusBadge status={v.version_status} /> }, { label: "Approved by", cell: (v) => v.approved_by ?? "—" },
            { label: "Signed", cell: (v) => (v.signed_on ? `${fmtDate(v.signed_on)} · ${v.signatory}` : "—") }, { label: "Template", cell: (v) => v.template_ref ?? "—" }, { label: "Fingerprint", cell: (v) => <span className="font-mono text-xs" title={v.content_hash ?? ""}>{v.content_hash?.slice(0, 12) ?? "—"}</span> },
          ]} />
        </Section>
        <Section title="Amendments"><DataTable rows={a.amendments} columns={[
          { label: "Number", cell: (m) => m.amendment_no }, { label: "Effective from", cell: (m) => fmtDate(m.effective_from) }, { label: "Reason", cell: (m) => m.reason }, { label: "Requested by", cell: (m) => m.created_by ?? "—" },
          { label: "Next 12 periods", align: "right", cell: (m) => <span className="whitespace-nowrap tabular-nums">{fmtNumber(m.impact.before_total, 2)} → {fmtNumber(m.impact.after_total, 2)}</span> }, { label: "Status", cell: (m) => <StatusBadge status={m.status} /> },
        ]} /></Section>
      </div>}
      {tab === "movein" && <Section title="Move-in" description="Each unit needs a completed inspection before it counts as occupied." actions={can("inspections", "create") && ["SCHEDULED", "ACTIVE"].includes(a.status) && <Button size="sm" onClick={() => router.push("/inspections?create=1")}>{tr("Plan a move-in")}</Button>}>
        <DataTable rows={a.inspections} columns={[
          { label: "Unit", cell: (i) => <Link className="text-primary hover:underline" href={`/inspections/${i.id}`}>{i.unit_code}</Link> }, { label: "Date", cell: (i) => fmtDate(i.scheduled_on) }, { label: "Move-in date", cell: (i) => (i.status === "COMPLETED" ? fmtDate(i.move_in_date) : "—") }, { label: "Status", cell: (i) => <StatusBadge status={i.status} /> },
        ]} />
      </Section>}
      {tab === "billing" && <BillingTab id={id} />}
      {tab === "documents" && <DocumentsPanel key={tick} entityType="AGREEMENT" entityId={id} />}
      {tab === "history" && <Section title="Approvals"><DataTable rows={a.requests} columns={[
        { label: "Request", cell: (r) => <div><div className="font-medium">{tr(r.request_type)}</div><div className="text-xs text-muted-foreground">{r.reason}</div><ul className="mt-1 space-y-0.5 text-xs text-muted-foreground">{r.history.map((h, i) => <li key={i}>{ts(h.action)} · {h.username} · {fmtDateTime(h.created_at)}{h.comment && ` · ${h.comment}`}</li>)}</ul></div> },
        { label: "Requested by", cell: (r) => r.requested_by }, { label: "Time", cell: (r) => fmtDateTime(r.created_at) }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> },
      ]} /></Section>}

      {amend && <Modal open onClose={() => setAmend(null)} title="Effect of the amendment" maxWidth="max-w-3xl"><div className="space-y-4">
        {amend.impact.retroactive && <Notice tone="warning">{tr("The change starts in the past. Later billing will need adjustments.")}</Notice>}
        {(Number(amend.discount_pct) > 0 || amend.reasons.length > 0) && <Notice tone="warning">{Number(amend.discount_pct) > 0 && <>{tr("Rent reduction")}: {fmtNumber(amend.discount_pct)}%. </>}{codeText(amend.reasons)}</Notice>}
        <DataTable rows={[...amend.impact.periods, { period_end: "", before: amend.impact.before_total, after: amend.impact.after_total }] as { id?: string; period_end: string; before: string; after: string }[]} size={13} columns={[
          { label: "Period to", cell: (p) => (p.period_end ? fmtDate(p.period_end) : <b>{tr("Total")}</b>) }, { label: "Before", align: "right", cell: (p) => <span className="tabular-nums">{money(p.before)}</span> }, { label: "After", align: "right", cell: (p) => <span className={cn("tabular-nums", p.before !== p.after && "font-semibold")}>{money(p.after)}</span> },
        ]} />
        {amend.impact.deposit_before !== amend.impact.deposit_after && <p className="text-sm khmer-safe">{tr("Deposit")}: {money(amend.impact.deposit_before)} → {money(amend.impact.deposit_after)}</p>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => setAmend(null)}>{tr("Cancel")}</Button><Button onClick={() => { const { body } = amend; setAmend(null); run(() => post("amend", body), tr("The request was sent for approval.")); }}>{tr("Send for approval")}</Button></div>
      </div></Modal>}
    </div>
  );
}

export default function Page(props: { params: Promise<{ id: string }> }) {
  return <Suspense fallback={null}><AgreementPage {...props} /></Suspense>;
}
