"use client";

import React, { use, useState } from "react";
import Link from "next/link";
import { ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { choices, decideSpec, DecideButtons, Money, type Pending, PrintButton } from "@/components/finance";
import { DataTable, Details, Notice, REASON, StatusBadge, useData, useDialog } from "@/components/form";
import { Button, PageHeader, Section } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDate } from "@/lib/format";

interface Deduction { id: string; category: string; proposed_amount: string; approved_amount: string | null; applied_amount: string; status: string; reason: string; evidence: string | null; invoice_no: string | null; by: string | null; pending_request: Pending | null }
interface Deposit {
  id: string; agreement_id: string; agreement_no: string; agreement_status: string; tenant_id: string; tenant_en: string; tenant_km: string | null; tenant_code: string; property_code: string; required: string; balance: string; currency: string; status: string; can_settle: boolean; disputed: string; refundable: string; pending_request: Pending | null;
  transactions: { id: string; txn_type: string; txn_date: string; amount: string; note: string | null; invoice_no: string | null; payment_no: string | null; by: string | null }[]; deductions: Deduction[]; refunds: { id: string; refund_no: string; amount: string; status: string; reason: string }[];
  advance: { id: string; received: string; applied: string; refunded: string; balance: string; refundable: string; keep_for_last_period: boolean } | null; unpaid_invoices: { id: string; invoice_no: string; outstanding: string }[];
}

