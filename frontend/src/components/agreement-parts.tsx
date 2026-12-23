"use client";

import React from "react";
import { useAuth } from "@/components/auth-provider";
import type { Assessment, Bill, Line } from "@/components/agreement-types";
import { DataTable, Notice } from "@/components/form";
import { fmtDate, fmtNumber } from "@/lib/format";

/** Turns a missing-field or reason code of the API into the words of the form. */
export function useCodeText() {
  const { tr } = useAuth();
  return (codes: string[]) => codes.map((c) => tr(c.toUpperCase())).join(", ");
}

export function AssessmentNotices({ a }: { a: Assessment }) {
  const { tr } = useAuth();
  const text = useCodeText();
  return <>
    {a.missing.length > 0 && <Notice tone="warning">{tr("Needed before submitting")}: {text(a.missing)}</Notice>}
    {a.conflicts.map((c, i) => <Notice key={i}>{c.agreement_no || c.agreement_id
      ? tr("{unit} is held by agreement {no} from {from} to {to}.", { unit: c.unit_code, no: c.agreement_no ?? tr("Draft"), from: fmtDate(c.start), to: c.end ? fmtDate(c.end) : tr("no fixed end") })
      : tr("{unit} cannot be let now: {status}.", { unit: c.unit_code, status: tr(c.status) })}</Notice>)}
    {(a.reasons.length > 0 || Number(a.discount_pct) > 0) && <Notice tone="warning">
      {Number(a.discount_pct) > 0 && <>{tr("Rent below the base price")}: {fmtNumber(a.discount_pct)}%. </>}
      {a.reasons.length > 0 && <>{tr("Needs the General Manager or Owner")}: {text(a.reasons)}</>}
    </Notice>}
  </>;
}

export function LinesTable({ lines, unitCode, currency }: { lines: (Line & { id?: string })[]; unitCode: (id: string | null) => string; currency: string }) {
  const { tr } = useAuth();
  return <DataTable rows={lines} columns={[
    { label: "Charge", cell: (x) => <div>{tr(x.charge_code)}{x.kind !== "BASE" && <div className="text-xs text-muted-foreground">{tr(x.kind)}</div>}</div> },
    { label: "Unit", cell: (x) => unitCode(x.unit_id) },
    { label: "Amount", align: "right", cell: (x) => <span className="whitespace-nowrap tabular-nums">{fmtNumber(x.amount, 2)} {currency}<span className="block text-xs text-muted-foreground">{tr(x.frequency)}</span></span> },
    { label: "From", cell: (x) => fmtDate(x.start_date) }, { label: "To", cell: (x) => (x.end_date ? fmtDate(x.end_date) : tr("no fixed end")) },
  ]} />;
}

export function BillsTable({ bills, unitCode, currency }: { bills: Bill[]; unitCode: (id: string | null) => string; currency: string }) {
  const { tr } = useAuth();
  return <DataTable<Bill & { id?: string }> rows={bills} size={12} columns={[
    { label: "Billing period", cell: (b) => <span className="whitespace-nowrap tabular-nums">{fmtDate(b.period_start)} – {fmtDate(b.period_end)}</span> },
    { label: "Due date", cell: (b) => <span className="tabular-nums">{fmtDate(b.due_date)}</span> },
    { label: "Items", cell: (b) => <ul className="space-y-0.5 text-xs">{b.items.map((i, n) => (
      <li key={n}>{tr(i.charge_code)} {i.unit_id && unitCode(i.unit_id)} · <span className="tabular-nums">{fmtNumber(i.amount, 2)}</span>{i.prorated && <span className="text-muted-foreground"> ({tr("{n} days of {amount}", { n: i.days, amount: fmtNumber(i.full_amount, 2) })})</span>}</li>))}</ul> },
    { label: "Total", align: "right", cell: (b) => <span className="whitespace-nowrap font-semibold tabular-nums">{fmtNumber(b.total, 2)} {currency}</span> },
  ]} />;
}
