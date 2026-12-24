"use client";

import React, { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Banknote, HandCoins } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { decideSpec, METHODS, Money, PAYOUT, payoutInitial, type Pending, TenantPicker, type Payer } from "@/components/finance";
import { DataTable, FilterBar, ListCard, Notice, REASON, StatusBadge, Tabs, useData, useDialog, useServerList } from "@/components/form";
import { Badge, Button, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { apiFetch, apiSend, errorText } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";

interface Payment { id: string; payment_no: string; receipt_no: string | null; tenant_en: string | null; tenant_km: string | null; tenant_code: string | null; property_code: string; payment_date: string; method: string; reference: string | null; amount: string; currency: string; tendered_amount: string; tendered_currency: string; status: string; received_by: string | null; unidentified: boolean }
interface Credit { id: string; payment_id: string | null; tenant_id: string | null; tenant_en: string | null; tenant_km: string | null; tenant_code: string | null; property_code: string; source: string; payment_no: string | null; amount: string; remaining: string; available: string; currency: string }
interface Refund { id: string; refund_no: string; source: string; tenant_en: string; tenant_km: string | null; amount: string; currency: string; status: string; reason: string; paid_on: string | null; pending_request: Pending | null }
interface Session { id: string; session_no: string; branch_code: string; cashier: string; status: string; opened_at: string; closed_at: string | null; opening_float: Record<string, string>; expected: Record<string, string> | null; counted: Record<string, string> | null; variance: Record<string, string> | null; payments: number; is_mine: boolean; note: string | null; reviewed_by_name: string | null }

const Sums = ({ v }: { v: Record<string, string> | null }) => <>{v && Object.keys(v).length ? Object.entries(v).map(([c, x]) => <div key={c}><Money v={x} c={c} /></div>) : "—"}</>;

function PaymentList() {
  const { tr, pick, activeBranchId } = useAuth();
  const router = useRouter();
  const [q, setQ] = useState(useSearchParams().get("q") ?? "");
  const [method, setMethod] = useState("");
  const [from, setFrom] = useState("");
  const [unknown, setUnknown] = useState(false);
  const list = useServerList<Payment>("/payments", { q, method, date_from: from, unidentified: unknown || null, branch_id: activeBranchId });
  return <ListCard>
    <FilterBar>
      <Input aria-label={tr("Search")} placeholder="Search number, reference or tenant..." value={q} onChange={(e) => setQ(e.target.value)} />
      <Select aria-label={tr("Method")} value={method} onChange={(e) => setMethod(e.target.value)}><option value="">All methods</option>{METHODS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}</Select>
      <Input type="date" aria-label={tr("From")} value={from} onChange={(e) => setFrom(e.target.value)} />
      <label className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={unknown} onChange={(e) => setUnknown(e.target.checked)} /> {tr("Only unknown senders")}</label>
    </FilterBar>
    <DataTable<Payment> rows={list.rows} server={list} onRow={(p) => router.push(`/payments/${p.id}`)} columns={[
      { label: "Number", sort: "payment_no", cell: (p) => <div className="whitespace-nowrap font-mono text-xs"><b>{p.payment_no}</b><div className="text-muted-foreground">{p.receipt_no}</div></div> },
      { label: "Date", sort: "payment_date", cell: (p) => <span className="tabular-nums">{fmtDate(p.payment_date)}</span> },
      { label: "Tenant", cell: (p) => (p.tenant_code ? <div className="font-medium">{pick(p.tenant_en ?? "", p.tenant_km)}<div className="text-xs font-normal text-muted-foreground">{p.tenant_code} · {p.property_code}</div></div> : <Badge tone="amber">Unknown sender</Badge>) },
      { label: "Method", cell: (p) => <div>{tr(p.method)}<div className="text-xs text-muted-foreground">{p.reference}</div></div> },
      { label: "Amount", sort: "amount", align: "right", cell: (p) => <div><Money v={p.amount} c={p.currency} />{p.tendered_currency !== p.currency && <div className="text-xs text-muted-foreground"><Money v={p.tendered_amount} c={p.tendered_currency} /></div>}</div> },
      { label: "Received by", cell: (p) => p.received_by ?? "—" }, { label: "Status", cell: (p) => <StatusBadge status={p.status} /> },
    ]} />
  </ListCard>;
}

function Credits() {
  const { tr, pick, can } = useAuth();
  const list = useServerList<Credit>("/tenant-credits", {});
  const [dialog, open] = useDialog();
  const [assign, setAssign] = useState<Credit | null>(null);
  const [payer, setPayer] = useState<Payer | null>(null);
  const [error, setError] = useState("");
  const use = async (c: Credit) => {
    const due = (await apiFetch<{ invoices: { id: string; invoice_no: string; outstanding: string; currency: string; on_request: boolean }[] }>(`/payments/outstanding?tenant_id=${c.tenant_id}`)).invoices.filter((i) => i.currency === c.currency);
    open({
      title: "Use tenant credit", submitLabel: "Use", note: due.length ? <>{tr("Available")}: <Money v={c.available} c={c.currency} /></> : "This tenant has no unpaid invoices.",
      fields: due.map((i) => ({ key: i.id, label: `${i.invoice_no} (${i.outstanding})`, type: "number" })),
      onSubmit: async (v) => { await apiSend("POST", `/tenant-credits/${c.id}/apply`, { allocations: Object.entries(v).filter(([, x]) => Number(x) > 0).map(([k, x]) => ({ invoice_id: k, amount: x })) }); list.reload(); },
    });
  };
  return <ListCard>
    {dialog}<Notice>{error}</Notice>
    {assign && <Modal open onClose={() => setAssign(null)} title="Who sent this money?"><div className="space-y-4"><TenantPicker value={payer} onChange={setPayer} /><div className="flex justify-end"><Button disabled={!payer} onClick={() => apiSend("POST", `/payments/${assign.payment_id}/identify`, { tenant_id: payer!.id }).then(() => { setAssign(null); list.reload(); }).catch((e) => { setAssign(null); setError(errorText(e)); })}>{tr("Save")}</Button></div></div></Modal>}
    <DataTable<Credit> rows={list.rows} server={list} columns={[
      { label: "Tenant", cell: (c) => (c.tenant_code ? <div className="font-medium">{pick(c.tenant_en ?? "", c.tenant_km)}<div className="text-xs font-normal text-muted-foreground">{c.tenant_code} · {c.property_code}</div></div> : <Badge tone="amber">Unknown sender</Badge>) },
      { label: "Comes from", cell: (c) => <div>{tr(c.source)}<div className="text-xs text-muted-foreground">{c.payment_no}</div></div> }, { label: "Amount", align: "right", cell: (c) => <Money v={c.amount} c={c.currency} /> }, { label: "Left", align: "right", cell: (c) => <Money v={c.remaining} c={c.currency} /> },
      { label: "Actions", align: "right", cell: (c) => <div className="flex justify-end gap-1">
        {!c.tenant_id && can("payments", "update") && <Button size="sm" onClick={() => { setPayer(null); setAssign(c); }}>{tr("Assign tenant")}</Button>}
        {c.tenant_id && can("payments", "update") && <Button size="sm" onClick={() => use(c).catch((e) => setError(errorText(e)))}>{tr("Use for invoices")}</Button>}
        {c.tenant_id && can("refunds", "create") && Number(c.available) > 0 && <Button size="sm" variant="outline" onClick={() => open({ title: "Ask for a refund", note: "Someone else has to approve the refund before it is paid.", fields: [{ key: "amount", label: "Amount", type: "number", required: true }, ...REASON], initial: { amount: c.available }, onSubmit: async (v) => { await apiSend("POST", "/refunds", { ...v, source: "CREDIT", source_id: c.id }); list.reload(); } })}>{tr("Refund")}</Button>}
      </div> },
    ]} />
  </ListCard>;
}

function Refunds() {
  const { tr, pick, can } = useAuth();
  const [status, setStatus] = useState("");
  const list = useServerList<Refund>("/refunds", { status });
  const banks = useData<{ id: string; name: string; currency: string; is_active: boolean }[]>("/bank-accounts");
  const [dialog, open] = useDialog();
  return <ListCard>
    {dialog}
    <FilterBar><Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["PENDING", "APPROVED", "PAID", "REJECTED"].map((s) => <option key={s} value={s}>{s}</option>)}</Select></FilterBar>
    <DataTable<Refund> rows={list.rows} server={list} columns={[
      { label: "Number", cell: (r) => <span className="font-mono text-xs font-semibold">{r.refund_no}</span> }, { label: "Tenant", cell: (r) => pick(r.tenant_en, r.tenant_km) }, { label: "Comes from", cell: (r) => tr(r.source) }, { label: "Reason", cell: (r) => r.reason },
      { label: "Amount", align: "right", cell: (r) => <Money v={r.amount} c={r.currency} /> }, { label: "Status", cell: (r) => <div><StatusBadge status={r.status} />{r.paid_on && <div className="text-xs text-muted-foreground">{fmtDate(r.paid_on)}</div>}</div> },
      { label: "Actions", align: "right", cell: (r) => <div className="flex justify-end gap-1">
        {r.pending_request?.can_decide && can("refunds", "approve") && <><Button size="sm" onClick={() => open(decideSpec(r.pending_request!, true, list.reload))}>{tr("Approve")}</Button><Button size="sm" variant="outline" onClick={() => open(decideSpec(r.pending_request!, false, list.reload))}>{tr("Reject")}</Button></>}
        {r.status === "APPROVED" && can("refunds", "create") && <Button size="sm" onClick={() => open({ title: "Pay out the refund", submitLabel: "Paid", note: <>{pick(r.tenant_en, r.tenant_km)}: <Money v={r.amount} c={r.currency} /></>, initial: payoutInitial(), fields: [...PAYOUT, { key: "bank_account_id", label: "Bank account", type: "select", options: (banks.data ?? []).filter((b) => b.is_active && b.currency === r.currency).map((b) => ({ value: b.id, label: b.name })), when: (v) => v.method !== "CASH" }], onSubmit: async (v) => { await apiSend("POST", `/refunds/${r.id}/pay`, v); list.reload(); } })}>{tr("Pay out")}</Button>}
      </div> },
    ]} />
  </ListCard>;
}

