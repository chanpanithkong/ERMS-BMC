"use client";

import React, { use, useState } from "react";
import Link from "next/link";
import { Eye, Flag, Pencil, Plus, Trash2, UserSquare2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { CURRENCIES, Money, PrintButton } from "@/components/finance";
import { DocumentsPanel } from "@/components/documents-panel";
import { DataTable, Details, type Field, Notice, REASON, StatusBadge, Tabs, useAddressText, useData, useDialog } from "@/components/form";
import { PortalAccess } from "@/components/portal-access";
import { ID_FIELDS, type TenantProfile, useTenantFields } from "@/components/tenant-fields";
import { Badge, Button, PageHeader, Section } from "@/components/ui";
import { apiSend, downloadFile, errorText } from "@/lib/api";
import { fmtDate, today } from "@/lib/format";

const options = (...values: string[]) => values.map((v) => ({ value: v, label: v }));
const CONTACT: Field[] = [
  { key: "contact_type", label: "Contact type", type: "select", required: true, options: options("PHONE", "EMAIL", "MESSAGING") },
  { key: "value", label: "Value", required: true },
  { key: "label", label: "Label", placeholder: "Telegram" },
  { key: "is_primary", label: "Primary contact", type: "checkbox" },
];
const ADDRESS: Field[] = [
  { key: "address_type", label: "Address type", type: "select", required: true, options: options("RESIDENTIAL", "BUSINESS", "BILLING") },
  { key: "address", label: "Address", type: "address" },
];
const RELATION: Field[] = [
  { key: "relation_type", label: "Relationship", type: "select", required: true, options: options("EMERGENCY_CONTACT", "REPRESENTATIVE", "GUARANTOR", "CO_TENANT", "OCCUPANT") },
  { key: "name", label: "Name", required: true },
  { key: "phone", label: "Phone" },
  { key: "email", label: "E-mail", type: "email" },
  { key: "details", label: "Details", type: "textarea" },
];
const NOTE: Field[] = [
  { key: "kind", label: "Kind", type: "select", required: true, options: options("NOTE", "COMPLAINT") },
  { key: "category", label: "Category", required: true },
  { key: "note_date", label: "Date", type: "date", required: true },
  { key: "body", label: "Text", type: "textarea", required: true },
];

interface Rental { id: string; agreement_no: string | null; status: string; role: string; property_code: string; units: string[]; start_date: string; end_date: string | null }

interface History {
  agreements: Rental[]; invoices: { id: string; invoice_no: string | null; invoice_type: string; status: string; issue_date: string | null; due_date: string; total: string; outstanding: string; currency: string }[];
  payments: { id: string; payment_no: string; payment_date: string; method: string; amount: string; currency: string; status: string }[]; deposits: { id: string; required: string; balance: string; currency: string; status: string }[];
}

function HistoryTab({ tenantId }: { tenantId: string }) {
  const { tr, can } = useAuth();
  const { data, error } = useData<History>(`/tenants/${tenantId}/history`);
  const [dialog, open] = useDialog();
  const money = can("invoices") || can("payments");
  return (
    <div className="space-y-4">
    {dialog}
    {money && <div className="flex flex-wrap justify-end gap-2">
      <PrintButton label="Statement of account" path={`/tenants/${tenantId}/statement`} name="statement" open={open} fields={[{ key: "format", label: "Format", type: "select", required: true, options: [{ value: "pdf", label: "PDF" }] }, { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES }, { key: "date_from", label: "From", type: "date" }, { key: "date_to", label: "To", type: "date" }]} />
      <Button variant="outline" onClick={() => downloadFile(`/tenants/${tenantId}/statement?format=xlsx`, "statement.xlsx")}>Excel</Button>
    </div>}
    <Section title="Agreements">
      <Notice>{error}</Notice>
      <DataTable<Rental> rows={data?.agreements ?? null} columns={[
        { label: "Agreement", cell: (a) => <Link className="text-primary hover:underline" href={`/agreements/${a.id}`}>{a.agreement_no ?? tr("Draft")}</Link> }, { label: "Role", cell: (a) => tr(a.role) }, { label: "Units", cell: (a) => `${a.property_code} · ${a.units.join(", ")}` },
        { label: "Period", cell: (a) => <span className="tabular-nums">{fmtDate(a.start_date)} → {a.end_date ? fmtDate(a.end_date) : tr("no fixed end")}</span> }, { label: "Status", cell: (a) => <StatusBadge status={a.status} /> },
      ]} />
    </Section>
    {can("invoices") && <Section title="Invoices"><DataTable rows={data?.invoices ?? null} columns={[
      { label: "Number", cell: (i) => <Link className="text-primary hover:underline" href={`/invoices/${i.id}`}>{i.invoice_no ?? tr("Draft")}</Link> }, { label: "Type", cell: (i) => tr(i.invoice_type) }, { label: "Due date", cell: (i) => fmtDate(i.due_date) }, { label: "Total", align: "right", cell: (i) => <Money v={i.total} c={i.currency} /> }, { label: "Outstanding", align: "right", cell: (i) => <Money v={i.outstanding} c={i.currency} /> }, { label: "Status", cell: (i) => <StatusBadge status={i.status} /> },
    ]} /></Section>}
    {can("payments") && <Section title="Payments"><DataTable rows={data?.payments ?? null} columns={[
      { label: "Number", cell: (p) => <Link className="text-primary hover:underline" href={`/payments/${p.id}`}>{p.payment_no}</Link> }, { label: "Date", cell: (p) => fmtDate(p.payment_date) }, { label: "Method", cell: (p) => tr(p.method) }, { label: "Amount", align: "right", cell: (p) => <Money v={p.amount} c={p.currency} /> }, { label: "Status", cell: (p) => <StatusBadge status={p.status} /> },
    ]} /></Section>}
    {can("deposits") && <Section title="Deposits"><DataTable rows={data?.deposits ?? null} columns={[
      { label: "Required", align: "right", cell: (d) => <Money v={d.required} c={d.currency} /> }, { label: "Held", align: "right", cell: (d) => <Money v={d.balance} c={d.currency} /> }, { label: "Status", cell: (d) => <StatusBadge status={d.status} /> }, { label: "Actions", align: "right", cell: (d) => <Link className="text-primary hover:underline khmer-safe" href={`/deposits/${d.id}`}>{tr("Open")}</Link> },
    ]} /></Section>}
    </div>
  );
}

export default function TenantPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, ts, can, pick, settings } = useAuth();
  const { data: t, error, reload } = useData<TenantProfile>(`/tenants/${id}`);
  const fields = useTenantFields(t?.tenant_type);
  const [tab, setTab] = useState("details");
  const [dialog, open] = useDialog();
  const [failure, setFailure] = useState("");
  const [numbers, setNumbers] = useState<Record<string, string>>({});
  const address = useAddressText();
  if (!t) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;

  const base = `/tenants/${id}`;
  const edit = can("tenant_details", "update");
  const run = (action: () => Promise<unknown>) => { setFailure(""); action().catch((e) => setFailure(errorText(e))); };
  const add = (title: string, path: string, f: Field[], initial = {}) => (
    <Button size="sm" onClick={() => open({ title, fields: f, initial, submitLabel: "Add", onSubmit: async (v) => { await apiSend("POST", `${base}/${path}`, v); reload(); } })}><Plus className="size-3.5" /> {tr("Add")}</Button>
  );
  const remove = (path: string, childId: string) => (
    <Button size="sm" variant="outline" tooltip={tr("Remove")} onClick={() => open({ title: "Remove this entry?", danger: true, submitLabel: "Remove", fields: [], note: "The removal is recorded in the audit log.", onSubmit: async () => { await apiSend("DELETE", `${base}/${path}/${childId}`); reload(); } })}><Trash2 className="size-3.5 text-danger" /></Button>
  );
  const status = (title: string, to: string, danger = false) => (
    <Button variant="outline" onClick={() => open({ title, danger, fields: REASON, onSubmit: async (v) => { await apiSend("POST", `${base}/status`, { ...v, to_status: to }); reload(); } })}>{to === "FLAGGED" && <Flag className="size-4 text-danger" />}{tr(title)}</Button>
  );
  const tabs = [
    { key: "details", label: "Details" },
    ...(t.contacts ? [{ key: "contacts", label: "Contacts" }, { key: "relationships", label: "Relationships" }] : []),
    ...(t.identifications ? [{ key: "identification", label: "Identification" }] : []),
    ...(can("documents") ? [{ key: "documents", label: "Documents" }] : []),
    ...(t.notes ? [{ key: "notes", label: "Notes and complaints" }] : []),
    { key: "history", label: "Rental history" },
    ...(settings?.portal_enabled && t.contacts ? [{ key: "portal", label: "Portal access" }] : []),
  ];

  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={pick(t.name_en, t.name_km)} subtitle={`${t.tenant_code} · ${t.branch_code} · ${tr(t.tenant_type)}`} icon={UserSquare2} action={<>
        <StatusBadge status={t.status} />
        {can("tenants", "update") && t.contacts && <Button variant="outline" onClick={() => open({ title: "Edit tenant", fields, initial: t, onSubmit: async (v) => { await apiSend("PATCH", base, v, t.row_version); reload(); } })}><Pencil className="size-4" /> {tr("Edit")}</Button>}
        {can("tenants", "approve") && (t.status === "FLAGGED" ? status("Remove flag", "UNFLAG") : <>
          {status("Flag tenant", "FLAGGED", true)}
          {["PROSPECT", "FORMER"].includes(t.status) && status("Deactivate", "INACTIVE", true)}
          {t.status === "INACTIVE" && status("Reactivate", "PROSPECT")}
        </>)}
      </>} />
      <Notice>{failure}</Notice>
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {tab === "details" && <Section title="Details"><Details items={[
        ["Name (EN)", t.name_en], ["Name (KM)", t.name_km],
        ...(t.tenant_type === "BUSINESS" ? [["Trading name (EN)", t.trading_name_en], ["Trading name (KM)", t.trading_name_km], ["Registration no.", t.registration_no]] as [string, React.ReactNode][] : []),
        ...(t.contacts ? [["Tax identifier", t.tax_identifier], ["Nationality", t.nationality]] as [string, React.ReactNode][] : []),
        ...(t.gender ? [["Gender", tr(t.gender)]] as [string, React.ReactNode][] : []), ...(t.date_of_birth ? [["Date of birth", fmtDate(t.date_of_birth)]] as [string, React.ReactNode][] : []),
        ["Preferred language", t.preferred_lang === "km" ? "ខ្មែរ" : "English"],
      ]} /></Section>}
      {tab === "contacts" && <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Section title="Contacts" actions={edit && add("New contact", "contacts", CONTACT, { contact_type: "PHONE" })}>
          <DataTable rows={t.contacts ?? []} columns={[
            { label: "Contact type", cell: (c) => tr(c.contact_type) },
            { label: "Value", cell: (c) => <span className="break-all">{c.value} {c.label && <span className="text-xs text-muted-foreground">({c.label})</span>} {c.is_primary && <Badge tone="emerald">Primary</Badge>}</span> },
            { label: "Actions", align: "right", cell: (c) => edit && remove("contacts", c.id) },
          ]} />
        </Section>
        <Section title="Addresses" actions={edit && add("New address", "addresses", ADDRESS)}>
          <DataTable rows={t.addresses ?? []} columns={[
            { label: "Address type", cell: (a) => tr(a.address_type) },
            { label: "Address", cell: (a) => address(a.address) },
            { label: "Actions", align: "right", cell: (a) => edit && remove("addresses", a.id) },
          ]} />
        </Section>
      </div>}
      {tab === "relationships" && <Section title="Relationships" description="Emergency contacts, representatives, guarantors, co-tenants and occupants." actions={edit && add("New relationship", "relationships", RELATION)}>
        <DataTable rows={t.relationships ?? []} columns={[
          { label: "Relationship", cell: (r) => tr(r.relation_type) }, { label: "Name", cell: (r) => r.name }, { label: "Phone", cell: (r) => r.phone ?? "—" }, { label: "E-mail", cell: (r) => r.email ?? "—" }, { label: "Details", cell: (r) => r.details ?? "—" },
          { label: "Actions", align: "right", cell: (r) => edit && remove("relationships", r.id) },
        ]} />
      </Section>}
      {tab === "identification" && <Section title="Identification" description="Numbers are encrypted. Showing a full number is recorded in the audit log." actions={can("tenant_sensitive", "update") && add("New identification", "identifications", ID_FIELDS, { issuing_country: "Cambodia" })}>
        <DataTable rows={t.identifications ?? []} columns={[
          { label: "ID type", cell: (i) => tr(i.id_type) },
          { label: "ID number", cell: (i) => <span className="font-mono">{numbers[i.id] ?? i.number_masked}</span> },
          { label: "Issuing country", cell: (i) => i.issuing_country }, { label: "Expiry date", cell: (i) => fmtDate(i.expiry_date) },
          { label: "Actions", align: "right", cell: (i) => <div className="flex justify-end gap-1">
            {!numbers[i.id] && <Button size="sm" variant="outline" tooltip={tr("Show full number")} onClick={() => run(async () => { const r = await apiSend<{ id_number: string }>("POST", `${base}/identifications/${i.id}/reveal`); setNumbers((n) => ({ ...n, [i.id]: r.id_number })); })}><Eye className="size-3.5" /></Button>}
            {can("tenant_sensitive", "update") && remove("identifications", i.id)}
          </div> },
        ]} />
      </Section>}
      {tab === "documents" && <DocumentsPanel entityType="TENANT" entityId={id} />}
      {tab === "notes" && <Section title="Notes and complaints" description="Visible to authorised staff only." actions={can("tenant_notes", "create") && add("New note", "notes", NOTE, { kind: "NOTE", note_date: today() })}>
        <DataTable rows={t.notes ?? []} columns={[
          { label: "Date", cell: (n) => fmtDate(n.note_date) }, { label: "Kind", cell: (n) => tr(n.kind) }, { label: "Category", cell: (n) => n.category },
          { label: "Text", cell: (n) => <span className="whitespace-pre-wrap">{n.body}</span> }, { label: "Author", cell: (n) => n.author ?? "—" },
          { label: "Status", cell: (n) => can("tenant_notes", "update") ? <button type="button" className="cursor-pointer" title={tr("Change status")} onClick={() => run(async () => { await apiSend("POST", `${base}/notes/${n.id}/status`, { status: n.status === "OPEN" ? "RESOLVED" : "OPEN" }); reload(); })}><StatusBadge status={n.status} /></button> : ts(n.status) },
        ]} />
      </Section>}
      {tab === "portal" && <PortalAccess tenantId={id} emails={(t.contacts ?? []).filter((c) => c.contact_type === "EMAIL").map((c) => c.value)} />}
      {tab === "history" && <HistoryTab tenantId={id} />}
    </div>
  );
}
