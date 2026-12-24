"use client";

import React, { useState } from "react";
import { Pencil, Plus, Settings as SettingsIcon } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { type Address, type Column, DataTable, Details, type Field, FieldInput, FormModal, Notice, StatusBadge, Tabs, useAddressText, useData, useDialog, useOptions, type Values } from "@/components/form";
import { Badge, Button, PageHeader, Section, Select } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDate, fmtNumber, today } from "@/lib/format";

interface Company { id: string; code: string; legal_name_en: string; legal_name_km: string | null; trading_name_en: string | null; trading_name_km: string | null; registration_no: string | null; tax_identifier: string | null; address: Address; phone: string | null; email: string | null; fiscal_year_start_month: number; base_currency: string; accounting_currency: string; is_active: boolean; row_version: number }
type Row = Values & { id: string };
const opts = (...v: string[]) => v.map((x) => ({ value: x, label: x }));
const NAMES: Field[] = [{ key: "name_en", label: "Name (EN)", required: true }, { key: "name_km", label: "Name (KM)" }];
const CODE: Field = { key: "code", label: "Code", required: true };
const ACTIVE: Field = { key: "is_active", label: "Active", type: "checkbox" };
const code = (r: Row) => <span className="font-mono text-xs font-semibold">{r.code}</span>;

/** A list saved with one PUT per row, keyed by its code. */
function Catalogue({ title, description, path, fields, columns, module, companyId, initial, refresh }: {
  title: string; description?: string; path: string; fields: Field[]; columns: Column<Row>[]; module: string; companyId?: string; initial?: Values; refresh?: () => void;
}) {
  const { tr, can } = useAuth();
  const list = useData<Row[]>(path);
  const [dialog, open] = useDialog();
  const edit = can(module, "update");
  const rows = list.data?.filter((r) => !companyId || r.company_id === companyId) ?? null;
  const save = (r?: Row) => open({
    title: r ? "Edit" : "Add New", fields: r ? fields.map((f) => (f.key === "code" ? { ...f, disabled: true } : f)) : fields, initial: r ?? { is_active: true, ...initial },
    onSubmit: async (v) => { await apiSend("PUT", path, { ...v, ...(r ? { code: r.code } : {}), ...(companyId ? { company_id: companyId } : {}) }); list.reload(); refresh?.(); },
  });
  return (
    <Section title={title} description={description} actions={edit && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
      {dialog}
      <Notice>{list.error}</Notice>
      <DataTable<Row> rows={rows} columns={[{ label: "Code", sort: "code", cell: code }, ...columns, { label: "Status", cell: (r) => <StatusBadge status={r.is_active ? "ACTIVE" : "INACTIVE"} /> },
        { label: "Actions", align: "right", cell: (r) => edit && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(r)}><Pencil className="size-3.5" /></Button> }]} />
    </Section>
  );
}

