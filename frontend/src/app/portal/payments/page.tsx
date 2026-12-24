"use client";

import React, { useState } from "react";
import { Download } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { DataTable, Notice, StatusBadge } from "@/components/form";
import { Button, Section } from "@/components/ui";
import { errorText } from "@/lib/api";
import { fmtDate } from "@/lib/format";
import { portalFile, usePortal } from "@/lib/portal";

interface Payment { id: string; receipt_no: string; payment_date: string; method: string; amount: string; currency: string; status: string }

export default function PortalPayments() {
  const { tr } = useAuth();
  const { data, error } = usePortal<Payment[]>("/payments?page_size=100");
  const [problem, setProblem] = useState("");
  return <Section title="Payments"><Notice>{error || problem}</Notice><DataTable<Payment> rows={data} size={25} columns={[
    { label: "Receipt", cell: (p) => <span className="font-mono text-xs font-semibold">{p.receipt_no}</span> }, { label: "Date", cell: (p) => fmtDate(p.payment_date) }, { label: "Method", cell: (p) => tr(p.method) },
    { label: "Amount", align: "right", cell: (p) => <Money v={p.amount} c={p.currency} /> }, { label: "Status", cell: (p) => <StatusBadge status={p.status} /> },
    { label: "", align: "right", cell: (p) => <Button size="sm" variant="outline" tooltip={tr("Download")} onClick={() => portalFile(`/payments/${p.id}/receipt`, `${p.receipt_no}.pdf`).catch((e) => setProblem(errorText(e)))}><Download className="size-3.5" /></Button> },
  ]} /></Section>;
}
