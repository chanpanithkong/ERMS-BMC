"use client";

import React, { use, useEffect, useState } from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { Notice, StatusBadge } from "@/components/form";
import { Button, Section } from "@/components/ui";
import { errorText } from "@/lib/api";
import { portalSend, usePortal } from "@/lib/portal";

interface Online { id: string; provider: string; amount: string; currency: string; status: string; checkout_url: string | null; invoices: { invoice_no: string; amount: string }[] }

export default function PortalPay({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr } = useAuth();
  const { data: o, error, reload } = usePortal<Online>(`/online-payments/${id}`);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const waiting = o?.status === "PENDING";
  useEffect(() => { // the provider confirms to the server; this page only asks for the result
    if (!waiting) return;
    const t = setInterval(reload, 4000);
    return () => clearInterval(t);
  }, [waiting, reload]);
  if (!o) return <Notice>{error}</Notice>;
  const play = (outcome: string) => { setBusy(true); portalSend("POST", `/online-payments/${id}/simulate`, { outcome }).then(reload).catch((e) => setProblem(errorText(e))).finally(() => setBusy(false)); };
  return <Section title="Online payment" actions={<StatusBadge status={o.status} />}><Notice>{problem}</Notice><div className="space-y-4">
    <Money v={o.amount} c={o.currency} className="block text-2xl font-semibold" />
    <ul className="text-sm text-muted-foreground">{o.invoices.map((i) => <li key={i.invoice_no}>{i.invoice_no} · <Money v={i.amount} c={o.currency} /></li>)}</ul>
    {waiting && <p className="text-sm khmer-safe">{tr("We are waiting for the confirmation of the payment provider. Do not pay twice.")}</p>}
    {o.status === "PAID" && <Notice tone="success">{tr("Thank you. The payment has arrived.")}</Notice>}
    {o.status === "REVIEW" && <Notice tone="warning">{tr("Your payment is being checked. Please do not pay again. The office will contact you.")}</Notice>}
    {["FAILED", "EXPIRED"].includes(o.status) && <Notice>{tr("Nothing was paid. You can try again.")}</Notice>}
    {waiting && o.provider === "SANDBOX" && <div className="space-y-2 rounded-lg border border-dashed border-border p-3"><p className="text-xs text-muted-foreground khmer-safe">{tr("Simulator: no real money moves.")}</p>
      <div className="flex gap-2"><Button disabled={busy} onClick={() => play("PAID")}>{tr("Simulate a payment")}</Button><Button disabled={busy} variant="outline" onClick={() => play("FAILED")}>{tr("Simulate a failure")}</Button></div></div>}
    {waiting && o.checkout_url?.startsWith("https://") && <a className="text-sm text-primary underline khmer-safe" href={o.checkout_url}>{tr("Go to the payment page")}</a>}
    <Link className="block text-sm text-primary underline khmer-safe" href="/portal/invoices">{tr("Back to the invoices")}</Link>
  </div></Section>;
}
