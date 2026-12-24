"use client";

import React, { useState } from "react";
import { FileText, Pencil, RotateCcw } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { choices } from "@/components/finance";
import { DataTable, FilterBar, Notice, StatusBadge, useData, useServerList } from "@/components/form";
import { Badge, Button, Input, Modal, Section, Select } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

interface Template { subject_en: string; subject_km: string; body_en: string; body_km: string; row_version: number }
interface Rule { id: string; event: string; offsets: number[]; channels: string[]; to_tenant: boolean; staff_roles: string[]; is_active: boolean; row_version: number; timed: boolean; unit: string; essential: boolean; for_tenant: boolean; fields: string[]; template: Template }
interface Data { channels: { code: string; configured: boolean }[]; roles: { code: string; name_en: string; name_km: string | null }[]; rules: Rule[] }
const label = "block text-xs font-medium text-muted-foreground khmer-safe";
const flip = (list: string[], x: string) => (list.includes(x) ? list.filter((y) => y !== x) : [...list, x]);

function RuleForm({ rule, data, onDone, onClose }: { rule: Rule; data: Data; onDone: () => void; onClose: () => void }) {
  const { tr, pick } = useAuth();
  const [v, setV] = useState({ ...rule, times: rule.offsets.join(", ") });
  const [error, setError] = useState("");
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await apiSend("PUT", `/notification-rules/${rule.event}`, { offsets: v.times.split(",").map((x) => x.trim()).filter(Boolean).map(Number), channels: v.channels, to_tenant: v.to_tenant, staff_roles: v.staff_roles, is_active: v.is_active }, rule.row_version);
      onDone();
    } catch (ex) { setError(errorText(ex)); }
  };
  const box = (text: string, checked: boolean, change: () => void, disabled = false) => <label key={text} className="flex items-center gap-2 text-sm khmer-safe"><input type="checkbox" checked={checked} disabled={disabled} onChange={change} /> {text}</label>;
  return <Modal open onClose={onClose} title={tr(rule.event)} maxWidth="max-w-xl"><form onSubmit={save} className="space-y-4">
    {box(tr("Active"), v.is_active, () => setV({ ...v, is_active: !v.is_active }))}
    {rule.timed && <label className={label}>{tr(rule.unit === "HOURS" ? "Hours of waiting" : "Days from the date (-3 = three days before)")}<Input value={v.times} onChange={(e) => setV({ ...v, times: e.target.value })} required /><span className="font-normal">{tr("Separate with commas")}</span></label>}
    <fieldset className="space-y-1.5"><legend className={label}>{tr("Ways to send")}</legend>{data.channels.map((c) => box(c.configured ? tr(c.code) : `${tr(c.code)} (${tr("not set up")})`, v.channels.includes(c.code), () => setV({ ...v, channels: flip(v.channels, c.code) }), !c.configured))}</fieldset>
    <fieldset className="space-y-1.5"><legend className={label}>{tr("Recipients")}</legend>{rule.for_tenant && box(tr("Tenant"), v.to_tenant, () => setV({ ...v, to_tenant: !v.to_tenant }))}<div className="grid grid-cols-2 gap-1.5">{data.roles.map((r) => box(pick(r.name_en, r.name_km), v.staff_roles.includes(r.code), () => setV({ ...v, staff_roles: flip(v.staff_roles, r.code) })))}</div></fieldset>
    <Notice>{error}</Notice><div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>{tr("Cancel")}</Button><Button type="submit">{tr("Save")}</Button></div>
  </form></Modal>;
}

function TextForm({ rule, onDone, onClose }: { rule: Rule; onDone: () => void; onClose: () => void }) {
  const { tr } = useAuth();
  const [v, setV] = useState(rule.template);
  const [error, setError] = useState("");
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const { subject_en, subject_km, body_en, body_km } = v;
    try { await apiSend("PUT", `/notification-rules/${rule.event}/template`, { subject_en, subject_km, body_en, body_km }, rule.template.row_version); onDone(); } catch (ex) { setError(errorText(ex)); }
  };
  return <Modal open onClose={onClose} title={tr(rule.event)} maxWidth="max-w-2xl"><form onSubmit={save} className="space-y-4">
    <p className="text-xs text-muted-foreground khmer-safe">{tr("These fields are filled in")}: {rule.fields.map((f) => <code key={f} className="mr-1">{`{${f}}`}</code>)}</p>
    {(["en", "km"] as const).map((l) => <fieldset key={l} className="space-y-2"><legend className="text-sm font-semibold">{l === "en" ? "English" : "ខ្មែរ"}</legend>
      <label className={label}>{tr("Subject")}<Input value={v[`subject_${l}`]} onChange={(e) => setV({ ...v, [`subject_${l}`]: e.target.value })} required /></label>
      <label className={label}>{tr("Text")}<textarea rows={6} required value={v[`body_${l}`]} onChange={(e) => setV({ ...v, [`body_${l}`]: e.target.value })} className="w-full rounded-lg border border-input bg-card px-3 py-2 text-sm text-foreground khmer-safe" /></label></fieldset>)}
    <Notice>{error}</Notice><div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>{tr("Cancel")}</Button><Button type="submit">{tr("Save")}</Button></div>
  </form></Modal>;
}

