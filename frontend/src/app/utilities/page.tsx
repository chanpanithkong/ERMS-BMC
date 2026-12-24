"use client";

import React, { useState } from "react";
import { Plus, Zap } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { choices, CURRENCIES, DecideButtons, Money, type Pending } from "@/components/finance";
import { DataTable, Details, FilterBar, ListCard, Notice, REASON, StatusBadge, Tabs, useData, useDialog, useServerList, type Values } from "@/components/form";
import { useProperties, useUnits } from "@/components/pickers";
import { Badge, Button, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, fmtNumber, today } from "@/lib/format";

interface Type { id: string; code: string; name_en: string; name_km: string | null; unit_of_measure: string; billing_method: string; is_active: boolean }
interface Meter { id: string; meter_no: string; unit_code: string | null; area: string | null; property_code: string; utility_en: string; utility_km: string | null; unit_of_measure: string; status: string; last_value: string | null; last_date: string | null; last_consumption: string | null; multiplier: string }
interface Rate { id: string; utility_en: string; utility_km: string | null; unit_of_measure: string; property_code: string | null; method: string; price: string; tiers: { upto: string | null; price: string }[]; minimum_charge: string; currency: string; effective_from: string; effective_to: string | null; source_reference: string; status: string; pending_request: Pending | null }
interface Pool { id: string; description: string; property_code: string; utility_en: string; utility_km: string | null; period_start: string; period_end: string; amount: string; currency: string; basis: string; vacant_policy: string; status: string; pending_request: Pending | null }
interface Share { id?: string; unit_code: string; agreement_no: string | null; weight: string | null; amount: string; invoice_no?: string | null }
type Tab = "meters" | "prices" | "shared" | "types";

/** "10:0.30, 20:0.45, 0.60" → steps */
const steps = (text: string) => text.split(",").map((x) => x.trim()).filter(Boolean).map((x) => { const [a, b] = x.split(":").map((y) => y.trim()); return b ? { upto: a, price: b } : { upto: null, price: a }; });

function Shares({ pool, onClose, reload }: { pool: Pool; onClose: () => void; reload: () => void }) {
  const { tr, can } = useAuth();
  const { data, error } = useData<Pool & { shares: Share[]; problem: string | null; preview: boolean; method_note: string | null; supplier_reference: string | null }>(`/shared-costs/${pool.id}`);
  const [failure, setFailure] = useState("");
  const act = (path: string, body?: unknown) => apiSend("POST", `/shared-costs/${pool.id}/${path}`, body).then(() => { reload(); onClose(); }).catch((e) => setFailure(e.message));
  return (
    <Modal open onClose={onClose} title={pool.description} maxWidth="max-w-3xl">
      <div className="space-y-4"><Notice>{failure || error || data?.problem}</Notice>
        <Details items={[["Amount", <Money key="a" v={pool.amount} c={pool.currency} />], ["Divided by", tr(pool.basis)], ["Empty units", tr(pool.vacant_policy)], ["Period", `${fmtDate(pool.period_start)} – ${fmtDate(pool.period_end)}`], ["Supplier reference", data?.supplier_reference], ["Formula", data?.method_note]]} />
        <DataTable<Share> rows={data?.shares ?? null} columns={[{ label: "Unit", cell: (s) => s.unit_code }, { label: "Agreement", cell: (s) => s.agreement_no ?? tr("Landlord") }, { label: "Weight", align: "right", cell: (s) => fmtNumber(s.weight) }, { label: "Amount", align: "right", cell: (s) => <Money v={s.amount} c={pool.currency} /> }, { label: "Invoice", cell: (s) => s.invoice_no ?? "—" }]} />
        {pool.status === "DRAFT" && can("utilities", "update") && <div className="flex justify-end gap-2"><Button variant="outline" onClick={() => act("cancel", { reason: "Entered by mistake" })}>{tr("Discard")}</Button><Button disabled={Boolean(data?.problem)} onClick={() => act("allocate")}>{tr("Send for approval")}</Button></div>}
      </div>
    </Modal>
  );
}

