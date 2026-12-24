"use client";

import React, { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { CalendarPlus, Car, Pencil, Plus } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { choices, CURRENCIES, Money, type Payer, TenantPicker } from "@/components/finance";
import { DataTable, type Field, FieldInput, FilterBar, ListCard, Notice, StatusBadge, Tabs, useData, useDialog, useServerList, type Values } from "@/components/form";
import { useProperties } from "@/components/pickers";
import { Badge, Button, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { apiSend, errorText, query } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtNumber } from "@/lib/format";

interface Asset { id: string; code: string; status: string; property_code: string; type_en: string; type_km: string | null; meter_unit: string; base_price: string; price_period: string; currency: string; default_deposit: string; last_reading: string | null;
  documents: { name_en: string; name_km: string | null; date: string; expired: boolean }[]; free: boolean | null }
interface Booking { id: string; booking_no: string; unit_code: string; status: string; start_at: string; end_at: string; tenant_en: string; tenant_km: string | null; tenant_code: string; currency: string; rate: string; rate_period: string; is_late: boolean }
interface AssetType { id: string; code: string; name_en: string; name_km: string | null; meter_unit: string; buffer_minutes: number; grace_minutes: number }

const iso = (local: string) => new Date(local).toISOString();
const label = "block text-xs font-medium text-muted-foreground khmer-safe";

/** Price fields of a booking; which ones show depends on the meter of the asset. */
const PRICE: Field[] = [
  { key: "rate", label: "Price", type: "number", required: true }, { key: "rate_period", label: "Price per", type: "select", required: true, options: choices("DAY", "HOUR") }, { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES },
  { key: "daily_limit", label: "Included usage per day", type: "number", hint: "Kilometres or hours. Empty: no limit", when: (v) => v.meter !== "NONE" }, { key: "overage_rate", label: "Price per km or hour above it", type: "number", when: (v) => v.meter !== "NONE" },
  { key: "late_rate", label: "Late return, per started hour", type: "number" }, { key: "deposit", label: "Deposit", type: "number", hint: "Must be received before the check-out" }, { key: "notes", label: "Notes", type: "textarea" },
];

function BookingForm({ asset, from, to, onClose }: { asset: Asset; from: string; to: string; onClose: () => void }) {
  const { tr } = useAuth();
  const router = useRouter();
  const [tenant, setTenant] = useState<Payer | null>(null);
  const [v, setV] = useState<Values>({ start: from, end: to, rate: asset.price_period === "DAILY" ? asset.base_price : "", rate_period: "DAY", currency: asset.currency, deposit: asset.default_deposit, meter: asset.meter_unit });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenant) return setError(tr("Choose the tenant"));
    setBusy(true); setError("");
    try {
      const { start, end, meter: _meter, ...rest } = v;
      const r = await apiSend<{ id: string }>("POST", "/asset-bookings", { ...rest, unit_id: asset.id, tenant_id: tenant.id, start_at: iso(start), end_at: iso(end), daily_limit: rest.daily_limit || null, overage_rate: rest.overage_rate || "0", late_rate: rest.late_rate || "0", deposit: rest.deposit || "0", notes: rest.notes || null });
      router.push(`/assets/${r.id}`);
    } catch (ex) { setError(errorText(ex)); setBusy(false); }
  };
  return <Modal open onClose={onClose} title={`${tr("New booking")} · ${asset.code}`} maxWidth="max-w-2xl"><form onSubmit={submit} className="space-y-4">
    <div><div className={label}>{tr("Tenant")}</div><TenantPicker value={tenant} onChange={setTenant} path="/tenants" /></div>
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      <label className={label}>{tr("From")}<Input type="datetime-local" required value={v.start} onChange={(e) => setV({ ...v, start: e.target.value })} /></label>
      <label className={label}>{tr("Until")}<Input type="datetime-local" required value={v.end} onChange={(e) => setV({ ...v, end: e.target.value })} /></label>
      {PRICE.filter((f) => !f.when || f.when(v)).map((f) => <div key={f.key} className={f.type === "textarea" ? `${label} sm:col-span-2` : label}>{tr(f.label)}<FieldInput f={f} value={v[f.key]} onChange={(x) => setV({ ...v, [f.key]: x })} />{f.hint && <span className="font-normal">{tr(f.hint)}</span>}</div>)}
    </div>
    <Notice>{error}</Notice><div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>{tr("Cancel")}</Button><Button type="submit" disabled={busy}>{tr("Save")}</Button></div>
  </form></Modal>;
}