function Sessions() {
  const { tr, can, branches } = useAuth();
  const list = useServerList<Session>("/cashier-sessions", {});
  const [dialog, open] = useDialog();
  const mine = list.rows?.find((s) => s.is_mine && s.status === "OPEN");
  const cash = [{ key: "USD", label: "USD", type: "number" as const }, { key: "KHR", label: "KHR", type: "number" as const }];
  const amounts = (v: Record<string, string>) => Object.fromEntries(["USD", "KHR"].filter((c) => v[c]).map((c) => [c, v[c]]));
  return <Section title="Cashier sessions" description="Cash can only be taken in an open session. Count the drawer before you see what is expected." actions={can("payments", "create") && (mine
    ? <Button onClick={() => open({ title: "Close the session", note: "Count all the cash in the drawer, the opening amount included.", fields: [...cash, { key: "note", label: "Note", type: "textarea" }], onSubmit: async (v) => { await apiSend("POST", `/cashier-sessions/${mine.id}/close`, { counted: amounts(v), note: v.note }); list.reload(); } })}>{tr("Count and close")}</Button>
    : <Button onClick={() => open({ title: "Open a session", note: "Enter the change that is in the drawer now.", fields: [{ key: "branch_id", label: "Branch", type: "select", required: true, options: branches.map((b) => ({ value: b.id, label: b.code })) }, ...cash], initial: { branch_id: branches[0]?.id }, onSubmit: async (v) => { await apiSend("POST", "/cashier-sessions", { branch_id: v.branch_id, opening_float: amounts(v) }); list.reload(); } })}>{tr("Open a session")}</Button>)}>
    {dialog}
    <DataTable<Session> rows={list.rows} server={list} columns={[
      { label: "Number", cell: (s) => <div className="font-mono text-xs font-semibold">{s.session_no}<div className="font-sans font-normal text-muted-foreground">{s.cashier}</div></div> }, { label: "Opened", cell: (s) => <div className="text-xs">{fmtDateTime(s.opened_at)}<div className="text-muted-foreground">{s.closed_at && fmtDateTime(s.closed_at)}</div></div> },
      { label: "Opening amount", align: "right", cell: (s) => <Sums v={s.opening_float} /> }, { label: "Payments", align: "right", cell: (s) => s.payments }, { label: "Expected", align: "right", cell: (s) => <Sums v={s.expected} /> }, { label: "Counted", align: "right", cell: (s) => <Sums v={s.counted} /> }, { label: "Difference", align: "right", cell: (s) => <Sums v={s.variance} /> },
      { label: "Status", cell: (s) => <div><StatusBadge status={s.status} /><div className="text-xs text-muted-foreground">{s.reviewed_by_name}</div></div> },
      { label: "Actions", align: "right", cell: (s) => s.status === "CLOSED" && !s.is_mine && (can("payments", "update") || can("payment_reversals", "approve")) && <Button size="sm" onClick={() => open({ title: "Confirm the count", note: s.note ?? undefined, fields: [{ key: "note", label: "Note", type: "textarea" }], submitLabel: "Confirm", onSubmit: async (v) => { await apiSend("POST", `/cashier-sessions/${s.id}/review`, v); list.reload(); } })}>{tr("Review")}</Button> },
    ]} />
  </Section>;
}

