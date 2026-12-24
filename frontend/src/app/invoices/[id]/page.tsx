"use client";

import React, { use, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { HandCoins, Pencil, ReceiptText } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DecideButtons, Money, type Pending, PrintButton } from "@/components/finance";
import { DataTable, Details, type Field, Notice, REASON, StatusBadge, useData, useDialog } from "@/components/form";
import { Badge, Button, PageHeader, Section } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";

interface Line { id: string; line_no: number; charge_code: string; description: string; quantity: string; unit_price: string; discount: string; tax_amount: string; amount: string; credited: string; unit_code: string | null; period_start: string | null; period_end: string | null; source: string }
interface Invoice {
  id: string; invoice_no: string | null; invoice_type: string; status: string; tenant_id: string; tenant_en: string; tenant_km: string | null; tenant_code: string; property_code: string; agreement_id: string | null; agreement_no: string | null; currency: string; issue_date: string | null; due_date: string; period_start: string | null; period_end: string | null; notes: string | null; cancel_reason: string | null;
  subtotal: string; discount: string; tax_total: string; total: string; settled: string; credited: string; written_off: string; outstanding: string; khr_rate: string | null; overdue: boolean; days_overdue: number; print_count: number; issued_by_name: string | null; pending_request: Pending | null; lines: Line[];
  allocations: { id: string; source: string; amount: string; allocated_on: string; payment_id: string | null; payment_no: string | null; method: string | null }[]; credit_notes: { id: string; credit_note_no: string | null; kind: string; status: string; total: string; reason: string; issue_date: string | null }[];
  related: { id: string; invoice_no: string | null; invoice_type: string; status: string; total: string }[]; journals: { id: string; entry_no: string; entry_date: string; description: string }[];
}

