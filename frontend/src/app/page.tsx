"use client";

import React, { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, CheckCheck, Info, UserSquare2, Users } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { DataTable, FilterBar, Notice, Tabs, useData } from "@/components/form";
import { useProperties } from "@/components/pickers";
import { type Bi, type ReportColumn, type ReportRow, ReportTable } from "@/components/report";
import { Badge, Card, cn, Input, PageHeader, Section, Select, StatCard, Tooltip } from "@/components/ui";
import { query } from "@/lib/api";
import { fmtDateTime, today } from "@/lib/format";

interface CardData { key: string; label: Bi; value: string | number | null; kind: string; definition: Bi; href: string; unit: "money" | "int" | "pct" | "none"; warn: boolean }
interface Board { type: string; currency: string; date_from: string; date_to: string; note: Bi | null; cards: CardData[]; tables: { key: string; title: Bi; columns: ReportColumn[]; rows: ReportRow[]; count: number; href: string }[] }
interface Activity { id: string; action: string; entity_type: string; username: string | null; created_at: string }
interface Summary { kpis: { key: string; label: string; value: number | string; href: string }[]; recent_activity: Activity[] }

const NAMES: Record<string, string> = { management: "Management", property: "Property manager", cashier: "Cashier" };
// The kind says which of the four income figures this is; they are never added together.
const KINDS: Record<string, { label: string; tone: "blue" | "emerald" | "amber" | "indigo" | "slate" | "rose" }> = {
  INVOICED: { label: "Invoiced", tone: "blue" }, COLLECTED: { label: "Cash collected", tone: "emerald" }, RECEIVABLE: { label: "Receivable", tone: "amber" }, RECOGNISED: { label: "Accounting", tone: "indigo" }, LIABILITY: { label: "Liability", tone: "slate" }, EXPENSE: { label: "Expense", tone: "rose" },
};

function Figure({ c, currency }: { c: CardData; currency: string }) {
  const { pick, tr } = useAuth();
  const kind = KINDS[c.kind];
  return <Card className="flex flex-col gap-1.5 p-4">
    <div className="flex items-start justify-between gap-2 text-xs font-medium text-muted-foreground khmer-safe"><span>{pick(c.label.en, c.label.km)}</span>
      {c.definition.en && <Tooltip content={pick(c.definition.en, c.definition.km)}><button type="button" aria-label={`${tr("Definition")}: ${pick(c.definition.en, c.definition.km)}`} className="cursor-help"><Info className="size-3.5" /></button></Tooltip>}</div>
    <div className={cn("text-xl font-semibold tabular-nums", c.warn && "text-danger")}>{c.value === null ? "—" : c.unit === "money" ? <Money v={c.value} c={currency} className="text-xl" /> : c.unit === "pct" ? `${c.value}%` : c.value}</div>
    <div className="mt-auto flex items-center justify-between gap-2">{kind ? <Badge tone={kind.tone}>{tr(kind.label)}</Badge> : <span />}{c.href && <Link href={c.href} className="flex items-center gap-1 text-xs text-primary hover:underline khmer-safe">{tr("Details")} <ArrowUpRight className="size-3" /></Link>}</div>
  </Card>;
}

function BoardView({ type }: { type: string }) {
  const { tr, pick, activeBranchId } = useAuth();
  const properties = useProperties();
  const [month, setMonth] = useState(today().slice(0, 7));
  const [property, setProperty] = useState("");
  const [currency, setCurrency] = useState("USD");
  const [y, m] = (month || today().slice(0, 7)).split("-").map(Number);
  const end = new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10);
  const { data, error } = useData<Board>(`/dashboards/${type}${query({ date_from: `${end.slice(0, 8)}01`, date_to: end, property_id: property, branch_id: property ? null : activeBranchId, currency })}`);
  return <>
    <FilterBar>
      {type !== "cashier" && <Input type="month" aria-label={tr("Month")} value={month} max={today().slice(0, 7)} onChange={(e) => setMonth(e.target.value)} />}
      <Select aria-label={tr("Property")} value={property} onChange={(e) => setProperty(e.target.value)}><option value="">All properties</option>{properties.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
      <Select aria-label={tr("Currency")} value={currency} onChange={(e) => setCurrency(e.target.value)}><option value="USD">USD</option><option value="KHR">KHR</option></Select>
    </FilterBar>
    <Notice>{error}</Notice>{data?.note && <Notice tone="warning">{pick(data.note.en, data.note.km)}</Notice>}
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">{data?.cards.map((c) => <Figure key={c.key} c={c} currency={data.currency} />)}</div>
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">{data?.tables.map((x) => <Section key={x.key} title={pick(x.title.en, x.title.km)} actions={<Link href={x.href} className="text-xs text-primary hover:underline khmer-safe">{x.count > x.rows.length ? tr("All {n}", { n: x.count }) : tr("Details")}</Link>}><ReportTable columns={x.columns} rows={x.rows} currency={data.currency} /></Section>)}</div>
  </>;
}

function Overview() {
  const { can, activeBranchId } = useAuth();
  const { data, error } = useData<Summary>(`/dashboard/summary${query({ branch_id: activeBranchId })}`);
  const ICONS = { tenants: UserSquare2, approvals: CheckCheck } as const;
  return <><Notice>{error}</Notice>
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">{data?.kpis.map((k) => { const Icon = ICONS[k.key as keyof typeof ICONS] ?? Users; return <Link key={k.key} href={k.href}><StatCard label={k.label} value={k.value} icon={<Icon className="size-4" />} /></Link>; })}</div>
    {can("audit") && <Section title="Recent Activity"><DataTable<Activity> rows={data?.recent_activity ?? null} columns={[{ label: "Time", cell: (a) => fmtDateTime(a.created_at) }, { label: "User", cell: (a) => a.username }, { label: "Action", cell: (a) => <span className="font-mono text-xs">{a.action}</span> }, { label: "Entity", cell: (a) => a.entity_type }]} /></Section>}
  </>;
}

export default function DashboardPage() {
  const { data, error } = useData<string[]>("/dashboards");
  const [chosen, setChosen] = useState("");
  const tabs = [...(data ?? []), "overview"];
  const tab = chosen || tabs[0];
  return <div className="space-y-5">
    <PageHeader title="Dashboard" subtitle="Each figure names what it counts" />
    <Notice>{error}</Notice>
    {data && <>{tabs.length > 1 && <Tabs value={tab} onChange={setChosen} tabs={tabs.map((k) => ({ key: k, label: NAMES[k] ?? "Overview" }))} />}{tab === "overview" ? <Overview /> : <BoardView key={tab} type={tab} />}</>}
  </div>;
}
