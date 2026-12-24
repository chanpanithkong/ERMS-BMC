"use client";

import React, { use } from "react";
import Link from "next/link";
import { Car } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { choices, Money } from "@/components/finance";
import { DataTable, Details, type Field, Notice, REASON, StatusBadge, useData, useDialog, type Values } from "@/components/form";
import { Badge, Button, PageHeader, Section } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDateTime, fmtNumber } from "@/lib/format";

interface Reading { id: string; kind: string; taken_at: string; reading: string | null; fuel_pct: number | null; condition: string; remarks: string | null; signatory: string | null; by: string | null }
interface Charge { charge_code: string; description: string; quantity: string | number; unit_price: string; amount: string }
interface Booking { id: string; booking_no: string; status: string; unit_id: string; unit_code: string; tenant_id: string; tenant_code: string; tenant_en: string; tenant_km: string | null; property_code: string; property_en: string; property_km: string | null; start_at: string; end_at: string; currency: string; rate: string;
  rate_period: string; daily_limit: string | null; overage_rate: string; late_rate: string; deposit: string; deposit_received: string | null; notes: string | null; cancel_reason: string | null; meter_unit: string; last_reading: string | null; is_late: boolean; expected_rent: string; invoice_id: string | null; invoice_no: string | null; invoice_status: string | null; charges: Charge[]; readings: Reading[] }