export function MessageRules() {
  const { tr, pick } = useAuth();
  const { data, error, reload } = useData<Data>("/notification-rules");
  const [edit, setEdit] = useState<{ rule: Rule; text: boolean } | null>(null);
  const close = () => setEdit(null);
  const done = () => { close(); reload(); };
  const role = (c: string) => { const r = data?.roles.find((x) => x.code === c); return r ? pick(r.name_en, r.name_km) : c; };
  return <Section title="Message rules" description="Which messages go out, when, to whom and how.">
    {edit && data && (edit.text ? <TextForm rule={edit.rule} onDone={done} onClose={close} /> : <RuleForm rule={edit.rule} data={data} onDone={done} onClose={close} />)}<Notice>{error}</Notice>
    <DataTable<Rule> rows={data?.rules ?? null} size={25} columns={[
      { label: "Message", cell: (r) => <div>{tr(r.event)}{r.essential && <div className="text-xs text-muted-foreground khmer-safe">{tr("Always sent")}</div>}</div> },
      { label: "When", cell: (r) => r.timed ? `${r.offsets.map((n) => (n > 0 ? `+${n}` : n)).join(", ")} ${tr(r.unit)}` : tr("At the event") },
      { label: "Recipients", cell: (r) => <span className="khmer-safe">{[...(r.to_tenant ? [tr("Tenant")] : []), ...r.staff_roles.map(role)].join(", ") || "—"}</span> }, { label: "Ways to send", cell: (r) => r.channels.map((c) => tr(c)).join(", ") || "—" },
      { label: "Status", cell: (r) => <Badge tone={r.is_active ? "emerald" : "slate"}>{r.is_active ? "Active" : "Off"}</Badge> },
      { label: "Actions", align: "right", cell: (r) => <span className="flex justify-end gap-1"><Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => setEdit({ rule: r, text: false })}><Pencil className="size-3.5" /></Button><Button size="sm" variant="outline" tooltip={tr("Text")} onClick={() => setEdit({ rule: r, text: true })}><FileText className="size-3.5" /></Button></span> },
    ]} /></Section>;
}

interface Delivery { id: string; event: string; channel: string; status: string; address: string | null; recipient_en: string | null; recipient_km: string | null; subject: string; attempts: number; last_error: string | null; created_at: string; sent_at: string | null }
export function Deliveries() {
  const { tr, pick } = useAuth();
  const [f, setF] = useState({ status: "", channel: "" });
  const list = useServerList<Delivery>("/notification-rules/deliveries", f);
  const [error, setError] = useState("");
  return <Section title="Sent messages"><Notice>{error}</Notice><FilterBar>
    <Select aria-label={tr("Status")} value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="">All statuses</option>{choices("QUEUED", "SENT", "DELIVERED", "FAILED").map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select>
    <Select aria-label={tr("Ways to send")} value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}><option value="">All ways</option>{choices("INAPP", "EMAIL", "SMS", "TELEGRAM").map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select></FilterBar>
    <DataTable<Delivery> rows={list.rows} server={list} columns={[{ label: "Time", cell: (d) => fmtDateTime(d.sent_at ?? d.created_at) }, { label: "Message", cell: (d) => <div className="khmer-safe">{d.subject}<div className="text-xs text-muted-foreground">{tr(d.event)}</div></div> },
      { label: "Recipient", cell: (d) => <div>{pick(d.recipient_en, d.recipient_km)}<div className="text-xs text-muted-foreground">{d.address}</div></div> }, { label: "Way", cell: (d) => tr(d.channel) },
      { label: "Status", cell: (d) => <div><StatusBadge status={d.status} />{d.last_error && <div className="max-w-60 truncate text-xs text-muted-foreground" title={d.last_error}>{d.last_error} ({d.attempts})</div>}</div> },
      { label: "Actions", align: "right", cell: (d) => d.status === "FAILED" && <Button size="sm" variant="outline" onClick={() => { setError(""); apiSend("POST", `/notification-rules/deliveries/${d.id}/retry`).then(list.reload).catch((e) => setError(errorText(e))); }}><RotateCcw className="size-3.5" /> {tr("Send again")}</Button> }]} /></Section>;
}
