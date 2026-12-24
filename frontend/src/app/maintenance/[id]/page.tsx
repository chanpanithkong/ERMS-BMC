"use client";

import React, { use, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Wrench } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { choices, decideSpec, Money } from "@/components/finance";
import { DataTable, Details, Notice, REASON, StatusBadge, useData, useDialog } from "@/components/form";
import { type MaintenanceOptions, type Order, PRIORITIES, type TicketDetail } from "@/components/maintenance";
import { Badge, Button, cn, PageHeader, Section } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, fmtDateTime, today } from "@/lib/format";

export default function TicketPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick } = useAuth();
  const router = useRouter();
  const { data: r, error, reload } = useData<TicketDetail>(`/maintenance/requests/${id}`);
  const options = useData<MaintenanceOptions>("/maintenance/options");
  const [dialog, open] = useDialog();
  const [msg, setMsg] = useState("");
  if (!r) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;
  const base = `/maintenance/requests/${id}`;
  const manage = can("maintenance", "create") && can("maintenance", "update");
  const late = r.is_emergency && !r.approved_cost && ["ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS", "COMPLETED"].includes(r.status);
  const staffed = ["ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS"].includes(r.status);
  const assignable = r.status === "APPROVED" || staffed || (r.is_emergency && ["SUBMITTED", "UNDER_REVIEW"].includes(r.status));
  const done = (text = "") => { setMsg(text); reload(); };
  const review = () => open({
    title: "Review and estimate", submitLabel: "Send for approval", initial: { responsibility: r.responsibility ?? "LANDLORD", estimated_cost: r.estimated_cost, responsibility_basis: r.responsibility_basis, tenant_share_pct: Number(r.tenant_share_pct) ? r.tenant_share_pct : "50", is_emergency: r.is_emergency },
    fields: [{ key: "responsibility", label: "Who is responsible?", type: "select", required: true, options: choices("LANDLORD", "TENANT", "SHARED") }, { key: "estimated_cost", label: `${tr("Estimated cost")} (${r.currency})`, type: "number", required: true }, { key: "tenant_share_pct", label: "Tenant's share (%)", type: "number", required: true, when: (v) => v.responsibility === "SHARED" },
      { key: "responsibility_basis", label: "Term of the agreement or reason", wide: true, required: true, when: (v) => v.responsibility !== "LANDLORD" }, ...(late ? [] : [{ key: "is_emergency", label: "Emergency: work may start before the cost is approved", type: "checkbox" as const }])],
    onSubmit: async (v) => { await apiSend("POST", `${base}/review`, v); done(tr("The request was sent for approval.")); },
  });
  const assign = () => open({
    title: "New work order", submitLabel: "Assign", initial: { who: "STAFF", due_date: today() },
    fields: [{ key: "who", label: "Who does the work?", type: "select", required: true, options: choices("STAFF", "CONTRACTOR") }, { key: "assignee_id", label: "Employee", type: "select", required: true, when: (v) => v.who === "STAFF", options: options.data?.staff.map((s) => ({ value: s.id, label: `${s.name} (${s.username})` })) }, { key: "contractor_id", label: "Contractor", type: "select", required: true, when: (v) => v.who === "CONTRACTOR", options: options.data?.contractors.map((c) => ({ value: c.id, label: c.name })) },
      { key: "due_date", label: "Due date", type: "date", required: true }, { key: "visit_on", label: "Planned visit", type: "date" }, { key: "visit_time", label: "Time", placeholder: "09:00" }, { key: "instructions", label: "Instructions", type: "textarea" }],
    onSubmit: async ({ who: _who, ...v }) => { await apiSend("POST", `${base}/work-orders`, v); done(); },
  });
  const finalize = () => open({
    title: "Finalise the costs", submitLabel: "Finalise", note: <>{tr("Actual cost")}: <Money v={r.actual_cost} c={r.currency} /></>, initial: { expense_date: today(), vendor_invoice_no: r.work_orders.find((w) => w.vendor_invoice_no)?.vendor_invoice_no },
    fields: [{ key: "expense_date", label: "Date of the expense", type: "date", required: true }],
    onSubmit: async (v) => { const x = await apiSend<{ tenant_charge: string }>("POST", `${base}/finalize`, v); done(Number(x.tenant_charge) ? tr("The charge for the tenant was sent for approval.") : tr("The costs are booked.")); },
  });
  const own = r.pending_request?.request_type === "MAINTENANCE_COST" && can("maintenance", "approve");
  const decide = (yes: boolean) => open({ ...decideSpec(r.pending_request!, yes, reload, own ? `${base}/approve` : undefined, own ? { decision: yes ? "APPROVE" : "REJECT" } : {}) });
  const link = (href: string, text: React.ReactNode) => <Link className="text-primary hover:underline" href={href}>{text}</Link>;
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={r.request_no} subtitle={`${r.title} · ${r.property_code} ${r.unit_code ?? ""}`} icon={Wrench} action={<>
        <StatusBadge status={r.status} />{r.is_emergency && <Badge tone="rose">Emergency</Badge>}
        {r.pending_request?.can_decide && <><Button onClick={() => decide(true)}>{tr("Approve")}</Button><Button variant="outline" onClick={() => decide(false)}>{tr("Reject")}</Button></>}
        {manage && !r.pending_request && (["SUBMITTED", "UNDER_REVIEW"].includes(r.status) || late) && <Button onClick={review}>{tr("Review")}</Button>}
        {manage && can("maintenance", "process") && assignable && <Button variant={staffed ? "outline" : "primary"} onClick={assign}>{tr("Work order")}</Button>}
        {["COMPLETED", "VERIFIED"].includes(r.status) && r.costs_status === "OPEN" && can("expenses", "update") && !r.pending_request && <Button onClick={finalize}>{tr("Finalise the costs")}</Button>}
        {manage && ["SUBMITTED", "UNDER_REVIEW"].includes(r.status) && <Button variant="outline" onClick={() => open({ title: "Edit", initial: r, fields: [{ key: "title", label: "What is wrong?", required: true, wide: true }, { key: "description", label: "Description", type: "textarea", required: true }, { key: "priority", label: "Priority", type: "select", required: true, options: PRIORITIES }, { key: "category_id", label: "Category", type: "select", required: true, options: options.data?.categories.map((c) => ({ value: c.id, label: pick(c.name_en, c.name_km) })) }], onSubmit: async (v) => { await apiSend("PATCH", base, v, r.row_version); done(); } })}>{tr("Edit")}</Button>}
        {manage && ["SUBMITTED", "UNDER_REVIEW", "APPROVED", "ASSIGNED"].includes(r.status) && <Button variant="outline" onClick={() => open({ title: "Cancel the request", danger: true, submitLabel: "Cancel the request", fields: REASON, onSubmit: async (v) => { await apiSend("POST", `${base}/cancel`, v); done(); } })}>{tr("Cancel the request")}</Button>}
      </>} />
      <Notice tone="success">{msg}</Notice>
      {r.pending_request && !r.pending_request.can_decide && <Notice tone="warning">{tr("Waiting for approval")}: {tr(r.pending_request.request_type)} · {r.pending_request.approver_roles?.map((x) => tr(x)).join(", ")}</Notice>}
      {late && !r.pending_request && <Notice tone="warning">{tr("The work has started without an approved cost. Enter the estimate now.")}</Notice>}
      <Section title="Details"><p className="mb-4 text-sm whitespace-pre-wrap khmer-safe">{r.description}</p><Details items={[
        ["Category", pick(r.category_en, r.category_km)], ["Priority", tr(r.priority)], ["Property", `${r.property_code} · ${pick(r.property_en, r.property_km)}`], ["Unit", r.unit_id && can("units") ? link(`/units/${r.unit_id}`, r.unit_code) : r.unit_code], ["Tenant", r.tenant_id && can("tenants") ? link(`/tenants/${r.tenant_id}`, pick(r.tenant_en ?? "", r.tenant_km)) : r.tenant_en], ["Reported by", `${r.created_by ?? tr("System")} · ${fmtDateTime(r.created_at)}`],
        ["Responsible", r.responsibility && `${tr(r.responsibility)}${r.responsibility === "SHARED" ? ` (${tr("Tenant")} ${Number(r.tenant_share_pct)}%)` : ""}`], ["Term of the agreement or reason", r.responsibility_basis],
      ]} /></Section>
      <Section title="Costs"><Details items={[["Estimated cost", r.estimated_cost && <Money key="e" v={r.estimated_cost} c={r.currency} />], ["Approved cost", r.approved_cost && <Money key="a" v={r.approved_cost} c={r.currency} />], ["Actual cost", <Money key="c" v={r.actual_cost} c={r.currency} className={cn("font-semibold", r.cost_ceiling && Number(r.actual_cost) > Number(r.cost_ceiling) && "text-danger")} />], ["Costs", tr(r.costs_status)], ["Expense", r.expense_no && (can("expenses") ? link(`/expenses/${r.expense_id}`, r.expense_no) : r.expense_no)],
        ...(r.tenant_charge ? [["Charge for the tenant", <><Money v={r.tenant_charge} c={r.currency} /> <StatusBadge status={r.tenant_charge_status ?? ""} /></>], ["Invoice", r.tenant_invoice_id && (can("invoices") ? link(`/invoices/${r.tenant_invoice_id}`, r.tenant_invoice_no ?? tr("Draft")) : r.tenant_invoice_no)]] as [string, React.ReactNode][] : [])]} /></Section>
      <Section title="Work orders"><DataTable<Order> rows={r.work_orders} onRow={(w) => router.push(`/maintenance/work-orders/${w.id}`)} columns={[{ label: "Number", cell: (w) => <span className="font-mono text-xs">{w.work_order_no}</span> }, { label: "Assigned to", cell: (w) => w.assignee ?? w.contractor }, { label: "Due date", cell: (w) => <span className={cn(w.overdue && "text-danger")}>{fmtDate(w.due_date)}</span> }, { label: "Actual cost", align: "right", cell: (w) => <Money v={w.actual_cost} c={r.currency} /> }, { label: "Status", cell: (w) => <StatusBadge status={w.status} /> }]} /></Section>
      {can("documents") && <DocumentsPanel entityType="MAINTENANCE" entityId={id} />}
      <Section title="History"><DataTable rows={r.history} columns={[{ label: "Date", cell: (h) => fmtDateTime(h.created_at) }, { label: "Status", cell: (h) => <StatusBadge status={h.to_status} /> }, { label: "Notes", cell: (h) => h.note ?? "—" }, { label: "User", cell: (h) => h.by ?? tr("System") }]} /></Section>
    </div>
  );
}
