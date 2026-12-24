"use client";

import React, { use, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { DoorOpen, Pencil, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { Money } from "@/components/finance";
import { DataTable, Details, type Field, Notice, REASON, StatusBadge, Tabs, useData, useDialog, useServerList } from "@/components/form";
import { type Ticket } from "@/components/maintenance";
import { type Attribute, choices, type Unit, unitBody, unitValues, useUnitFields } from "@/components/unit-fields";
import { Button, PageHeader, Section } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtNumber, today } from "@/lib/format";

interface Item { id: string; name_en: string; name_km: string | null; quantity: number; condition: string; serial_no: string | null; notes: string | null; is_active: boolean }
interface UnitDetail extends Unit {
  attributes: Attribute[]; missing_attributes: string[]; pending_requests: string[]; inventory: Item[];
  status_history: { id: string; from_status: string | null; to_status: string; reason: string | null; username: string; created_at: string }[];
  base_prices: { id: string; amount: string; currency: string; effective_from: string; reason: string | null; created_by: string | null; approved_by: string | null }[];
  agreements?: { id: string; agreement_no: string | null; status: string; tenant_en: string | null; tenant_km: string | null; start: string; end: string | null }[];
  inspections?: { id: string; inspection_type: string; status: string; scheduled_on: string; move_in_date: string | null }[];
}
const ITEM: Field[] = [
  { key: "name_en", label: "Name (EN)", required: true }, { key: "name_km", label: "Name (KM)" }, { key: "quantity", label: "Quantity", type: "number", required: true },
  { key: "condition", label: "Condition", type: "select", required: true, options: choices("GOOD", "FAIR", "DAMAGED", "MISSING") }, { key: "serial_no", label: "Serial no." }, { key: "notes", label: "Notes", type: "textarea" },
];

function UnitMaintenance({ id }: { id: string }) {
  const router = useRouter();
  const list = useServerList<Ticket>("/maintenance/requests", { unit_id: id });
  return <Section title="Maintenance"><DataTable<Ticket> rows={list.rows} server={list} onRow={(r) => router.push(`/maintenance/${r.id}`)} columns={[
    { label: "Date", cell: (r) => fmtDate(r.created_at) }, { label: "Number", cell: (r) => <span className="font-mono text-xs">{r.request_no}</span> }, { label: "Request", cell: (r) => r.title },
    { label: "Approved cost", align: "right", cell: (r) => (r.approved_cost ? <Money v={r.approved_cost} c={r.currency} /> : "—") }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> },
  ]} /></Section>;
}