export default function BookingPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, pick, can } = useAuth();
  const { data: b, error, reload } = useData<Booking>(`/asset-bookings/${id}`);
  const [dialog, open] = useDialog();
  if (!b) return error ? <Notice>{error}</Notice> : null;
  const live = ["BOOKED", "CHECKED_OUT"].includes(b.status);
  const post = (path: string, map: (v: Values) => Values = (v) => v) => async (v: Values) => { await apiSend("POST", `/asset-bookings/${id}/${path}`, map(v)); reload(); };
  const state: Field[] = [
    ...(b.meter_unit === "NONE" ? [] : [{ key: "reading", label: b.meter_unit === "KMS" ? "Odometer (km)" : "Hour meter", type: "number" as const, required: true, hint: b.last_reading ? `${tr("Last reading")}: ${fmtNumber(b.last_reading)}` : undefined }]),
    { key: "fuel_pct", label: "Fuel or battery (%)", type: "number" }, { key: "condition", label: "Condition", type: "select", required: true, options: choices("GOOD", "FAIR", "DAMAGED") }, { key: "signatory", label: "Signed by" }, { key: "remarks", label: "Remarks", type: "textarea" }];
  const extra: Field[] = [["DAMAGE", "Damage"], ["FUEL", "Fuel"], ["OTHER", "Other charge"]].flatMap(([k, l]): Field[] => [{ key: `${k}_amount`, label: l, type: "number" }, { key: `${k}_text`, label: "Reason of the charge", required: true, when: (v) => !!v[`${k}_amount`] }]);
  const checked = (v: Values) => ({ reading: v.reading ?? null, fuel_pct: v.fuel_pct ? Number(v.fuel_pct) : null, condition: v.condition, signatory: v.signatory, remarks: v.remarks });
  return <div className="space-y-5">{dialog}
    <PageHeader title={b.booking_no} subtitle={`${b.unit_code} · ${pick(b.tenant_en, b.tenant_km)}`} icon={Car} action={<div className="flex flex-wrap items-center gap-2"><StatusBadge status={b.status} />{b.is_late && <Badge tone="rose">Late</Badge>}
      {b.status === "BOOKED" && can("inspections", "update") && <Button onClick={() => open({ title: "Check-out", fields: state, onSubmit: post("check-out", checked) })}>{tr("Check-out")}</Button>}
      {b.status === "CHECKED_OUT" && can("inspections", "update") && <Button onClick={() => open({ title: "Check-in", maxWidth: "max-w-2xl", note: tr("Rent, extra usage and late return are calculated. Accounting checks the draft invoice."), fields: [...state, ...extra],
        onSubmit: post("check-in", (v) => ({ ...checked(v), charges: ["DAMAGE", "FUEL", "OTHER"].filter((k) => Number(v[`${k}_amount`]) > 0).map((k) => ({ charge_code: k, description: v[`${k}_text`], amount: v[`${k}_amount`] })) })) })}>{tr("Check-in")}</Button>}
      {live && can("agreements", "update") && <Button variant="outline" onClick={() => open({ title: "Extend", fields: [{ key: "end_at", label: "Until", type: "datetime-local", required: true }], onSubmit: post("extend", (v) => ({ end_at: new Date(v.end_at).toISOString() })) })}>{tr("Extend")}</Button>}
      {b.status === "BOOKED" && can("agreements", "update") && <Button variant="outline" onClick={() => open({ title: "Cancel booking", danger: true, fields: REASON, onSubmit: post("cancel") })}>{tr("Cancel booking")}</Button>}</div>} />
    {b.cancel_reason && <Notice tone="warning">{b.cancel_reason}</Notice>}
    {b.status === "BOOKED" && Number(b.deposit_received) < Number(b.deposit) && <Notice tone="warning">{tr("The deposit is not received yet. Record it as a payment without an invoice; it stays as credit of the tenant.")}</Notice>}
    <Section title="Booking"><Details items={[["Tenant", <Link key="t" className="text-primary underline" href={`/tenants/${b.tenant_id}`}>{pick(b.tenant_en, b.tenant_km)} ({b.tenant_code})</Link>], ["Asset", <Link key="u" className="text-primary underline" href={`/units/${b.unit_id}`}>{b.unit_code}</Link>], ["Property", `${b.property_code} · ${pick(b.property_en, b.property_km)}`],
      ["From", fmtDateTime(b.start_at)], ["Until", fmtDateTime(b.end_at)], ["Price", <span key="p"><Money v={b.rate} c={b.currency} /> / {tr(b.rate_period)}</span>], ["Expected rent", <Money key="e" v={b.expected_rent} c={b.currency} />], ["Included usage per day", b.daily_limit && `${fmtNumber(b.daily_limit)} ${tr(b.meter_unit)}`],
      ["Price per km or hour above it", Number(b.overage_rate) ? `${fmtNumber(b.overage_rate)} ${b.currency}` : null], ["Late return, per started hour", Number(b.late_rate) ? <Money key="l" v={b.late_rate} c={b.currency} /> : null], ["Deposit", <Money key="d" v={b.deposit} c={b.currency} />], ["Notes", b.notes]]} /></Section>
    <Section title="Condition and usage"><DataTable<Reading> rows={b.readings} columns={[{ label: "Kind", cell: (r) => tr(r.kind === "OUT" ? "Check-out" : "Check-in") }, { label: "Time", cell: (r) => fmtDateTime(r.taken_at) }, { label: "Reading", align: "right", cell: (r) => r.reading && fmtNumber(r.reading) }, { label: "Fuel or battery (%)", align: "right", cell: (r) => r.fuel_pct },
      { label: "Condition", cell: (r) => <div>{tr(r.condition)}<div className="text-xs text-muted-foreground">{r.remarks}</div></div> }, { label: "By", cell: (r) => <div>{r.by}<div className="text-xs text-muted-foreground">{r.signatory}</div></div> }]} /></Section>
    {b.status === "RETURNED" && <Section title="Proposed charges" actions={b.invoice_id && can("invoices") && <Link className="text-sm text-primary underline khmer-safe" href={`/invoices/${b.invoice_id}`}>{b.invoice_no ?? tr("Draft invoice")}</Link>}>
      <DataTable<Charge & { id?: string }> rows={b.charges} columns={[{ label: "Charge", cell: (c) => tr(c.charge_code) }, { label: "Description", cell: (c) => c.description }, { label: "Quantity", align: "right", cell: (c) => fmtNumber(c.quantity) }, { label: "Amount", align: "right", cell: (c) => <Money v={c.amount} c={b.currency} /> }]} /></Section>}
    {can("documents") && <DocumentsPanel entityType="ASSET_BOOKING" entityId={id} />}
  </div>;
}