function CompanyTab({ company, reload }: { company: Company; reload: () => void }) {
  const { tr, can, pick, refreshProfile } = useAuth();
  const branches = useData<Row[]>(`/branches?company_id=${company.id}&include_inactive=true`);
  const managers = useData<{ id: string; name_en: string; name_km: string | null }[]>("/property-managers");
  const managerOptions = useOptions(managers.data, (m) => m.id, (m) => pick(m.name_en, m.name_km));
  const [dialog, open] = useDialog();
  const address = useAddressText();
  const edit = can("org", "update");
  const fields: Field[] = [
    { key: "legal_name_en", label: "Legal name (EN)", required: true }, { key: "legal_name_km", label: "Legal name (KM)" }, { key: "trading_name_en", label: "Trading name (EN)" }, { key: "trading_name_km", label: "Trading name (KM)" },
    { key: "registration_no", label: "Registration no." }, { key: "tax_identifier", label: "Tax identifier" }, { key: "phone", label: "Phone" }, { key: "email", label: "E-mail", type: "email" },
    { key: "fiscal_year_start_month", label: "Fiscal year starts in month", type: "select", required: true, options: Array.from({ length: 12 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) })) },
    { key: "address", label: "Address", type: "address" }, ACTIVE,
  ];
  const branchFields: Field[] = [CODE, ...NAMES, { key: "phone", label: "Phone" }, { key: "manager_user_id", label: "Manager", type: "select", options: managerOptions }, { key: "address", label: "Address", type: "address" }];
  const saveBranch = (b?: Row) => open({
    title: b ? "Edit branch" : "New branch", fields: b ? [...branchFields.map((f) => (f.key === "code" ? { ...f, disabled: true } : f)), ACTIVE] : branchFields, initial: b,
    onSubmit: async (v) => { await (b ? apiSend("PATCH", `/branches/${b.id}`, v, b.row_version) : apiSend("POST", "/branches", { ...v, company_id: company.id })); branches.reload(); await refreshProfile(); },
  });
  return (
    <div className="space-y-4">
      {dialog}
      <Section title="Company" actions={edit && <Button size="sm" variant="outline" onClick={() => open({ title: "Edit company", maxWidth: "max-w-3xl", fields, initial: { ...company, fiscal_year_start_month: String(company.fiscal_year_start_month) }, onSubmit: async (v) => { await apiSend("PATCH", `/companies/${company.id}`, v, company.row_version); reload(); } })}><Pencil className="size-3.5" /> {tr("Edit")}</Button>}>
        <Details items={[["Code", company.code], ["Legal name (EN)", company.legal_name_en], ["Legal name (KM)", company.legal_name_km], ["Trading name (EN)", company.trading_name_en], ["Trading name (KM)", company.trading_name_km], ["Registration no.", company.registration_no], ["Tax identifier", company.tax_identifier],
          ["Phone", company.phone], ["E-mail", company.email], ["Address", address(company.address)], ["Base currency", company.base_currency], ["Accounting currency", company.accounting_currency], ["Fiscal year starts in month", company.fiscal_year_start_month]]} />
      </Section>
      <Section title="Branches" actions={can("org", "create") && <Button size="sm" onClick={() => saveBranch()}><Plus className="size-3.5" /> {tr("New branch")}</Button>}>
        <Notice>{branches.error}</Notice>
        <DataTable<Row> rows={branches.data} columns={[
          { label: "Code", sort: "code", cell: code }, { label: "Name", sort: "name_en", cell: (b) => pick(b.name_en, b.name_km) }, { label: "Phone", cell: (b) => b.phone ?? "—" }, { label: "Properties", cell: (b) => b.property_count },
          { label: "Status", cell: (b) => <StatusBadge status={b.is_active ? "ACTIVE" : "INACTIVE"} /> },
          { label: "Actions", align: "right", cell: (b) => edit && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => saveBranch(b)}><Pencil className="size-3.5" /></Button> },
        ]} />
      </Section>
      {can("documents") && <DocumentsPanel entityType="COMPANY" entityId={company.id} />}
    </div>
  );
}

function MoneyTab({ companyId }: { companyId: string }) {
  const { tr, can, pick, refreshProfile } = useAuth();
  const rates = useData<Row[]>("/exchange-rates");
  const [dialog, open] = useDialog();
  return (
    <div className="space-y-4">
      {dialog}
      <Section title="Exchange rates" description="Each transaction keeps the rate of its own date. A new rate never changes older records." actions={can("finance_settings", "create") && <Button size="sm" onClick={() => open({
        title: "New exchange rate", initial: { from_currency: "USD", to_currency: "KHR", effective_date: today() },
        fields: [{ key: "from_currency", label: "From currency", required: true }, { key: "to_currency", label: "To currency", required: true }, { key: "rate", label: "Rate", type: "number", required: true }, { key: "effective_date", label: "Effective date", type: "date", required: true }, { key: "source", label: "Source", required: true, placeholder: "NBC", wide: true }],
        onSubmit: async (v) => { await apiSend("POST", "/exchange-rates", { ...v, company_id: companyId }); rates.reload(); await refreshProfile(); },
      })}><Plus className="size-3.5" /> {tr("New exchange rate")}</Button>}>
        <Notice>{rates.error}</Notice>
        <DataTable<Row> rows={rates.data?.filter((r) => r.company_id === companyId) ?? null} columns={[
          { label: "Effective date", sort: "effective_date", cell: (r) => fmtDate(r.effective_date) }, { label: "Currencies", cell: (r) => `${r.from_currency} → ${r.to_currency}` },
          { label: "Rate", align: "right", cell: (r) => <span className="tabular-nums">{fmtNumber(r.rate)}</span> }, { label: "Source", cell: (r) => r.source }, { label: "Entered by", cell: (r) => r.entered_by },
        ]} />
      </Section>
      <Catalogue title="Currencies" path="/settings/currencies" module="finance_settings" initial={{ minor_units: "2", cash_rounding: "0.01" }}
        fields={[CODE, ...NAMES, { key: "symbol", label: "Symbol", required: true }, { key: "minor_units", label: "Decimal places", type: "number", required: true }, { key: "cash_rounding", label: "Cash rounding", type: "number", required: true }, ACTIVE]}
        columns={[{ label: "Name", cell: (r) => pick(r.name_en, r.name_km) }, { label: "Symbol", cell: (r) => r.symbol }, { label: "Decimal places", cell: (r) => r.minor_units }, { label: "Cash rounding", cell: (r) => fmtNumber(r.cash_rounding) }]} />
    </div>
  );
}