export default function InvoicePage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick } = useAuth();
  const router = useRouter();
  const { data: i, error, reload } = useData<Invoice>(`/invoices/${id}`);
  const [dialog, open] = useDialog();
  const [msg, setMsg] = useState("");
  const [failure, setFailure] = useState("");
  if (!i) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;
  const asksMoney = ["DEPOSIT_REQUEST", "ADVANCE_RENT"].includes(i.invoice_type);
  const issued = !["DRAFT", "CANCELLED"].includes(i.status);
  const done = (r?: { status?: string; approval_request_id?: string | null }) => { setMsg(r?.approval_request_id || r?.status === "PENDING" ? tr("The request was sent for approval.") : ""); reload(); };
  const credit = () => {
    const left = i.lines.filter((l) => Number(l.amount) - Number(l.discount) - Number(l.credited) > 0);
    const fields: Field[] = [...left.map((l): Field => ({ key: l.id, label: `${l.description} (${fmtNumber((Number(l.amount) - Number(l.discount) - Number(l.credited)).toFixed(2), 2)})`, type: "number", wide: true })), ...REASON];
    open({ title: "Credit note", submitLabel: "Create credit note", note: "Enter how much to take off each line. Tax follows. What was already paid becomes tenant credit.", fields, onSubmit: async ({ reason, ...v }) => done(await apiSend("POST", "/credit-notes", { invoice_id: id, reason, lines: Object.entries(v).filter(([, x]) => Number(x) > 0).map(([k, x]) => ({ invoice_line_id: k, amount: x })) })) });
  };
  const sums: [string, string, boolean?][] = [["Subtotal", i.subtotal], ...(Number(i.discount) ? [["Discount", `-${i.discount}`] as [string, string]] : []), ...(Number(i.tax_total) ? [["Tax", i.tax_total] as [string, string]] : []), ["Total", i.total, true], ["Paid", i.settled], ...(Number(i.credited) ? [["Credited", i.credited] as [string, string]] : []), ...(Number(i.written_off) ? [["Written off", i.written_off] as [string, string]] : []), ["Outstanding", i.outstanding, true]];
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={i.invoice_no ?? tr("Draft invoice")} subtitle={`${pick(i.tenant_en, i.tenant_km)} · ${i.property_code} · ${tr(i.invoice_type)}`} icon={ReceiptText} action={<>
        <StatusBadge status={i.status} />{i.overdue && <Badge tone="rose">{tr("{n} days overdue", { n: i.days_overdue })}</Badge>}
        <DecideButtons p={i.pending_request} open={open} done={reload} />
        {i.status === "DRAFT" && can("invoices", "process") && <Button onClick={() => { setFailure(""); apiSend("POST", `/invoices/${id}/issue`).then(reload).catch((e) => setFailure(errorText(e))); }}>{tr("Issue")}</Button>}
        {i.status === "DRAFT" && can("invoices", "update") && i.lines.every((l) => l.source === "MANUAL") && <Button variant="outline" onClick={() => router.push(`/invoices/new?edit=${id}`)}><Pencil className="size-4" /> {tr("Edit")}</Button>}
        {issued && Number(i.outstanding) > 0 && can("payments", "create") && <Button onClick={() => router.push(`/payments/new?tenant=${i.tenant_id}&invoice=${id}`)}><HandCoins className="size-4" /> {tr("Collect Payment")}</Button>}
        <PrintButton path={`/invoices/${id}/pdf`} name={i.invoice_no ?? "invoice-draft"} open={open} done={reload} />
        {issued && !asksMoney && can("credit_notes", "create") && !i.pending_request && <Button variant="outline" onClick={credit}>{tr("Credit note")}</Button>}
        {i.overdue && !asksMoney && can("credit_notes", "create") && <Button variant="outline" onClick={() => open({ title: "Write off", danger: true, note: "For money that will not come in any more. Someone else has to approve it.", fields: [{ key: "amount", label: "Amount", type: "number", required: true }, ...REASON], initial: { amount: i.outstanding }, onSubmit: async (v) => done(await apiSend("POST", `/invoices/${id}/write-off`, v)) })}>{tr("Write off")}</Button>}
        {["DRAFT", "ISSUED"].includes(i.status) && !asksMoney && can("invoices", "cancel") && !i.pending_request && <Button variant="outline" onClick={() => open({ title: i.status === "DRAFT" ? "Discard the draft" : "Cancel the invoice", danger: true, submitLabel: i.status === "DRAFT" ? "Discard the draft" : "Cancel the invoice", fields: REASON, onSubmit: async (v) => done(await apiSend("POST", `/invoices/${id}/cancel`, v)) })}>{tr(i.status === "DRAFT" ? "Discard the draft" : "Cancel the invoice")}</Button>}
      </>} />
      <Notice tone="success">{msg}</Notice><Notice>{failure}</Notice>
      {i.pending_request && !i.pending_request.can_decide && <Notice tone="warning">{tr("Waiting for approval")}: {tr(i.pending_request.request_type)}</Notice>}
      {i.cancel_reason && <Notice tone="warning">{tr("Cancelled")}: {i.cancel_reason}</Notice>}
      <Section title="Details"><Details items={[
        ["Tenant", <Link key="t" className="text-primary hover:underline" href={`/tenants/${i.tenant_id}`}>{i.tenant_code} · {pick(i.tenant_en, i.tenant_km)}</Link>], ["Agreement", i.agreement_id && (can("agreements") ? <Link className="text-primary hover:underline" href={`/agreements/${i.agreement_id}`}>{i.agreement_no}</Link> : i.agreement_no)],
        ["Issued", i.issue_date ? `${fmtDate(i.issue_date)}${i.issued_by_name ? ` · ${i.issued_by_name}` : ""}` : null], ["Due date", fmtDate(i.due_date)], ["Period", i.period_start ? `${fmtDate(i.period_start)} → ${fmtDate(i.period_end)}` : null], ["KHR rate", i.khr_rate ? fmtNumber(i.khr_rate) : null], ["Printed", i.print_count ? tr("{n} times", { n: i.print_count }) : null], ["Notes", i.notes],
      ]} /></Section>
      <Section title="Lines">
        <DataTable<Line> rows={i.lines} size={50} columns={[
          { label: "Description", cell: (l) => <div>{l.description}{l.unit_code && <span className="ml-1 text-xs text-muted-foreground">{l.unit_code}</span>}</div> }, { label: "Quantity", align: "right", cell: (l) => fmtNumber(l.quantity) }, { label: "Price", align: "right", cell: (l) => <Money v={l.unit_price} /> },
          ...(Number(i.discount) ? [{ label: "Discount", align: "right" as const, cell: (l: Line) => <Money v={l.discount} /> }] : []), ...(Number(i.tax_total) ? [{ label: "Tax", align: "right" as const, cell: (l: Line) => <Money v={l.tax_amount} /> }] : []), { label: "Amount", align: "right", cell: (l) => <Money v={l.amount} /> },
        ]} />
        <dl className="mt-3 ml-auto max-w-xs space-y-1 text-sm">{sums.map(([l, v, bold]) => <div key={l} className={bold ? "flex justify-between border-t border-border pt-1 font-semibold" : "flex justify-between"}><dt className="khmer-safe">{tr(l)}</dt><dd><Money v={v} c={i.currency} /></dd></div>)}</dl>
      </Section>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {issued && <Section title="Payments and credits used"><DataTable rows={i.allocations} columns={[
          { label: "Date", cell: (a) => fmtDate(a.allocated_on) }, { label: "Type", cell: (a) => tr(a.source) }, { label: "Payment", cell: (a) => (a.payment_id ? <Link className="text-primary hover:underline" href={`/payments/${a.payment_id}`}>{a.payment_no}</Link> : "—") }, { label: "Amount", align: "right", cell: (a) => <Money v={a.amount} /> },
        ]} /></Section>}
        {!!i.credit_notes.length && <Section title="Credit notes and write-offs"><DataTable rows={i.credit_notes} columns={[
          { label: "Number", cell: (n) => n.credit_note_no ?? tr(n.kind) }, { label: "Reason", cell: (n) => n.reason }, { label: "Total", align: "right", cell: (n) => <Money v={n.total} /> }, { label: "Status", cell: (n) => <StatusBadge status={n.status} /> },
          { label: "Actions", align: "right", cell: (n) => n.status === "ISSUED" && n.kind === "CREDIT" && can("credit_notes") && <PrintButton path={`/credit-notes/${n.id}/pdf`} name={n.credit_note_no ?? "credit-note"} open={open} /> },
        ]} /></Section>}
        {!!i.related.length && <Section title="Related invoices"><DataTable rows={i.related} columns={[{ label: "Number", cell: (r) => <Link className="text-primary hover:underline" href={`/invoices/${r.id}`}>{r.invoice_no ?? tr("Draft")}</Link> }, { label: "Type", cell: (r) => tr(r.invoice_type) }, { label: "Total", align: "right", cell: (r) => <Money v={r.total} /> }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> }]} /></Section>}
        {!!i.journals.length && <Section title="Journals"><DataTable rows={i.journals} columns={[{ label: "Number", cell: (j) => <Link className="text-primary hover:underline" href={`/accounting?journal=${j.id}`}>{j.entry_no}</Link> }, { label: "Date", cell: (j) => fmtDate(j.entry_date) }, { label: "Description", cell: (j) => j.description }]} /></Section>}
      </div>
    </div>
  );
}
