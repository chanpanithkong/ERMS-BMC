"use client";

import React, { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { FileSignature, Plus, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { AssessmentNotices, BillsTable, LinesTable } from "@/components/agreement-parts";
import { addDays, type Agreement, type Assessment, type Bill, type Line, type Options, type Party, TERM_TEXTS } from "@/components/agreement-types";
import { DataTable, type Field, FieldInput, Notice, StatusBadge, Tabs, useData, useServerList, type Values } from "@/components/form";
import { choices, CHARGE_FREQUENCIES, type PropertyOption, type Unit } from "@/components/unit-fields";
import { Button, Input, PageHeader, Section } from "@/components/ui";
import { apiFetch, apiSend, ApiError, errorText } from "@/lib/api";
import { fmtNumber, today } from "@/lib/format";

const STEPS = [{ key: "who", label: "1. Tenants and units" }, { key: "when", label: "2. Dates and payment" }, { key: "money", label: "3. Charges" }, { key: "texts", label: "4. Contract texts" }, { key: "review", label: "5. Review and submit" }] as const;
type Step = (typeof STEPS)[number]["key"];
const TERM_FIELDS = ["due_day", "grace_days", "notice_days", "proration_method", "billing_anchor"];

/** An agreement as the form shows it. Dates that follow the term stay empty, so they move with it. */
function fromAgreement(a: Agreement): Values {
  const c = a.current;
  const nights = c.agreement_type === "SHORT_TERM" ? 1 : 0; // the API stores the last night, the form shows the check-out day
  const last = c.end_date && addDays(c.end_date, -nights);
  const term = (x: Values) => ({ ...x, start: x.start === c.start_date ? null : x.start, end: x.end === last ? null : x.end && addDays(x.end, nights) });
  return {
    property_id: a.property_id, agreement_type: c.agreement_type, currency: a.currency, start_date: c.start_date, end_date: c.end_date, deposit_required: c.deposit_required, advance_rent: c.advance_rent, internal_notes: a.internal_notes,
    ...Object.fromEntries(TERM_FIELDS.map((k) => [k, c[k as keyof typeof c]])), late_fee_rule: c.late_fee_rule, terms: c.terms, parties: a.parties,
    units: c.units.map(term), charges: c.pricing.charges.map(term), escalations: c.pricing.escalations, promotions: c.pricing.promotions, rent_free: c.pricing.rent_free,
  };
}

/** Rows of small inputs with add and remove, used for charges, increases, promotions and rent-free periods. */
function Rows({ title, hint, fields, rows, onChange, blank }: { title: string; hint?: string; fields: Field[]; rows: Values[]; onChange: (rows: Values[]) => void; blank: () => Values }) {
  const { tr } = useAuth();
  return (
    <Section title={title} description={hint} actions={<Button type="button" size="sm" variant="outline" onClick={() => onChange([...rows, blank()])}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
      <div className="space-y-3">
        {rows.length === 0 && <p className="text-sm text-muted-foreground khmer-safe">{tr("None")}</p>}
        {rows.map((r, i) => (
          <div key={i} className="grid grid-cols-2 items-end gap-2 rounded-lg border border-border p-3 md:grid-cols-4 xl:grid-cols-8">
            {fields.filter((f) => !f.when || f.when(r)).map((f) => <label key={f.key} className="text-xs font-medium text-muted-foreground khmer-safe">{tr(f.label)}<FieldInput f={f} value={r[f.key]} onChange={(x) => onChange(rows.map((o, n) => (n === i ? { ...o, [f.key]: x || null } : o)))} /></label>)}
            <Button type="button" variant="outline" aria-label={tr("Remove")} className="justify-self-start" onClick={() => onChange(rows.filter((_, n) => n !== i))}><Trash2 className="size-4 text-danger" /></Button>
          </div>
        ))}
      </div>
    </Section>
  );
}

function TenantPicker({ onPick, taken }: { onPick: (t: Party) => void; taken: string[] }) {
  const { pick, tr } = useAuth();
  const [q, setQ] = useState("");
  const list = useServerList<{ id: string; tenant_code: string; name_en: string; name_km: string | null; status: string }>("/tenants", { q }, 6);
  return (
    <div className="space-y-2">
      <Input aria-label={tr("Find a tenant")} placeholder="Find a tenant by name, code or phone..." value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="flex flex-wrap gap-2">
        {list.rows?.filter((t) => !taken.includes(t.id) && t.status !== "INACTIVE").map((t) => (
          <Button key={t.id} type="button" size="sm" variant="outline" onClick={() => onPick({ tenant_id: t.id, tenant_code: t.tenant_code, name_en: t.name_en, name_km: t.name_km, tenant_status: t.status, role: "", responsibilities: null })}><Plus className="size-3.5" /> {t.tenant_code} · {pick(t.name_en, t.name_km)}</Button>
        ))}
      </div>
    </div>
  );
}

function Wizard() {
  const { tr, pick } = useAuth();
  const router = useRouter();
  const editId = useSearchParams().get("edit");
  const existing = useData<Agreement>(editId ? `/agreements/${editId}` : null);
  const properties = useData<PropertyOption[]>("/units/options");
  const [saved, setSaved] = useState<{ id: string; version: number } | null>(null);
  const [step, setStep] = useState<Step>("who");
  const [v, setV] = useState<Values>({ agreement_type: "FIXED_TERM", currency: "USD", start_date: today(), end_date: "", deposit_required: "0", advance_rent: "0", parties: [], units: [], charges: [], escalations: [], promotions: [], rent_free: [], terms: {} });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [check, setCheck] = useState<(Assessment & { lines: Line[]; bills: Bill[] }) | null>(null);
  const loaded = useRef(false);
  useEffect(() => {
    if (!existing.data || loaded.current) return;
    loaded.current = true;
    setV(fromAgreement(existing.data));
    setSaved({ id: existing.data.id, version: existing.data.row_version });
  }, [existing.data]);
  const units = useData<Unit[]>(v.property_id ? `/units?property_id=${v.property_id}&page_size=200` : null);
  const options = useData<Options>(v.property_id ? `/agreements/options?property_id=${v.property_id}` : null);
  const set = (change: Values) => setV((old) => ({ ...old, ...change }));

  const unitCode = (id: string | null) => (id ? units.data?.find((u) => u.id === id)?.code ?? "" : tr("All units"));
  const unitOptions = v.units.map((u: Values) => ({ value: u.unit_id, label: unitCode(u.unit_id) }));
  const chargeOptions = (options.data?.charges ?? []).map((c) => ({ value: c.code, label: c.name_km ? pick(c.name_en, c.name_km) : tr(c.code) }));

  /** Ticking a unit also adds its rent and its deposit as a starting point. */
  const toggleUnit = (u: Unit) => {
    const on = !v.units.some((x: Values) => x.unit_id === u.id);
    const same = (x: Values) => x.unit_id !== u.id;
    const chosen = on ? [...v.units, { unit_id: u.id }] : v.units.filter(same);
    const usual = units.data?.filter((x) => chosen.some((c: Values) => c.unit_id === x.id) && x.currency === v.currency).reduce((n, x) => n + Math.round(Number(x.default_deposit) * 100), 0) ?? 0;
    set({
      units: chosen, deposit_required: (usual / 100).toFixed(2),
      charges: on ? [...v.charges, { unit_id: u.id, charge_code: "RENT", amount: u.base_price, frequency: u.price_period }] : v.charges.filter(same),
      escalations: v.escalations.filter(same), promotions: v.promotions.filter(same), rent_free: v.rent_free.filter(same),
    });
  };
  const body = (): Values => {
    const optional = Object.fromEntries(TERM_FIELDS.filter((k) => v[k]).map((k) => [k, v[k]]));
    const row = (keys: string[]) => (r: Values) => Object.fromEntries(keys.map((k) => [k, r[k] || null]));
    const priced = (keys: string[]) => (r: Values) => ({ ...row(["unit_id", ...keys])(r), charge_code: "RENT" });
    const fee = v.late_fee_rule;
    return {
      ...optional, property_id: v.property_id, agreement_type: v.agreement_type, currency: v.currency, start_date: v.start_date, end_date: v.agreement_type === "MONTH_TO_MONTH" ? null : v.end_date || null,
      deposit_required: v.deposit_required || "0", advance_rent: v.advance_rent || "0", internal_notes: v.internal_notes || null, terms: Object.fromEntries(TERM_TEXTS.map(([k]) => [k, v.terms[k] || null])),
      ...(fee === undefined ? {} : { late_fee_rule: fee?.method ? { method: fee.method, value: fee.value, cap: fee.cap || null } : null }),
      parties: v.parties.map((p: Party) => ({ tenant_id: p.tenant_id, role: p.role, responsibilities: p.responsibilities || null })), units: v.units.map(row(["unit_id", "start", "end"])),
      charges: v.charges.map(row(["unit_id", "charge_code", "amount", "frequency", "start", "end", "daily_rate", "tax_code_id", "description"])),
      escalations: v.escalations.map(priced(["effective_from", "method", "value"])), promotions: v.promotions.map(priced(["start", "end", "method", "value", "description"])), rent_free: v.rent_free.map(priced(["start", "end", "description"])),
    };
  };
  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      const issues = e instanceof ApiError && Array.isArray(e.details) ? (e.details as { field: string; message_en: string }[]).map((i) => `${i.field}: ${i.message_en}`).join("; ") : "";
      setError([errorText(e), issues].filter(Boolean).join(" "));
    }
    setBusy(false);
  };
  const save = async (): Promise<string> => {
    const r = await apiSend<{ id: string; row_version: number }>(saved ? "PATCH" : "POST", saved ? `/agreements/${saved.id}` : "/agreements", body(), saved?.version);
    setSaved({ id: r.id, version: r.row_version }); // a second save changes this draft instead of making another one
    return r.id;
  };
  const go = (to: Step) => {
    setStep(to);
    if (to === "review") {
      setCheck(null);
      run(async () => setCheck(await apiSend("POST", `/agreements/preview${saved ? `?agreement_id=${saved.id}` : ""}`, body())));
    }
  };

  const field = (f: Field, value = v[f.key], change = (x: unknown) => set({ [f.key]: x })) => (
    <label key={f.key} className="text-xs font-medium text-muted-foreground khmer-safe">{tr(f.label)}<FieldInput f={f} value={value} onChange={change} />{f.hint && <span className="mt-1 block font-normal">{tr(f.hint)}</span>}</label>
  );
  const index = STEPS.findIndex((s) => s.key === step);
  const defaults = options.data?.defaults;
  const fee = v.late_fee_rule === undefined ? defaults?.late_fee_rule : v.late_fee_rule;
  const allUnits = v.units.length !== 1;
  const unitField: Field = { key: "unit_id", label: "Unit", type: "select", options: unitOptions, required: false };
  const grid = "grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4";
  if (editId && !loaded.current && !existing.data) return existing.error ? <Notice>{existing.error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;
  if (existing.data && existing.data.status !== "DRAFT") return <Notice>{tr("Only a draft can be edited. Create an amendment instead.")}</Notice>;

  return (
    <div className="space-y-5">
      <PageHeader title={editId ? "Edit draft agreement" : "New Agreement"} subtitle="A draft does not hold the units. They are held when you submit it." icon={FileSignature}
        action={<Button variant="outline" disabled={busy || !v.property_id || !v.units.length} onClick={() => run(async () => router.push(`/agreements/${await save()}`))}>{tr("Save draft")}</Button>} />
      <Tabs tabs={STEPS.map((s) => ({ ...s }))} value={step} onChange={go} />
      <Notice>{error || properties.error}</Notice>

      {step === "who" && <>
        <Section title="Type and property"><div className={grid}>
          {field({ key: "agreement_type", label: "Agreement type", type: "select", required: true, options: choices("FIXED_TERM", "MONTH_TO_MONTH", "SHORT_TERM", "COMMERCIAL") })}
          {field({ key: "property_id", label: "Property", type: "select", required: true, options: (properties.data ?? []).map((p) => ({ value: p.id, label: `${p.code} · ${pick(p.name_en, p.name_km)}` })) }, v.property_id, (x) => set({ property_id: x, units: [], charges: [], escalations: [], promotions: [], rent_free: [] }))}
          {field({ key: "currency", label: "Currency", required: true }, v.currency, (x) => set({ currency: String(x).toUpperCase() }))}
        </div></Section>
        <Section title="Tenants" description="One primary tenant. Co-tenants and guarantors sign with them.">
          <div className="space-y-3">
            <DataTable<Party> rows={v.parties} columns={[
              { label: "Tenant", cell: (p) => <div className="font-medium">{pick(p.name_en, p.name_km)} <span className="text-xs text-muted-foreground">{p.tenant_code}</span> {p.tenant_status === "FLAGGED" && <StatusBadge status="FLAGGED" />}</div> },
              { label: "Role", cell: (p) => <FieldInput f={{ key: "role", label: "Role", type: "select", required: true, options: choices("PRIMARY", "CO_TENANT", "GUARANTOR", "AUTHORISED_CONTACT") }} value={p.role} onChange={(x) => set({ parties: v.parties.map((o: Party) => (o.tenant_id === p.tenant_id ? { ...o, role: x } : o)) })} /> },
              { label: "Responsibilities", cell: (p) => <Input aria-label={tr("Responsibilities")} value={p.responsibilities ?? ""} onChange={(e) => set({ parties: v.parties.map((o: Party) => (o.tenant_id === p.tenant_id ? { ...o, responsibilities: e.target.value } : o)) })} /> },
              { label: "Actions", align: "right", cell: (p) => <Button size="sm" variant="outline" aria-label={tr("Remove")} onClick={() => set({ parties: v.parties.filter((o: Party) => o.tenant_id !== p.tenant_id) })}><Trash2 className="size-3.5 text-danger" /></Button> },
            ]} />
            <TenantPicker taken={v.parties.map((p: Party) => p.tenant_id)} onPick={(t) => set({ parties: [...v.parties, { ...t, role: v.parties.some((p: Party) => p.role === "PRIMARY") ? "CO_TENANT" : "PRIMARY" }] })} />
          </div>
        </Section>
        {v.property_id && <Section title="Units" description="The base price and the default deposit are filled in for each unit you choose.">
          <DataTable<Unit> rows={units.data?.filter((u) => u.status !== "RETIRED") ?? null} columns={[
            { label: "Choose", cell: (u) => <input type="checkbox" aria-label={u.code} checked={v.units.some((x: Values) => x.unit_id === u.id)} onChange={() => toggleUnit(u)} /> },
            { label: "Code", sort: "code", cell: (u) => <span className="font-mono text-xs font-semibold">{u.code}</span> }, { label: "Type", cell: (u) => pick(u.type_name_en, u.type_name_km) },
            { label: "Size", align: "right", cell: (u) => `${fmtNumber(u.size)} ${u.size_unit === "SQM" ? "m²" : "ft²"}` }, { label: "Base price", align: "right", cell: (u) => <span className="tabular-nums">{fmtNumber(u.base_price, 2)} {u.currency} · {tr(u.price_period)}</span> }, { label: "Status", cell: (u) => <StatusBadge status={u.status} /> },
          ]} />
        </Section>}
      </>}

      {step === "when" && <>
        <Section title="Dates"><div className={grid}>
          {field({ key: "start_date", label: v.agreement_type === "SHORT_TERM" ? "Check-in date" : "Start date", type: "date", required: true })}
          {v.agreement_type !== "MONTH_TO_MONTH" && field({ key: "end_date", label: v.agreement_type === "SHORT_TERM" ? "Check-out date" : "End date", type: "date", hint: v.agreement_type === "SHORT_TERM" ? "The last night is the night before" : "The last day of the agreement" })}
          {field({ key: "notice_days", label: "Notice period (days)", type: "number" }, v.notice_days ?? defaults?.notice_days)}
        </div></Section>
        <Section title="Payment"><div className={grid}>
          {field({ key: "due_day", label: "Due day of the month", type: "number", hint: "In shorter months: the last day" }, v.due_day ?? defaults?.due_day)}
          {field({ key: "grace_days", label: "Grace period (days)", type: "number" }, v.grace_days ?? defaults?.grace_days)}
          {field({ key: "proration_method", label: "Proration", type: "select", required: true, options: choices("ACTUAL_DAYS", "DAYS_30", "DAILY_RATE") }, v.proration_method ?? defaults?.proration_method)}
          {field({ key: "billing_anchor", label: "Billing periods", type: "select", required: true, options: choices("CALENDAR", "ANNIVERSARY") }, v.billing_anchor ?? (v.agreement_type === "SHORT_TERM" ? "ANNIVERSARY" : "CALENDAR"))}
          {field({ key: "deposit_required", label: "Deposit", type: "number", required: true })}
          {field({ key: "advance_rent", label: "Advance rent", type: "number", required: true })}
          {field({ key: "method", label: "Late fee", type: "select", options: choices("FIXED", "PERCENT") }, fee?.method, (x) => set({ late_fee_rule: { ...fee, method: x } }))}
          {fee?.method && field({ key: "value", label: "Late fee value", type: "number", required: true }, fee.value, (x) => set({ late_fee_rule: { ...fee, value: x } }))}
          {fee?.method && field({ key: "cap", label: "Late fee cap", type: "number" }, fee.cap, (x) => set({ late_fee_rule: { ...fee, cap: x } }))}
        </div></Section>
      </>}

      {step === "money" && <>
        <Rows title="Charges" hint="Leave the dates empty for the whole agreement." rows={v.charges} onChange={(charges) => set({ charges })} blank={() => ({ unit_id: v.units[0]?.unit_id, charge_code: "SERVICE", frequency: "MONTHLY" })} fields={[
          { key: "charge_code", label: "Charge", type: "select", required: true, options: chargeOptions }, unitField, { key: "amount", label: "Amount", type: "number", required: true }, { key: "frequency", label: "Charged", type: "select", required: true, options: CHARGE_FREQUENCIES },
          { key: "start", label: "From", type: "date" }, { key: "end", label: "To", type: "date" }, ...((v.proration_method ?? defaults?.proration_method) === "DAILY_RATE" ? [{ key: "daily_rate", label: "Daily rate", type: "number" as const }] : []),
          ...(options.data?.tax_codes.length ? [{ key: "tax_code_id", label: "Tax code", type: "select" as const, options: options.data.tax_codes.map((t) => ({ value: t.id, label: `${t.code} · ${pick(t.name_en, t.name_km)}` })) }] : []),
        ]} />
        <Rows title="Agreed rent increases" rows={v.escalations} onChange={(escalations) => set({ escalations })} blank={() => ({ method: "PERCENT" })} fields={[
          ...(allUnits ? [unitField] : []), { key: "effective_from", label: "Effective from", type: "date", required: true }, { key: "method", label: "Method", type: "select", required: true, options: choices("PERCENT", "FIXED", "NEW_AMOUNT") }, { key: "value", label: "Value", type: "number", required: true },
        ]} />
        <Rows title="Promotions" hint="A lower rent for a limited time" rows={v.promotions} onChange={(promotions) => set({ promotions })} blank={() => ({ method: "PERCENT", start: v.start_date })} fields={[
          ...(allUnits ? [unitField] : []), { key: "start", label: "From", type: "date", required: true }, { key: "end", label: "To", type: "date", required: true }, { key: "method", label: "Method", type: "select", required: true, options: choices("PERCENT", "FIXED", "NEW_AMOUNT") }, { key: "value", label: "Value", type: "number", required: true }, { key: "description", label: "Description" },
        ]} />
        <Rows title="Rent-free periods" rows={v.rent_free} onChange={(rent_free) => set({ rent_free })} blank={() => ({ start: v.start_date })} fields={[
          ...(allUnits ? [unitField] : []), { key: "start", label: "From", type: "date", required: true }, { key: "end", label: "To", type: "date", required: true }, { key: "description", label: "Description" },
        ]} />
      </>}

      {step === "texts" && <Section title="Contract texts" description="Printed in the agreement. Have a lawyer check the wording.">
        <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
          {TERM_TEXTS.filter(([k]) => k !== "fit_out" || v.agreement_type === "COMMERCIAL").map(([k, l]) => field({ key: k, label: l, type: "textarea" }, v.terms[k], (x) => set({ terms: { ...v.terms, [k]: x } })))}
          {field({ key: "internal_notes", label: "Internal notes (not printed)", type: "textarea" })}
        </div>
      </Section>}

      {step === "review" && (check ? <>
        <AssessmentNotices a={check} />
        <Section title="Charges"><LinesTable lines={check.lines} unitCode={unitCode} currency={v.currency} /></Section>
        <Section title="Next 12 billing periods" description="What the tenant will be asked to pay"><BillsTable bills={check.bills} unitCode={unitCode} currency={v.currency} /></Section>
      </> : !error && <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>)}

      <div className="flex justify-between gap-2">
        <Button variant="outline" disabled={index === 0} onClick={() => go(STEPS[index - 1].key)}>{tr("Back")}</Button>
        {step !== "review" ? <Button disabled={!v.property_id || !v.units.length} onClick={() => go(STEPS[index + 1].key)}>{tr("Next")}</Button>
          : <Button disabled={busy || !check || check.missing.length > 0 || check.conflicts.length > 0} onClick={() => run(async () => {
            const id = await save();
            await apiFetch(`/agreements/${id}/submit`, { method: "POST", body: "{}" });
            router.push(`/agreements/${id}`);
          })}>{tr("Submit for approval")}</Button>}
      </div>
    </div>
  );
}

export default function NewAgreementPage() {
  return <Suspense fallback={null}><Wizard /></Suspense>;
}