function TaxTab({ companyId }: { companyId: string }) {
  const { tr, can, pick } = useAuth();
  const taxes = useData<Row[]>("/settings/tax-codes");
  const [dialog, open] = useDialog();
  const [error, setError] = useState("");
  const edit = can("finance_settings", "update");
  const fields: Field[] = [CODE, ...NAMES, { key: "rate_pct", label: "Rate (%)", type: "number", required: true }, { key: "tax_base", label: "Tax base", required: true, hint: "What the rate applies to" },
    { key: "effective_from", label: "Effective from", type: "date", required: true }, { key: "effective_to", label: "Effective to", type: "date" },
    { key: "verification_reference", label: "Verification reference", wide: true, hint: "Law, circular or adviser letter that confirms the rate. Needed before activation." }, { key: "is_inclusive", label: "Prices include this tax", type: "checkbox" }];
  const save = (t?: Row) => open({ title: t ? "Edit tax code" : "New tax code", fields: t ? fields.map((f) => (f.key === "code" ? { ...f, disabled: true } : f)) : fields, initial: t,
    onSubmit: async (v) => { await apiSend(t ? "PUT" : "POST", `/settings/tax-codes${t ? `/${t.id}` : ""}`, { ...v, code: t?.code ?? v.code, company_id: companyId }); taxes.reload(); } });
  const toggle = (t: Row) => { setError(""); apiSend("POST", `/settings/tax-codes/${t.id}/${t.status === "ACTIVE" ? "deactivate" : "activate"}`).then(taxes.reload).catch((e) => setError(errorText(e))); };
  return (
    <div className="space-y-4">
      {dialog}
      <Section title="Tax codes" description="No rate is preset. Enter only rates your tax adviser has confirmed." actions={can("finance_settings", "create") && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("New tax code")}</Button>}>
        <Notice>{error || taxes.error}</Notice>
        <DataTable<Row> rows={taxes.data?.filter((r) => r.company_id === companyId) ?? null} columns={[
          { label: "Code", sort: "code", cell: code }, { label: "Name", cell: (t) => pick(t.name_en, t.name_km) }, { label: "Rate (%)", align: "right", cell: (t) => <span className="tabular-nums">{fmtNumber(t.rate_pct)}</span> }, { label: "Tax base", cell: (t) => t.tax_base },
          { label: "Effective from", cell: (t) => fmtDate(t.effective_from) }, { label: "Verification reference", cell: (t) => t.verification_reference ?? "—" }, { label: "Status", cell: (t) => <StatusBadge status={t.status} /> },
          { label: "Actions", align: "right", cell: (t) => edit && <div className="flex justify-end gap-1">{t.status === "DRAFT" && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(t)}><Pencil className="size-3.5" /></Button>}<Button size="sm" variant="outline" onClick={() => toggle(t)}>{tr(t.status === "ACTIVE" ? "Deactivate" : "Activate")}</Button></div> },
        ]} />
      </Section>
      <Catalogue title="Fee codes" path="/settings/fee-codes" module="finance_settings" companyId={companyId} initial={{ currency: "USD" }}
        fields={[CODE, ...NAMES, { key: "default_amount", label: "Default amount", type: "number" }, { key: "currency", label: "Currency", required: true }, ACTIVE]}
        columns={[{ label: "Name", cell: (r) => pick(r.name_en, r.name_km) }, { label: "Default amount", align: "right", cell: (r) => <span className="tabular-nums">{r.default_amount === null ? "—" : `${fmtNumber(r.default_amount, 2)} ${r.currency}`}</span> }]} />
    </div>
  );
}

