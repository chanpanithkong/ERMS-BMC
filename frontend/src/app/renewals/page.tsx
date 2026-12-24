"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { CalendarClock } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, FilterBar, ListCard, StatusBadge, useServerList } from "@/components/form";
import { cn, PageHeader, Select } from "@/components/ui";
import { fmtDate } from "@/lib/format";

interface Row { id: string; agreement_no: string; tenant_en: string; tenant_km: string | null; tenant_code: string; property_code: string; end_date: string; days_left: number; offer_status: string | null; termination_status: string | null }

export default function RenewalsPage() {
  const { tr, pick } = useAuth();
  const router = useRouter();
  const [days, setDays] = useState("90");
  const list = useServerList<Row>("/renewals", { days });
  return (
    <div className="space-y-5">
      <PageHeader title="Renewals" subtitle="Agreements that end soon and need a decision" icon={CalendarClock} />
      <ListCard>
        <FilterBar><Select aria-label={tr("Period")} value={days} onChange={(e) => setDays(e.target.value)}>{["30", "60", "90", "180", "365"].map((d) => <option key={d} value={d}>{tr("Ends within {n} days", { n: d })}</option>)}</Select></FilterBar>
        <DataTable<Row> rows={list.rows} server={list} onRow={(r) => router.push(`/agreements/${r.id}?tab=end`)} columns={[
          { label: "Tenant", cell: (r) => <div className="font-medium">{pick(r.tenant_en, r.tenant_km)}<div className="text-xs font-normal text-muted-foreground">{r.tenant_code}</div></div> }, { label: "Agreement", cell: (r) => <div className="font-mono text-xs">{r.agreement_no}<div className="text-muted-foreground">{r.property_code}</div></div> },
          { label: "End date", cell: (r) => <div>{fmtDate(r.end_date)}<div className={cn("text-xs khmer-safe", r.days_left < 0 ? "font-semibold text-danger" : r.days_left <= 30 ? "text-warning" : "text-muted-foreground")}>{r.days_left < 0 ? tr("{n} days ago", { n: -r.days_left }) : tr("in {n} days", { n: r.days_left })}</div></div> },
          { label: "Renewal offer", cell: (r) => (r.offer_status ? <StatusBadge status={r.offer_status} /> : "—") }, { label: "Termination", cell: (r) => (r.termination_status ? <StatusBadge status={r.termination_status} /> : "—") },
        ]} />
      </ListCard>
    </div>
  );
}
