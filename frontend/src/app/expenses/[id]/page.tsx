"use client";

import React, { use } from "react";
import Link from "next/link";
import { Ban, Undo2, Wallet } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { decideSpec, Money, PAYOUT, payoutInitial, type Pending } from "@/components/finance";
import { DataTable, Details, Notice, REASON, StatusBadge, useData, useDialog } from "@/components/form";
import { Badge, Button, PageHeader, Section } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate } from "@/lib/format";

interface Line { id: string; property_code: string; unit_code: string | null; amount: string }
interface Payment { id: string; paid_on: string; amount: string; method: string; reference: string | null; bank_name: string | null; paid_by: string | null; reversed: boolean }
interface Expense { id: string; expense_no: string; description: string; status: string; expense_date: string; due_date: string | null; currency: string; amount: string; tax_amount: string; total: string; paid: string; open: string; property_id: string; property_code: string; property_en: string; property_km: string | null; unit_code: string | null; category_en: string; category_km: string | null;
  is_capital: boolean; vendor_name: string | null; vendor_invoice_no: string | null; maintenance_request_id: string | null; over_budget: boolean; cancel_reason: string | null; created_by_name: string | null; allocation: { method: string } | null; pending_request: Pending | null; lines: Line[]; payments: Payment[] }

export default function ExpensePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, pick, can } = useAuth();
  const { data: e, error, reload } = useData<Expense>(`/expenses/${id}`);
  const banks = useData<{ id: string; name: string; currency: string }[]>(can("expenses", "process") ? "/bank-accounts" : null);
  const [dialog, open] = useDialog();
  if (!e) return error ? <Notice>{error}</Notice> : null;
  const payable = ["APPROVED", "PARTIALLY_PAID"].includes(e.status);
  const decide = (yes: boolean) => open(decideSpec(e.pending_request!, yes, reload, `/expenses/${id}/approve`, { decision: yes ? "APPROVE" : "REJECT" }));
  return <div className="space-y-5">
    {dialog}
    <PageHeader title={e.expense_no} subtitle={e.description} icon={Wallet} action={<div className="flex flex-wrap items-center gap-2"><StatusBadge status={e.status} />
      {e.pending_request?.can_decide && <><Button onClick={() => decide(true)}>{tr("Approve")}</Button><Button variant="outline" onClick={() => decide(false)}>{tr("Reject")}</Button></>}
      {payable && can("expenses", "process") && <Button onClick={() => open({ title: "Pay the vendor", initial: { ...payoutInitial(), amount: e.open }, fields: [{ key: "amount", label: "Amount", type: "number", required: true }, ...PAYOUT, { key: "bank_account_id", label: "Bank account", type: "select", when: (v) => v.method !== "CASH", options: (banks.data ?? []).filter((b) => b.currency === e.currency).map((b) => ({ value: b.id, label: b.name })) }], note: "Records a payment that was made. It does not move money.", onSubmit: async (v) => { await apiSend("POST", `/expenses/${id}/pay`, v); reload(); } })}><Wallet className="size-4" /> {tr("Record payment")}</Button>}
      {!e.maintenance_request_id && (e.status === "PENDING" || (e.status === "APPROVED" && !Number(e.paid))) && can("expenses", "update") && <Button variant="outline" onClick={() => open({ title: "Cancel expense", danger: true, fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/expenses/${id}/cancel`, v); reload(); } })}><Ban className="size-4" /> {tr("Cancel")}</Button>}</div>} />
    {e.pending_request && !e.pending_request.can_decide && <Notice tone="warning">{tr("Waiting for approval by")}: {e.pending_request.approver_roles?.join(", ")}</Notice>}
    {e.over_budget && <Notice tone="warning">{tr("This expense is above the budget of the year.")}</Notice>}{e.cancel_reason && <Notice tone="warning">{e.cancel_reason}</Notice>}
    <Section title="Expense"><Details items={[["Property", `${e.property_code} · ${pick(e.property_en, e.property_km)}`], ["Unit", e.unit_code], ["Category", <span key="c">{pick(e.category_en, e.category_km)} {e.is_capital && <Badge tone="blue">Capital</Badge>}</span>], ["Vendor", e.vendor_name], ["Vendor invoice no.", e.vendor_invoice_no], ["Expense date", fmtDate(e.expense_date)], ["Pay until", e.due_date && fmtDate(e.due_date)],
      ["Amount without tax", <Money key="a" v={e.amount} c={e.currency} />], ["Tax", <Money key="t" v={e.tax_amount} c={e.currency} />], ["Total", <Money key="s" v={e.total} c={e.currency} className="font-semibold" />], ["Paid", <Money key="p" v={e.paid} c={e.currency} />], ["Still open", <Money key="o" v={e.open} c={e.currency} />], ["Entered by", e.created_by_name], ["Comes from", e.maintenance_request_id && <Link key="m" className="text-primary underline" href={`/maintenance/${e.maintenance_request_id}`}>{tr("Maintenance request")}</Link>]]} /></Section>
    {(e.lines.length > 1 || e.allocation) && <Section title="Shares" description={e.allocation ? e.allocation.method : undefined}><DataTable<Line> rows={e.lines} columns={[{ label: "Property", cell: (l) => l.property_code }, { label: "Unit", cell: (l) => l.unit_code }, { label: "Amount", align: "right", cell: (l) => <Money v={l.amount} c={e.currency} /> }]} /></Section>}
    <Section title="Payments"><DataTable<Payment> rows={e.payments} columns={[{ label: "Date", cell: (p) => fmtDate(p.paid_on) }, { label: "Method", cell: (p) => <div>{tr(p.method)}<div className="text-xs text-muted-foreground">{[p.bank_name, p.reference].filter(Boolean).join(" · ")}</div></div> }, { label: "Entered by", cell: (p) => p.paid_by }, { label: "Amount", align: "right", cell: (p) => <Money v={p.amount} c={e.currency} /> }, { label: "Status", cell: (p) => <StatusBadge status={p.reversed ? "REVERSED" : "PAID"} /> },
      { label: "Actions", align: "right", cell: (p) => !p.reversed && can("expenses", "process") && <Button size="sm" variant="outline" tooltip={tr("Reverse")} onClick={() => open({ title: "Reverse payment", danger: true, fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/expenses/${id}/payments/${p.id}/reverse`, v); reload(); } })}><Undo2 className="size-3.5" /></Button> }]} /></Section>
    {can("documents") && <DocumentsPanel entityType="EXPENSE" entityId={id} />}
  </div>;
}