function NumberingTab({ companyId }: { companyId: string }) {
  const { tr, can } = useAuth();
  const list = useData<Row[]>(`/settings/sequences?company_id=${companyId}`);
  const [dialog, open] = useDialog();
  return (
    <Section title="Document numbering" description="A change starts a new version. Numbers already issued stay as they are.">
      {dialog}
      <Notice>{list.error}</Notice>
      <DataTable<Row> rows={list.data} size={25} columns={[
        { label: "Document", sort: "doc_type", cell: (s) => tr(s.doc_type) }, { label: "Pattern", cell: (s) => <span className="font-mono text-xs">{s.pattern}</span> }, { label: "Example", cell: (s) => <span className="font-mono text-xs">{s.example}</span> }, { label: "Version", cell: (s) => s.version },
        { label: "Status", cell: (s) => <StatusBadge status={s.is_active ? "ACTIVE" : "INACTIVE"} /> },
        { label: "Actions", align: "right", cell: (s) => s.is_active && can("settings", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => open({ title: "Change numbering pattern", initial: s, fields: [{ key: "pattern", label: "Pattern", required: true, wide: true, hint: "Placeholders: {COMPANY} {BRANCH} {PROPERTY} {YYYY} {YY} {SEQ:5}" }], onSubmit: async (v) => { await apiSend("PUT", `/settings/sequences/${s.id}`, v); list.reload(); } })}><Pencil className="size-3.5" /></Button> },
      ]} />
    </Section>
  );
}

function TemplatesTab({ companyId }: { companyId: string }) {
  const { tr, can } = useAuth();
  const list = useData<{ placeholders: string[]; items: Row[] }>("/settings/templates");
  const [dialog, open] = useDialog();
  const [error, setError] = useState("");
  const edit = can("settings", "update");
  const save = (t?: Row) => open({
    title: t ? "New version of the template" : "New template", maxWidth: "max-w-3xl", initial: t, note: `${tr("Placeholders")}: ${list.data?.placeholders.map((p) => `{{${p}}}`).join(" ")}`,
    fields: [{ key: "template_type", label: "Document", type: "select", required: true, options: opts("AGREEMENT", "INVOICE", "RECEIPT", "CREDIT_NOTE", "DEPOSIT_STATEMENT", "NOTICE") }, { key: "language", label: "Language", type: "select", required: true, options: opts("EN", "KM", "BILINGUAL") }, { key: "name", label: "Name", required: true, wide: true }, { key: "body", label: "Text", type: "textarea", required: true }],
    onSubmit: async (v) => { await apiSend("POST", "/settings/templates", { ...v, company_id: companyId }); list.reload(); },
  });
  return (
    <Section title="Document templates" description="Each save is a new draft version. Activate it to use it for new documents." actions={edit && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("New template")}</Button>}>
      {dialog}
      <Notice>{error || list.error}</Notice>
      <DataTable<Row> rows={list.data?.items.filter((t) => t.company_id === companyId) ?? null} columns={[
        { label: "Document", cell: (t) => tr(t.template_type) }, { label: "Language", cell: (t) => tr(t.language) }, { label: "Name", cell: (t) => t.name }, { label: "Version", cell: (t) => t.version }, { label: "Status", cell: (t) => <StatusBadge status={t.status} /> },
        { label: "Actions", align: "right", cell: (t) => edit && <div className="flex justify-end gap-1"><Button size="sm" variant="outline" onClick={() => save(t)}>{tr("New version")}</Button>{t.status !== "ACTIVE" && <Button size="sm" variant="outline" onClick={() => { setError(""); apiSend("POST", `/settings/templates/${t.id}/activate`).then(list.reload).catch((e) => setError(errorText(e))); }}>{tr("Activate")}</Button>}</div> },
      ]} />
    </Section>
  );
}

