"use client";

import React, { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { DataTable, FilterBar, ListCard, StatusBadge, useServerList } from "@/components/form";
import { Badge, Input, PageHeader, Select } from "@/components/ui";

interface Row { id: string; agreement_no: string; agreement_status: string; tenant_en: string; tenant_km: string | null; tenant_code: string; property_code: string; required: string; balance: string; currency: string; status: string; pending: number }

function Deposits() {
  const { tr, pick, activeBranchId } = useAuth();
  const router = useRouter();
  const [q, setQ] = useState(useSearchParams().get("q") ?? "");
  const [status, setStatus] = useState("");
  const list = useServerList<Row>("/deposits", { q, status, branch_id: activeBranchId });
  return (
    <div className="space-y-5">
      <PageHeader title="Deposits" subtitle="Money held for tenants. It is not income." icon={ShieldCheck} />
      <ListCard>
        <FilterBar>
          <Input aria-label={tr("Search")} placeholder="Search tenant or agreement..." value={q} onChange={(e) => setQ(e.target.value)} />
          <Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["REQUIRED", "PARTIALLY_HELD", "HELD", "IN_SETTLEMENT", "DISPUTED", "SETTLED", "WAIVED"].map((s) => <option key={s} value={s}>{s}</option>)}</Select>
        </FilterBar>
        <DataTable<Row> rows={list.rows} server={list} onRow={(d) => router.push(`/deposits/${d.id}`)} columns={[
          { label: "Tenant", cell: (d) => <div className="font-medium">{pick(d.tenant_en, d.tenant_km)}<div className="text-xs font-normal text-muted-foreground">{d.tenant_code}</div></div> },
          { label: "Agreement", cell: (d) => <div><span className="font-mono text-xs">{d.agreement_no}</span><div className="text-xs text-muted-foreground">{d.property_code} · {tr(d.agreement_status)}</div></div> },
          { label: "Required", align: "right", cell: (d) => <Money v={d.required} c={d.currency} /> }, { label: "Held", align: "right", cell: (d) => <Money v={d.balance} c={d.currency} className="font-semibold" /> },
          { label: "Status", cell: (d) => <div className="flex flex-wrap gap-1"><StatusBadge status={d.status} />{d.pending > 0 && <Badge tone="amber">Deduction waiting</Badge>}</div> },
        ]} />
      </ListCard>
    </div>
  );
}

export default function DepositsPage() {
  return <Suspense fallback={null}><Deposits /></Suspense>;
}
