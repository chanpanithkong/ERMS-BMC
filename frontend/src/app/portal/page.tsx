"use client";

import React from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { DataTable, StatusBadge } from "@/components/form";
import { usePortalMe } from "@/components/portal-shell";
import { Card, Section } from "@/components/ui";
import { fmtDate } from "@/lib/format";
import type { PortalMe } from "@/lib/portal";

export default function PortalHome() {
  const { tr, pick } = useAuth();
  const { me } = usePortalMe();
  return <>
    <div className="grid gap-4 sm:grid-cols-2">
      <Card className="space-y-2 p-4"><div className="text-sm text-muted-foreground khmer-safe">{tr("To pay")}</div>
        {me.owed.length ? me.owed.map((o) => <div key={o.currency}><Money v={o.amount} c={o.currency} className="text-2xl font-semibold" /><div className="text-xs text-muted-foreground khmer-safe">{tr("Next due date")}: {fmtDate(o.next_due)}</div></div>) : <div className="text-lg font-medium khmer-safe">{tr("Nothing to pay")}</div>}
        {me.owed.length > 0 && <Link className="text-sm text-primary underline khmer-safe" href="/portal/invoices">{tr("See the invoices")}</Link>}</Card>
      <Card className="space-y-2 p-4"><div className="text-sm text-muted-foreground khmer-safe">{tr("Credit")}</div>
        {me.credit.length ? me.credit.map((c) => <Money key={c.currency} v={c.amount} c={c.currency} className="block text-2xl font-semibold" />) : <div className="text-lg font-medium">—</div>}</Card>
    </div>
    <Section title="Agreements"><DataTable<PortalMe["agreements"][number]> rows={me.agreements} columns={[
      { label: "Number", cell: (a) => <span className="font-mono text-xs font-semibold">{a.agreement_no}</span> }, { label: "Property", cell: (a) => <div>{pick(a.property_en, a.property_km)}<div className="text-xs text-muted-foreground">{a.units.join(", ")}</div></div> },
      { label: "Period", cell: (a) => `${fmtDate(a.start_date)} – ${a.end_date ? fmtDate(a.end_date) : ""}` }, { label: "Deposit", align: "right", cell: (a) => a.deposit && <Money v={a.deposit} c={a.currency} /> }, { label: "Status", cell: (a) => <StatusBadge status={a.status} /> },
    ]} /></Section>
  </>;
}