function TermsTab({ companyId }: { companyId: string }) {
  const { tr, can } = useAuth();
  const list = useData<Row[]>("/settings/rental-defaults");
  const properties = useData<Row[]>("/properties?page_size=100");
  const [dialog, open] = useDialog();
  const edit = can("settings", "update");
  const rows = list.data?.filter((r) => r.company_id === companyId) ?? null;
  const save = (r?: Row) => open({
    title: r ? "Edit rental terms" : "Terms for one property", initial: r ? { ...r, method: r.late_fee_rule?.method, value: r.late_fee_rule?.value, cap: r.late_fee_rule?.cap } : { proration_method: "ACTUAL_DAYS" },
    fields: [
      ...(r ? [] : [{ key: "property_id", label: "Property", type: "select" as const, required: true, wide: true, options: (properties.data ?? []).map((p) => ({ value: p.id, label: `${p.code} · ${p.name_en}` })) }]),
      { key: "due_day", label: "Due day of the month", type: "number", required: true }, { key: "grace_days", label: "Grace period (days)", type: "number", required: true }, { key: "notice_days", label: "Notice period (days)", type: "number", required: true },
      { key: "proration_method", label: "Proration", type: "select", required: true, options: opts("ACTUAL_DAYS", "DAYS_30", "DAILY_RATE") },
      { key: "method", label: "Late fee", type: "select", options: opts("FIXED", "PERCENT") }, { key: "value", label: "Late fee value", type: "number", required: true, when: (v) => Boolean(v.method) }, { key: "cap", label: "Late fee cap", type: "number", when: (v) => Boolean(v.method) },
    ],
    onSubmit: async ({ method, value, cap, ...v }) => { await apiSend("PUT", "/settings/rental-defaults", { ...v, company_id: companyId, property_id: r ? r.property_id : v.property_id, late_fee_rule: method ? { method, value, cap } : null }); list.reload(); },
  });
  return (
    <Section title="Rental terms" description="Used as the starting values of new agreements. A property can have its own terms." actions={edit && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Terms for one property")}</Button>}>
      {dialog}
      <Notice>{list.error}</Notice>
      <DataTable<Row> rows={rows} columns={[
        { label: "Applies to", cell: (r) => r.property_code ?? <Badge tone="indigo">Whole company</Badge> }, { label: "Due day of the month", cell: (r) => r.due_day }, { label: "Grace period (days)", cell: (r) => r.grace_days }, { label: "Notice period (days)", cell: (r) => r.notice_days }, { label: "Proration", cell: (r) => tr(r.proration_method) },
        { label: "Late fee", cell: (r) => (r.late_fee_rule ? `${fmtNumber(r.late_fee_rule.value, 2)}${r.late_fee_rule.method === "PERCENT" ? "%" : ""}` : tr("None")) },
        { label: "Actions", align: "right", cell: (r) => edit && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(r)}><Pencil className="size-3.5" /></Button> },
      ]} />
    </Section>
  );
}

