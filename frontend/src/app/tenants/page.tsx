"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Download, Plus, UserSquare2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, type Field, FilterBar, FormModal, ListCard, Notice, StatusBadge, useServerList, type Values } from "@/components/form";
import { type TenantRow, useTenantFields } from "@/components/tenant-fields";
import { Button, Input, PageHeader, Select } from "@/components/ui";
import { apiSend, downloadFile, errorText, query } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

function Tenants() {
  const { tr, can, pick, branches, activeBranchId } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [status, setStatus] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const filters = { q, tenant_type: type, status, branch_id: activeBranchId };
  const list = useServerList<TenantRow>("/tenants", filters);
  const base = useTenantFields();
  useEffect(() => {
    if (params.get("create") === "1") setCreating(true);
    if (params.get("q")) setQ(params.get("q") ?? "");
  }, [params]);

  const business = (v: Values) => v.tenant_type === "BUSINESS";
  const person = (v: Values) => !business(v);
  const fields: Field[] = [
    { key: "tenant_type", label: "Tenant type", type: "select", required: true, options: [{ value: "INDIVIDUAL", label: "INDIVIDUAL" }, { value: "BUSINESS", label: "BUSINESS" }] },
    { key: "branch_id", label: "Branch", type: "select", required: true, options: branches.map((b) => ({ value: b.id, label: `${b.code} · ${pick(b.name_en, b.name_km)}` })) },
    ...base,
    { key: "phone", label: "Phone", required: true, placeholder: "012345678" },
    { key: "email", label: "E-mail", type: "email" },
    ...(can("tenant_sensitive", "update") ? [
      { key: "id_type", label: "ID type", type: "select" as const, when: person, options: ["NATIONAL_ID", "PASSPORT", "RESIDENCE_CARD", "DRIVING_LICENCE", "OTHER"].map((v) => ({ value: v, label: v })) },
      { key: "id_number", label: "ID number", required: true, when: (v: Values) => person(v) && Boolean(v.id_type) },
      { key: "issuing_country", label: "Issuing country", required: true, when: (v: Values) => person(v) && Boolean(v.id_type) },
      { key: "id_expiry", label: "Expiry date", type: "date" as const, when: (v: Values) => person(v) && Boolean(v.id_type) },
    ] : []),
    { key: "rel_name", label: "Emergency contact", when: person },
    { key: "agent_name", label: "Authorised representative", when: business },
    { key: "rel_phone", label: "Their phone", when: (v) => Boolean(v.rel_name || v.agent_name) },
    { key: "address", label: "Address", type: "address" },
  ];

  const create = async (v: Values) => {
    const { phone, email, id_type, id_number, issuing_country, id_expiry, rel_name, agent_name, rel_phone, address, ...rest } = v;
    const name = rel_name || agent_name;
    const hasAddress = [address.en, address.km].some((p) => Object.values(p).some(Boolean));
    const made = await apiSend<{ id: string }>("POST", "/tenants", {
      ...rest,
      contacts: [{ contact_type: "PHONE", value: phone, is_primary: true }, ...(email ? [{ contact_type: "EMAIL", value: email }] : [])],
      identification: id_type ? { id_type, id_number, issuing_country, expiry_date: id_expiry } : null,
      relationships: name ? [{ relation_type: rel_name ? "EMERGENCY_CONTACT" : "REPRESENTATIVE", name, phone: rel_phone }] : [],
      addresses: hasAddress ? [{ address_type: business(v) ? "BUSINESS" : "RESIDENTIAL", address }] : [],
    });
    router.push(`/tenants/${made.id}`);
  };

  return (
    <div className="space-y-5">
      <PageHeader title="Tenants" subtitle="Individuals and businesses registered by your branches" icon={UserSquare2} action={<>
        {can("tenants", "export") && <Button variant="outline" onClick={() => { setError(""); downloadFile(`/tenants/export${query(filters)}`, "tenants.xlsx").catch((e) => setError(errorText(e))); }}><Download className="size-4" /> Excel</Button>}
        {can("tenants", "create") && <Button onClick={() => setCreating(true)}><Plus className="size-4" /> {tr("New Tenant")}</Button>}
      </>} />
      <Notice>{error}</Notice>
      <ListCard>
        <FilterBar>
          <Input aria-label={tr("Search")} placeholder={can("tenant_details") ? "Search code, name or phone..." : "Search code or name..."} value={q} onChange={(e) => setQ(e.target.value)} />
          <Select aria-label={tr("Tenant type")} value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">All types</option><option value="INDIVIDUAL">INDIVIDUAL</option><option value="BUSINESS">BUSINESS</option>
          </Select>
          <Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option>
            {["PROSPECT", "ACTIVE", "FORMER", "INACTIVE", "FLAGGED"].map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
        </FilterBar>
        <DataTable<TenantRow> rows={list.rows} server={list} onRow={(t) => router.push(`/tenants/${t.id}`)} columns={[
          { label: "Code", sort: "tenant_code", cell: (t) => <span className="whitespace-nowrap font-mono text-xs font-semibold">{t.tenant_code}</span> },
          { label: "Name", sort: "name_en", cell: (t) => <div><div className="font-medium">{t.name_en}</div><div className="text-xs text-muted-foreground khmer-safe">{t.name_km}</div></div> },
          { label: "Tenant type", cell: (t) => tr(t.tenant_type) },
          ...(can("tenant_details") ? [{ label: "Phone", cell: (t: TenantRow) => <span className="tabular-nums">{t.phone ?? "—"}</span> }] : []),
          { label: "Branch", cell: (t) => t.branch_code },
          { label: "Status", sort: "status", cell: (t) => <StatusBadge status={t.status} /> },
          { label: "Registered", sort: "created_at", cell: (t) => <span className="text-xs tabular-nums">{fmtDateTime(t.created_at)}</span> },
        ]} />
      </ListCard>
      <FormModal open={creating} onClose={() => setCreating(false)} title="New Tenant" maxWidth="max-w-3xl" submitLabel="Register" fields={fields} onSubmit={create}
        initial={{ tenant_type: "INDIVIDUAL", preferred_lang: "km", issuing_country: "Cambodia", branch_id: activeBranchId || (branches.length === 1 ? branches[0].id : "") }} />
    </div>
  );
}

export default function TenantsPage() {
  return <Suspense fallback={null}><Tenants /></Suspense>;
}
