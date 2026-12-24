"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Plus, ReceiptText, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { CURRENCIES, Money, type Payer, TenantPicker } from "@/components/finance";
import { type Field, FieldInput, Notice, useData, useOptions, type Values } from "@/components/form";
import { Button, PageHeader, Section } from "@/components/ui";
import { apiFetch, apiSend, errorText } from "@/lib/api";
import { today } from "@/lib/format";

interface Charge { code: string; name_en: string; name_km: string; category: string }
interface Agreement { id: string; agreement_no: string; property_id: string; property_code: string; currency: string; status: string }
interface Draft { id: string; tenant_id: string; tenant_code: string; tenant_en: string; tenant_km: string | null; agreement_id: string | null; property_id: string; currency: string; due_date: string; notes: string | null; row_version: number; lines: Values[] }

function Editor() {
  const { tr, pick } = useAuth();
  const router = useRouter();
  const edit = useSearchParams().get("edit");
  const [tenant, setTenant] = useState<Payer | null>(null);
  const [v, setV] = useState<Values>({ currency: "USD", due_date: today() });
  const [lines, setLines] = useState<Values[]>([{ quantity: "1" }]);
  const [version, setVersion] = useState<number>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const charges = useData<Charge[]>("/charge-codes");
  const agreements = useData<Agreement[]>(tenant && !edit ? `/invoices/agreements?tenant_id=${tenant.id}` : null);
  const properties = useData<{ id: string; code: string; name_en: string; name_km: string | null }[]>("/properties?page_size=200");
  useEffect(() => {
    if (!edit) return;
    apiFetch<Draft>(`/invoices/${edit}`).then((d) => {
      setTenant({ id: d.tenant_id, tenant_code: d.tenant_code, name_en: d.tenant_en, name_km: d.tenant_km });
      setV({ currency: d.currency, due_date: d.due_date, notes: d.notes, property_id: d.property_id, agreement_id: d.agreement_id });
      setLines(d.lines); setVersion(d.row_version);
    }).catch((e) => setError(errorText(e)));
  }, [edit]);
  const agreement = agreements.data?.find((a) => a.id === v.agreement_id);
  const property = agreement?.property_id ?? v.property_id;
  const units = useData<{ id: string; code: string }[]>(property ? `/units?property_id=${property}&page_size=200` : null);
  const unitOptions = useOptions(units.data, (u) => u.id, (u) => u.code);
  const set = (k: string, x: unknown) => setV((o) => ({ ...o, [k]: x, ...(k === "agreement_id" ? { currency: agreements.data?.find((a) => a.id === x)?.currency ?? o.currency } : {}) }));
  const sum = lines.reduce((n, l) => n + Math.round(Number(l.quantity || 0) * Number(l.unit_price || 0) * 100) / 100 - Number(l.discount || 0), 0);
  const field = ({ f, value, on }: { f: Field; value: unknown; on: (x: unknown) => void }) => <div className="text-xs font-medium text-muted-foreground khmer-safe">{tr(f.label)}{f.required && <span className="text-danger"> *</span>}<FieldInput f={f} value={value as string} onChange={on} values={v} /></div>;
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    const body = { due_date: v.due_date, notes: v.notes || null, lines: lines.map((l) => ({ charge_code: l.charge_code, description: l.description || null, quantity: l.quantity || "1", unit_price: l.unit_price, discount: l.discount || "0", unit_id: l.unit_id || null })) };
    const sent = edit ? apiSend<{ id: string }>("PUT", `/invoices/${edit}`, body, version) : apiSend<{ id: string }>("POST", "/invoices", { ...body, tenant_id: tenant?.id, currency: v.currency, ...(v.agreement_id ? { agreement_id: v.agreement_id } : { property_id: v.property_id }) });
    sent.then((r) => router.push(`/invoices/${r.id}`)).catch((x) => { setError(errorText(x)); setBusy(false); });
  };
  return (
    <form onSubmit={save} className="space-y-5">
      <PageHeader title={edit ? "Edit draft invoice" : "New Invoice"} subtitle="Rent is billed by the billing run. Use this page for other charges." icon={ReceiptText} />
      <Section title="Tenant and due date">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="text-xs font-medium text-muted-foreground khmer-safe sm:col-span-2">{tr("Tenant")}<span className="text-danger"> *</span>{edit ? <p className="mt-2 text-sm text-foreground">{tenant && pick(tenant.name_en, tenant.name_km)}</p> : <TenantPicker path="/tenants" value={tenant} onChange={(t) => { setTenant(t); set("agreement_id", ""); }} />}</div>
          {field({ f: { key: "due_date", label: "Due date", type: "date", required: true }, value: v.due_date, on: (x) => set("due_date", x) })}
          {!edit && <>
            {field({ f: { key: "agreement_id", label: "Agreement", type: "select", options: (agreements.data ?? []).map((a) => ({ value: a.id, label: `${a.agreement_no} · ${a.property_code}` })) }, value: v.agreement_id, on: (x) => set("agreement_id", x) })}
            {!v.agreement_id && field({ f: { key: "property_id", label: "Property", type: "select", required: true, options: (properties.data ?? []).map((p) => ({ value: p.id, label: `${p.code} · ${pick(p.name_en, p.name_km)}` })) }, value: v.property_id, on: (x) => set("property_id", x) })}
            {!v.agreement_id && field({ f: { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES }, value: v.currency, on: (x) => set("currency", x) })}
          </>}
        </div>
      </Section>
      <Section title="Lines" actions={<Button type="button" size="sm" variant="outline" onClick={() => setLines([...lines, { quantity: "1" }])}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
        <div className="space-y-3">
          {lines.map((l, i) => {
            const on = (k: string) => (x: unknown) => setLines(lines.map((o, j) => (j === i ? { ...o, [k]: x } : o)));
            return <div key={i} className="grid grid-cols-2 items-end gap-2 rounded-lg border border-border p-3 sm:grid-cols-4 lg:grid-cols-[2fr_3fr_1fr_1fr_1fr_1.3fr_auto]">
              {field({ f: { key: "charge_code", label: "Charge", type: "select", required: true, options: (charges.data ?? []).filter((c) => !["DEPOSIT", "ADVANCE"].includes(c.category)).map((c) => ({ value: c.code, label: pick(c.name_en, c.name_km) })) }, value: l.charge_code, on: on("charge_code") })}
              {field({ f: { key: "description", label: "Description" }, value: l.description, on: on("description") })}
              {field({ f: { key: "quantity", label: "Quantity", type: "number", required: true }, value: l.quantity, on: on("quantity") })}
              {field({ f: { key: "unit_price", label: "Price", type: "number", required: true }, value: l.unit_price, on: on("unit_price") })}
              {field({ f: { key: "discount", label: "Discount", type: "number" }, value: l.discount, on: on("discount") })}
              {field({ f: { key: "unit_id", label: "Unit", type: "select", options: unitOptions }, value: l.unit_id, on: on("unit_id") })}
              <Button type="button" variant="outline" tooltip={tr("Remove")} disabled={lines.length === 1} onClick={() => setLines(lines.filter((_, j) => j !== i))}><Trash2 className="size-4 text-danger" /></Button>
            </div>;
          })}
          <p className="text-right text-sm khmer-safe">{tr("Total before tax")}: <Money v={sum.toFixed(2)} c={v.currency} className="text-base font-semibold" /></p>
          {field({ f: { key: "notes", label: "Notes", type: "textarea" }, value: v.notes, on: (x) => set("notes", x) })}
        </div>
      </Section>
      <Notice>{error}</Notice>
      <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => router.back()}>{tr("Cancel")}</Button><Button type="submit" disabled={busy || !tenant}>{tr("Save as draft")}</Button></div>
    </form>
  );
}

export default function NewInvoicePage() {
  return <Suspense fallback={null}><Editor /></Suspense>;
}
