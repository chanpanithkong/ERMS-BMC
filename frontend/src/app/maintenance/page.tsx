"use client";

import React, { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Plus, Wrench } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { DataTable, type Field, FilterBar, ListCard, StatusBadge, Tabs, useData, useDialog, useServerList } from "@/components/form";
import { type MaintenanceOptions, type Order, PRIORITIES, type Ticket } from "@/components/maintenance";
import { useProperties, useUnits } from "@/components/pickers";
import { Badge, Button, cn, Input, PageHeader, Select } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, today } from "@/lib/format";

interface Contractor { id: string; name: string; services: string | null; phone: string | null; email: string | null; is_active: boolean; open_orders: number; vendor_id: string | null; vendor_name: string | null; row_version: number }
interface Schedule { id: string; title: string; property_id: string; unit_id: string | null; category_id: string; property_code: string; unit_code: string | null; category_en: string; category_km: string | null; every_months: number; next_due: string; estimated_cost: string; description: string | null; is_active: boolean; row_version: number }
type Tab = "requests" | "orders" | "contractors" | "schedules";
const STATUSES = ["SUBMITTED", "UNDER_REVIEW", "APPROVED", "ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS", "COMPLETED", "VERIFIED", "REJECTED", "CANCELLED"];

function Maintenance() {
  const { tr, can, pick } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const worker = can("maintenance", "update") && !can("maintenance", "create");
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) ?? (worker ? "orders" : "requests"));
  const [q, setQ] = useState(params.get("q") ?? "");
  const [status, setStatus] = useState("");
  const [property, setProperty] = useState("");
  const [mine, setMine] = useState(worker);
  const props = useProperties();
  const units = useUnits(can("units"));
  const options = useData<MaintenanceOptions>("/maintenance/options");
  const tickets = useServerList<Ticket>("/maintenance/requests", { q, status: tab === "requests" ? status : "", property_id: property, open_only: status ? null : true });
  const orders = useServerList<Order>("/maintenance/work-orders", { q, status: tab === "orders" ? status : "", property_id: property, mine: mine || null });
  const contractors = useServerList<Contractor>("/contractors", { q });
  const schedules = useServerList<Schedule>("/maintenance/schedules", { property_id: property });
  const manage = can("maintenance", "process") && can("maintenance", "create");
  const categories = (options.data?.categories ?? []).map((c) => ({ value: c.id, label: pick(c.name_en, c.name_km) }));
  const place: Field[] = [{ key: "property_id", label: "Property", type: "select", required: true, options: props.options }, { key: "unit_id", label: "Unit", type: "select", options: (v) => units.of(v.property_id), hint: "Leave empty for a common area" }, { key: "category_id", label: "Category", type: "select", required: true, options: categories }];
  const newRequest = () => ({
    title: "New maintenance request", submitLabel: "Submit", initial: { property_id: property || (props.rows.length === 1 ? props.rows[0].id : ""), priority: "NORMAL" },
    fields: [...place, { key: "priority", label: "Priority", type: "select", required: true, options: PRIORITIES }, { key: "title", label: "What is wrong?", required: true, wide: true }, { key: "description", label: "Description", type: "textarea", required: true }, { key: "is_emergency", label: "Emergency: work may start before the cost is approved", type: "checkbox" }] as Field[],
    onSubmit: async (v: Record<string, unknown>) => { const r = await apiSend<{ id: string }>("POST", "/maintenance/requests", v); router.push(`/maintenance/${r.id}`); },
  });
  const [dialog, open] = useDialog();
  const [asked, setAsked] = useState(params.get("create") !== "1");
  if (!asked && options.data && props.rows.length) { setAsked(true); open(newRequest()); }
  const contractor = (c?: Contractor) => open({
    title: c ? "Edit contractor" : "New contractor", initial: c ?? { is_active: true }, fields: [{ key: "name", label: "Name", required: true }, { key: "services", label: "Services" }, { key: "phone", label: "Phone" }, { key: "email", label: "Email", type: "email" }, { key: "is_active", label: "Active", type: "checkbox" }],
    onSubmit: async (v) => { await apiSend(c ? "PUT" : "POST", c ? `/contractors/${c.id}` : "/contractors", { ...v, vendor_id: c?.vendor_id ?? null }, c?.row_version); contractors.reload(); options.reload(); },
  });
  const schedule = (s?: Schedule) => open({
    title: s ? "Edit the plan" : "New preventive plan", note: "A request is created 7 days before the work is due.", initial: s ? { ...s, every_months: String(s.every_months) } : { property_id: property, next_due: today(), every_months: "6", estimated_cost: "0", is_active: true },
    fields: [...place, { key: "title", label: "Title", required: true }, { key: "description", label: "Description", type: "textarea" }, { key: "every_months", label: "Every how many months", type: "number", required: true }, { key: "next_due", label: "Next due", type: "date", required: true }, { key: "estimated_cost", label: "Estimated cost", type: "number", required: true }, { key: "is_active", label: "Active", type: "checkbox" }],
    onSubmit: async (v) => { await apiSend(s ? "PUT" : "POST", s ? `/maintenance/schedules/${s.id}` : "/maintenance/schedules", v, s?.row_version); schedules.reload(); },
  });
  const adds: Record<Tab, [string, () => void] | null> = { requests: can("maintenance", "create") ? ["New request", () => open(newRequest())] : null, orders: null, contractors: manage ? ["New contractor", () => contractor()] : null, schedules: manage ? ["New plan", () => schedule()] : null };
  const add = adds[tab];
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title="Maintenance" subtitle="Requests, work orders and contractors" icon={Wrench} action={add && <Button onClick={add[1]}><Plus className="size-4" /> {tr(add[0])}</Button>} />
      <ListCard>
        <Tabs value={tab} onChange={(t) => { setTab(t); setStatus(""); }} tabs={[{ key: "requests", label: "Requests" }, { key: "orders", label: "Work orders" }, { key: "contractors", label: "Contractors" }, { key: "schedules", label: "Preventive plans" }]} />
        <div className="pt-4"><FilterBar>
          {tab !== "schedules" && <Input aria-label={tr("Search")} placeholder="Search..." value={q} onChange={(e) => setQ(e.target.value)} />}
          {tab !== "contractors" && <Select aria-label={tr("Property")} value={property} onChange={(e) => setProperty(e.target.value)}><option value="">All properties</option>{props.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>}
          {(tab === "requests" || tab === "orders") && <Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">{tab === "requests" ? "Open requests" : "All statuses"}</option>{(tab === "requests" ? STATUSES : STATUSES.slice(3).filter((s) => s !== "REJECTED")).map((s) => <option key={s} value={s}>{s}</option>)}</Select>}
          {tab === "orders" && <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> {tr("Only mine")}</label>}
        </FilterBar>
          {tab === "requests" && <DataTable<Ticket> rows={tickets.rows} server={tickets} onRow={(r) => router.push(`/maintenance/${r.id}`)} columns={[
            { label: "Number", sort: "request_no", cell: (r) => <div className="font-mono text-xs">{r.request_no}<div className="text-muted-foreground">{fmtDate(r.created_at)}</div></div> }, { label: "Request", cell: (r) => <div className="font-medium">{r.title}<div className="text-xs font-normal text-muted-foreground">{pick(r.category_en, r.category_km)}</div></div> },
            { label: "Place", cell: (r) => <div>{r.unit_code ?? tr("Common area")}<div className="text-xs text-muted-foreground">{r.property_code}</div></div> }, { label: "Priority", cell: (r) => <div className="flex flex-wrap gap-1"><StatusBadge status={r.priority} />{r.is_emergency && <Badge tone="rose">Emergency</Badge>}</div> },
            { label: "Estimated cost", align: "right", cell: (r) => (r.estimated_cost ? <Money v={r.estimated_cost} c={r.currency} /> : "—") }, { label: "Status", sort: "status", cell: (r) => <StatusBadge status={r.status} /> },
          ]} />}
          {tab === "orders" && <DataTable<Order> rows={orders.rows} server={orders} onRow={(o) => router.push(`/maintenance/work-orders/${o.id}`)} columns={[
            { label: "Number", cell: (o) => <span className="font-mono text-xs">{o.work_order_no}</span> }, { label: "Work", cell: (o) => <div className="font-medium">{o.title}<div className="text-xs font-normal text-muted-foreground">{o.property_code} {o.unit_code}</div></div> }, { label: "Assigned to", cell: (o) => o.assignee ?? o.contractor ?? "—" },
            { label: "Due date", cell: (o) => <span className={cn(o.overdue && "font-semibold text-danger")}>{fmtDate(o.due_date)}</span> }, { label: "Visit", cell: (o) => (o.visit_on ? `${fmtDate(o.visit_on)} ${o.visit_time ?? ""}` : "—") }, { label: "Status", cell: (o) => <StatusBadge status={o.status} /> },
          ]} />}
          {tab === "contractors" && <DataTable<Contractor> rows={contractors.rows} server={contractors} onRow={manage ? contractor : undefined} columns={[
            { label: "Name", cell: (c) => <div className="font-medium">{c.name}<div className="text-xs font-normal text-muted-foreground">{c.services}</div></div> }, { label: "Phone", cell: (c) => c.phone ?? "—" }, { label: "Email", cell: (c) => c.email ?? "—" }, { label: "Open work orders", align: "right", cell: (c) => c.open_orders }, { label: "Status", cell: (c) => <StatusBadge status={c.is_active ? "ACTIVE" : "INACTIVE"} /> },
          ]} />}
          {tab === "schedules" && <DataTable<Schedule> rows={schedules.rows} server={schedules} onRow={manage ? schedule : undefined} columns={[
            { label: "Title", cell: (s) => <div className="font-medium">{s.title}<div className="text-xs font-normal text-muted-foreground">{pick(s.category_en, s.category_km)}</div></div> }, { label: "Place", cell: (s) => `${s.property_code} ${s.unit_code ?? ""}` }, { label: "Every how many months", align: "right", cell: (s) => s.every_months }, { label: "Next due", cell: (s) => fmtDate(s.next_due) }, { label: "Estimated cost", align: "right", cell: (s) => <Money v={s.estimated_cost} /> }, { label: "Status", cell: (s) => <StatusBadge status={s.is_active ? "ACTIVE" : "INACTIVE"} /> },
          ]} />}
        </div>
      </ListCard>
    </div>
  );
}

export default function MaintenancePage() {
  return <Suspense fallback={null}><Maintenance /></Suspense>;
}
