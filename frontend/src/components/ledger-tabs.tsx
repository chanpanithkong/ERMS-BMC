"use client";

// Accounting: manual journals, closing of months, bank reconciliation, export.
import React, { useState } from "react";
import { Check, Download, Link2, Lock, LockOpen, Plus, Trash2, Undo2, Upload, Wand2, X } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { cents, CURRENCIES, DecideButtons, Money, type Pending } from "@/components/finance";
import { DataTable, FilterBar, Notice, REASON, StatusBadge, useData, useDialog } from "@/components/form";
import { useProperties } from "@/components/pickers";
import { Badge, Button, cn, Input, Modal, Section, Select } from "@/components/ui";
import { apiFetch, apiSend, downloadFile, errorText } from "@/lib/api";
import { fmtDate, fmtDateTime, today } from "@/lib/format";

interface Account { id: string; code: string; name_en: string; name_km: string | null; is_postable: boolean; is_control: boolean; is_active: boolean }
const small = "text-xs font-medium text-muted-foreground khmer-safe";

export function NewJournal({ onClose, done }: { onClose: () => void; done: () => void }) {
  const { tr, pick } = useAuth();
  const accounts = useData<Account[]>("/accounting/accounts");
  const properties = useProperties();
  const [head, setHead] = useState({ entry_date: today(), description: "", currency: "USD", property_id: "" });
  const [lines, setLines] = useState([{ account_id: "", debit: "", credit: "", memo: "" }, { account_id: "", debit: "", credit: "", memo: "" }]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (i: number, part: object) => setLines((old) => old.map((l, n) => (n === i ? { ...l, ...part } : l)));
  const debit = lines.reduce((n, l) => n + cents(l.debit), 0), credit = lines.reduce((n, l) => n + cents(l.credit), 0);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError("");
    try { await apiSend("POST", "/accounting/journals", { ...head, property_id: head.property_id || null, lines: lines.map((l) => ({ account_id: l.account_id, debit: l.debit || "0", credit: l.credit || "0", memo: l.memo || null })) }); done(); onClose(); } catch (ex) { setError(errorText(ex)); setBusy(false); }
  };
  return <Modal open onClose={onClose} title={tr("New journal")} maxWidth="max-w-4xl"><form onSubmit={save} className="space-y-4">
    <p className="text-sm text-muted-foreground khmer-safe">{tr("Someone else has to approve it before it counts. Tenant, deposit and vendor balances are corrected in their own records.")}</p>
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
      <label className={small}>{tr("Date")}<Input type="date" required value={head.entry_date} onChange={(e) => setHead({ ...head, entry_date: e.target.value })} /></label>
      <label className={small}>{tr("Currency")}<Select aria-label={tr("Currency")} value={head.currency} onChange={(e) => setHead({ ...head, currency: e.target.value })}>{CURRENCIES.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</Select></label>
      <label className={cn(small, "sm:col-span-2")}>{tr("Property")}<Select aria-label={tr("Property")} value={head.property_id} onChange={(e) => setHead({ ...head, property_id: e.target.value })}><option value="">The company as a whole</option>{properties.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select></label>
      <label className={cn(small, "sm:col-span-4")}>{tr("Description")}<Input required minLength={5} value={head.description} onChange={(e) => setHead({ ...head, description: e.target.value })} /></label>
    </div>
    <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="text-left text-xs text-muted-foreground khmer-safe">{["Account", "Debit", "Credit", "Note"].map((h) => <th key={h} className="px-1 py-1">{tr(h)}</th>)}<th /></tr></thead>
      <tbody>{lines.map((l, i) => <tr key={i}>
        <td className="min-w-56 p-1"><Select aria-label={tr("Account")} required value={l.account_id} onChange={(e) => set(i, { account_id: e.target.value })}><option value="">Select...</option>{(accounts.data ?? []).filter((a) => a.is_postable && !a.is_control && a.is_active).map((a) => <option key={a.id} value={a.id}>{`${a.code} ${pick(a.name_en, a.name_km)}`}</option>)}</Select></td>
        <td className="w-32 p-1"><Input inputMode="decimal" aria-label={tr("Debit")} disabled={!!l.credit} value={l.debit} onChange={(e) => set(i, { debit: e.target.value })} /></td><td className="w-32 p-1"><Input inputMode="decimal" aria-label={tr("Credit")} disabled={!!l.debit} value={l.credit} onChange={(e) => set(i, { credit: e.target.value })} /></td>
        <td className="min-w-32 p-1"><Input aria-label={tr("Note")} value={l.memo} onChange={(e) => set(i, { memo: e.target.value })} /></td><td className="p-1">{lines.length > 2 && <Button type="button" size="sm" variant="outline" tooltip={tr("Remove")} onClick={() => setLines(lines.filter((_, n) => n !== i))}><Trash2 className="size-3.5" /></Button>}</td>
      </tr>)}</tbody>
      <tfoot><tr className="font-semibold"><td className="p-1"><Button type="button" size="sm" variant="outline" onClick={() => setLines([...lines, { account_id: "", debit: "", credit: "", memo: "" }])}><Plus className="size-3.5" /> {tr("Add line")}</Button></td><td className="p-1"><Money v={debit / 100} /></td><td className="p-1"><Money v={credit / 100} /></td><td className="p-1 khmer-safe">{debit !== credit && <span className="text-danger">{tr("Difference")} <Money v={(debit - credit) / 100} /></span>}</td></tr></tfoot></table></div>
    <Notice>{error}</Notice>
    <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>{tr("Cancel")}</Button><Button type="submit" disabled={busy || !debit || debit !== credit}>{tr("Send for approval")}</Button></div>
  </form></Modal>;
}

interface Period { id: string; start_date: string; end_date: string; status: string; closed_at: string | null }
interface Checks { checks: { code: string; label_en: string; label_km: string; ok: boolean; count: number }[]; ready: boolean; status: string; pending_request: Pending | null }

function PeriodChecks({ p, onClose, done }: { p: Period; onClose: () => void; done: () => void }) {
  const { tr, pick, can, user } = useAuth();
  const { data, error, reload } = useData<Checks>(`/accounting/periods/${p.id}/checks`);
  const [dialog, open] = useDialog();
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const again = () => { reload(); done(); };
  const ask = () => { setBusy(true); setProblem(""); apiSend("POST", `/accounting/periods/${p.id}/close`).then(again).catch((e) => setProblem(errorText(e))).finally(() => setBusy(false)); };
  return <Modal open onClose={onClose} title={`${tr("Month")} ${p.start_date.slice(5, 7)}/${p.start_date.slice(0, 4)}`}><div className="space-y-4">{dialog}<Notice>{error || problem}</Notice>
    <ul className="space-y-2">{data?.checks.map((c) => <li key={c.code} className="flex items-center gap-2 text-sm khmer-safe">{c.ok ? <Check className="size-4 text-success" aria-label={tr("Yes")} /> : <X className="size-4 text-danger" aria-label={tr("No")} />}{pick(c.label_en, c.label_km)}{!c.ok && c.count > 0 && <Badge tone="rose">{c.count}</Badge>}</li>)}</ul>
    {data?.pending_request && <Notice tone="warning">{tr("Closing waits for approval")}</Notice>}
    <div className="flex flex-wrap justify-end gap-2">
      <DecideButtons p={data?.pending_request ?? null} open={open} done={again} />
      {data?.status === "OPEN" && !data.pending_request && can("journals", "process") && <Button disabled={!data.ready || busy} onClick={ask}><Lock className="size-4" /> {tr("Close the month")}</Button>}
      {data?.status === "CLOSED" && user?.role_codes.includes("OWNER") && <Button variant="outline" onClick={() => open({ title: "Reopen the month", danger: true, fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/accounting/periods/${p.id}/reopen`, v); again(); } })}><LockOpen className="size-4" /> {tr("Reopen")}</Button>}
    </div></div></Modal>;
}

export function Periods() {
  const list = useData<Period[]>("/accounting/periods");
  const [shown, setShown] = useState<Period | null>(null);
  return <Section title="Months" description="After closing nothing can be posted in a month. The General Manager or the Owner approves closing; only the Owner can reopen."><Notice>{list.error}</Notice>
    {shown && <PeriodChecks key={shown.id} p={shown} onClose={() => setShown(null)} done={list.reload} />}
    <DataTable<Period> rows={list.data} size={24} onRow={setShown} columns={[{ label: "From", cell: (p) => fmtDate(p.start_date) }, { label: "To", cell: (p) => fmtDate(p.end_date) }, { label: "Status", cell: (p) => <StatusBadge status={p.status} /> }, { label: "Closed on", cell: (p) => p.closed_at && fmtDateTime(p.closed_at) }]} /></Section>;
}

interface Item { id: string; date: string; amount: string; entry_no: string; description: string; reference: string | null }
interface BankLine { id: string; txn_date: string; amount: string; description: string; reference: string | null; is_matched: boolean; proposal?: (Item & { sure: boolean }) | null }
interface Work { bank: { currency: string }; lines: BankLine[]; items: Item[]; ledger_balance: string; expected_statement: string; outstanding: number; unmatched: number; reconciliations: { id: string; statement_date: string; statement_balance: string; ledger_balance: string; status: string; matched_count: number; outstanding: Item[]; prepared_by: string | null; reviewed_by_name: string | null; can_review: boolean }[] }

function MatchModal({ line, items, cur, onClose, done }: { line: BankLine; items: Item[]; cur: string; onClose: () => void; done: () => void }) {
  const { tr } = useAuth();
  const [chosen, setChosen] = useState<string[]>(line.proposal ? [line.proposal.id] : []);
  const [error, setError] = useState("");
  const sum = items.filter((i) => chosen.includes(i.id)).reduce((n, i) => n + cents(i.amount), 0);
  return <Modal open onClose={onClose} title={tr("Match a bank line")} maxWidth="max-w-2xl"><div className="space-y-3">
    <p className="text-sm khmer-safe">{fmtDate(line.txn_date)} · {line.description} · <Money v={line.amount} c={cur} className="font-semibold" /></p>
    <ul className="max-h-80 divide-y divide-border overflow-y-auto rounded-lg border border-border">{items.map((i) => <li key={i.id}><label className="flex cursor-pointer items-center gap-3 px-3 py-2 text-sm khmer-safe"><input type="checkbox" checked={chosen.includes(i.id)} onChange={(e) => setChosen(e.target.checked ? [...chosen, i.id] : chosen.filter((x) => x !== i.id))} /><span className="flex-1">{fmtDate(i.date)} · {i.description}{i.reference && <span className="text-muted-foreground"> · {i.reference}</span>}</span><Money v={i.amount} /></label></li>)}{!items.length && <li className="p-4 text-center text-sm text-muted-foreground khmer-safe">{tr("No records found")}</li>}</ul>
    <p className="text-sm khmer-safe">{tr("Chosen")}: <Money v={sum / 100} c={cur} /></p><Notice>{error}</Notice>
    <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr("Cancel")}</Button><Button disabled={!chosen.length || sum !== cents(line.amount)} onClick={() => apiSend("POST", `/accounting/bank-transactions/${line.id}/match`, { journal_line_ids: chosen }).then(() => { done(); onClose(); }).catch((e) => setError(errorText(e)))}>{tr("Match")}</Button></div>
  </div></Modal>;
}

export function BankReconciliation() {
  const { tr, can } = useAuth();
  const banks = useData<{ id: string; name: string; currency: string; is_active: boolean }[]>("/bank-accounts");
  const [chosen, setChosen] = useState("");
  const [day, setDay] = useState(today());
  const id = chosen || banks.data?.[0]?.id;
  const { data, error, reload } = useData<Work>(id && day ? `/accounting/bank-accounts/${id}/reconciliation?statement_date=${day}` : null);
  const [line, setLine] = useState<BankLine | null>(null);
  const [dialog, open] = useDialog();
  const [note, setNote] = useState("");
  const [problem, setProblem] = useState("");
  const edit = can("journals", "process");
  const cur = data?.bank.currency ?? "USD";
  const run = (p: Promise<unknown>, said?: (r: never) => string) => { setProblem(""); setNote(""); p.then((r) => { if (said) setNote(said(r as never)); reload(); }).catch((e) => setProblem(errorText(e))); };
  const upload = (file?: File) => { if (!file) return; const form = new FormData(); form.append("file", file); run(apiFetch(`/accounting/bank-accounts/${id}/statement`, { method: "POST", body: form }), (r: { imported: number; repeated: number }) => tr("{n} lines imported, {m} were there already", { n: r.imported, m: r.repeated })); };
  return <Section title="Bank reconciliation" description="Import the statement of the bank, match its lines with the ledger, then confirm the balance.">{dialog}{line && <MatchModal line={line} items={data?.items ?? []} cur={cur} onClose={() => setLine(null)} done={reload} />}
    <FilterBar><Select aria-label={tr("Bank account")} value={id ?? ""} onChange={(e) => setChosen(e.target.value)}>{(banks.data ?? []).map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select><Input type="date" aria-label={tr("Statement date")} value={day} max={today()} onChange={(e) => setDay(e.target.value)} /></FilterBar>
    {edit && <div className="mb-2 flex flex-wrap gap-2">
      <label className="inline-flex h-9 cursor-pointer items-center justify-center gap-2 rounded-lg border border-border bg-card px-3 text-sm font-medium hover:bg-muted khmer-safe"><Upload className="size-4" /> {tr("Import statement (CSV)")}<input type="file" accept=".csv,text/csv" className="sr-only" onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} /></label>
      <Button variant="outline" onClick={() => run(apiSend("POST", `/accounting/bank-accounts/${id}/auto-match`), (r: { matched: number }) => tr("{n} lines matched", { n: r.matched }))}><Wand2 className="size-4" /> {tr("Match the sure ones")}</Button>
    </div>}
    <p className="mb-3 text-xs text-muted-foreground khmer-safe">{tr("The first line of the file names the columns: date, description, reference, amount (or credit and debit).")}</p>
    <Notice>{banks.error || error || problem}</Notice>{note && <Notice tone="success">{note}</Notice>}
    {data && <div className="space-y-5">
      <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4 khmer-safe">{([["Ledger balance", <Money key="l" v={data.ledger_balance} c={cur} />], ["Not yet at the bank", data.outstanding], ["Bank lines without match", data.unmatched], ["The statement should say", <Money key="e" v={data.expected_statement} c={cur} className="font-semibold" />]] as [string, React.ReactNode][]).map(([k, v]) => <div key={k} className="rounded-lg border border-border p-3"><div className="text-xs text-muted-foreground">{tr(k)}</div>{v}</div>)}</div>
      <DataTable<BankLine> rows={data.lines} size={25} columns={[{ label: "Date", cell: (l) => fmtDate(l.txn_date) }, { label: "Bank line", cell: (l) => <div>{l.description}{l.reference && <div className="text-xs text-muted-foreground">{l.reference}</div>}</div> }, { label: "Amount", align: "right", cell: (l) => <Money v={l.amount} /> },
        { label: "Ledger", cell: (l) => l.is_matched ? <Badge tone="emerald">Matched</Badge> : l.proposal ? <span className="text-xs khmer-safe">{tr("Proposal")}: {l.proposal.description}</span> : <Badge tone="amber">No match</Badge> },
        { label: "Actions", align: "right", cell: (l) => edit && (l.is_matched ? <Button size="sm" variant="outline" tooltip={tr("Undo the match")} onClick={() => run(apiSend("POST", `/accounting/bank-transactions/${l.id}/unmatch`))}><Undo2 className="size-3.5" /></Button> : <Button size="sm" variant="outline" onClick={() => setLine(l)}><Link2 className="size-3.5" /> {tr("Match")}</Button>) }]} />
      {edit && <Button onClick={() => open({ title: "Confirm the reconciliation", fields: [{ key: "statement_date", label: "Statement date", type: "date", required: true }, { key: "statement_balance", label: "Balance on the statement", type: "number", required: true }, { key: "note", label: "Note", type: "textarea" }], initial: { statement_date: day }, onSubmit: async (v) => { await apiSend("POST", `/accounting/bank-accounts/${id}/reconciliations`, v); reload(); } })}><Check className="size-4" /> {tr("Confirm the reconciliation")}</Button>}
      <DataTable rows={data.reconciliations} columns={[{ label: "Statement date", cell: (r) => fmtDate(r.statement_date) }, { label: "Statement", align: "right", cell: (r) => <Money v={r.statement_balance} /> }, { label: "Ledger", align: "right", cell: (r) => <Money v={r.ledger_balance} /> }, { label: "Not yet at the bank", align: "right", cell: (r) => r.outstanding.length }, { label: "Prepared by", cell: (r) => r.prepared_by }, { label: "Reviewed by", cell: (r) => r.reviewed_by_name }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> },
        { label: "Actions", align: "right", cell: (r) => r.can_review && <Button size="sm" variant="outline" onClick={() => run(apiSend("POST", `/accounting/bank-reconciliations/${r.id}/review`))}>{tr("Reviewed")}</Button> }]} />
    </div>}
  </Section>;
}

interface Batch { id: string; batch_no: number; repeats_no: number | null; date_from: string; date_to: string; entry_count: number; control_total: string; created_by_name: string | null; created_at: string }
export function JournalExports() {
  const { tr } = useAuth();
  const { data, error, reload } = useData<{ waiting: number; batches: Batch[] }>("/accounting/exports");
  const [dialog, open] = useDialog();
  const [problem, setProblem] = useState("");
  return <Section title="Export to another accounting system" description="Each journal leaves once, in a numbered batch with a control total." actions={<Button size="sm" disabled={!data?.waiting} onClick={() => open({ title: "New batch", initial: { date_from: `${today().slice(0, 4)}-01-01`, date_to: today() }, fields: [{ key: "date_from", label: "From", type: "date", required: true }, { key: "date_to", label: "To", type: "date", required: true }], onSubmit: async (v) => { await apiSend("POST", "/accounting/exports", v); reload(); } })}><Plus className="size-3.5" /> {tr("New batch")}</Button>}>{dialog}<Notice>{error || problem}</Notice>
    {data && <p className="mb-3 text-sm text-muted-foreground khmer-safe">{tr("{n} journals were not exported yet", { n: data.waiting })}</p>}
    <DataTable<Batch> rows={data?.batches ?? null} columns={[{ label: "Batch", cell: (b) => <span>{b.batch_no}{b.repeats_no && <span className="ml-1 text-xs text-muted-foreground">({tr("repeats {n}", { n: b.repeats_no })})</span>}</span> }, { label: "Period", cell: (b) => `${fmtDate(b.date_from)} - ${fmtDate(b.date_to)}` }, { label: "Journals", align: "right", cell: (b) => b.entry_count }, { label: "Control total", align: "right", cell: (b) => <Money v={b.control_total} /> }, { label: "Made", cell: (b) => <div>{fmtDateTime(b.created_at)}<div className="text-xs text-muted-foreground">{b.created_by_name}</div></div> },
      { label: "Actions", align: "right", cell: (b) => <span className="flex justify-end gap-1"><Button size="sm" variant="outline" tooltip={tr("Download")} onClick={() => downloadFile(`/accounting/exports/${b.id}/file`, `journals-${b.batch_no}.csv`).then(() => setProblem("")).catch((e) => setProblem(errorText(e)))}><Download className="size-3.5" /></Button><Button size="sm" variant="outline" onClick={() => open({ title: "Export again", note: "The other system may then have these journals twice.", fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/accounting/exports/${b.id}/repeat`, v); reload(); } })}>{tr("Export again")}</Button></span> }]} /></Section>;
}