function UnitListsTab() {
  const { pick, tr, can } = useAuth();
  const types = useData<Row[]>("/unit-types");
  const checklist = useData<Row[]>("/inspections/checklists");
  const [dialog, open] = useDialog();
  const edit = can("settings", "update");
  const typeOptions = (types.data ?? []).map((t) => ({ value: t.id, label: pick(t.name_en, t.name_km) }));
  const attributes = (types.data ?? []).flatMap((t) => (t.attributes as Row[]).map((a) => ({ ...a, type: t }) as unknown as Row));
  const keep = (r: Row | undefined, keys: string[]) => (r ? Object.fromEntries(keys.map((k) => [k, r[k]])) : undefined);
  const saveAttribute = (a?: Row) => open({
    title: a ? "Edit attribute" : "New attribute", initial: a ? { ...a, unit_type_id: a.type.id } : { data_type: "TEXT", sort_order: "0", is_active: true },
    fields: [{ key: "unit_type_id", label: "Unit type", type: "select", required: true, options: typeOptions, disabled: Boolean(a) }, { key: "key", label: "Key", required: true, disabled: Boolean(a), hint: "Small letters and _, for example max_occupancy" }, ...NAMES,
      { key: "data_type", label: "Kind of value", type: "select", required: true, options: opts("TEXT", "NUMBER", "BOOLEAN", "CHOICE", "DATE") }, { key: "options", label: "Choices", type: "list", hint: "Separate with commas", when: (v) => v.data_type === "CHOICE" }, { key: "unit_label", label: "Measured in", when: (v) => v.data_type === "NUMBER" },
      { key: "min_value", label: "Smallest value", type: "number", when: (v) => v.data_type === "NUMBER" }, { key: "max_value", label: "Largest value", type: "number", when: (v) => v.data_type === "NUMBER" }, { key: "sort_order", label: "Order", type: "number", required: true }, { key: "required", label: "Needed before a unit can be let", type: "checkbox" }, ACTIVE],
    onSubmit: async ({ unit_type_id, ...v }) => { await apiSend("PUT", `/unit-types/${a ? a.type.id : unit_type_id}/attributes`, { ...v, ...(a ? { key: a.key } : {}) }); types.reload(); },
  });
  const CHECK = ["unit_type_id", "area_en", "area_km", "name_en", "name_km", "sort_order", "required", "is_active"];
  const saveCheck = (c?: Row) => open({
    title: c ? "Edit checklist item" : "New checklist item", initial: keep(c, CHECK) ?? { required: true, sort_order: "0", is_active: true }, note: "Items of a unit type replace the general list for that type.",
    fields: [{ key: "unit_type_id", label: "Unit type", type: "select", options: typeOptions, hint: "Empty: for all types without their own list" }, { key: "sort_order", label: "Order", type: "number", required: true }, { key: "area_en", label: "Area (EN)", required: true }, { key: "area_km", label: "Area (KM)" }, ...NAMES, { key: "required", label: "Required", type: "checkbox" }, ACTIVE],
    onSubmit: async (v) => { await apiSend(c ? "PUT" : "POST", `/inspections/checklists${c ? `/${c.id}` : ""}`, v); checklist.reload(); },
  });
  const pencil = (onClick: () => void) => edit && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={onClick}><Pencil className="size-3.5" /></Button>;
  return (
    <div className="space-y-4">
      {dialog}
      <Catalogue title="Unit types" path="/unit-types" module="settings" description="A capacity above 1 lets several agreements share the unit, for example beds in a room." initial={{ capacity: "1" }} refresh={types.reload}
        fields={[CODE, ...NAMES, { key: "capacity", label: "Tenants at the same time", type: "number", required: true }, ACTIVE]} columns={[{ label: "Name", cell: (r) => pick(r.name_en, r.name_km) }, { label: "Tenants at the same time", cell: (r) => r.capacity }]} />
      <Section title="Attributes of unit types" actions={edit && <Button size="sm" onClick={() => saveAttribute()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
        <DataTable<Row> rows={types.data && attributes} columns={[
          { label: "Unit type", cell: (a) => pick(a.type.name_en, a.type.name_km) }, { label: "Name", cell: (a) => pick(a.name_en, a.name_km) }, { label: "Kind of value", cell: (a) => tr(a.data_type) }, { label: "Needed", cell: (a) => tr(a.required ? "Yes" : "No") },
          { label: "Status", cell: (a) => <StatusBadge status={a.is_active ? "ACTIVE" : "INACTIVE"} /> }, { label: "Actions", align: "right", cell: (a) => pencil(() => saveAttribute(a)) },
        ]} />
      </Section>
      <Section title="Move-in checklist" actions={edit && <Button size="sm" onClick={() => saveCheck()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
        <DataTable<Row> rows={checklist.data} columns={[
          { label: "Unit type", cell: (c) => (c.unit_type_id ? pick(c.type_name_en, c.type_name_km) : tr("All types")) }, { label: "Area", cell: (c) => pick(c.area_en, c.area_km) }, { label: "Name", cell: (c) => pick(c.name_en, c.name_km) }, { label: "Required", cell: (c) => tr(c.required ? "Yes" : "No") },
          { label: "Status", cell: (c) => <StatusBadge status={c.is_active ? "ACTIVE" : "INACTIVE"} /> }, { label: "Actions", align: "right", cell: (c) => pencil(() => saveCheck(c)) },
        ]} />
      </Section>
    </div>
  );
}

function ListsTab() {
  const { pick, tr } = useAuth();
  return (
    <div className="space-y-4">
      <Catalogue title="Property types" path="/property-types" module="settings" fields={[CODE, ...NAMES, ACTIVE]} columns={[{ label: "Name", cell: (r) => pick(r.name_en, r.name_km) }]} />
      <Catalogue title="Document categories" path="/documents/categories" module="settings" description="Restricted documents, such as ID copies, need a special permission."
        fields={[CODE, ...NAMES, { key: "classification", label: "Classification", type: "select", required: true, options: opts("INTERNAL", "CONFIDENTIAL", "RESTRICTED") }, { key: "retention_months", label: "Keep for (months)", type: "number", hint: "Empty means no limit is set" }, ACTIVE]}
        columns={[{ label: "Name", cell: (r) => pick(r.name_en, r.name_km) }, { label: "Classification", cell: (r) => tr(r.classification) }, { label: "Keep for (months)", cell: (r) => r.retention_months ?? "—" }]} />
    </div>
  );
}

const GENERAL: Field[] = [
  { key: "default_lang", label: "Default Language", type: "select", required: true, options: [{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ" }] },
  { key: "date_format", label: "Date format", type: "select", required: true, options: opts("DD/MM/YYYY", "YYYY-MM-DD", "DD-MM-YYYY") },
  { key: "number_format", label: "Number format", type: "select", required: true, options: opts("1,234.56", "1.234,56") },
  { key: "max_upload_mb", label: "Largest file (MB)", type: "number", required: true },
  { key: "business_hours_start", label: "Business hours start", type: "number", required: true },
  { key: "business_hours_end", label: "Business hours end", type: "number", required: true },
];
const SWITCHES: [string, string][] = [["collect_gender", "Record the gender of tenants"], ["collect_date_of_birth", "Record the date of birth of tenants"]];
const DUPLICATES: [string, string][] = [["PHONE", "Same phone"], ["EMAIL", "Same e-mail"], ["IDENTIFICATION", "Same ID number"], ["NAME_DOB", "Same name and date of birth"], ["REGISTRATION_NO", "Same registration no."]];

const WORKING: Field[] = [
  { key: "reading_high_factor", label: "Flag a meter reading above this multiple of the average", type: "number", required: true }, { key: "reading_average_periods", label: "Periods in the average", type: "number", required: true },
  { key: "cost_overrun_pct", label: "Maintenance cost may exceed the approval by (%)", type: "number", required: true }, { key: "emergency_approval_hours", label: "Hours to approve an emergency afterwards", type: "number", required: true },
  { key: "renewal_alert_days", label: "Warn before an agreement ends (days)", required: true, hint: "Separate with commas" }, { key: "online_payment_bank_account", label: "Bank account for online payments", type: "select", options: [] }, { key: "over_budget", label: "Expense above the budget", type: "select", required: true, options: opts("WARN", "ESCALATE") },
];

function WorkingRules() {
  const { tr, can } = useAuth();
  const cfg = useData<Values>("/settings/options");
  const properties = useData<{ id: string; code: string }[]>("/properties?page_size=200");
  const banks = useData<{ id: string; name: string; currency: string }[]>(can("payments") || can("expenses") ? "/bank-accounts" : null);
  const [changes, setChanges] = useState<Values>({});
  const [error, setError] = useState("");
  const edit = can("settings", "update");
  if (!cfg.data) return <Notice>{cfg.error}</Notice>;
  const v: Values = { ...cfg.data, renewal_alert_days: (cfg.data.renewal_alert_days as number[]).join(", "), ...changes };
  const separate = v.separate_utility_invoice as string[];
  const save = async () => {
    setError("");
    const body = { ...changes };
    if (body.online_payment_bank_account === "") body.online_payment_bank_account = null;
    if (body.renewal_alert_days) body.renewal_alert_days = String(body.renewal_alert_days).split(",").map((x) => Number(x.trim())).filter(Boolean);
    try { await apiSend("PUT", "/settings/options", body); setChanges({}); cfg.reload(); } catch (e) { setError(errorText(e)); }
  };
  return (
    <Section title="Working rules" actions={edit && <Button size="sm" disabled={!Object.keys(changes).length} onClick={save}>{tr("Save")}</Button>}>
      <div className="space-y-5"><Notice>{error}</Notice>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">{WORKING.map((f) => <div key={f.key} className="text-xs font-medium text-muted-foreground khmer-safe">{tr(f.label)}<FieldInput f={{ ...f, disabled: !edit, ...(f.key === "online_payment_bank_account" ? { options: (banks.data ?? []).map((b) => ({ value: b.id, label: `${b.name} (${b.currency})` })) } : {}) }} value={v[f.key]} onChange={(x) => setChanges({ ...changes, [f.key]: x })} /></div>)}</div>
        {([["portal_enabled", "Tenant portal: tenants can sign in"], ["assets_enabled", "Rent out vehicles and equipment"]] as const).map(([k, l]) => <label key={k} className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" disabled={!edit} checked={Boolean(v[k])} onChange={(e) => setChanges({ ...changes, [k]: e.target.checked })} /> {tr(l)}</label>)}
        <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" disabled={!edit} checked={Boolean(v.credit_unused_rent)} onChange={(e) => setChanges({ ...changes, credit_unused_rent: e.target.checked })} /> {tr("Credit unused rent when an agreement ends early")}</label>
        <div className="space-y-2"><h3 className="text-sm font-semibold khmer-safe">{tr("Utilities on their own invoice")}</h3><div className="flex flex-wrap gap-4">{properties.data?.map((p) => <label key={p.id} className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={!edit} checked={separate.includes(p.id)} onChange={(e) => setChanges({ ...changes, separate_utility_invoice: e.target.checked ? [...separate, p.id] : separate.filter((x) => x !== p.id) })} /> {p.code}</label>)}</div></div>
      </div>
    </Section>
  );
}

function GeneralTab() {
  const { tr, can, user, refreshProfile } = useAuth();
  const cfg = useData<Values>("/settings");
  const [changes, setChanges] = useState<Values>({});
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const edit = can("settings", "update");
  if (!cfg.data) return <Notice>{cfg.error}</Notice>;
  const v = { ...cfg.data, ...changes };
  const set = (k: string, x: unknown) => { setMsg(""); setChanges({ ...changes, [k]: x }); };
  const rules: string[] = v.duplicate_rules ?? [];
  const save = async () => {
    setError("");
    try {
      await apiSend("PATCH", "/settings", changes);
      setChanges({});
      cfg.reload();
      await refreshProfile();
      setMsg(tr("Settings saved"));
    } catch (e) {
      setError(errorText(e));
    }
  };
  const check = (key: string, label: string, checked: boolean, onChange: (on: boolean) => void, disabled = !edit) => (
    <label key={key} className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} /> {tr(label)}</label>
  );
  return (
    <Section title="General" actions={edit && <Button size="sm" disabled={!Object.keys(changes).length} onClick={save}>{tr("Save")}</Button>}>
      <div className="space-y-5">
        <Notice>{error}</Notice><Notice tone="success">{msg}</Notice>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {GENERAL.map((f) => <div key={f.key} className="text-xs font-medium text-muted-foreground khmer-safe">{tr(f.label)}<FieldInput f={{ ...f, disabled: !edit }} value={v[f.key]} onChange={(x) => set(f.key, x)} /></div>)}
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-semibold khmer-safe">{tr("Tenant data")}</h3>
          {SWITCHES.map(([k, l]) => check(k, l, Boolean(v[k]), (on) => set(k, on)))}
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-semibold khmer-safe">{tr("Warn about a possible duplicate tenant when")}</h3>
          {DUPLICATES.map(([k, l]) => check(k, l, rules.includes(k), (on) => set("duplicate_rules", on ? [...rules, k] : rules.filter((r) => r !== k))))}
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-semibold khmer-safe">{tr("Separation of duties")}</h3>
          {check("reduced_sod_mode", "Small team: allow people to approve their own requests. Each one is listed as a control exception.", Boolean(v.reduced_sod_mode), (on) => set("reduced_sod_mode", on), !edit || !user?.role_codes.includes("OWNER"))}
        </div>
      </div>
    </Section>
  );
}

export default function SettingsPage() {
  const { tr, can, pick } = useAuth();
  const companies = useData<Company[]>("/companies");
  const [chosen, setChosen] = useState("");
  const [creating, setCreating] = useState(false);
  const [tab, setTab] = useState("company");
  const company = companies.data?.find((c) => c.id === chosen) ?? companies.data?.[0];
  const all = can("settings");
  const tabs = [
    { key: "company", label: "Company and branches" }, { key: "money", label: "Currencies and rates" }, { key: "tax", label: "Tax and fee codes" },
    ...(all ? [{ key: "numbering", label: "Numbering" }, { key: "templates", label: "Templates" }, { key: "terms", label: "Rental terms" }, { key: "units", label: "Units and move-in" }, { key: "lists", label: "Lists" }, { key: "general", label: "General" }] : []),
  ];
  return (
    <div className="space-y-5">
      <PageHeader title="Settings" subtitle="Company, money, numbering, templates and lists" icon={SettingsIcon} action={<>
        {(companies.data?.length ?? 0) > 1 && <Select aria-label={tr("Company")} className="w-60" value={company?.id} onChange={(e) => setChosen(e.target.value)}>{companies.data!.map((c) => <option key={c.id} value={c.id}>{`${c.code} · ${pick(c.legal_name_en, c.legal_name_km)}`}</option>)}</Select>}
        {can("org", "create") && <Button variant="outline" onClick={() => setCreating(true)}><Plus className="size-4" /> {tr("New company")}</Button>}
      </>} />
      <FormModal open={creating} onClose={() => setCreating(false)} title="New company" initial={{ base_currency: "USD", accounting_currency: "USD" }}
        fields={[CODE, { key: "legal_name_en", label: "Legal name (EN)", required: true }, { key: "legal_name_km", label: "Legal name (KM)" }, { key: "base_currency", label: "Base currency", required: true }, { key: "accounting_currency", label: "Accounting currency", required: true }]}
        onSubmit={async (v) => { const c = await apiSend<Company>("POST", "/companies", v); companies.reload(); setChosen(c.id); }} />
      <Notice>{companies.error}</Notice>
      <Tabs tabs={tabs} value={tab} onChange={setTab} />
      {company && <div key={company.id}>
        {tab === "company" && <CompanyTab company={company} reload={companies.reload} />}
        {tab === "money" && <MoneyTab companyId={company.id} />}
        {tab === "tax" && <TaxTab companyId={company.id} />}
        {tab === "numbering" && <NumberingTab companyId={company.id} />}
        {tab === "templates" && <TemplatesTab companyId={company.id} />}
        {tab === "terms" && <TermsTab companyId={company.id} />}
      </div>}
      {tab === "units" && <UnitListsTab />}
      {tab === "lists" && <ListsTab />}
      {tab === "general" && <div className="space-y-5"><GeneralTab /><WorkingRules /></div>}
    </div>
  );
}
