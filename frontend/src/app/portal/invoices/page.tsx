"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { CreditCard, Download } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { cents, Money } from "@/components/finance";
import { DataTable, Notice, StatusBadge } from "@/components/form";
import { usePortalMe } from "@/components/portal-shell";
import { Button, Section } from "@/components/ui";
import { errorText } from "@/lib/api";
import { fmtDate, fmtNumber } from "@/lib/format";
import { portalFile, portalSend, usePortal } from "@/lib/portal";

interface Invoice { id: string; invoice_no: string; invoice_type: string; status: string; currency: string; issue_date: string; due_date: string; total: string; outstanding: string; property_id: string }

export default function PortalInvoices() {
  const { tr } = useAuth();
  const { me } = usePortalMe();
  const router = useRouter();
  const { data, error, reload } = usePortal<Invoice[]>("/invoices?page_size=100");
  const [chosen, setChosen] = useState<string[]>([]);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const rows = (data ?? []).filter((i) => chosen.includes(i.id));
  const open = (i: Invoice) => Number(i.outstanding) > 0 && ["ISSUED", "PARTIALLY_PAID", "OVERDUE"].includes(i.status);
  const fits = (i: Invoice) => !rows.length || (rows[0].currency === i.currency && rows[0].property_id === i.property_id);
  const pay = async () => {
    setBusy(true); setProblem("");
    try {
      const o = await portalSend<{ checkout_url: string }>("POST", "/online-payments", { invoice_ids: chosen });
      if (o.checkout_url.startsWith("/")) router.push(o.checkout_url); else window.location.assign(o.checkout_url);
    } catch (e) { setProblem(errorText(e)); setBusy(false); void reload(); }
  };
  return <Section title="Invoices" description={me.online_payment ? "Tick the invoices you want to pay now." : undefined}
    actions={me.online_payment && rows.length > 0 && <Button disabled={busy} onClick={pay}><CreditCard className="size-4" /> {tr("Pay online")} {fmtNumber(rows.reduce((s, i) => s + cents(i.outstanding), 0) / 100, 2)} {rows[0].currency}</Button>}>
    <Notice>{error || problem}</Notice>
    <DataTable<Invoice> rows={data} size={25} columns={[
      ...(me.online_payment ? [{ label: "", cell: (i: Invoice) => open(i) && <input type="checkbox" aria-label={`${tr("Pay online")} ${i.invoice_no}`} disabled={!fits(i)} checked={chosen.includes(i.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, i.id] : chosen.filter((x) => x !== i.id))} /> }] : []),
      { label: "Number", cell: (i) => <div><span className="font-mono text-xs font-semibold">{i.invoice_no}</span><div className="text-xs text-muted-foreground khmer-safe">{tr(i.invoice_type)}</div></div> }, { label: "Due date", cell: (i) => fmtDate(i.due_date) },
      { label: "Total", align: "right", cell: (i) => <Money v={i.total} c={i.currency} /> }, { label: "Open", align: "right", cell: (i) => <Money v={i.outstanding} c={i.currency} /> }, { label: "Status", cell: (i) => <StatusBadge status={i.status} /> },
      { label: "", align: "right", cell: (i) => <Button size="sm" variant="outline" tooltip={tr("Download")} onClick={() => portalFile(`/invoices/${i.id}/pdf`, `${i.invoice_no}.pdf`).catch((e) => setProblem(errorText(e)))}><Download className="size-3.5" /></Button> },
    ]} /></Section>;
}
