"use client";

import React, { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { CalendarCheck, Plus, ReceiptText } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { DataTable, FilterBar, ListCard, StatusBadge, Tabs, useServerList } from "@/components/form";
import { Badge, Button, Input, PageHeader, Select } from "@/components/ui";
import { fmtDate } from "@/lib/format";

interface Row { id: string; invoice_no: string | null; invoice_type: string; status: string; tenant_en: string; tenant_km: string | null; tenant_code: string; property_code: string; agreement_no: string | null; issue_date: string | null; due_date: string; period_start: string | null; total: string; outstanding: string; currency: string; overdue: boolean; days_overdue: number }
interface Note { id: string; credit_note_no: string | null; kind: string; invoice_no: string; tenant_en: string; tenant_km: string | null; issue_date: string | null; total: string; currency: string; status: string; reason: string; invoice_id: string }

function Invoices() {
  const { tr, can, pick, activeBranchId } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [tab, setTab] = useState<"invoices" | "notes">("invoices");
  const [q, setQ] = useState(params.get("q") ?? "");
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [type, setType] = useState(params.get("type") ?? "");
  const [overdue, setOverdue] = useState(params.get("overdue") === "true");
  const list = useServerList<Row>("/invoices", { q, status, invoice_type: type, overdue: overdue || null, branch_id: activeBranchId });
  return (
    <div className="space-y-5">
      <PageHeader title="Invoices" subtitle="What tenants are asked to pay" icon={ReceiptText} action={<>
        {can("invoices", "process") && <Button variant="outline" onClick={() => router.push("/billing-runs")}><CalendarCheck className="size-4" /> {tr("Billing Run")}</Button>}
        {can("invoices", "create") && <Button onClick={() => router.push("/invoices/new")}><Plus className="size-4" /> {tr("New Invoice")}</Button>}
      </>} />
      {can("credit_notes") && <Tabs value={tab} onChange={setTab} tabs={[{ key: "invoices", label: "Invoices" }, { key: "notes", label: "Credit notes and write-offs" }]} />}
      {tab === "notes" ? <Notes /> : <ListCard>
        <FilterBar>
          <Input aria-label={tr("Search")} placeholder="Search number or tenant..." value={q} onChange={(e) => setQ(e.target.value)} />
          <Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["DRAFT", "ISSUED", "PARTIALLY_PAID", "PAID", "CANCELLED"].map((s) => <option key={s} value={s}>{s}</option>)}</Select>
          <Select aria-label={tr("Type")} value={type} onChange={(e) => setType(e.target.value)}><option value="">All types</option>{["RENT", "UTILITY", "SERVICE", "LATE_FEE", "DEPOSIT_REQUEST", "ADVANCE_RENT", "OTHER"].map((s) => <option key={s} value={s}>{s}</option>)}</Select>
          <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={overdue} onChange={(e) => setOverdue(e.target.checked)} /> {tr("Only overdue")}</label>
        </FilterBar>
        {!!list.meta?.totals?.length && <div className="mb-3 flex flex-wrap gap-x-6 gap-y-1 text-sm khmer-safe">{list.meta.totals.map((t) => <span key={t.currency}>{tr("Invoiced")}: <Money v={t.total} c={t.currency} className="font-semibold" /> · {tr("Outstanding")}: <Money v={t.outstanding} c={t.currency} className="font-semibold" /></span>)}</div>}
        <DataTable<Row> rows={list.rows} server={list} onRow={(i) => router.push(`/invoices/${i.id}`)} columns={[
          { label: "Number", sort: "invoice_no", cell: (i) => <div className="whitespace-nowrap"><span className="font-mono text-xs font-semibold">{i.invoice_no ?? tr("Draft")}</span><div className="text-xs text-muted-foreground">{tr(i.invoice_type)}</div></div> },
          { label: "Tenant", cell: (i) => <div className="font-medium">{pick(i.tenant_en, i.tenant_km)}<div className="text-xs font-normal text-muted-foreground">{i.property_code}{i.agreement_no && ` · ${i.agreement_no}`}</div></div> },
          { label: "Issued", sort: "issue_date", cell: (i) => <span className="tabular-nums">{fmtDate(i.issue_date)}</span> },
          { label: "Due date", sort: "due_date", cell: (i) => <span className={i.overdue ? "text-danger tabular-nums" : "tabular-nums"}>{fmtDate(i.due_date)}</span> },
          { label: "Total", sort: "total", align: "right", cell: (i) => <Money v={i.total} c={i.currency} /> },
          { label: "Outstanding", sort: "outstanding", align: "right", cell: (i) => <Money v={i.outstanding} c={i.currency} /> },
          { label: "Status", sort: "status", cell: (i) => <div className="flex flex-wrap gap-1"><StatusBadge status={i.status} />{i.overdue && <Badge tone="rose">{tr("{n} days overdue", { n: i.days_overdue })}</Badge>}</div> },
        ]} />
      </ListCard>}
    </div>
  );
}

function Notes() {
  const { pick, tr } = useAuth();
  const router = useRouter();
  const list = useServerList<Note>("/credit-notes", {});
  return <ListCard><DataTable<Note> rows={list.rows} server={list} onRow={(n) => router.push(`/invoices/${n.invoice_id}`)} columns={[
    { label: "Number", cell: (n) => <span className="font-mono text-xs font-semibold">{n.credit_note_no ?? "—"}</span> }, { label: "Type", cell: (n) => tr(n.kind === "CREDIT" ? "CREDIT_NOTE" : n.kind) }, { label: "Invoice", cell: (n) => n.invoice_no },
    { label: "Tenant", cell: (n) => pick(n.tenant_en, n.tenant_km) }, { label: "Reason", cell: (n) => n.reason }, { label: "Total", align: "right", cell: (n) => <Money v={n.total} c={n.currency} /> }, { label: "Status", cell: (n) => <StatusBadge status={n.status} /> },
  ]} /></ListCard>;
}

export default function InvoicesPage() {
  return <Suspense fallback={null}><Invoices /></Suspense>;
}