export default function DepositPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick } = useAuth();
  const { data: d, error, reload } = useData<Deposit>(`/deposits/${id}`);
  const others = useData<{ id: string; agreement_no: string; status: string; currency: string }[]>(d && can("invoices", "create") ? `/invoices/agreements?tenant_id=${d.tenant_id}` : null);
  const [dialog, open] = useDialog();
  const [msg, setMsg] = useState("");
  const [failure, setFailure] = useState("");
  if (!d) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;
  const base = `/deposits/${id}`;
  const sent = () => { setMsg(tr("The request was sent for approval.")); reload(); };
  const targets = others.data?.filter((a) => a.id !== d.agreement_id && a.currency === d.currency && ["APPROVED", "AWAITING_SIGNATURE", "SCHEDULED", "ACTIVE"].includes(a.status)) ?? [];
  const holds = Number(d.balance) > 0;
  const deduct = () => open({
    title: "Propose a deduction", submitLabel: "Send for approval", note: "Say why and name the evidence. The tenant's money is only taken after approval.",
    fields: [{ key: "category", label: "Category", type: "select", required: true, options: choices(...(d.unpaid_invoices.length ? ["UNPAID_INVOICE"] : []), "DAMAGE", "CLEANING", "TERMINATION_FEE", "OTHER") },
      { key: "invoice_id", label: "Invoice", type: "select", required: true, options: d.unpaid_invoices.map((i) => ({ value: i.id, label: `${i.invoice_no} (${i.outstanding})` })), when: (v) => v.category === "UNPAID_INVOICE" }, { key: "amount", label: "Amount", type: "number", required: true },
      { key: "evidence", label: "Evidence", required: true, hint: "Inspection, photos or contractor invoice", when: (v) => v.category !== "UNPAID_INVOICE" }, ...REASON],
    onSubmit: async (v) => { await apiSend("POST", `${base}/deductions`, v); sent(); },
  });
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title={`${tr("Deposit")} ${d.agreement_no}`} subtitle={`${pick(d.tenant_en, d.tenant_km)} · ${d.property_code}`} icon={ShieldCheck} action={<>
        <StatusBadge status={d.status} /><DecideButtons p={d.pending_request} open={open} done={reload} />
        {holds && can("deposits", "create") && <Button variant="outline" onClick={deduct}>{tr("Propose a deduction")}</Button>}
        {holds && d.can_settle && !["IN_SETTLEMENT", "DISPUTED", "SETTLED"].includes(d.status) && can("deposits", "update") && <Button onClick={() => { setFailure(""); apiSend("POST", `${base}/settlement`).then(reload).catch((e) => setFailure(errorText(e))); }}>{tr("Start settlement")}</Button>}
        {Number(d.refundable) > 0 && (d.can_settle || Number(d.balance) > Number(d.required)) && can("refunds", "create") && <Button onClick={() => open({ title: "Ask for a refund", note: "Disputed amounts are held back.", fields: REASON, initial: { reason: "" }, onSubmit: async (v) => { await apiSend("POST", `${base}/refund`, v); sent(); } })}>{tr("Refund")}</Button>}
        {holds && !!targets.length && can("deposits", "create") && !d.pending_request && <Button variant="outline" onClick={() => open({ title: "Move to another agreement", submitLabel: "Send for approval", fields: [{ key: "target_agreement_id", label: "Agreement", type: "select", required: true, options: targets.map((a) => ({ value: a.id, label: a.agreement_no })) }, { key: "amount", label: "Amount", type: "number", required: true }, ...REASON], initial: { amount: d.refundable }, onSubmit: async (v) => { await apiSend("POST", `${base}/transfer`, v); sent(); } })}>{tr("Move")}</Button>}
        <PrintButton label="Print statement" path={`${base}/settlement/pdf`} name={`deposit-${d.agreement_no}`} open={open} />
      </>} />
      <Notice tone="success">{msg}</Notice><Notice>{failure}</Notice>
      <Section title="Details"><Details items={[["Required", <Money key="r" v={d.required} c={d.currency} />], ["Held", <Money key="b" v={d.balance} c={d.currency} className="font-semibold" />], ["Disputed", <Money key="d" v={d.disputed} c={d.currency} />], ["Can be refunded", <Money key="f" v={d.can_settle ? d.refundable : "0"} c={d.currency} />],
        ["Agreement", can("agreements") ? <Link className="text-primary hover:underline" href={`/agreements/${d.agreement_id}`}>{d.agreement_no}</Link> : d.agreement_no], ["Agreement status", tr(d.agreement_status)], ["Tenant", <Link key="t" className="text-primary hover:underline" href={`/tenants/${d.tenant_id}`}>{d.tenant_code}</Link>]]} /></Section>
      <Section title="Movements"><DataTable rows={d.transactions} columns={[
        { label: "Date", cell: (t) => fmtDate(t.txn_date) }, { label: "Type", cell: (t) => tr(t.txn_type) }, { label: "Document", cell: (t) => t.payment_no ?? t.invoice_no ?? t.note ?? "—" }, { label: "User", cell: (t) => t.by ?? "—" }, { label: "Amount", align: "right", cell: (t) => <Money v={t.amount} c={d.currency} /> },
      ]} /></Section>
      <Section title="Deductions"><DataTable<Deduction> rows={d.deductions} columns={[
        { label: "Category", cell: (x) => <div>{tr(x.category)}<div className="text-xs text-muted-foreground">{x.invoice_no}</div></div> }, { label: "Reason", cell: (x) => <div>{x.reason}<div className="text-xs text-muted-foreground">{x.evidence}</div></div> }, { label: "Proposed", align: "right", cell: (x) => <Money v={x.proposed_amount} /> }, { label: "Taken", align: "right", cell: (x) => <Money v={x.applied_amount} /> }, { label: "Status", cell: (x) => <StatusBadge status={x.status} /> },
        { label: "Actions", align: "right", cell: (x) => <div className="flex justify-end gap-1">
          {x.pending_request?.can_decide && <><Button size="sm" onClick={() => open({ ...decideSpec(x.pending_request!, true, reload, `${base}/deductions/${x.id}/approve`, { decision: "APPROVE" }, [{ key: "approved_amount", label: "Approved amount", type: "number", required: true, hint: "Lower it to approve only a part" }]), initial: { approved_amount: x.proposed_amount } })}>{tr("Approve")}</Button><Button size="sm" variant="outline" onClick={() => open(decideSpec(x.pending_request!, false, reload, `${base}/deductions/${x.id}/approve`, { decision: "REJECT" }))}>{tr("Reject")}</Button></>}
          {x.status === "PENDING" && can("deposits", "update") && <Button size="sm" variant="outline" onClick={() => open({ title: "The tenant disagrees", note: "The amount is held back until this is settled.", fields: REASON, onSubmit: async (v) => { await apiSend("POST", `${base}/deductions/${x.id}/dispute`, v); reload(); } })}>{tr("Disputed")}</Button>}
          {x.status === "DISPUTED" && can("deposits", "update") && <Button size="sm" onClick={() => open({ title: "Send to approval again", fields: [{ key: "reason", label: "Result of the talk", type: "textarea", required: true }], onSubmit: async (v) => { await apiSend("POST", `${base}/deductions/${x.id}/resolve`, v); reload(); } })}>{tr("Settle dispute")}</Button>}
        </div> },
      ]} /></Section>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Section title="Refunds"><DataTable rows={d.refunds} columns={[{ label: "Number", cell: (r) => can("refunds") ? <Link className="text-primary hover:underline" href="/payments?tab=refunds">{r.refund_no}</Link> : r.refund_no }, { label: "Reason", cell: (r) => r.reason }, { label: "Amount", align: "right", cell: (r) => <Money v={r.amount} c={d.currency} /> }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> }]} /></Section>
        {d.advance && <Section title="Advance rent" actions={d.can_settle && Number(d.advance.refundable) > 0 && can("refunds", "create") && <Button size="sm" variant="outline" onClick={() => open({ title: "Ask for a refund", fields: [{ key: "amount", label: "Amount", type: "number", required: true }, ...REASON], initial: { amount: d.advance!.refundable }, onSubmit: async (v) => { await apiSend("POST", "/refunds", { ...v, source: "ADVANCE", source_id: d.advance!.id }); sent(); } })}>{tr("Refund")}</Button>}>
          <Details items={[["Received", <Money key="r" v={d.advance.received} c={d.currency} />], ["Used for rent", <Money key="a" v={d.advance.applied} c={d.currency} />], ["Refunded", <Money key="f" v={d.advance.refunded} c={d.currency} />], ["Left", <Money key="b" v={d.advance.balance} c={d.currency} className="font-semibold" />]]} />
          <label className="mt-3 flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" disabled={!can("deposits", "update")} checked={d.advance.keep_for_last_period} onChange={(e) => apiSend("PATCH", `/advance-rent/${d.advance!.id}`, { keep_for_last_period: e.target.checked }).then(reload).catch((x) => setFailure(errorText(x)))} /> {tr("Keep it for the last month")}</label>
        </Section>}
      </div>
    </div>
  );
}
