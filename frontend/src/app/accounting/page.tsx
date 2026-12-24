"use client";

import React, { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { BookOpen, Pencil, Plus, Undo2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { choices, CURRENCIES, DecideButtons, Money, type Pending } from "@/components/finance";
import { DataTable, type Field, FilterBar, Notice, REASON, StatusBadge, Tabs, useData, useDialog, useServerList } from "@/components/form";
import { BankReconciliation, JournalExports, NewJournal, Periods } from "@/components/ledger-tabs";
import { Badge, Button, Input, Modal, PageHeader, Section } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDate, fmtNumber, today } from "@/lib/format";

interface Account { id: string; code: string; name_en: string; name_km: string | null; account_type: string; is_postable: boolean; is_control: boolean; is_active: boolean; balance: string; company_id: string; row_version: number }
interface Journal { id: string; entry_no: string | null; entry_date: string; description: string; kind: string; status: string; currency: string; total: string }
interface JournalView extends Journal { fx_rate: string; created_by_name: string | null; reversal_of_id: string | null; reversed_by_id: string | null; reversed_by_no: string | null; pending_request: Pending | null; lines: { id: string; account_code: string; account_en: string; account_km: string | null; property_code: string | null; debit: string; credit: string; base_debit: string; base_credit: string; memo?: string | null }[] }
interface Mapping { id: string; mapping_key: string; account_id: string; account_code: string; account_en: string; account_km: string | null; property_id: string | null; property_code: string | null }

function Accounts() {
  const { tr, pick, can } = useAuth();
  const list = useData<Account[]>("/accounting/accounts");
  const [dialog, open] = useDialog();
  const types = choices("ASSET", "LIABILITY", "EQUITY", "REVENUE", "EXPENSE");
  const names: Field[] = [{ key: "name_en", label: "Name (EN)", required: true }, { key: "name_km", label: "Name (KM)" }, { key: "is_postable", label: "Can be posted to", type: "checkbox" }];
  return <Section title="Accounts" description="Balances in the accounting currency." actions={can("finance_settings", "create") && <Button size="sm" onClick={() => open({ title: "New account", initial: { is_postable: true }, fields: [{ key: "code", label: "Code", required: true }, { key: "account_type", label: "Type", type: "select", required: true, options: types }, { key: "parent_id", label: "Belongs under", type: "select", options: (v) => (list.data ?? []).filter((a) => a.account_type === v.account_type && !a.is_postable).map((a) => ({ value: a.id, label: `${a.code} ${pick(a.name_en, a.name_km)}` })) }, ...names], onSubmit: async (v) => { await apiSend("POST", "/accounting/accounts", v); list.reload(); } })}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
    {dialog}<Notice>{list.error}</Notice>
    <DataTable<Account> rows={list.data} size={50} columns={[
      { label: "Code", sort: "code", cell: (a) => <span className="font-mono text-xs font-semibold">{a.code}</span> }, { label: "Name", sort: "name_en", cell: (a) => <span className={a.is_postable ? "" : "font-semibold"}>{pick(a.name_en, a.name_km)} {a.is_control && <Badge tone="blue">Control account</Badge>}</span> }, { label: "Type", sort: "account_type", cell: (a) => tr(a.account_type) },
      { label: "Balance", align: "right", cell: (a) => <Money v={a.balance} /> }, { label: "Status", cell: (a) => <StatusBadge status={a.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { label: "Actions", align: "right", cell: (a) => can("finance_settings", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => open({ title: "Edit account", initial: a, fields: [...names, { key: "is_active", label: "Active", type: "checkbox" }], onSubmit: async (v) => { await apiSend("PATCH", `/accounting/accounts/${a.id}`, v, a.row_version); list.reload(); } })}><Pencil className="size-3.5" /></Button> },
    ]} />
  </Section>;
}

function JournalModal({ id, onClose, done }: { id: string; onClose: () => void; done: () => void }) {
  const { tr, pick, can } = useAuth();
  const [dialog, open] = useDialog();
  const [shown, setShown] = useState(id);
  const { data: j, error, reload } = useData<JournalView>(`/accounting/journals/${shown}`);
  return <Modal open onClose={onClose} title={j?.entry_no ?? tr("Journal")} maxWidth="max-w-3xl"><div className="space-y-3">
    {dialog}<Notice>{error}</Notice>
    {j && <><p className="text-sm khmer-safe">{fmtDate(j.entry_date)} · {j.description} · <StatusBadge status={j.status} /></p><p className="text-xs text-muted-foreground khmer-safe">{tr(j.kind)} · {j.currency} · {tr("Exchange rate")} {fmtNumber(j.fx_rate)}{j.created_by_name && ` · ${j.created_by_name}`}</p>
      <DataTable rows={j.lines} size={100} columns={[{ label: "Account", cell: (l) => <div>{l.account_code} {pick(l.account_en, l.account_km)}{l.property_code && <span className="ml-1 text-xs text-muted-foreground">{l.property_code}</span>}</div> }, { label: "Debit", align: "right", cell: (l) => Number(l.debit) ? <Money v={l.debit} /> : "" }, { label: "Credit", align: "right", cell: (l) => Number(l.credit) ? <Money v={l.credit} /> : "" }]} />
      {j.reversed_by_id && <button type="button" className="cursor-pointer text-sm text-primary underline khmer-safe" onClick={() => setShown(j.reversed_by_id!)}>{tr("Reversed by")} {j.reversed_by_no}</button>}
      {j.reversal_of_id && <button type="button" className="cursor-pointer text-sm text-primary underline khmer-safe" onClick={() => setShown(j.reversal_of_id!)}>{tr("Reverses another journal")}</button>}
      <div className="flex flex-wrap justify-end gap-2"><DecideButtons p={j.pending_request} open={open} done={() => { reload(); done(); }} />
        {j.kind === "MANUAL" && j.status === "POSTED" && !j.reversal_of_id && !j.reversed_by_id && can("journals", "reverse") && <Button variant="outline" onClick={() => open({ title: "Reverse journal", danger: true, note: "A second journal with the opposite amounts is sent for approval.", initial: { entry_date: today() }, fields: [{ key: "entry_date", label: "Date", type: "date", required: true }, ...REASON], onSubmit: async (v) => { await apiSend("POST", `/accounting/journals/${j.id}/reverse`, v); done(); onClose(); } })}><Undo2 className="size-4" /> {tr("Reverse")}</Button>}</div>
      {j.kind === "MANUAL" && can("documents") && <DocumentsPanel entityType="JOURNAL" entityId={j.id} />}
    </>}
  </div></Modal>;
}

function Journals({ first }: { first: string | null }) {
  const { tr, can } = useAuth();
  const [adding, setAdding] = useState(false);
  const [q, setQ] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [shown, setShown] = useState(first);
  const list = useServerList<Journal>("/accounting/journals", { q, date_from: from, date_to: to });
  return <Section title="Journals" actions={can("journals", "create") && <Button size="sm" onClick={() => setAdding(true)}><Plus className="size-3.5" /> {tr("New journal")}</Button>}>
    {adding && <NewJournal onClose={() => setAdding(false)} done={list.reload} />}
    {shown && <JournalModal key={shown} id={shown} onClose={() => setShown(null)} done={list.reload} />}
    <FilterBar><Input aria-label={tr("Search")} placeholder="Search number or text..." value={q} onChange={(e) => setQ(e.target.value)} /><Input type="date" aria-label={tr("From")} value={from} onChange={(e) => setFrom(e.target.value)} /><Input type="date" aria-label={tr("To")} value={to} onChange={(e) => setTo(e.target.value)} /></FilterBar>
    <DataTable<Journal> rows={list.rows} server={list} onRow={(j) => setShown(j.id)} columns={[
      { label: "Number", cell: (j) => <span className="font-mono text-xs font-semibold">{j.entry_no ?? tr("Draft")}</span> }, { label: "Date", cell: (j) => fmtDate(j.entry_date) }, { label: "Description", cell: (j) => j.description }, { label: "Kind", cell: (j) => tr(j.kind) }, { label: "Amount", align: "right", cell: (j) => <Money v={j.total} c={j.currency} /> }, { label: "Status", cell: (j) => <StatusBadge status={j.status} /> },
    ]} />
  </Section>;
}

function Mappings() {
  const { tr, pick, can } = useAuth();
  const list = useData<Mapping[]>("/accounting/mappings");
  const accounts = useData<Account[]>("/accounting/accounts");
  const properties = useData<{ id: string; code: string }[]>("/properties?page_size=200");
  const [dialog, open] = useDialog();
  const edit = can("finance_settings", "update");
  const options = (accounts.data ?? []).filter((a) => a.is_postable && a.is_active).map((a) => ({ value: a.id, label: `${a.code} ${pick(a.name_en, a.name_km)}` }));
  const save = (m?: Mapping) => open({ title: m ? "Edit" : "Own account for one property", initial: m, fields: [m ? { key: "mapping_key", label: "Used for", disabled: true } : { key: "mapping_key", label: "Used for", type: "select", required: true, options: [...new Set((list.data ?? []).map((x) => x.mapping_key))].map((k) => ({ value: k, label: k })) }, ...(m ? [] : [{ key: "property_id", label: "Property", type: "select" as const, required: true, options: (properties.data ?? []).map((p) => ({ value: p.id, label: p.code })) }]), { key: "account_id", label: "Account", type: "select", required: true, options }],
    onSubmit: async (v) => { await apiSend("PUT", "/accounting/mappings", { ...v, ...(m ? { mapping_key: m.mapping_key, property_id: m.property_id } : {}) }); list.reload(); } });
  return <Section title="Account mapping" description="Which account each kind of transaction is posted to. An accountant should confirm it." actions={edit && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
    {dialog}<Notice>{list.error}</Notice>
    <DataTable<Mapping> rows={list.data} size={50} columns={[{ label: "Used for", sort: "mapping_key", cell: (m) => <span className="font-mono text-xs">{m.mapping_key}</span> }, { label: "Property", cell: (m) => m.property_code ?? tr("All") }, { label: "Account", cell: (m) => `${m.account_code} ${pick(m.account_en, m.account_km)}` }, { label: "Actions", align: "right", cell: (m) => edit && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(m)}><Pencil className="size-3.5" /></Button> }]} />
  </Section>;
}

function Banks() {
  const { tr, can } = useAuth();
  const list = useData<(Record<string, string | boolean> & { id: string })[]>("/bank-accounts");
  const accounts = useData<Account[]>("/accounting/accounts");
  const [dialog, open] = useDialog();
  const company = accounts.data?.[0]?.company_id;
  const fields: Field[] = [{ key: "name", label: "Name", required: true }, { key: "bank_name", label: "Bank", required: true }, { key: "account_holder", label: "Account holder" }, { key: "account_number", label: "Account number", required: true }, { key: "currency", label: "Currency", type: "select", required: true, options: CURRENCIES },
    { key: "account_id", label: "Ledger account", type: "select", required: true, options: (accounts.data ?? []).filter((a) => a.account_type === "ASSET" && a.is_postable && !a.is_control).map((a) => ({ value: a.id, label: `${a.code} ${a.name_en}` })) }, { key: "show_on_invoice", label: "Print on invoices", type: "checkbox" }, { key: "is_active", label: "Active", type: "checkbox" }];
  return <Section title="Bank accounts" actions={can("finance_settings", "create") && <Button size="sm" onClick={() => open({ title: "New bank account", fields, initial: { currency: "USD", show_on_invoice: true, is_active: true }, onSubmit: async (v) => { await apiSend("POST", "/bank-accounts", { ...v, company_id: company }); list.reload(); } })}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
    {dialog}<Notice>{list.error}</Notice>
    <DataTable rows={list.data} columns={[{ label: "Name", cell: (b) => b.name }, { label: "Bank", cell: (b) => <div>{b.bank_name}<div className="text-xs text-muted-foreground">{b.account_number} {b.account_holder && `· ${b.account_holder}`}</div></div> }, { label: "Currency", cell: (b) => b.currency }, { label: "Ledger account", cell: (b) => b.account_code }, { label: "Print on invoices", cell: (b) => tr(b.show_on_invoice ? "Yes" : "No") }, { label: "Status", cell: (b) => <StatusBadge status={b.is_active ? "ACTIVE" : "INACTIVE"} /> },
      { label: "Actions", align: "right", cell: (b) => can("finance_settings", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => open({ title: "Edit", fields, initial: b, onSubmit: async (v) => { await apiSend("PUT", `/bank-accounts/${b.id}`, { ...v, company_id: b.company_id }); list.reload(); } })}><Pencil className="size-3.5" /></Button> }]} />
  </Section>;
}

function Reconciliation() {
  const { tr } = useAuth();
  const { data, error } = useData<{ balanced: boolean; rows: { id?: string; label: string; currency: string; ledger: string; subledger: string; difference: string }[] }>("/accounting/reconciliation");
  return <Section title="Reconciliation" description="The ledger compared with the invoices, credits and deposits themselves.">
    <Notice>{error}</Notice>{data && <div className="mb-3"><Notice tone={data.balanced ? "success" : "danger"}>{tr(data.balanced ? "Everything matches." : "There are differences. Tell the system administrator.")}</Notice></div>}
    <DataTable rows={data?.rows ?? null} size={50} columns={[{ label: "Balance of", cell: (r) => tr(r.label) }, { label: "Currency", cell: (r) => r.currency }, { label: "Ledger", align: "right", cell: (r) => <Money v={r.ledger} /> }, { label: "Records", align: "right", cell: (r) => <Money v={r.subledger} /> }, { label: "Difference", align: "right", cell: (r) => <Money v={r.difference} /> }]} />
  </Section>;
}

function Accounting() {
  const params = useSearchParams();
  const { can } = useAuth();
  const journal = params.get("journal");
  const [tab, setTab] = useState(journal ? "journals" : params.get("tab") ?? "journals");
  return <div className="space-y-5">
    <PageHeader title="Accounting" subtitle="Journals, accounts and checks" icon={BookOpen} />
    <Tabs value={tab} onChange={setTab} tabs={[{ key: "journals", label: "Journals" }, { key: "accounts", label: "Accounts" }, { key: "bank", label: "Bank reconciliation" }, { key: "periods", label: "Closing" }, { key: "reconciliation", label: "Reconciliation" }, { key: "mappings", label: "Account mapping" }, { key: "banks", label: "Bank accounts" }, ...(can("journals", "export") ? [{ key: "export", label: "Export" }] : [])]} />
    {tab === "journals" && <Journals first={journal} />}{tab === "accounts" && <Accounts />}{tab === "reconciliation" && <Reconciliation />}{tab === "mappings" && <Mappings />}{tab === "banks" && <Banks />}{tab === "bank" && <BankReconciliation />}{tab === "periods" && <Periods />}{tab === "export" && <JournalExports />}
  </div>;
}

export default function AccountingPage() {
  return <Suspense fallback={null}><Accounting /></Suspense>;
}