export default function UnitPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick } = useAuth();
  const { data: u, error, reload } = useData<UnitDetail>(`/units/${id}`);
  const fields = useUnitFields();
  const [tab, setTab] = useState("overview");
  const [dialog, open] = useDialog();
  const [msg, setMsg] = useState("");
  if (!u) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;

  const edit = can("units", "update") && u.status !== "RETIRED";
  const send = async (path: string, body: unknown) => {
    const r = await apiSend<{ approval_request_id?: string | null }>("POST", `/units/${id}/${path}`, body);
    setMsg(r.approval_request_id ? tr("Sent to the General Manager for approval.") : "");
    reload();
  };
  const status = (title: string, to: string, danger = false) => <Button variant="outline" onClick={() => open({ title, danger, fields: REASON, onSubmit: (v) => send("status", { ...v, to_status: to }) })}>{tr(title)}</Button>;
  const letNow = u.agreements?.some((a) => a.status === "ACTIVE") && u.inspections?.some((i) => i.status === "COMPLETED");
  const saveItem = (i?: Item) => open({ title: i ? "Edit item" : "New item", fields: ITEM, initial: i ?? { quantity: "1", condition: "GOOD" }, onSubmit: async (v) => { await apiSend(i ? "PUT" : "POST", `/units/${id}/inventory${i ? `/${i.id}` : ""}`, v); reload(); } });
  const tabs = [{ key: "overview", label: "Overview" }, { key: "prices", label: "Price history" }, { key: "status", label: "Status history" }, { key: "inventory", label: "Inventory" },
    ...(u.agreements ? [{ key: "agreements", label: "Agreements" }] : []), ...(u.inspections ? [{ key: "inspections", label: "Inspections" }] : []), ...(can("maintenance") ? [{ key: "maintenance", label: "Maintenance" }] : []), ...(can("documents") ? [{ key: "documents", label: "Photos and documents" }] : [])];
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={u.code} subtitle={`${u.property_code} · ${pick(u.property_name_en, u.property_name_km)} · ${pick(u.type_name_en, u.type_name_km)}`} icon={DoorOpen} action={<>
        <StatusBadge status={u.status} />
        {edit && <>
          <Button variant="outline" onClick={() => open({ title: "Edit unit", maxWidth: "max-w-3xl", fields: fields.edit, initial: unitValues(u), onSubmit: async (v) => { await apiSend("PATCH", `/units/${id}`, unitBody(v), u.row_version); reload(); } })}><Pencil className="size-4" /> {tr("Edit")}</Button>
          <Button variant="outline" onClick={() => open({ title: "Change base price", note: "Agreements that already exist keep their amounts.", initial: { effective_from: today() }, fields: [{ key: "amount", label: "New price", type: "number", required: true }, { key: "effective_from", label: "Effective from", type: "date", required: true }, ...REASON], onSubmit: (v) => send("base-price", v) })}>{tr("Change base price")}</Button>
          {u.status === "UNAVAILABLE" && status("Release for letting", "AVAILABLE")}
          {["AVAILABLE", "OCCUPIED"].includes(u.status) && status("Start maintenance", "UNDER_MAINTENANCE")}
          {u.status === "UNDER_MAINTENANCE" && status("Finish maintenance", letNow ? "OCCUPIED" : "AVAILABLE")}
          {["UNAVAILABLE", "AVAILABLE", "UNDER_MAINTENANCE"].includes(u.status) && status("Retire unit", "RETIRED", true)}
        </>}
      </>} />
      <Notice tone="success">{msg}</Notice>
      {u.pending_requests.length > 0 && <Notice tone="warning">{tr("Waiting for approval")}: {u.pending_requests.map((r) => tr(r)).join(", ")}</Notice>}
      {u.missing_attributes.length > 0 && <Notice tone="warning">{tr("Fill in before this unit can be let")}: {u.missing_attributes.join(", ")}</Notice>}
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {tab === "overview" && <Section title="Overview"><Details items={[
        ["Building", u.building_code], ["Floor", u.floor], ["Size", `${fmtNumber(u.size)} ${u.size_unit === "SQM" ? "m²" : "ft²"}`], ["Furnishing", tr(u.furnishing)],
        ["Base price", `${fmtNumber(u.base_price, 2)} ${u.currency} · ${tr(u.price_period)}`], ["Default deposit", `${fmtNumber(u.default_deposit, 2)} ${u.currency}`], ["Tenants at the same time", u.capacity],
        ["Electricity meter no.", u.electricity_meter], ["Water meter no.", u.water_meter],
        ...u.attributes.map((a): [string, React.ReactNode] => [pick(a.name_en, a.name_km), a.value === null || a.value === undefined ? null : a.data_type === "BOOLEAN" ? tr(a.value === "true" ? "Yes" : "No") : `${a.value}${a.unit_label ? ` ${a.unit_label}` : ""}`]),
        ["Notes", u.notes],
      ]} /></Section>}
      {tab === "prices" && <Section title="Price history"><DataTable rows={u.base_prices} columns={[
        { label: "Effective from", sort: "effective_from", cell: (p) => <>{fmtDate(p.effective_from)}{p.effective_from > today() && <span className="ml-2 text-xs text-info">{tr("Planned")}</span>}</> },
        { label: "Base price", align: "right", cell: (p) => <span className="tabular-nums">{fmtNumber(p.amount, 2)} {p.currency}</span> }, { label: "Reason", cell: (p) => p.reason }, { label: "Requested by", cell: (p) => p.created_by ?? "—" }, { label: "Approved by", cell: (p) => p.approved_by ?? "—" },
      ]} /></Section>}
      {tab === "status" && <Section title="Status history"><DataTable rows={u.status_history} columns={[
        { label: "Time", cell: (h) => fmtDateTime(h.created_at) }, { label: "Status", cell: (h) => <div className="flex flex-wrap items-center gap-1">{h.from_status && <><StatusBadge status={h.from_status} /> →</>} <StatusBadge status={h.to_status} /></div> },
        { label: "Reason", cell: (h) => h.reason }, { label: "User", cell: (h) => h.username },
      ]} /></Section>}
      {tab === "inventory" && <Section title="Inventory" description="Items that belong to the unit. They are checked at move-in." actions={edit && <Button size="sm" onClick={() => saveItem()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
        <DataTable<Item> rows={u.inventory} columns={[
          { label: "Name", cell: (i) => pick(i.name_en, i.name_km) }, { label: "Quantity", align: "right", cell: (i) => i.quantity }, { label: "Condition", cell: (i) => <StatusBadge status={i.condition} /> }, { label: "Serial no.", cell: (i) => i.serial_no ?? "—" }, { label: "Notes", cell: (i) => i.notes ?? "—" },
          { label: "Actions", align: "right", cell: (i) => edit && <div className="flex justify-end gap-1"><Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => saveItem(i)}><Pencil className="size-3.5" /></Button>
            <Button size="sm" variant="outline" onClick={() => open({ title: "Remove this entry?", danger: true, submitLabel: "Remove", fields: [], note: "The removal is recorded in the audit log.", onSubmit: async () => { const { id: itemId, name_en, name_km, quantity, condition, serial_no, notes } = i; await apiSend("PUT", `/units/${id}/inventory/${itemId}`, { name_en, name_km, quantity, condition, serial_no, notes, is_active: false }); reload(); } })}>{tr("Remove")}</Button></div> },
        ]} />
      </Section>}
      {tab === "agreements" && <Section title="Agreements"><DataTable rows={u.agreements ?? []} columns={[
        { label: "Number", cell: (a) => <Link className="text-primary hover:underline" href={`/agreements/${a.id}`}>{a.agreement_no ?? tr("Draft")}</Link> }, { label: "Tenant", cell: (a) => pick(a.tenant_en ?? "—", a.tenant_km) },
        { label: "Period", cell: (a) => `${fmtDate(a.start)} → ${a.end ? fmtDate(a.end) : tr("no fixed end")}` }, { label: "Status", cell: (a) => <StatusBadge status={a.status} /> },
      ]} /></Section>}
      {tab === "inspections" && <Section title="Inspections"><DataTable rows={u.inspections ?? []} columns={[
        { label: "Date", cell: (i) => <Link className="text-primary hover:underline" href={`/inspections/${i.id}`}>{fmtDate(i.scheduled_on)}</Link> }, { label: "Move-in date", cell: (i) => i.status === "COMPLETED" ? fmtDate(i.move_in_date) : "—" }, { label: "Status", cell: (i) => <StatusBadge status={i.status} /> },
      ]} /></Section>}
      {tab === "maintenance" && <UnitMaintenance id={id} />}
      {tab === "documents" && <DocumentsPanel entityType="UNIT" entityId={id} />}
    </div>
  );
}