export default function UtilitiesPage() {
  const { tr, can, pick } = useAuth();
  const [tab, setTab] = useState<Tab>("meters");
  const [q, setQ] = useState("");
  const [property, setProperty] = useState("");
  const props = useProperties();
  const units = useUnits(can("units"));
  const types = useData<Type[]>("/utilities/types");
  const meters = useServerList<Meter>("/utilities/meters", { q, property_id: property });
  const rates = useData<Rate[]>("/utility-rates");
  const pools = useServerList<Pool>("/shared-costs", { property_id: property });
  const [dialog, open] = useDialog();
  const [shown, setShown] = useState<Pool | null>(null);
  const kinds = (...m: string[]) => (types.data ?? []).filter((t) => t.is_active && m.includes(t.billing_method)).map((t) => ({ value: t.id, label: pick(t.name_en, t.name_km) }));
  const create = can("utilities", "create"), update = can("utilities", "update");

  const add: Record<Tab, (() => void) | null> = {
    meters: create ? () => open({
      title: "New meter", initial: { property_id: property, installed_on: today(), opening_reading: "0", multiplier: "1" },
      fields: [{ key: "property_id", label: "Property", type: "select", required: true, options: props.options }, { key: "unit_id", label: "Unit", type: "select", options: (v) => units.of(v.property_id), hint: "Leave empty for a common meter" }, { key: "area", label: "Common area", when: (v) => !v.unit_id, required: true }, { key: "utility_type_id", label: "Utility", type: "select", required: true, options: kinds("METERED") },
        { key: "meter_no", label: "Meter number", required: true }, { key: "opening_reading", label: "Opening reading", type: "number", required: true }, { key: "installed_on", label: "Installed on", type: "date", required: true }, { key: "multiplier", label: "Multiplier", type: "number", required: true }, { key: "max_value", label: "Highest number", type: "number", hint: "For example 99999, before it starts again at zero" }],
      onSubmit: async (v) => { await apiSend("POST", "/utilities/meters", v); meters.reload(); },
    }) : null,
    prices: update ? () => open({
      title: "New price", submitLabel: "Send for approval", note: "The price counts after another manager approved it. Bills already issued do not change.", initial: { method: "FLAT", currency: "USD", effective_from: today() },
      fields: [{ key: "utility_type_id", label: "Utility", type: "select", required: true, options: kinds("METERED", "FIXED") }, { key: "property_id", label: "Property", type: "select", options: props.options, hint: "Leave empty for all properties" }, { key: "method", label: "Method", type: "select", required: true, options: choices("FLAT", "TIERED", "FIXED") }, { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES },
        { key: "price", label: "Price", type: "number", required: true, when: (v) => v.method !== "TIERED" }, { key: "tiers", label: "Steps", required: true, wide: true, when: (v) => v.method === "TIERED", placeholder: "10:0.30, 20:0.45, 0.60", hint: "Up to 10 at 0.30, up to 20 at 0.45, the rest at 0.60" }, { key: "minimum_charge", label: "Minimum charge", type: "number" }, { key: "effective_from", label: "Effective from", type: "date", required: true }, { key: "source_reference", label: "Source", required: true, wide: true, hint: "Supplier notice or contract" }],
      onSubmit: async ({ tiers, minimum_charge, ...v }: Values) => { await apiSend("POST", "/utility-rates", { ...v, company_id: props.rows[0]?.company_id, minimum_charge: minimum_charge ?? "0", ...(tiers ? { tiers: steps(tiers) } : {}) }); rates.reload(); },
    }) : null,
    shared: create ? () => open({
      title: "New shared cost", submitLabel: "Show the shares", initial: { property_id: property, currency: "USD", basis: "AREA", vacant_policy: "LANDLORD", period_start: `${today().slice(0, 8)}01`, period_end: today() },
      fields: [{ key: "property_id", label: "Property", type: "select", required: true, options: props.options }, { key: "utility_type_id", label: "Utility", type: "select", required: true, options: kinds("SHARED", "METERED") }, { key: "description", label: "Description", required: true, wide: true }, { key: "period_start", label: "From", type: "date", required: true }, { key: "period_end", label: "To", type: "date", required: true },
        { key: "amount", label: "Amount", type: "number", required: true }, { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES }, { key: "basis", label: "Divided by", type: "select", required: true, options: choices("AREA", "UNIT_COUNT", "OCCUPANCY", "CONSUMPTION") }, { key: "vacant_policy", label: "Empty units", type: "select", required: true, options: choices("LANDLORD", "REDISTRIBUTE") }, { key: "supplier_reference", label: "Supplier reference" }],
      onSubmit: async (v) => { await apiSend("POST", "/shared-costs", v); pools.reload(); },
    }) : null,
    types: update ? () => open({
      title: "New utility", initial: { billing_method: "METERED" }, fields: [{ key: "code", label: "Code", required: true }, { key: "name_en", label: "Name (English)", required: true }, { key: "name_km", label: "Name (Khmer)" }, { key: "unit_of_measure", label: "Unit of measure", required: true }, { key: "billing_method", label: "Method", type: "select", required: true, options: choices("METERED", "FIXED", "SHARED") }],
      onSubmit: async (v) => { await apiSend("POST", "/utilities/types", v); types.reload(); },
    }) : null,
  };
  const replace = (m: Meter) => open({
    title: "Replace the meter", initial: { replaced_on: today(), opening_reading: "0", multiplier: m.multiplier, closing_reading: m.last_value }, note: <>{m.unit_code ?? m.area} · {m.meter_no}</>,
    fields: [{ key: "closing_reading", label: "Last reading of the old meter", type: "number", required: true }, { key: "replaced_on", label: "Date", type: "date", required: true }, { key: "meter_no", label: "New meter number", required: true }, { key: "opening_reading", label: "First reading of the new meter", type: "number", required: true }, { key: "multiplier", label: "Multiplier", type: "number", required: true }, { key: "max_value", label: "Highest number", type: "number" }, ...REASON],
    onSubmit: async (v) => { await apiSend("POST", `/utilities/meters/${m.id}/replace`, v); meters.reload(); },
  });
  return (
    <div className="space-y-5">
      {dialog}{shown && <Shares pool={shown} onClose={() => setShown(null)} reload={pools.reload} />}
      <PageHeader title="Utilities" subtitle="Meters, prices and shared costs" icon={Zap} action={add[tab] && <Button onClick={add[tab]!}><Plus className="size-4" /> {tr("Add")}</Button>} />
      <ListCard>
        <Tabs value={tab} onChange={setTab} tabs={[{ key: "meters", label: "Meters" }, { key: "prices", label: "Prices" }, { key: "shared", label: "Shared costs" }, { key: "types", label: "Kinds of utilities" }]} />
        <div className="pt-4">
          {(tab === "meters" || tab === "shared") && <FilterBar>{tab === "meters" && <Input aria-label={tr("Search")} placeholder="Search meter or unit..." value={q} onChange={(e) => setQ(e.target.value)} />}<Select aria-label={tr("Property")} value={property} onChange={(e) => setProperty(e.target.value)}><option value="">All properties</option>{props.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select></FilterBar>}
          {tab === "meters" && <DataTable<Meter> rows={meters.rows} server={meters} columns={[
            { label: "Unit", cell: (m) => <div className="font-medium">{m.unit_code ?? m.area}<div className="text-xs font-normal text-muted-foreground">{m.property_code}</div></div> }, { label: "Utility", cell: (m) => pick(m.utility_en, m.utility_km) }, { label: "Meter number", cell: (m) => <span className="font-mono text-xs">{m.meter_no}</span> },
            { label: "Last reading", align: "right", cell: (m) => <div className="tabular-nums">{fmtNumber(m.last_value)}<div className="text-xs text-muted-foreground">{fmtDate(m.last_date)}</div></div> }, { label: "Usage", align: "right", cell: (m) => `${fmtNumber(m.last_consumption)} ${m.unit_of_measure}` }, { label: "Status", cell: (m) => <StatusBadge status={m.status} /> },
            { label: "Actions", align: "right", cell: (m) => m.status === "ACTIVE" && update && <Button size="sm" variant="outline" onClick={() => replace(m)}>{tr("Replace")}</Button> },
          ]} />}
          {tab === "prices" && <><Notice>{rates.error}</Notice><DataTable<Rate> rows={rates.data} columns={[
            { label: "Utility", cell: (r) => <div className="font-medium">{pick(r.utility_en, r.utility_km)}<div className="text-xs font-normal text-muted-foreground">{r.property_code ?? tr("All properties")}</div></div> },
            { label: "Price", cell: (r) => (r.method === "TIERED" ? <span className="text-xs tabular-nums">{r.tiers.map((t) => `${t.upto ? `≤ ${fmtNumber(t.upto)}` : tr("rest")}: ${fmtNumber(t.price)}`).join(" · ")} {r.currency}</span> : <span className="tabular-nums">{fmtNumber(r.price)} {r.currency} / {tr(r.method === "FIXED" ? "month" : r.unit_of_measure)}</span>) },
            { label: "Period", cell: (r) => <span className="text-xs">{fmtDate(r.effective_from)} → {r.effective_to ? fmtDate(r.effective_to) : "…"}</span> }, { label: "Source", cell: (r) => <span className="text-xs">{r.source_reference}</span> }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> }, { label: "Actions", align: "right", cell: (r) => <div className="flex justify-end gap-1"><DecideButtons p={r.pending_request} open={open} done={rates.reload} /></div> },
          ]} /></>}
          {tab === "shared" && <DataTable<Pool> rows={pools.rows} server={pools} onRow={setShown} columns={[
            { label: "Description", cell: (p) => <div className="font-medium">{p.description}<div className="text-xs font-normal text-muted-foreground">{p.property_code} · {pick(p.utility_en, p.utility_km)}</div></div> }, { label: "Period", cell: (p) => <span className="text-xs">{fmtDate(p.period_start)} – {fmtDate(p.period_end)}</span> }, { label: "Divided by", cell: (p) => tr(p.basis) },
            { label: "Amount", align: "right", cell: (p) => <Money v={p.amount} c={p.currency} /> }, { label: "Status", cell: (p) => <StatusBadge status={p.status} /> }, { label: "Actions", align: "right", cell: (p) => <div className="flex justify-end gap-1" onClick={(e) => e.stopPropagation()}><DecideButtons p={p.pending_request} open={open} done={pools.reload} /></div> },
          ]} />}
          {tab === "types" && <Section title="Kinds of utilities"><DataTable<Type> rows={types.data} columns={[{ label: "Code", cell: (t) => t.code }, { label: "Name", cell: (t) => pick(t.name_en, t.name_km) }, { label: "Unit of measure", cell: (t) => t.unit_of_measure }, { label: "Method", cell: (t) => <Badge>{t.billing_method}</Badge> }]} /></Section>}
        </div>
      </ListCard>
    </div>
  );
}
