"use client";

import React, { useState } from "react";
import { Download, ScrollText, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, Details, FilterBar, ListCard, Notice, Tabs, useData, useServerList } from "@/components/form";
import { Badge, Button, Input, Modal, PageHeader, Section, Select } from "@/components/ui";
import { apiSend, downloadFile, errorText, query } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

type Json = Record<string, unknown> | null;
interface Log { id: string; seq: number; username: string | null; role_code: string | null; client_ip: string | null; action: string; entity_type: string; entity_id: string | null; reason: string | null; correlation_id: string | null; old_values: Json; new_values: Json; created_at: string }
interface Login { id: string; username: string; success: boolean; failure_reason: string | null; ip_address: string | null; created_at: string }
interface Exception { type: string; at: string; username: string | null; detail: string; amount: string | null }
const text = (v: unknown) => (v === undefined || v === null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

function Diff({ log }: { log: Log }) {
  const { tr } = useAuth();
  const keys = [...new Set([...Object.keys(log.old_values ?? {}), ...Object.keys(log.new_values ?? {})])];
  if (!keys.length) return null;
  return (
    <table className="mt-4 w-full text-left text-xs">
      <thead><tr className="border-b border-border text-muted-foreground khmer-safe"><th className="py-2">{tr("Field")}</th><th>{tr("Before")}</th><th>{tr("After")}</th></tr></thead>
      <tbody className="divide-y divide-border">
        {keys.map((k) => <tr key={k}><td className="py-1.5 pr-3 font-mono">{k}</td><td className="pr-3 break-all">{text(log.old_values?.[k])}</td><td className="break-all">{text(log.new_values?.[k])}</td></tr>)}
      </tbody>
    </table>
  );
}

function Search() {
  const { tr, can } = useAuth();
  const [f, setF] = useState({ user: "", action: "", entity_type: "", date_from: "", date_to: "" });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const list = useServerList<Log>("/audit-logs", f);
  const types = useData<string[]>("/audit-logs/entity-types");
  const integrity = useData<{ checked: boolean; valid: boolean; ran_at: string | null; last_seq: number }>("/audit-logs/integrity");
  const [selected, setSelected] = useState<Log | null>(null);
  const [error, setError] = useState("");
  const run = (action: () => Promise<unknown>) => { setError(""); action().catch((e) => setError(errorText(e))); };
  const status = integrity.data;
  return (
    <div className="space-y-4">
      <Notice>{error}</Notice>
      {status && <Notice tone={!status.checked ? "warning" : status.valid ? "success" : "danger"}>
        <span className="flex flex-wrap items-center gap-3">
          <ShieldCheck className="size-4" />
          {tr(!status.checked ? "The audit trail has not been checked yet." : status.valid ? "Audit trail intact" : "The audit trail was changed. Investigate now.")}
          {status.ran_at && <span className="text-xs">{fmtDateTime(status.ran_at)} · #{status.last_seq}</span>}
          <Button size="sm" variant="outline" onClick={() => run(async () => { await apiSend("POST", "/audit-logs/verify"); integrity.reload(); list.reload(); })}>{tr("Check now")}</Button>
        </span>
      </Notice>}
      <ListCard>
        <div className="mb-4 grid grid-cols-1 items-end gap-2 sm:grid-cols-2 lg:grid-cols-6">
          <Input aria-label={tr("User")} placeholder="User" value={f.user} onChange={set("user")} />
          <Input aria-label={tr("Action")} placeholder="Action" value={f.action} onChange={set("action")} />
          <Select aria-label={tr("Entity")} value={f.entity_type} onChange={set("entity_type")}><option value="">All entities</option>{types.data?.map((t) => <option key={t} value={t}>{t}</option>)}</Select>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("From")}<Input type="date" value={f.date_from} onChange={set("date_from")} /></label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("To")}<Input type="date" value={f.date_to} onChange={set("date_to")} /></label>
          {can("audit", "export") && <Button variant="outline" onClick={() => run(() => downloadFile(`/audit-logs/export${query(f)}`, "audit_log.xlsx"))}><Download className="size-4" /> Excel</Button>}
        </div>
        <DataTable<Log> rows={list.rows} server={list} onRow={setSelected} columns={[
          { label: "#", cell: (l) => <span className="text-xs tabular-nums">{l.seq}</span> },
          { label: "Time", cell: (l) => <span className="text-xs tabular-nums">{fmtDateTime(l.created_at)}</span> },
          { label: "User", cell: (l) => <div>{l.username ?? "—"}<div className="text-xs text-muted-foreground">{l.role_code}</div></div> },
          { label: "Action", cell: (l) => <span className="font-mono text-xs">{l.action}</span> },
          { label: "Entity", cell: (l) => l.entity_type },
          { label: "Reason", cell: (l) => l.reason ?? "—" },
          { label: "IP", cell: (l) => <span className="font-mono text-xs">{l.client_ip}</span> },
        ]} />
      </ListCard>
      <Modal open={!!selected} onClose={() => setSelected(null)} title={selected?.action ?? ""} maxWidth="max-w-3xl">
        {selected && <>
          <Details items={[["Time", fmtDateTime(selected.created_at)], ["User", selected.username], ["Role", selected.role_code], ["Entity", selected.entity_type], ["Entity ID", selected.entity_id], ["IP", selected.client_ip], ["Reason", selected.reason], ["Correlation ID", selected.correlation_id]]} />
          <Diff log={selected} />
        </>}
      </Modal>
    </div>
  );
}

