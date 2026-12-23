"use client";

import React, { use, useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, Pencil, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { DataTable, Details, type Field, Notice, REASON, StatusBadge, Tabs, useAddressText, useData, useDialog, useServerList } from "@/components/form";
import { type Building, type Property, usePropertyFields } from "@/components/property-fields";
import { type Unit, useUnitColumns } from "@/components/unit-fields";
import { Button, PageHeader, Section } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate } from "@/lib/format";

const BUILDING: Field[] = [
  { key: "code", label: "Code", required: true },
  { key: "name_en", label: "Name (EN)", required: true },
  { key: "name_km", label: "Name (KM)" },
  { key: "floor_labels", label: "Floors", type: "list", hint: "Separate with commas, for example G, 1, 2, 3" },
  { key: "is_active", label: "Active", type: "checkbox" },
];

function UnitsTab({ propertyId }: { propertyId: string }) {
  const { tr, can } = useAuth();
  const router = useRouter();
  const list = useServerList<Unit>("/units", { property_id: propertyId });
  const columns = useUnitColumns();
  return (
    <Section title="Units" actions={can("units", "create") && <Button size="sm" onClick={() => router.push(`/units?create=1&property=${propertyId}`)}><Plus className="size-3.5" /> {tr("New Unit")}</Button>}>
      <DataTable<Unit> rows={list.rows} server={list} columns={columns} onRow={(u) => router.push(`/units/${u.id}`)} />
    </Section>
  );
}

export default function PropertyPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick } = useAuth();
  const { data: p, error, reload } = useData<Property>(`/properties/${id}`);
  const { fields } = usePropertyFields();
  const [tab, setTab] = useState<"overview" | "units" | "buildings" | "documents">("overview");
  const [dialog, open] = useDialog();
  const address = useAddressText();
  if (!p) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;

  const next = p.status === "ACTIVE" ? "INACTIVE" : "ACTIVE";
  const save = (b?: Building) => open({
    title: b ? "Edit building" : "New building", fields: b ? BUILDING.map((f) => (f.key === "code" ? { ...f, disabled: true } : f)) : BUILDING, initial: b ?? { is_active: true },
    onSubmit: async (v) => { await apiSend(b ? "PUT" : "POST", `/properties/${id}/buildings${b ? `/${b.id}` : ""}`, b ? { ...v, code: b.code } : v); reload(); },
  });
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={pick(p.name_en, p.name_km)} subtitle={`${p.code} · ${p.branch_code}`} icon={Building2} action={<>
        <StatusBadge status={p.status} />
        {can("properties", "update") && <Button variant="outline" onClick={() => open({ title: "Edit property", maxWidth: "max-w-3xl", fields: fields.map((f) => (f.key === "code" ? { ...f, disabled: true } : f)), initial: p, onSubmit: async (v) => { await apiSend("PATCH", `/properties/${id}`, v, p.row_version); reload(); } })}><Pencil className="size-4" /> {tr("Edit")}</Button>}
        {can("properties", "approve") && <Button variant="outline" onClick={() => open({ title: next === "ACTIVE" ? "Reactivate property" : "Deactivate property", danger: next === "INACTIVE", fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/properties/${id}/status`, { ...v, to_status: next }); reload(); } })}>{tr(next === "ACTIVE" ? "Reactivate" : "Deactivate")}</Button>}
      </>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "overview", label: "Overview" }, ...(can("units") ? [{ key: "units" as const, label: "Units" }] : []), { key: "buildings", label: "Buildings" }, ...(can("documents") ? [{ key: "documents" as const, label: "Documents" }] : [])]} />
      {tab === "overview" && <Section title="Overview"><Details items={[
        ["Name (EN)", p.name_en], ["Name (KM)", p.name_km], ["Type", pick(p.type_name_en, p.type_name_km)], ["Address", address(p.address)], ["Property manager", p.manager_name],
        ["Owner or management entity", p.owner_entity], ["Number of floors", p.floors], ["Acquisition date", fmtDate(p.acquisition_date)], ["Registration no.", p.registration_no], ["Description", p.description], ["Notes", p.notes],
      ]} /></Section>}
      {tab === "units" && <UnitsTab propertyId={id} />}
      {tab === "buildings" && <Section title="Buildings" actions={can("properties", "update") && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("New building")}</Button>}>
        <DataTable<Building> rows={p.buildings ?? []} columns={[
          { label: "Code", sort: "code", cell: (b) => <span className="font-mono text-xs font-semibold">{b.code}</span> },
          { label: "Name", sort: "name_en", cell: (b) => pick(b.name_en, b.name_km) },
          { label: "Floors", cell: (b) => b.floor_labels.join(", ") || "—" },
          { label: "Status", cell: (b) => <StatusBadge status={b.is_active ? "ACTIVE" : "INACTIVE"} /> },
          { label: "Actions", align: "right", cell: (b) => can("properties", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(b)}><Pencil className="size-3.5" /></Button> },
        ]} />
      </Section>}
      {tab === "documents" && <DocumentsPanel entityType="PROPERTY" entityId={id} />}
    </div>
  );
}
