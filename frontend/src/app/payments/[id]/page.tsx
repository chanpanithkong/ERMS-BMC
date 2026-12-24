"use client";

import React, { use, useState } from "react";
import Link from "next/link";
import { Banknote } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { choices, DecideButtons, Money, type Pending, PrintButton } from "@/components/finance";
import { DataTable, Details, Notice, REASON, StatusBadge, useData, useDialog } from "@/components/form";
import { Button, PageHeader, Section } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";

interface Allocation { id: string; invoice_id: string; invoice_no: string; invoice_type: string; amount: string; net: string; allocated_on: string; by: string | null }
interface Payment {
  id: string; payment_no: string; status: string; tenant_id: string | null; tenant_en: string | null; tenant_km: string | null; tenant_code: string | null; property_code: string; payment_date: string; method: string; reference: string | null; amount: string; currency: string; tendered_amount: string; tendered_currency: string; exchange_rate: string | null; rate_source: string | null; rounding_difference: string;
  notes: string | null; received_by: string | null; bank_account: string | null; session_no: string | null; receipt: { id: string; receipt_no: string; print_count: number } | null; allocations: Allocation[]; credits: { id: string; remaining: string; currency: string }[]; journals: { id: string; entry_no: string; entry_date: string; description: string }[]; pending_request: Pending | null; reversal_reason?: string | null;
}

export default function PaymentPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick } = useAuth();
  const { data: p, error, reload } = useData<Payment>(`/payments/${id}`);
  const [dialog, open] = useDialog();
  const [msg, setMsg] = useState("");
  if (!p) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;
  const placed = Object.values(Object.fromEntries(p.allocations.map((a) => [a.invoice_id, a]))).filter((a) => Number(a.net) > 0);
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={p.payment_no} subtitle={p.tenant_en ? `${pick(p.tenant_en, p.tenant_km)} · ${p.property_code}` : "Unknown sender"} icon={Banknote} action={<>
        <StatusBadge status={p.status} /><DecideButtons p={p.pending_request} open={open} done={reload} />
        {p.receipt && <PrintButton label="Print receipt" path={`/receipts/${p.receipt.id}/pdf`} name={p.receipt.receipt_no} open={open} done={reload} fields={[{ key: "format", label: "Paper", type: "select", required: true, options: choices("A4", "80MM") }]} />}
        {p.status === "COMPLETED" && can("payments", "update") && !!placed.length && <Button variant="outline" onClick={() => open({ title: "Take off an invoice", note: "The amount becomes tenant credit. From there it can pay another invoice.", fields: placed.map((a) => ({ key: a.invoice_id, label: `${a.invoice_no} (${fmtNumber(a.net, 2)})`, type: "number" })), onSubmit: async (v) => { await apiSend("POST", `/payments/${id}/allocate`, { remove: Object.entries(v).filter(([, x]) => Number(x) > 0).map(([k, x]) => ({ invoice_id: k, amount: x })) }); reload(); } })}>{tr("Take off an invoice")}</Button>}
        {p.status === "COMPLETED" && can("payment_reversals", "create") && !p.pending_request && <Button variant="outline" onClick={() => open({ title: "Reverse the payment", danger: true, submitLabel: "Send for approval", note: "The payment and its receipt stay on record. The invoices are owed again.", fields: [...REASON, { key: "evidence", label: "Evidence" }], onSubmit: async (v) => { await apiSend("POST", `/payments/${id}/reverse`, v); setMsg(tr("The request was sent for approval.")); reload(); } })}>{tr("Reverse the payment")}</Button>}
      </>} />
      <Notice tone="success">{msg}</Notice>
      {p.pending_request && !p.pending_request.can_decide && <Notice tone="warning">{tr("Waiting for approval")}: {tr(p.pending_request.request_type)}</Notice>}
      <Section title="Details"><Details items={[
        ["Amount", <Money key="a" v={p.amount} c={p.currency} className="font-semibold" />], ...(p.tendered_currency !== p.currency ? [["Received in", <Money key="t" v={p.tendered_amount} c={p.tendered_currency} />], ["Exchange rate", `${fmtNumber(p.exchange_rate)} (${p.rate_source})`], ["Rounding difference", p.rounding_difference]] as [string, React.ReactNode][] : []),
        ["Date", fmtDate(p.payment_date)], ["Method", tr(p.method)], ["Reference", p.reference], ["Bank account", p.bank_account], ["Session", p.session_no], ["Receipt", p.receipt?.receipt_no], ["Received by", p.received_by], ["Tenant", p.tenant_id && <Link className="text-primary hover:underline" href={`/tenants/${p.tenant_id}`}>{p.tenant_code}</Link>], ["Notes", p.notes],
      ]} /></Section>
      <Section title="Invoices paid"><DataTable<Allocation> rows={p.allocations} columns={[
        { label: "Invoice", cell: (a) => (can("invoices") ? <Link className="text-primary hover:underline" href={`/invoices/${a.invoice_id}`}>{a.invoice_no}</Link> : a.invoice_no) }, { label: "Type", cell: (a) => tr(a.invoice_type) }, { label: "Date", cell: (a) => fmtDate(a.allocated_on) }, { label: "User", cell: (a) => a.by ?? "—" }, { label: "Amount", align: "right", cell: (a) => <Money v={a.amount} /> },
      ]} />{p.credits.filter((c) => Number(c.remaining) > 0).map((c) => <p key={c.id} className="mt-3 text-sm khmer-safe">{tr("Kept as tenant credit")}: <Money v={c.remaining} c={c.currency} /></p>)}</Section>
      {!!p.journals.length && <Section title="Journals"><DataTable rows={p.journals} columns={[{ label: "Number", cell: (j) => <Link className="text-primary hover:underline" href={`/accounting?journal=${j.id}`}>{j.entry_no}</Link> }, { label: "Date", cell: (j) => fmtDate(j.entry_date) }, { label: "Description", cell: (j) => j.description }]} /></Section>}
    </div>
  );
}
