"use client";

import React, { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { FileSignature, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, FilterBar, ListCard, StatusBadge, useServerList } from "@/components/form";
import { Badge, Button, Input, PageHeader, Select } from "@/components/ui";
import { fmtDate } from "@/lib/format";

interface Row { id: string; agreement_no: string | null; agreement_type: string; status: string; tenant_en: string | null; tenant_km: string | null; tenant_code: string | null; property_code: string; units: string[]; start_date: string; end_date: string | null; term_flag: string | null; activation_block: string | null }

function Agreements() {
  const { tr, can, pick, activeBranchId } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [type, setType] = useState("");
  const [flag, setFlag] = useState(params.get("flag") ?? "");
  const list = useServerList<Row>("/agreements", { q, status, agreement_type: type, flag, branch_id: activeBranchId });
  return (
    <div className="space-y-5">
      <PageHeader title="Agreements" subtitle="Rental agreements from draft to active" icon={FileSignature}
        action={can("agreements", "create") && <Button onClick={() => router.push("/agreements/new")}><Plus className="size-4" /> {tr("New Agreement")}</Button>} />
      <ListCard>
        <FilterBar>
          <Input aria-label={tr("Search")} placeholder="Search number, tenant or unit..." value={q} onChange={(e) => setQ(e.target.value)} />
          <Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option>{["DRAFT", "PENDING_APPROVAL", "APPROVED", "AWAITING_SIGNATURE", "SCHEDULED", "ACTIVE", "CANCELLED"].map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
          <Select aria-label={tr("Type")} value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">All types</option>{["FIXED_TERM", "MONTH_TO_MONTH", "SHORT_TERM", "COMMERCIAL"].map((s) => <option key={s} value={s}>{s}</option>)}
          </Select>
          <Select aria-label={tr("Needs attention")} value={flag} onChange={(e) => setFlag(e.target.value)}>
            <option value="">With or without attention</option><option value="EXPIRING">Ending within 60 days</option><option value="END_REACHED">End date passed</option><option value="BLOCKED">Cannot start yet</option>
          </Select>
        </FilterBar>
        <DataTable<Row> rows={list.rows} server={list} onRow={(a) => router.push(`/agreements/${a.id}`)} columns={[
          { label: "Number", sort: "agreement_no", cell: (a) => <span className="whitespace-nowrap font-mono text-xs font-semibold">{a.agreement_no ?? tr("Draft")}</span> },
          { label: "Tenant", cell: (a) => <div className="font-medium">{pick(a.tenant_en ?? "—", a.tenant_km)}<div className="text-xs font-normal text-muted-foreground">{a.tenant_code}</div></div> },
          { label: "Units", cell: (a) => <div>{a.units.join(", ")}<div className="text-xs text-muted-foreground">{a.property_code}</div></div> },
          { label: "Type", cell: (a) => tr(a.agreement_type) },
          { label: "Period", sort: "start_date", cell: (a) => <span className="whitespace-nowrap text-xs tabular-nums">{fmtDate(a.start_date)} → {a.end_date ? fmtDate(a.end_date) : tr("no fixed end")}</span> },
          { label: "Status", sort: "status", cell: (a) => <div className="flex flex-wrap gap-1"><StatusBadge status={a.status} />{a.term_flag && <Badge tone="amber">{a.term_flag}</Badge>}{a.activation_block && <Badge tone="rose">{a.activation_block}</Badge>}</div> },
        ]} />
      </ListCard>
    </div>
  );
}

export default function AgreementsPage() {
  return <Suspense fallback={null}><Agreements /></Suspense>;
}