function SignIns() {
  const { tr } = useAuth();
  const [failed, setFailed] = useState(false);
  const list = useServerList<Login>("/login-history", { failed_only: failed });
  return (
    <ListCard>
      <label className="mb-4 flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={failed} onChange={(e) => setFailed(e.target.checked)} /> {tr("Failed attempts only")}</label>
      <DataTable<Login> rows={list.rows} server={list} columns={[
        { label: "Time", cell: (l) => fmtDateTime(l.created_at) }, { label: "User", cell: (l) => l.username },
        { label: "Result", cell: (l) => <Badge tone={l.success ? "emerald" : "rose"}>{l.success ? "Successful" : l.failure_reason ?? "Failed"}</Badge> },
        { label: "IP", cell: (l) => <span className="font-mono text-xs">{l.ip_address}</span> },
      ]} />
    </ListCard>
  );
}

function Exceptions() {
  const { tr } = useAuth();
  const [f, setF] = useState({ date_from: "", date_to: "" });
  const { data, error } = useData<{ items: Exception[]; total: number }>(`/reports/control-exceptions${query(f)}`);
  return (
    <Section title="Control exceptions" description="Self-approvals, requests above a limit, decisions outside business hours and blocked access. The last 90 days unless you choose dates.">
      <Notice>{error}</Notice>
      <FilterBar>
        <label className="text-xs text-muted-foreground khmer-safe">{tr("From")}<Input type="date" value={f.date_from} onChange={(e) => setF({ ...f, date_from: e.target.value })} /></label>
        <label className="text-xs text-muted-foreground khmer-safe">{tr("To")}<Input type="date" value={f.date_to} onChange={(e) => setF({ ...f, date_to: e.target.value })} /></label>
      </FilterBar>
      <DataTable rows={(data?.items ?? (error ? [] : null)) as (Exception & { id?: string })[] | null} size={25} columns={[
        { label: "Time", sort: "at", cell: (x) => fmtDateTime(x.at) }, { label: "Type", sort: "type", cell: (x) => <Badge tone="amber">{x.type}</Badge> },
        { label: "User", sort: "username", cell: (x) => x.username ?? "—" }, { label: "Details", cell: (x) => x.detail },
      ]} />
    </Section>
  );
}

function Retention() {
  const { data, error } = useData<{ id: string; title: string; category: string; entity_type: string; due_since: string }[]>("/documents/retention-due");
  return (
    <Section title="Documents past retention" description="For review only. Nothing is deleted automatically.">
      <Notice>{error}</Notice>
      <DataTable rows={data} columns={[{ label: "Title", cell: (d) => d.title }, { label: "Category", cell: (d) => d.category }, { label: "Entity", cell: (d) => d.entity_type }, { label: "Due since", cell: (d) => d.due_since }]} />
    </Section>
  );
}

export default function AuditLogsPage() {
  const [tab, setTab] = useState<"search" | "signins" | "exceptions" | "retention">("search");
  return (
    <div className="space-y-5">
      <PageHeader title="Audit Log" subtitle="Append-only record of every important action" icon={ScrollText} />
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "search", label: "Audit trail" }, { key: "signins", label: "Sign-ins" }, { key: "exceptions", label: "Control exceptions" }, { key: "retention", label: "Document retention" }]} />
      {tab === "search" && <Search />}
      {tab === "signins" && <SignIns />}
      {tab === "exceptions" && <Exceptions />}
      {tab === "retention" && <Retention />}
    </div>
  );
}
