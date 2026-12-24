"use client";

// Shared by the invoice, payment, deposit and accounting pages.
import React, { useEffect, useState } from "react";
import { Printer, Search, X } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { type DialogSpec, type Field, type Values } from "@/components/form";
import { Button, cn, Input } from "@/components/ui";
import { apiFetch, apiSend, downloadFile, query } from "@/lib/api";
import { fmtNumber, today } from "@/lib/format";

export const choices = (...v: string[]) => v.map((x) => ({ value: x, label: x }));
export const LANGUAGE: Field = { key: "language", label: "Language", type: "select", required: true, options: choices("BILINGUAL", "EN", "KM") };
export const METHODS = choices("CASH", "BANK_TRANSFER", "CARD", "E_PAYMENT", "OTHER");
export const CURRENCIES = choices("USD", "KHR");
export const cents = (v: string | number | null | undefined) => Math.round(Number(v || 0) * 100);

export function Money({ v, c, className }: { v: string | number | null | undefined; c?: string | null; className?: string }) {
  return <span className={cn("whitespace-nowrap tabular-nums", Number(v) < 0 && "text-danger", className)}>{fmtNumber(v, c === "KHR" ? 0 : 2)}{c && <span className="ml-1 text-xs text-muted-foreground">{c}</span>}</span>;
}

export interface Pending { id: string; request_type: string; can_decide: boolean; approver_roles?: string[]; reason?: string | null; title?: string }
/** Approve or reject the request that waits on a record. */
export function decideSpec(p: Pending, approve: boolean, done: () => void, path = `/approvals/${p.id}/${approve ? "approve" : "reject"}`, body: Values = {}, more: Field[] = []): DialogSpec {
  return {
    title: approve ? "Approve request" : "Reject request", submitLabel: approve ? "Approve" : "Reject", danger: !approve, note: p.title ? <b>{p.title}</b> : p.reason,
    fields: [...more, { key: "comment", label: "Comment", type: "textarea", required: !approve }],
    onSubmit: async (v) => { await apiSend("POST", path, { ...body, ...v }); done(); },
  };
}

export function DecideButtons({ p, open, done }: { p: Pending | null; open: (s: DialogSpec) => void; done: () => void }) {
  const { tr } = useAuth();
  if (!p?.can_decide) return null;
  return <><Button onClick={() => open(decideSpec(p, true, done))}>{tr("Approve")}</Button><Button variant="outline" onClick={() => open(decideSpec(p, false, done))}>{tr("Reject")}</Button></>;
}

export function PrintButton({ path, name, open, fields = [], done, label = "Print" }: { path: string; name: string; open: (s: DialogSpec) => void; fields?: Field[]; done?: () => void; label?: string }) {
  const { tr } = useAuth();
  return <Button variant="outline" onClick={() => open({
    title: label, submitLabel: "Download", fields: [LANGUAGE, ...fields], initial: { language: "BILINGUAL", ...Object.fromEntries(fields.map((f) => [f.key, Array.isArray(f.options) ? f.options[0]?.value : ""])) },
    onSubmit: async (v) => { await downloadFile(`${path}${query(v)}`, `${name}.pdf`); done?.(); },
  })}><Printer className="size-4" /> {tr(label)}</Button>;
}

export interface Payer { id: string; tenant_code: string; name_en: string; name_km: string | null; owed?: { currency: string; amount: string }[] }
/** Search by name, code or invoice number. */
export function TenantPicker({ value, onChange, path = "/payments/tenants" }: { value: Payer | null; onChange: (t: Payer | null) => void; path?: string }) {
  const { tr, pick } = useAuth();
  const [q, setQ] = useState("");
  const [found, setFound] = useState<Payer[] | null>(null);
  useEffect(() => {
    if (q.trim().length < 2) return setFound(null);
    let live = true;
    const timer = setTimeout(() => apiFetch<Payer[]>(`${path}${query({ q: q.trim(), page_size: 20 })}`).then((r) => live && setFound(r)).catch(() => live && setFound([])), 250);
    return () => { live = false; clearTimeout(timer); };
  }, [q, path]);
  if (value) {
    return <div className="flex items-center justify-between gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm khmer-safe"><span><b>{pick(value.name_en, value.name_km)}</b> <span className="text-muted-foreground">{value.tenant_code}</span></span><Button size="sm" variant="outline" tooltip={tr("Choose another tenant")} onClick={() => { setQ(""); onChange(null); }}><X className="size-3.5" /></Button></div>;
  }
  return (
    <div className="relative">
      <Input autoFocus aria-label={tr("Tenant")} placeholder="Search tenant or invoice number..." value={q} onChange={(e) => setQ(e.target.value)} />
      {!q && <Search className="pointer-events-none absolute top-2.5 right-3 size-4 text-muted-foreground" />}
      {found && <ul className="mt-1 max-h-72 divide-y divide-border overflow-y-auto rounded-lg border border-border bg-card shadow-sm">
        {found.map((t) => <li key={t.id}><button type="button" onClick={() => onChange(t)} className="flex w-full cursor-pointer items-center justify-between gap-3 px-3 py-2 text-left text-sm hover:bg-muted khmer-safe">
          <span>{pick(t.name_en, t.name_km)} <span className="text-xs text-muted-foreground">{t.tenant_code}</span></span><span className="space-x-2">{t.owed?.map((o) => <Money key={o.currency} v={o.amount} c={o.currency} />)}</span>
        </button></li>)}
        {!found.length && <li className="px-3 py-4 text-center text-sm text-muted-foreground khmer-safe">{tr("No records found")}</li>}
      </ul>}
    </div>
  );
}

export const PAYOUT: Field[] = [
  { key: "method", label: "Method", type: "select", required: true, options: METHODS }, { key: "paid_on", label: "Date", type: "date", required: true },
  { key: "reference", label: "Reference", hint: "Bank or voucher number" },
];
export const payoutInitial = () => ({ method: "BANK_TRANSFER", paid_on: today() });
