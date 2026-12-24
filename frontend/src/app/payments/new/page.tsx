"use client";

import React, { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { CheckCircle2, HandCoins } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { cents, choices, CURRENCIES, METHODS, Money, type Payer, PrintButton, TenantPicker } from "@/components/finance";
import { DataTable, type Field, FieldInput, Notice, useData, useDialog, type Values } from "@/components/form";
import { Badge, Button, Card, Input, PageHeader, Section } from "@/components/ui";
import { ApiError, apiFetch, apiSend, errorText, query } from "@/lib/api";
import { fmtDate, fmtNumber, today } from "@/lib/format";

interface Due { id: string; invoice_no: string; invoice_type: string; currency: string; due_date: string; total: string; outstanding: string; property_id: string; property_code: string; on_request: boolean }
interface Outstanding { tenant: Payer; invoices: Due[]; credits: { id: string; currency: string; remaining: string }[] }
interface Done { id: string; payment_no: string; receipt_id: string; receipt_no: string; amount: string; currency: string; credit: string; exchange_rate: string | null; allocations: { invoice_no: string; amount: string; outstanding: string }[] }

function Collect() {
  const { tr, pick } = useAuth();
  const params = useSearchParams();
  const first = params.get("invoice");
  const [payer, setPayer] = useState<Payer | null>(null);
  const [tenantId, setTenantId] = useState(params.get("tenant"));
  const [unknown, setUnknown] = useState(false);
  const due = useData<Outstanding>(tenantId ? `/payments/outstanding?tenant_id=${tenantId}` : null);
  const properties = useData<{ id: string; code: string; name_en: string; name_km: string | null }[]>("/properties?page_size=200");
  const banks = useData<{ id: string; name: string; currency: string; is_active: boolean }[]>("/bank-accounts");
  const session = useData<{ id: string; session_no: string; status: string }[]>("/cashier-sessions?mine=true&status=OPEN");
  const [v, setV] = useState<Values>({ method: "CASH", currency: "USD", settlement_currency: "USD", payment_date: today() });
  const [own, setOwn] = useState<Record<string, string> | null>(null); // null: the server uses the default order
  const [quote, setQuote] = useState<{ amount: string; rate: string | null; source: string | null } | null>(null);
  const [done, setDone] = useState<Done | null>(null);
  const [error, setError] = useState("");
  const [again, setAgain] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dialog, open] = useDialog();
  const data = tenantId ? due.data : null;
  const invoices = data?.invoices.filter((i) => i.currency === v.settlement_currency) ?? [];
  const property = v.property_id ?? invoices.find((i) => i.id === first)?.property_id ?? invoices[0]?.property_id ?? properties.data?.[0]?.id;
  const set = (k: string, x: unknown) => { setV((o) => ({ ...o, [k]: x })); setAgain(false); };

  useEffect(() => { // opened from an invoice: that invoice, in full
    const i = data?.invoices.find((x) => x.id === first);
    if (i) { setV((o) => ({ ...o, settlement_currency: i.currency, currency: i.currency, amount: o.amount ?? i.outstanding })); setOwn({ [i.id]: i.outstanding }); }
  }, [data, first]);
  useEffect(() => {
    setQuote(null);
    if (v.currency === v.settlement_currency || !Number(v.amount) || !property) return;
    let live = true;
    const timer = setTimeout(() => apiFetch<{ amount: string; rate: string; source: string }>(`/payments/quote${query({ property_id: property, amount: v.amount, currency: v.currency, target: v.settlement_currency, on: v.payment_date })}`).then((q) => { if (live) { setQuote(q); setError(""); } }).catch((e) => live && setError(errorText(e))), 300);
    return () => { live = false; clearTimeout(timer); };
  }, [v.amount, v.currency, v.settlement_currency, v.payment_date, property]);

  const amount = v.currency === v.settlement_currency ? v.amount : quote?.amount;
  // What the default order will do, for the eye only: the server decides.
  const auto: Record<string, string> = {};
  let left = cents(amount);
  if (!own) for (const i of invoices) if (!i.on_request) { const x = Math.min(left, cents(i.outstanding)); if (x > 0) auto[i.id] = (x / 100).toFixed(2); left -= x; }
  const parts = own ?? auto;
  const used = Object.values(parts).reduce((n, x) => n + cents(x), 0);
  const rest = cents(amount) - used;
  const save = (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    apiSend<Done>("POST", "/payments", {
      property_id: property, tenant_id: unknown ? null : tenantId, payment_date: v.payment_date, method: v.method, amount: v.amount, currency: v.currency, settlement_currency: v.settlement_currency, bank_account_id: v.method === "CASH" ? null : v.bank_account_id || null,
      reference: v.reference || null, notes: v.notes || null, allocations: unknown || !own ? null : Object.entries(own).filter(([, x]) => Number(x) > 0).map(([invoice_id, x]) => ({ invoice_id, amount: x })), confirm_duplicate: again,
    }).then(setDone).catch((x) => { if (x instanceof ApiError && x.code === "DUPLICATE_REFERENCE") setAgain(true); setError(errorText(x)); }).finally(() => setBusy(false));
  };
  const restart = () => { setDone(null); setPayer(null); setTenantId(null); setOwn(null); setV({ method: v.method, currency: "USD", settlement_currency: "USD", payment_date: today() }); };
  const field = (f: Field) => <div className="text-xs font-medium text-muted-foreground khmer-safe">{tr(f.label)}{f.required && <span className="text-danger"> *</span>}<FieldInput f={f} value={v[f.key]} onChange={(x) => set(f.key, x)} values={v} /></div>;

  if (done) return (
    <div className="mx-auto max-w-xl space-y-5">
      {dialog}
      <Card className="space-y-4 p-6 text-center">
        <CheckCircle2 className="mx-auto size-10 text-success" />
        <h1 className="text-lg font-semibold khmer-safe">{tr("Payment recorded")}</h1>
        <p className="text-2xl"><Money v={done.amount} c={done.currency} className="font-semibold" /></p>
        <p className="font-mono text-sm">{done.receipt_no}</p>
        <ul className="divide-y divide-border text-left text-sm">{done.allocations.map((a) => <li key={a.invoice_no} className="flex justify-between py-1.5"><span>{a.invoice_no}</span><span><Money v={a.amount} /> <span className="text-xs text-muted-foreground khmer-safe">({tr("Still owed")}: <Money v={a.outstanding} />)</span></span></li>)}</ul>
        {Number(done.credit) > 0 && <Notice tone="warning">{tr("Kept as tenant credit")}: <Money v={done.credit} c={done.currency} /></Notice>}
        <div className="flex flex-wrap justify-center gap-2">
          <PrintButton label="Print receipt" path={`/receipts/${done.receipt_id}/pdf`} name={done.receipt_no} open={open} fields={[{ key: "format", label: "Paper", type: "select", required: true, options: choices("A4", "80MM") }]} />
          <Link href={`/payments/${done.id}`}><Button variant="outline">{tr("Open payment")}</Button></Link><Button onClick={restart}>{tr("Next payment")}</Button>
        </div>
      </Card>
    </div>
  );
  return (
    <form onSubmit={save} className="space-y-5">
      <PageHeader title="Collect Payment" subtitle="Find the tenant, enter the amount, hand over the receipt" icon={HandCoins} action={session.data?.[0] && <Badge tone="emerald">{session.data[0].session_no}</Badge>} />
      {v.method === "CASH" && session.data?.length === 0 && <Notice tone="warning">{tr("Open a cashier session before you take cash.")} <Link className="underline" href="/payments?tab=sessions">{tr("Cashier sessions")}</Link></Notice>}
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-[1fr_1.4fr]">
        <Section title="Payment"><div className="space-y-3">
          {!unknown && <TenantPicker value={payer ?? data?.tenant ?? null} onChange={(t) => { setPayer(t); setTenantId(t?.id ?? null); setOwn(null); setV((o) => ({ ...o, property_id: undefined, amount: undefined })); }} />}
          {!tenantId && v.method !== "CASH" && <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={unknown} onChange={(e) => setUnknown(e.target.checked)} /> {tr("The sender is not known yet")}</label>}
          <div className="grid grid-cols-2 gap-3">
            {field({ key: "method", label: "Method", type: "select", required: true, options: METHODS })}
            {field({ key: "payment_date", label: "Date", type: "date", required: true })}
            {field({ key: "amount", label: "Amount received", type: "number", required: true })}
            {field({ key: "currency", label: "Received in", type: "select", required: true, options: CURRENCIES })}
            {field({ key: "settlement_currency", label: "For invoices in", type: "select", required: true, options: CURRENCIES })}
            {v.method !== "CASH" && field({ key: "bank_account_id", label: "Bank account", type: "select", options: (banks.data ?? []).filter((b) => b.is_active && b.currency === v.currency).map((b) => ({ value: b.id, label: b.name })) })}
            {v.method !== "CASH" && field({ key: "reference", label: "Reference", required: v.method === "BANK_TRANSFER" })}
          </div>
          {!invoices.length && <div className="text-xs font-medium text-muted-foreground khmer-safe">{tr("Property")}<FieldInput f={{ key: "property_id", label: "Property", type: "select", required: true, options: (properties.data ?? []).map((p) => ({ value: p.id, label: `${p.code} · ${pick(p.name_en, p.name_km)}` })) }} value={property} onChange={(x) => set("property_id", x)} /></div>}
          {quote && <p className="rounded-lg bg-muted/50 px-3 py-2 text-sm khmer-safe">{tr("Counts as")} <Money v={quote.amount} c={v.settlement_currency} className="font-semibold" /> · {tr("Exchange rate")} {fmtNumber(quote.rate)} ({quote.source})</p>}
          {field({ key: "notes", label: "Notes" })}
          <Notice>{error}</Notice>
          {rest < 0 && <Notice>{tr("The chosen invoices need more than the amount received.")}</Notice>}
          {rest > 0 && tenantId && <Notice tone="warning">{tr("Kept as tenant credit")}: <Money v={(rest / 100).toFixed(2)} c={v.settlement_currency} /></Notice>}
          <Button type="submit" size="lg" className="w-full" disabled={busy || rest < 0 || !Number(v.amount) || (!tenantId && !unknown)}>{tr(again ? "Record it anyway" : "Record payment")}</Button>
        </div></Section>
        <Section title="Unpaid invoices" description="The oldest are paid first. Deposits and advance rent only when you choose them." actions={!!invoices.length && <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={own !== null} onChange={(e) => setOwn(e.target.checked ? auto : null)} /> {tr("Choose myself")}</label>}>
          <Notice>{tenantId ? due.error : ""}</Notice>
          {data?.credits.map((c) => <p key={c.id} className="mb-2 text-sm text-muted-foreground khmer-safe">{tr("Tenant credit")}: <Money v={c.remaining} c={c.currency} /></p>)}
          <DataTable<Due> rows={tenantId ? data?.invoices ?? null : []} size={50} columns={[
            { label: "Number", cell: (i) => <div className="whitespace-nowrap"><span className="font-mono text-xs font-semibold">{i.invoice_no}</span><div className="text-xs text-muted-foreground">{tr(i.invoice_type)}</div></div> }, { label: "Due date", cell: (i) => <span className={i.due_date < today() ? "text-danger" : ""}>{fmtDate(i.due_date)}</span> }, { label: "Outstanding", align: "right", cell: (i) => <Money v={i.outstanding} c={i.currency} /> },
            { label: "Pays now", align: "right", cell: (i) => (i.currency !== v.settlement_currency ? "—" : own ? <Input className="w-28 text-right" inputMode="decimal" aria-label={`${tr("Pays now")} ${i.invoice_no}`} value={own[i.id] ?? ""} onChange={(e) => setOwn({ ...own, [i.id]: e.target.value })} /> : <Money v={parts[i.id] ?? "0"} />) },
          ]} />
        </Section>
      </div>
    </form>
  );
}

export default function CollectPage() {
  return <Suspense fallback={null}><Collect /></Suspense>;
}