interface Online { id: string; created_at: string; tenant_en: string; tenant_km: string | null; tenant_code: string; provider: string; provider_ref: string | null; amount: string; currency: string; status: string; note: string | null; payment_id: string | null; invoices: { invoice_no: string }[] }
function OnlinePayments() {
  const { tr, pick, can } = useAuth();
  const [status, setStatus] = useState("");
  const list = useServerList<Online>("/online-payments", { status });
  const [dialog, open] = useDialog();
  return <Section title="Online payments" description="Attempts of tenants in the portal. Only a signed message of the provider records money.">{dialog}
    <FilterBar><Select aria-label={tr("Status")} value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["PENDING", "PAID", "REVIEW", "CHECKED", "FAILED", "EXPIRED"].map((s) => <option key={s} value={s}>{s}</option>)}</Select></FilterBar>
    <DataTable<Online> rows={list.rows} server={list} columns={[{ label: "Time", cell: (o) => fmtDateTime(o.created_at) }, { label: "Tenant", cell: (o) => <div>{pick(o.tenant_en, o.tenant_km)}<div className="text-xs text-muted-foreground">{o.invoices.map((i) => i.invoice_no).join(", ")}</div></div> },
      { label: "Provider", cell: (o) => <div>{o.provider}<div className="font-mono text-xs text-muted-foreground">{o.provider_ref}</div></div> }, { label: "Amount", align: "right", cell: (o) => <Money v={o.amount} c={o.currency} /> },
      { label: "Status", cell: (o) => <div><StatusBadge status={o.status} /><div className="max-w-72 text-xs text-muted-foreground">{o.note}</div></div> },
      { label: "Actions", align: "right", cell: (o) => o.status === "REVIEW" && can("payments", "process") && <Button size="sm" onClick={() => open({ title: "Mark as settled", note: tr("First record the money or have it returned. Then write here what you did."), fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/online-payments/${o.id}/checked`, v); list.reload(); } })}>{tr("Mark as settled")}</Button> }]} />
  </Section>;
}

function Payments() {
  const { tr, can } = useAuth();
  const router = useRouter();
  const [tab, setTab] = useState(useSearchParams().get("tab") ?? "payments");
  return <div className="space-y-5">
    <PageHeader title="Payments" subtitle="Money received, credit, refunds and cash counts" icon={Banknote} action={can("payments", "create") && <Button onClick={() => router.push("/payments/new")}><HandCoins className="size-4" /> {tr("Collect Payment")}</Button>} />
    <Tabs value={tab} onChange={setTab} tabs={[{ key: "payments", label: "Payments" }, { key: "credits", label: "Tenant credit" }, ...(can("refunds") ? [{ key: "refunds", label: "Refunds" }] : []), { key: "sessions", label: "Cashier sessions" }, { key: "online", label: "Online payments" }]} />
    {tab === "payments" && <PaymentList />}{tab === "credits" && <Credits />}{tab === "refunds" && <Refunds />}{tab === "sessions" && <Sessions />}{tab === "online" && <OnlinePayments />}
  </div>;
}

export default function PaymentsPage() {
  return <Suspense fallback={null}><Payments /></Suspense>;
}