function Assets() {
  const { tr, pick, can } = useAuth();
  const [f, setF] = useState({ from: "", to: "", property_id: "" });
  const properties = useProperties();
  const period = f.from && f.to && f.to > f.from ? { start_at: iso(f.from), end_at: iso(f.to) } : {};
  const { data, error } = useData<Asset[]>(`/assets${query({ ...period, property_id: f.property_id })}`);
  const [chosen, setChosen] = useState<Asset | null>(null);
  return <ListCard>{chosen && <BookingForm asset={chosen} from={f.from} to={f.to} onClose={() => setChosen(null)} />}<Notice>{error}</Notice>
    <FilterBar>
      <label className={`${label} sm:col-span-2 lg:col-span-1 lg:min-w-52`}>{tr("Free from")}<Input type="datetime-local" value={f.from} onChange={(e) => setF({ ...f, from: e.target.value })} /></label>
      <label className={`${label} sm:col-span-2 lg:col-span-1 lg:min-w-52`}>{tr("Free until")}<Input type="datetime-local" value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></label>
      <label className={label}>{tr("Property")}<Select aria-label={tr("Property")} value={f.property_id} onChange={(e) => setF({ ...f, property_id: e.target.value })}><option value="">All properties</option>{properties.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select></label>
    </FilterBar>
    <DataTable<Asset> rows={data} size={25} columns={[
      { label: "Code", sort: "code", cell: (a) => <span className="font-mono text-xs font-semibold">{a.code}</span> }, { label: "Type", cell: (a) => pick(a.type_en, a.type_km) }, { label: "Property", cell: (a) => a.property_code },
      { label: "Price", align: "right", cell: (a) => <span><Money v={a.base_price} c={a.currency} /><span className="block text-xs text-muted-foreground khmer-safe">{tr(a.price_period)}</span></span> },
      { label: "Last reading", align: "right", cell: (a) => a.last_reading && `${fmtNumber(a.last_reading)} ${tr(a.meter_unit)}` },
      { label: "Documents", cell: (a) => a.documents.map((d) => <div key={d.name_en} className="text-xs">{pick(d.name_en, d.name_km)}: {d.expired ? <Badge tone="rose">{tr("Expired")}</Badge> : fmtDate(d.date)}</div>) },
      { label: "Status", cell: (a) => <span className="flex flex-wrap gap-1"><StatusBadge status={a.status} />{a.free !== null && <Badge tone={a.free ? "emerald" : "rose"}>{a.free ? "Free" : "Not free"}</Badge>}</span> },
      { label: "Actions", align: "right", cell: (a) => can("agreements", "create") && a.free !== false && <Button size="sm" variant="outline" onClick={() => setChosen(a)}><CalendarPlus className="size-3.5" /> {tr("Book")}</Button> },
    ]} />
    {data?.length === 0 && <p className="text-sm text-muted-foreground khmer-safe">{tr("Add a type first, then create each vehicle or machine as a unit of that type.")}</p>}
  </ListCard>;
}

function Bookings() {
  const { tr, pick } = useAuth();
  const router = useRouter();
  const [f, setF] = useState({ q: "", status: "", late: false });
  const list = useServerList<Booking>("/asset-bookings", f);
  return <ListCard><FilterBar><Input aria-label={tr("Search")} placeholder="Search number, asset or tenant..." value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
    <Select aria-label={tr("Status")} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">All statuses</option>{choices("BOOKED", "CHECKED_OUT", "RETURNED", "CANCELLED").map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
    <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={f.late} onChange={(e) => setF({ ...f, late: e.target.checked })} /> {tr("Late")}</label></FilterBar>
    <DataTable<Booking> rows={list.rows} server={list} onRow={(b) => router.push(`/assets/${b.id}`)} columns={[
      { label: "Number", sort: "booking_no", cell: (b) => <span className="font-mono text-xs font-semibold">{b.booking_no}</span> }, { label: "Asset", cell: (b) => b.unit_code }, { label: "Tenant", cell: (b) => <div>{pick(b.tenant_en, b.tenant_km)}<div className="text-xs text-muted-foreground">{b.tenant_code}</div></div> },
      { label: "From", sort: "start_at", cell: (b) => fmtDateTime(b.start_at) }, { label: "Until", sort: "end_at", cell: (b) => fmtDateTime(b.end_at) }, { label: "Price", align: "right", cell: (b) => <span><Money v={b.rate} c={b.currency} /> / {tr(b.rate_period)}</span> },
      { label: "Status", sort: "status", cell: (b) => <span className="flex flex-wrap gap-1"><StatusBadge status={b.status} />{b.is_late && <Badge tone="rose">Late</Badge>}</span> },
    ]} /></ListCard>;
}

function Types() {
  const { tr, pick, can } = useAuth();
  const list = useData<AssetType[]>("/asset-types");
  const [dialog, open] = useDialog();
  const save = (t?: AssetType) => open({ title: t ? "Edit" : "New type", initial: t ?? { meter_unit: "KMS", buffer_minutes: 60, grace_minutes: 30 }, fields: [...(t ? [] : [{ key: "code", label: "Code", required: true, placeholder: "CAR", hint: "Capital letters, digits and _" }]), { key: "name_en", label: "Name (EN)", required: true }, { key: "name_km", label: "Name (KM)" },
    { key: "meter_unit", label: "Usage meter", type: "select", required: true, options: choices("KMS", "HOURS", "NONE") }, { key: "buffer_minutes", label: "Minutes between two rentals", type: "number", required: true }, { key: "grace_minutes", label: "Minutes a return may be late without a charge", type: "number", required: true }],
    onSubmit: async (v) => { await apiSend(t ? "PUT" : "POST", `/asset-types${t ? `/${t.id}` : ""}`, { ...v, buffer_minutes: Number(v.buffer_minutes), grace_minutes: Number(v.grace_minutes) }); list.reload(); } });
  return <Section title="Types" actions={can("settings", "update") && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>{dialog}<Notice>{list.error}</Notice>
    <DataTable<AssetType> rows={list.data} columns={[{ label: "Code", cell: (t) => <span className="font-mono text-xs">{t.code}</span> }, { label: "Name", cell: (t) => pick(t.name_en, t.name_km) }, { label: "Usage meter", cell: (t) => tr(t.meter_unit) }, { label: "Minutes between two rentals", align: "right", cell: (t) => t.buffer_minutes },
      { label: "Actions", align: "right", cell: (t) => can("settings", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(t)}><Pencil className="size-3.5" /></Button> }]} /></Section>;
}

function Page() {
  const [tab, setTab] = useState(useSearchParams().get("tab") ?? "assets");
  const { can } = useAuth();
  return <div className="space-y-5"><PageHeader title="Vehicles and equipment" subtitle="Rental by the hour or day" icon={Car} />
    <Tabs value={tab} onChange={setTab} tabs={[{ key: "assets", label: "Availability" }, ...(can("agreements") ? [{ key: "bookings", label: "Bookings" }] : []), { key: "types", label: "Types" }]} />
    {tab === "bookings" ? <Bookings /> : tab === "types" ? <Types /> : <Assets />}</div>;
}

export default function AssetsPage() {
  return <Suspense fallback={null}><Page /></Suspense>;
}
