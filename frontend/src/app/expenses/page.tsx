"use client";

import React, { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Eye, Pencil, Plus, Wallet } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { choices, CURRENCIES, Money } from "@/components/finance";
import { DataTable, type Field, FilterBar, ListCard, Notice, type Option, StatusBadge, Tabs, useData, useDialog, useServerList, type Values } from "@/components/form";
import { useProperties, useUnits } from "@/components/pickers";
import { Badge, Button, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { apiFetch, apiSend, errorText, query } from "@/lib/api";
import { fmtDate, today } from "@/lib/format";

interface Expense { id: string; expense_no: string; description: string; status: string; expense_date: string; due_date: string | null; currency: string; total: string; open: string; property_code: string; category_en: string; category_km: string | null; vendor_name: string | null; over_budget: boolean; is_capital: boolean }
interface Category { id: string; code: string; name_en: string; name_km: string | null; mapping_key: string; is_capital: boolean; is_active: boolean; row_version: number }
interface Vendor { id: string; vendor_code: string; name: string; contact: string | null; phone: string | null; email: string | null; tax_number: string | null; has_bank_details: boolean; is_active: boolean; row_version: number }
interface Budget { id: string; property_id: string; property_code: string; category_id: string; category_en: string; category_km: string | null; year: number; currency: string; months: string[]; total: string }

function useCategories() {
  const { pick } = useAuth();
  const list = useData<Category[]>("/expense-categories");
  return { ...list, options: (list.data ?? []).filter((c) => c.is_active).map((c) => ({ value: c.id, label: pick(c.name_en, c.name_km) })) };
}

function Expenses({ create }: { create: boolean }) {
  const { tr, pick, can } = useAuth();
  const router = useRouter();
  const [f, setF] = useState({ q: "", status: "", property_id: "", category_id: "", unpaid: false });
  const list = useServerList<Expense>("/expenses", f);
  const properties = useProperties();
  const units = useUnits(can("expenses", "create"));
  const cats = useCategories();
  const vendors = useData<Vendor[]>("/vendors?active=true&page_size=200");
  const [adding, setAdding] = useState(create && can("expenses", "create"));
  const [dialog, open] = useDialog();
  const [note, setNote] = useState("");
  const fields: Field[] = [
    { key: "property_id", label: "Property", type: "select", required: true, options: properties.options }, { key: "unit_id", label: "Unit", type: "select", options: (v) => units.of(v.property_id), when: (v) => !v.share },
    { key: "category_id", label: "Category", type: "select", required: true, options: cats.options }, { key: "vendor_id", label: "Vendor", type: "select", options: (vendors.data ?? []).map((v) => ({ value: v.id, label: v.name })) },
    { key: "vendor_invoice_no", label: "Vendor invoice no.", when: (v) => !!v.vendor_id }, { key: "description", label: "Description", required: true, wide: true },
    { key: "expense_date", label: "Expense date", type: "date", required: true, hint: "The day the cost arose. It counts in this month." }, { key: "due_date", label: "Pay until", type: "date" },
    { key: "amount", label: "Amount without tax", type: "number", required: true }, { key: "tax_amount", label: "Tax on the invoice", type: "number" }, { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES },
    { key: "share", label: "Divide between", type: "select", options: [{ value: "PROPERTIES", label: "All properties" }, { value: "UNITS", label: "All units of the property" }] },
    { key: "method", label: "Divide by", type: "select", required: true, options: (v) => choices("EQUAL", "AREA", ...(v.share === "PROPERTIES" ? ["UNIT_COUNT"] : [])), when: (v) => !!v.share },
  ];
  const save = async ({ share, method, ...v }: Values) => {
    const shared = share && { method, ...(share === "UNITS" ? { unit_ids: units.rows.filter((u) => u.property_id === v.property_id && u.status !== "RETIRED").map((u) => u.id) } : { property_ids: properties.rows.map((p) => p.id) }) };
    const r = await apiSend<{ id: string; over_budget: boolean }>("POST", "/expenses", { ...v, tax_amount: v.tax_amount ?? "0", shared: shared || null });
    list.reload();
    setNote(r.over_budget ? "Saved. This expense is above the budget of the year." : "Saved. It now waits for approval.");
  };
  const start = () => open({ title: "New expense", maxWidth: "max-w-2xl", fields, initial: { expense_date: today(), currency: "USD" }, onSubmit: save });
  if (adding && properties.rows.length && cats.data) { setAdding(false); start(); }
  return <ListCard>
    {dialog}{note && <div className="mb-3"><Notice tone="success">{tr(note)}</Notice></div>}
    <FilterBar>
      <Input aria-label={tr("Search")} placeholder="Search number, vendor or text..." value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
      <Select aria-label={tr("Status")} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">All statuses</option>{choices("PENDING", "APPROVED", "PARTIALLY_PAID", "PAID", "REJECTED", "CANCELLED").map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
      <Select aria-label={tr("Property")} value={f.property_id} onChange={(e) => setF({ ...f, property_id: e.target.value })}><option value="">All properties</option>{properties.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
      <Select aria-label={tr("Category")} value={f.category_id} onChange={(e) => setF({ ...f, category_id: e.target.value })}><option value="">All categories</option>{cats.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
      <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={f.unpaid} onChange={(e) => setF({ ...f, unpaid: e.target.checked })} /> {tr("Still to pay")}</label>
      {can("expenses", "create") && <Button className="lg:col-start-4" onClick={start}><Plus className="size-4" /> {tr("New expense")}</Button>}
    </FilterBar>
    <DataTable<Expense> rows={list.rows} server={list} onRow={(e) => router.push(`/expenses/${e.id}`)} columns={[
      { label: "Number", sort: "expense_no", cell: (e) => <span className="font-mono text-xs font-semibold">{e.expense_no}</span> }, { label: "Date", sort: "expense_date", cell: (e) => fmtDate(e.expense_date) }, { label: "Property", cell: (e) => e.property_code },
      { label: "Description", cell: (e) => <div>{e.description}<div className="text-xs text-muted-foreground">{[pick(e.category_en, e.category_km), e.vendor_name].filter(Boolean).join(" · ")}</div></div> },
      { label: "Total", sort: "total", align: "right", cell: (e) => <Money v={e.total} c={e.currency} /> }, { label: "Open", align: "right", cell: (e) => ["APPROVED", "PARTIALLY_PAID"].includes(e.status) ? <Money v={e.open} c={e.currency} /> : "" },
      { label: "Status", sort: "status", cell: (e) => <span className="flex flex-wrap gap-1"><StatusBadge status={e.status} />{e.over_budget && <Badge tone="amber">Over budget</Badge>}{e.is_capital && <Badge tone="blue">Capital</Badge>}</span> },
    ]} />
  </ListCard>;
}

function Vendors() {
  const { tr, can } = useAuth();
  const [q, setQ] = useState("");
  const list = useServerList<Vendor>("/vendors", { q });
  const [dialog, open] = useDialog();
  const [bank, setBank] = useState<{ name: string; text: string } | null>(null);
  const [error, setError] = useState("");
  const base: Field[] = [{ key: "name", label: "Name", required: true, wide: true }, { key: "contact", label: "Contact person" }, { key: "phone", label: "Phone" }, { key: "email", label: "Email", type: "email" }, { key: "tax_number", label: "Tax ID" }];
  const details: Field = { key: "bank_details", label: "Bank details", type: "textarea", hint: "Stored encrypted. Only those who pay can read them, and every look is recorded." };
  const active: Field = { key: "is_active", label: "Active", type: "checkbox" };
  const change: Field = { key: "new_bank", label: "Replace the bank details", type: "checkbox" };
  const save = (v?: Vendor) => open({ title: v ? "Edit vendor" : "New vendor", initial: v ?? { is_active: true }, fields: v ? [...base, active, change, { ...details, when: (x) => x.new_bank }] : [...base, details, active],
    onSubmit: async ({ new_bank, ...x }) => { if (v && !new_bank) delete x.bank_details; await apiSend(v ? "PUT" : "POST", v ? `/vendors/${v.id}` : "/vendors", x, v?.row_version); list.reload(); } });
  return <Section title="Vendors" actions={can("expenses", "update") && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
    {dialog}<Notice>{error}</Notice>{bank && <Modal open onClose={() => setBank(null)} title={bank.name}><p className="text-sm whitespace-pre-wrap">{bank.text}</p></Modal>}
    <FilterBar><Input aria-label={tr("Search")} placeholder="Search name, code or phone..." value={q} onChange={(e) => setQ(e.target.value)} /></FilterBar>
    <DataTable<Vendor> rows={list.rows} server={list} columns={[{ label: "Code", cell: (v) => <span className="font-mono text-xs">{v.vendor_code}</span> }, { label: "Name", cell: (v) => v.name }, { label: "Contact", cell: (v) => [v.contact, v.phone, v.email].filter(Boolean).join(" · ") }, { label: "Tax ID", cell: (v) => v.tax_number }, { label: "Status", cell: (v) => <StatusBadge status={v.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { label: "Actions", align: "right", cell: (v) => <span className="flex justify-end gap-1">{v.has_bank_details && can("expenses", "process") && <Button size="sm" variant="outline" tooltip={tr("Show bank details")} onClick={() => apiFetch<{ bank_details: string }>(`/vendors/${v.id}/bank-details`).then((r) => setBank({ name: v.name, text: r.bank_details })).catch((e) => setError(errorText(e)))}><Eye className="size-3.5" /></Button>}{can("expenses", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(v)}><Pencil className="size-3.5" /></Button>}</span> }]} />
  </Section>;
}

function Categories() {
  const { tr, pick, can } = useAuth();
  const list = useCategories();
  const accounts = useData<{ id: string; code: string; name_en: string; name_km: string | null; account_type: string; is_control: boolean; is_postable: boolean }[]>(can("finance_settings", "view") ? "/accounting/accounts" : null);
  const [dialog, open] = useDialog();
  const save = (c?: Category) => open({ title: c ? "Edit" : "New category", initial: c ?? { is_active: true }, fields: [{ key: "code", label: "Code", required: true, hint: "Capital letters, digits and _" }, { key: "name_en", label: "Name (EN)", required: true }, { key: "name_km", label: "Name (KM)" },
    { key: "account_id", label: "Own ledger account", type: "select", hint: "Empty: as before, or the general account", options: (v): Option[] => (accounts.data ?? []).filter((a) => a.is_postable && !a.is_control && a.account_type === (v.is_capital ? "ASSET" : "EXPENSE")).map((a) => ({ value: a.id, label: `${a.code} ${pick(a.name_en, a.name_km)}` })) },
    { key: "is_capital", label: "Capital spending (an asset, not a cost)", type: "checkbox" }, { key: "is_active", label: "Active", type: "checkbox" }], onSubmit: async (v) => { await apiSend(c ? "PUT" : "POST", `/expense-categories${c ? `/${c.id}` : ""}`, v, c?.row_version); list.reload(); } });
  return <Section title="Categories" actions={can("finance_settings", "create") && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>{dialog}<Notice>{list.error}</Notice>
    <DataTable<Category> rows={list.data} size={25} columns={[{ label: "Code", cell: (c) => <span className="font-mono text-xs">{c.code}</span> }, { label: "Name", cell: (c) => <span>{pick(c.name_en, c.name_km)} {c.is_capital && <Badge tone="blue">Capital</Badge>}</span> }, { label: "Account mapping", cell: (c) => <span className="font-mono text-xs">{c.mapping_key}</span> }, { label: "Status", cell: (c) => <StatusBadge status={c.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { label: "Actions", align: "right", cell: (c) => can("finance_settings", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(c)}><Pencil className="size-3.5" /></Button> }]} /></Section>;
}

const MONTHS = Array.from({ length: 12 }, (_, i) => String(i + 1).padStart(2, "0"));
function Budgets() {
  const { tr, pick, can } = useAuth();
  const [year, setYear] = useState(today().slice(0, 4));
  const properties = useProperties();
  const cats = useCategories();
  const list = useData<Budget[]>(/^20\d\d$/.test(year) ? `/budgets${query({ year })}` : null);
  const [dialog, open] = useDialog();
  const save = (b?: Budget) => open({ title: b ? `${b.property_code} · ${pick(b.category_en, b.category_km)} · ${b.year}` : "New budget", maxWidth: "max-w-2xl", note: "Enter one amount for the whole year to divide it equally, or the amount of each month.",
    initial: b ? { ...b, ...Object.fromEntries(MONTHS.map((m, i) => [m, b.months[i]])), months: undefined } : { currency: "USD", year },
    fields: [...(b ? [] : [{ key: "property_id", label: "Property", type: "select", required: true, options: properties.options }, { key: "category_id", label: "Category", type: "select", required: true, options: cats.options }] as Field[]), { key: "year", label: "Year", type: "number", required: true, disabled: !!b }, { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES },
      { key: "whole", label: "Whole year", type: "number" }, ...MONTHS.map((m): Field => ({ key: m, label: m, type: "number", when: (v) => !v.whole }))],
    onSubmit: async (v) => {
      const all = Math.round(Number(v.whole ?? 0) * 100), part = Math.floor(all / 12);
      const months = v.whole ? MONTHS.map((_, i) => ((part + (i < all - part * 12 ? 1 : 0)) / 100).toFixed(2)) : MONTHS.map((m) => v[m] ?? "0");
      await apiSend("PUT", "/budgets", { property_id: b?.property_id ?? v.property_id, category_id: b?.category_id ?? v.category_id, year: Number(b?.year ?? v.year), currency: v.currency, months }); list.reload();
    } });
  return <Section title="Budgets" description="By property, category and month. The report RPT-39 compares them with the actual costs." actions={can("expenses", "update") && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>{dialog}<Notice>{list.error}</Notice>
    <FilterBar><Input aria-label={tr("Year")} inputMode="numeric" value={year} onChange={(e) => setYear(e.target.value)} /></FilterBar>
    <DataTable<Budget> rows={list.data} size={25} onRow={can("expenses", "update") ? save : undefined} columns={[{ label: "Property", sort: "property_code", cell: (b) => b.property_code }, { label: "Category", cell: (b) => pick(b.category_en, b.category_km) }, { label: "Average per month", align: "right", cell: (b) => <Money v={Number(b.total) / 12} /> }, { label: "Whole year", align: "right", cell: (b) => <Money v={b.total} c={b.currency} /> }]} /></Section>;
}

function Page() {
  const params = useSearchParams();
  const { can } = useAuth();
  const [tab, setTab] = useState(params.get("tab") ?? "expenses");
  return <div className="space-y-5">
    <PageHeader title="Expenses" subtitle="Costs of the properties, vendors and budgets" icon={Wallet} />
    <Tabs value={tab} onChange={setTab} tabs={[{ key: "expenses", label: "Expenses" }, { key: "vendors", label: "Vendors" }, { key: "budgets", label: "Budgets" }, ...(can("finance_settings") ? [{ key: "categories", label: "Categories" }] : [])]} />
    {tab === "vendors" ? <Vendors /> : tab === "budgets" ? <Budgets /> : tab === "categories" ? <Categories /> : <Expenses create={params.get("create") === "1"} />}
  </div>;
}

export default function ExpensesPage() {
  return <Suspense fallback={null}><Page /></Suspense>;
}
