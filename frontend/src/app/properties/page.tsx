"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Building2, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, FilterBar, FormModal, ListCard, StatusBadge, useAddressText, useServerList } from "@/components/form";
import { type Property, usePropertyFields } from "@/components/property-fields";
import { Button, Input, PageHeader, Select } from "@/components/ui";
import { apiSend } from "@/lib/api";

function Properties() {
  const { tr, can, pick, activeBranchId } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("ACTIVE");
  const [creating, setCreating] = useState(false);
  const list = useServerList<Property>("/properties", { q, property_type_id: type, status, branch_id: activeBranchId });
  const { fields, types } = usePropertyFields();
  const address = useAddressText();
  useEffect(() => { if (params.get("create") === "1") setCreating(true); }, [params]);

  return (
    <div className="space-y-5">
      <PageHeader title="Properties" subtitle="Properties and buildings in your branches" icon={Building2}
        action={can("properties", "create") && <Button onClick={() => setCreating(true)}><Plus className="size-4" /> {tr("New Property")}</Button>} />
      <ListCard>
        <FilterBar>
          <Input aria-label={tr("Search")} placeholder="Search code, name or owner..." value={q} onChange={(e) => setQ(e.target.value)} />
          <Select aria-label={tr("Type")} value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">All types</option>
            {types.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
          </Select>
          <Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option><option value="ACTIVE">ACTIVE</option><option value="INACTIVE">INACTIVE</option>
          </Select>
        </FilterBar>
        <DataTable<Property> rows={list.rows} server={list} onRow={(p) => router.push(`/properties/${p.id}`)} columns={[
          { label: "Code", sort: "code", cell: (p) => <span className="whitespace-nowrap font-mono text-xs font-semibold">{p.code}</span> },
          { label: "Name", sort: "name_en", cell: (p) => <span className="font-medium">{pick(p.name_en, p.name_km)}</span> },
          { label: "Type", cell: (p) => pick(p.type_name_en, p.type_name_km) },
          { label: "Branch", cell: (p) => p.branch_code },
          { label: "Address", cell: (p) => <span className="text-xs text-muted-foreground">{address(p.address)}</span> },
          { label: "Manager", cell: (p) => p.manager_name ?? "—" },
          { label: "Status", sort: "status", cell: (p) => <StatusBadge status={p.status} /> },
        ]} />
      </ListCard>
      <FormModal open={creating} onClose={() => setCreating(false)} title="New Property" maxWidth="max-w-3xl" fields={fields} initial={{ branch_id: activeBranchId }}
        onSubmit={async (v) => router.push(`/properties/${(await apiSend<Property>("POST", "/properties", v)).id}`)} />
    </div>
  );
}

export default function PropertiesPage() {
  return <Suspense fallback={null}><Properties /></Suspense>;
}
