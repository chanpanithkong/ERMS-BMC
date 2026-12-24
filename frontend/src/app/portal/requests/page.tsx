"use client";

import React from "react";
import { Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, Notice, StatusBadge, useDialog } from "@/components/form";
import { Button, Section } from "@/components/ui";
import { fmtDateTime } from "@/lib/format";
import { portalSend, usePortal } from "@/lib/portal";

interface Request { id: string; request_no: string; title: string; description: string; status: string; unit_code: string | null; created_at: string }
interface Data { requests: Request[]; units: { id: string; code: string }[]; categories: { id: string; name_en: string; name_km: string | null }[] }

export default function PortalRequests() {
  const { tr, pick } = useAuth();
  const { data, error, reload } = usePortal<Data>("/requests");
  const [dialog, open] = useDialog();
  const add = () => open({ title: "New request", note: tr("In danger (fire, gas, flooding) call the emergency services and the office first."), initial: { unit_id: data?.units.length === 1 ? data.units[0].id : "" }, submitLabel: "Send", fields: [
    { key: "unit_id", label: "Unit", type: "select", required: true, options: (data?.units ?? []).map((u) => ({ value: u.id, label: u.code })) },
    { key: "category_id", label: "Category", type: "select", required: true, options: (data?.categories ?? []).map((c) => ({ value: c.id, label: pick(c.name_en, c.name_km) })) },
    { key: "title", label: "What is wrong?", required: true, wide: true }, { key: "description", label: "Description", type: "textarea", required: true, hint: "Where is it, since when, and when can we come?" }, { key: "is_emergency", label: "Urgent", type: "checkbox" }],
    onSubmit: async (v) => { await portalSend("POST", "/requests", v); await reload(); } });
  return <Section title="Repairs" actions={!!data?.units.length && <Button onClick={add}><Plus className="size-4" /> {tr("New request")}</Button>}>{dialog}<Notice>{error}</Notice>
    {data && !data.units.length && <p className="mb-3 text-sm text-muted-foreground khmer-safe">{tr("You can send a request once you have moved in.")}</p>}
    <DataTable<Request> rows={data?.requests ?? null} columns={[{ label: "Number", cell: (r) => <span className="font-mono text-xs font-semibold">{r.request_no}</span> }, { label: "Description", cell: (r) => <div>{r.title}<div className="text-xs text-muted-foreground">{r.description}</div></div> },
      { label: "Unit", cell: (r) => r.unit_code }, { label: "Date", cell: (r) => fmtDateTime(r.created_at) }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> }]} />
  </Section>;
}
