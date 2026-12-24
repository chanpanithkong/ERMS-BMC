"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ClipboardCheck, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, FilterBar, FormModal, ListCard, StatusBadge, useData, useServerList } from "@/components/form";
import { Badge, Button, Input, PageHeader, Select } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, today } from "@/lib/format";

interface Row { inspection_type: string; id: string; unit_code: string; property_code: string; agreement_no: string | null; tenant_en: string | null; tenant_km: string | null; scheduled_on: string; scheduled_time: string | null; inspector: string | null; inspector_en: string | null; inspector_km: string | null; status: string; agreement_status: string }
interface Planning { units: { agreement_id: string; unit_id: string; agreement_no: string; unit_code: string; tenant_en: string | null; tenant_km: string | null; start_date: string }[]; inspectors: { id: string; name_en: string; name_km: string | null }[] }

function Inspections() {
  const { tr, can, pick, activeBranchId } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [kind, setKind] = useState("");
  const [mine, setMine] = useState(false);
  const [creating, setCreating] = useState(false);
  const list = useServerList<Row>("/inspections", { q, status, inspection_type: kind, mine: mine || "", branch_id: activeBranchId });
  const planning = useData<Planning>(can("inspections", "create") ? "/inspections/planning" : null);
  useEffect(() => { if (params.get("create") === "1") setCreating(true); }, [params]);
  return (
    <div className="space-y-5">
      <PageHeader title="Inspections" subtitle="Condition, meter readings and keys when a unit is handed over or returned" icon={ClipboardCheck}
        action={can("inspections", "create") && <Button onClick={() => setCreating(true)}><Plus className="size-4" /> {tr("Plan a move-in")}</Button>} />
      <ListCard>
        <FilterBar>
          <Input aria-label={tr("Search")} placeholder="Search number, tenant or unit..." value={q} onChange={(e) => setQ(e.target.value)} />
          <Select aria-label={tr("Type")} value={kind} onChange={(e) => setKind(e.target.value)}><option value="">All types</option>{["MOVE_IN", "MOVE_OUT", "ROUTINE"].map((s) => <option key={s} value={s}>{s}</option>)}</Select>
          <Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["SCHEDULED", "IN_PROGRESS", "COMPLETED", "CANCELLED"].map((s) => <option key={s} value={s}>{s}</option>)}</Select>
          <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} /> {tr("Only mine")}</label>
        </FilterBar>
        <DataTable<Row> rows={list.rows} server={list} onRow={(i) => router.push(`/inspections/${i.id}`)} columns={[
          { label: "Date", sort: "scheduled_on", cell: (i) => <span className="whitespace-nowrap tabular-nums">{fmtDate(i.scheduled_on)} {i.scheduled_time}</span> },
          { label: "Type", cell: (i) => tr(i.inspection_type) },
          { label: "Unit", cell: (i) => <div className="font-medium">{i.unit_code}<div className="text-xs font-normal text-muted-foreground">{i.property_code}</div></div> },
          { label: "Tenant", cell: (i) => <div>{pick(i.tenant_en ?? "—", i.tenant_km)}<div className="text-xs text-muted-foreground">{i.agreement_no}</div></div> },
          { label: "Inspector", cell: (i) => (i.inspector ? pick(i.inspector_en ?? "", i.inspector_km) : "—") },
          { label: "Status", sort: "status", cell: (i) => <div className="flex flex-wrap gap-1"><StatusBadge status={i.status} />{i.agreement_status !== "ACTIVE" && i.status !== "COMPLETED" && i.status !== "CANCELLED" && <Badge tone="amber">Agreement not active</Badge>}</div> },
        ]} />
      </ListCard>
      <FormModal open={creating} onClose={() => setCreating(false)} title="Plan a move-in" note="The inspector gets a notification, and the tenant an e-mail if we have an address." initial={{ scheduled_on: today() }}
        fields={[
          { key: "target", label: "Agreement and unit", type: "select", required: true, wide: true, options: (planning.data?.units ?? []).map((u) => ({ value: `${u.agreement_id}|${u.unit_id}`, label: `${u.unit_code} · ${pick(u.tenant_en ?? "", u.tenant_km)} · ${u.agreement_no} · ${fmtDate(u.start_date)}` })) },
          { key: "scheduled_on", label: "Date", type: "date", required: true }, { key: "scheduled_time", label: "Time", placeholder: "09:30" },
          { key: "inspector_id", label: "Inspector", type: "select", options: (planning.data?.inspectors ?? []).map((p) => ({ value: p.id, label: pick(p.name_en, p.name_km) })) },
        ]}
        onSubmit={async ({ target, ...v }) => { const [agreement_id, unit_id] = String(target).split("|"); router.push(`/inspections/${(await apiSend<{ id: string }>("POST", "/inspections", { ...v, agreement_id, unit_id })).id}`); }} />
    </div>
  );
}

export default function InspectionsPage() {
  return <Suspense fallback={null}><Inspections /></Suspense>;
}
