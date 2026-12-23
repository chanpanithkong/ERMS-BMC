"use client";

import React from "react";
import { Banknote } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, ListCard, REASON, StatusBadge, useDialog, useServerList } from "@/components/form";
import { Button, PageHeader } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, fmtNumber, today } from "@/lib/format";

interface Fund { id: string; kind: string; amount: string; received_on: string; reference: string; voided: boolean }
interface Row { id: string; agreement_no: string; status: string; start_date: string; currency: string; tenant_en: string | null; tenant_km: string | null; units: string[]; deposit_required: string; advance_rent: string; deposit_received: string; advance_received: string; deposit_waived: boolean; advance_waived: boolean; funds: Fund[] }

export default function FundsPage() {
  const { tr, pick, can } = useAuth();
  const list = useServerList<Row>("/agreements/funds", {});
  const [dialog, open] = useDialog();
  const amounts = (required: string, received: string, waived: boolean, currency: string) => (
    <span className="whitespace-nowrap tabular-nums">{fmtNumber(received, 2)} / {fmtNumber(required, 2)} {currency}{waived && <span className="block text-xs text-warning">{tr("Waived")}</span>}</span>
  );
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title="Deposits and advance rent" subtitle="Record what tenants paid before the agreement starts" icon={Banknote} />
      <ListCard>
        <DataTable<Row> rows={list.rows} server={list} columns={[
          { label: "Agreement", cell: (r) => <div><span className="whitespace-nowrap font-mono text-xs font-semibold">{r.agreement_no}</span><div className="text-xs text-muted-foreground">{r.units.join(", ")} · {fmtDate(r.start_date)}</div></div> },
          { label: "Tenant", cell: (r) => pick(r.tenant_en ?? "—", r.tenant_km) },
          { label: "Deposit received", align: "right", cell: (r) => amounts(r.deposit_required, r.deposit_received, r.deposit_waived, r.currency) },
          { label: "Advance rent received", align: "right", cell: (r) => amounts(r.advance_rent, r.advance_received, r.advance_waived, r.currency) },
          { label: "Entries", cell: (r) => <ul className="space-y-1 text-xs">{r.funds.map((f) => (
            <li key={f.id} className={f.voided ? "text-muted-foreground line-through" : ""}>{tr(f.kind)} {fmtNumber(f.amount, 2)} · {fmtDate(f.received_on)} · {f.reference}
              {!f.voided && r.status !== "ACTIVE" && can("deposits", "update") && <button type="button" className="ml-2 cursor-pointer text-danger hover:underline" onClick={() => open({ title: "Cancel this entry", danger: true, fields: REASON, note: "Use this only for an entry made by mistake.", onSubmit: async (v) => { await apiSend("POST", `/agreements/${r.id}/funds/${f.id}/void`, v); list.reload(); } })}>{tr("Cancel entry")}</button>}</li>))}</ul> },
          { label: "Status", cell: (r) => <StatusBadge status={r.status} /> },
          { label: "Actions", align: "right", cell: (r) => r.status !== "CANCELLED" && (Number(r.deposit_required) > Number(r.deposit_received) || Number(r.advance_rent) > Number(r.advance_received)) && (
            <Button size="sm" onClick={() => open({
              title: "Record money received", note: <b>{r.agreement_no}</b>, initial: { kind: Number(r.deposit_required) > Number(r.deposit_received) ? "DEPOSIT" : "ADVANCE", received_on: today() },
              fields: [{ key: "kind", label: "Purpose", type: "select", required: true, options: [{ value: "DEPOSIT", label: "DEPOSIT" }, { value: "ADVANCE", label: "ADVANCE" }] }, { key: "amount", label: "Amount", type: "number", required: true, hint: r.currency },
                { key: "received_on", label: "Received on", type: "date", required: true }, { key: "reference", label: "Receipt or bank reference", required: true }],
              onSubmit: async (v) => { await apiSend("POST", `/agreements/${r.id}/funds`, v); list.reload(); },
            })}>{tr("Record")}</Button>) },
        ]} />
      </ListCard>
    </div>
  );
}
