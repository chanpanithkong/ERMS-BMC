"use client";

import React, { use, useState } from "react";
import Link from "next/link";
import { ClipboardList, Plus, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { Money } from "@/components/finance";
import { DataTable, Details, Notice, StatusBadge, useData, useDialog } from "@/components/form";
import { type OrderDetail } from "@/components/maintenance";
import { Button, Input, PageHeader, Section } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtNumber } from "@/lib/format";

interface Material { description: string; quantity: string; unit_cost: string }

export default function WorkOrderPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick } = useAuth();
  const { data: w, error, reload } = useData<OrderDetail>(`/maintenance/work-orders/${id}`);
  const [dialog, open] = useDialog();
  const [failure, setFailure] = useState("");
  const [costs, setCosts] = useState<{ labour: string; invoice: string; materials: Material[] } | null>(null);
  if (!w) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;
  const base = `/maintenance/work-orders/${id}`, r = w.request;
  const manager = can("maintenance", "create") && can("maintenance", "update");
  const work = can("maintenance", "update") && (manager || w.is_mine);
  const live = ["ASSIGNED", "IN_PROGRESS", "AWAITING_PARTS"].includes(w.status);
  const editable = work && r.costs_status === "OPEN" && !["CANCELLED", "VERIFIED"].includes(w.status);
  const step = (to_status: string, title: string, fields: Parameters<typeof open>[0]["fields"] = []) => open({ title, submitLabel: "Save", fields, onSubmit: async (v) => { await apiSend("POST", `${base}/status`, { to_status, ...v }); reload(); } });
  const verify = (passed: boolean) => open({ title: passed ? "The work is good" : "Send back to work", submitLabel: passed ? "Confirm" : "Send back", danger: !passed, fields: [{ key: "note", label: passed ? "Notes" : "What has to be done again?", type: "textarea", required: !passed }], onSubmit: async (v) => { await apiSend("POST", `${base}/verify`, { passed, ...v }); reload(); } });
  const save = async () => {
    setFailure("");
    try { await apiSend("PATCH", base, { labour_cost: costs!.labour || "0", vendor_invoice_no: costs!.invoice || null, materials: costs!.materials.filter((m) => m.description) }, w.row_version); setCosts(null); reload(); } catch (e) { setFailure(errorText(e)); }
  };
  const setMaterial = (n: number, v: Partial<Material>) => setCosts({ ...costs!, materials: costs!.materials.map((m, i) => (i === n ? { ...m, ...v } : m)) });
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={w.work_order_no} subtitle={`${r.title} · ${r.property_code} ${r.unit_code ?? ""}`} icon={ClipboardList} action={<>
        <StatusBadge status={w.status} />
        {work && w.status === "ASSIGNED" && <Button onClick={() => step("IN_PROGRESS", "Start the work")}>{tr("Start the work")}</Button>}
        {work && w.status === "AWAITING_PARTS" && <Button onClick={() => step("IN_PROGRESS", "Go on with the work")}>{tr("Go on with the work")}</Button>}
        {work && w.status === "IN_PROGRESS" && <><Button onClick={() => step("COMPLETED", "The work is done", [{ key: "note", label: "What was done?", type: "textarea", required: true }])}>{tr("Done")}</Button><Button variant="outline" onClick={() => step("AWAITING_PARTS", "Wait for parts", [{ key: "parts_expected_on", label: "Parts expected on", type: "date", required: true }, { key: "note", label: "Which parts?", type: "textarea" }])}>{tr("Wait for parts")}</Button></>}
        {w.status === "COMPLETED" && can("maintenance", "process") && !w.is_mine && <><Button onClick={() => verify(true)}>{tr("The work is good")}</Button><Button variant="outline" onClick={() => verify(false)}>{tr("Send back to work")}</Button></>}
        {work && live && <Button variant="outline" onClick={() => open({ title: "Plan the visit", note: "The tenant is told by e-mail.", initial: { visit_on: w.visit_on, visit_time: w.visit_time, due_date: w.due_date, instructions: w.instructions }, fields: [{ key: "visit_on", label: "Planned visit", type: "date" }, { key: "visit_time", label: "Time", placeholder: "09:00" }, ...(manager ? [{ key: "due_date", label: "Due date", type: "date" as const, required: true }, { key: "instructions", label: "Instructions", type: "textarea" as const }] : [])], onSubmit: async (v) => { await apiSend("PATCH", base, v, w.row_version); reload(); } })}>{tr("Plan the visit")}</Button>}
      </>} />
      <Notice>{failure}</Notice>
      <Section title="Details"><Details items={[["Request", <Link key="r" className="text-primary hover:underline" href={`/maintenance/${r.id}`}>{r.request_no}</Link>], ["Category", pick(r.category_en, r.category_km)], ["Assigned to", w.assignee ?? w.contractor], ["Due date", fmtDate(w.due_date)], ["Planned visit", w.visit_on && `${fmtDate(w.visit_on)} ${w.visit_time ?? ""}`], ["Parts expected on", w.parts_expected_on && fmtDate(w.parts_expected_on)], ["Completed at", w.completed_at && fmtDateTime(w.completed_at)], ["Checked by", w.verified_by && `${w.verified_by} · ${fmtDateTime(w.verified_at)}`]]} />
        <div className="mt-4 space-y-2 text-sm whitespace-pre-wrap khmer-safe"><p>{r.description}</p>{w.instructions && <p><b>{tr("Instructions")}:</b> {w.instructions}</p>}{w.summary && <p><b>{tr("What was done?")}</b> {w.summary}</p>}</div></Section>
      <Section title="Costs" description={w.cost_ceiling ? `${tr("Without a new approval at most")} ${fmtNumber(w.cost_ceiling, 2)} ${r.currency}` : undefined} actions={editable && !costs && <Button size="sm" variant="outline" onClick={() => setCosts({ labour: w.labour_cost, invoice: w.vendor_invoice_no ?? "", materials: w.materials.map(({ description, quantity, unit_cost }) => ({ description, quantity: String(Number(quantity)), unit_cost: String(Number(unit_cost)) })) })}>{tr("Edit")}</Button>}>
        {!costs ? <><Details items={[["Labour", <Money key="l" v={w.labour_cost} c={r.currency} />], ["Materials", <Money key="m" v={w.materials_cost} c={r.currency} />], ["Total", <Money key="t" v={w.actual_cost} c={r.currency} className="font-semibold" />], ["Vendor invoice", w.vendor_invoice_no]]} />
          {w.materials.length > 0 && <div className="mt-4"><DataTable rows={w.materials} columns={[{ label: "Material", cell: (m) => m.description }, { label: "Quantity", align: "right", cell: (m) => fmtNumber(m.quantity) }, { label: "Unit price", align: "right", cell: (m) => <Money v={m.unit_cost} /> }, { label: "Amount", align: "right", cell: (m) => <Money v={m.amount} c={r.currency} /> }]} /></div>}</>
          : <div className="space-y-3"><div className="grid grid-cols-1 gap-3 sm:grid-cols-2"><label className="text-xs text-muted-foreground khmer-safe">{tr("Labour")}<Input inputMode="decimal" value={costs.labour} onChange={(e) => setCosts({ ...costs, labour: e.target.value })} /></label><label className="text-xs text-muted-foreground khmer-safe">{tr("Vendor invoice")}<Input value={costs.invoice} onChange={(e) => setCosts({ ...costs, invoice: e.target.value })} /></label></div>
            {costs.materials.map((m, n) => <div key={n} className="grid grid-cols-[1fr_5rem_6rem_auto] items-end gap-2">{([["description", "Material"], ["quantity", "Quantity"], ["unit_cost", "Unit price"]] as const).map(([k, l]) => <label key={k} className="text-xs text-muted-foreground khmer-safe">{tr(l)}<Input inputMode={k === "description" ? undefined : "decimal"} value={m[k]} onChange={(e) => setMaterial(n, { [k]: e.target.value })} /></label>)}<Button variant="outline" aria-label={tr("Remove")} onClick={() => setCosts({ ...costs, materials: costs.materials.filter((_, i) => i !== n) })}><Trash2 className="size-4 text-danger" /></Button></div>)}
            <div className="flex flex-wrap justify-between gap-2"><Button variant="outline" size="sm" onClick={() => setCosts({ ...costs, materials: [...costs.materials, { description: "", quantity: "1", unit_cost: "" }] })}><Plus className="size-3.5" /> {tr("Material")}</Button><div className="flex gap-2"><Button variant="outline" onClick={() => setCosts(null)}>{tr("Cancel")}</Button><Button onClick={save}>{tr("Save")}</Button></div></div></div>}
      </Section>
      {can("documents") && <DocumentsPanel entityType="WORK_ORDER" entityId={id} />}
    </div>
  );
}
