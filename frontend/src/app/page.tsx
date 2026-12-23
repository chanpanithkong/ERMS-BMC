"use client";

import React from "react";
import Link from "next/link";
import { Building2, CalendarClock, CheckCheck, ClipboardCheck, DoorOpen, FileSignature, Flag, Percent, Users, UserSquare2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Donut } from "@/components/charts";
import { DataTable, Notice, useData } from "@/components/form";
import { PageHeader, Section, StatCard } from "@/components/ui";
import { query } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

interface Activity { id: string; action: string; entity_type: string; username: string | null; created_at: string }
interface Summary {
  kpis: { key: string; label: string; value: number | string; href: string }[];
  charts: { properties_by_type?: { label_en: string; label_km: string; value: number }[]; units_by_status?: { status: string; value: number }[]; tenants_by_status?: { status: string; value: number }[] };
  recent_activity: Activity[];
}
const ICONS = { properties: Building2, tenants: UserSquare2, flagged: Flag, approvals: CheckCheck, users: Users, vacant: DoorOpen, occupancy: Percent, agreements: FileSignature, expiring: CalendarClock, move_ins: ClipboardCheck };

export default function DashboardPage() {
  const { tr, ts, pick, can, activeBranchId } = useAuth();
  const { data, error } = useData<Summary>(`/dashboard/summary${query({ branch_id: activeBranchId })}`);
  const { properties_by_type: types, tenants_by_status: tenants, units_by_status: units } = data?.charts ?? {};
  const sum = (rows: { value: number }[]) => String(rows.reduce((n, r) => n + r.value, 0));
  return (
    <div className="space-y-5">
      <PageHeader title="Dashboard" subtitle="Key figures and recent activity" />
      <Notice>{error}</Notice>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {data?.kpis.map((k) => {
          const Icon = ICONS[k.key as keyof typeof ICONS] ?? Users;
          return <Link key={k.key} href={k.href}><StatCard label={k.label} value={k.value} accent={k.key === "flagged" ? "danger" : ["approvals", "expiring"].includes(k.key) ? "warning" : "emerald"} icon={<Icon className="size-4" />} /></Link>;
        })}
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {!!units?.length && <Section title="Units by status"><Donut data={units.map((t) => ({ name: ts(t.status), value: t.value }))} centre={sum(units)} sub={tr("Units")} /></Section>}
        {!!types?.length && <Section title="Properties by type"><Donut data={types.map((t) => ({ name: pick(t.label_en, t.label_km), value: t.value }))} centre={sum(types)} sub={tr("Properties")} /></Section>}
        {!!tenants?.length && <Section title="Tenants by status"><Donut data={tenants.map((t) => ({ name: ts(t.status), value: t.value }))} centre={sum(tenants)} sub={tr("Tenants")} /></Section>}
      </div>
      {can("audit") && (
        <Section title="Recent Activity">
          <DataTable<Activity> rows={data?.recent_activity ?? null} columns={[
            { label: "Time", cell: (a) => fmtDateTime(a.created_at) },
            { label: "User", cell: (a) => a.username },
            { label: "Action", cell: (a) => <span className="font-mono text-xs">{a.action}</span> },
            { label: "Entity", cell: (a) => a.entity_type },
          ]} />
        </Section>
      )}
    </div>
  );
}
