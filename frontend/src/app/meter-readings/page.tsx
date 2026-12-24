"use client";

import React, { useState } from "react";
import { Camera, FileDown, Gauge, Upload } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DecideButtons, type Pending } from "@/components/finance";
import { DataTable, FilterBar, ListCard, Notice, REASON, StatusBadge, Tabs, useData, useDialog, useServerList } from "@/components/form";
import { useProperties } from "@/components/pickers";
import { Badge, Button, Input, PageHeader, Select } from "@/components/ui";
import { apiFetch, apiSend, downloadFile, errorText } from "@/lib/api";
import { fmtDate, fmtNumber, today } from "@/lib/format";

interface Meter { id: string; meter_no: string; unit_code: string | null; area: string | null; property_code: string; utility: string; utility_en: string; utility_km: string | null; unit_of_measure: string; last_value: string | null; last_date: string | null; last_consumption: string | null; max_value: string | null }
interface Reading { id: string; meter_no: string; unit_code: string | null; area: string | null; utility_en: string; utility_km: string | null; unit_of_measure: string; reading_date: string; value: string; previous_value: string | null; consumption: string; kind: string; status: string; flags: string[]; reviewed: boolean; reader: string | null; invoice_no: string | null; pending_request: Pending | null }
interface Checked { rows: { row: number; errors: string[] }[]; valid: number; invalid: number; imported: number }
const firstDay = () => `${today().slice(0, 8)}01`;

/** The round: all meters without a reading in the period, one field each. */
function Round({ property }: { property: string }) {
  const { tr, pick } = useAuth();
  const [day, setDay] = useState(today());
  const meters = useServerList<Meter>("/utilities/meters", { property_id: property, status: "ACTIVE", unread_since: firstDay() }, 50);
  const [values, setValues] = useState<Record<string, string>>({});
  const [over, setOver] = useState<Record<string, boolean>>({});
  const [photos, setPhotos] = useState<Record<string, File>>({});
  const [failure, setFailure] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [dialog, open] = useDialog();
  const entered = Object.entries(values).filter(([, v]) => v !== "");
  const save = async () => {
    setBusy(true); setFailure(""); setMsg("");
    try {
      const { readings } = await apiSend<{ readings: { id: string; meter_id: string; meter_no: string; flags: string[] }[] }>("POST", "/meter-readings", { readings: entered.map(([meter_id, value]) => ({ meter_id, value, reading_date: day, ...(over[meter_id] ? { kind: "ROLLOVER", reason: "Meter passed its highest number" } : {}) })) });
      const lost: string[] = [];
      for (const r of readings) {
        if (!photos[r.meter_id]) continue;
        const form = new FormData();
        form.append("file", photos[r.meter_id]);
        await apiFetch(`/meter-readings/${r.id}/photo`, { method: "POST", body: form }).catch(() => lost.push(r.meter_no));
      }
      const odd = readings.filter((r) => r.flags.length).map((r) => r.meter_no);
      setMsg([tr("{n} readings saved.", { n: readings.length }), odd.length ? `${tr("Please check")}: ${odd.join(", ")}` : "", lost.length ? `${tr("Photo not saved")}: ${lost.join(", ")}` : ""].filter(Boolean).join(" "));
      setValues({}); setOver({}); setPhotos({}); meters.reload();
    } catch (e) { setFailure(errorText(e)); }
    setBusy(false);
  };
  return (
    <div className="space-y-4">
      {dialog}
      <div className="flex flex-wrap items-end gap-3"><label className="text-xs text-muted-foreground khmer-safe">{tr("Reading date")}<Input type="date" max={today()} value={day} onChange={(e) => setDay(e.target.value)} /></label><p className="pb-2 text-sm text-muted-foreground khmer-safe">{tr("Meters without a reading this month")}: {meters.total}</p></div>
      <Notice>{failure}</Notice><Notice tone="success">{msg}</Notice>
      <DataTable<Meter> rows={meters.rows} server={meters} columns={[
        { label: "Unit", cell: (m) => <div className="font-medium">{m.unit_code ?? m.area}<div className="text-xs font-normal text-muted-foreground">{m.property_code}</div></div> },
        { label: "Meter", cell: (m) => <div>{pick(m.utility_en, m.utility_km)}<div className="font-mono text-xs text-muted-foreground">{m.meter_no}</div></div> },
        { label: "Last reading", align: "right", cell: (m) => <div className="tabular-nums">{fmtNumber(m.last_value)}<div className="text-xs text-muted-foreground">{fmtDate(m.last_date)}</div></div> },
        { label: "New reading", cell: (m) => { const less = values[m.id] !== "" && values[m.id] !== undefined && Number(values[m.id]) < Number(m.last_value); return (
          <div className="flex min-w-52 flex-wrap items-center gap-2"><Input className="w-32" inputMode="decimal" aria-label={`${tr("New reading")} ${m.meter_no}`} value={values[m.id] ?? ""} onChange={(e) => setValues({ ...values, [m.id]: e.target.value.replace(/[^\d.]/g, "") })} />
            <label className="inline-flex cursor-pointer items-center text-muted-foreground hover:text-primary" title={tr("Photo")}><Camera className={photos[m.id] ? "size-5 text-success" : "size-5"} /><span className="sr-only">{tr("Photo")}</span><input type="file" accept="image/jpeg,image/png" capture="environment" className="sr-only" onChange={(e) => { const f = e.target.files?.[0]; if (f) setPhotos({ ...photos, [m.id]: f }); }} /></label>
            {less && <label className="flex items-center gap-1 text-xs text-warning khmer-safe">{m.max_value ? <><input type="checkbox" checked={Boolean(over[m.id])} onChange={(e) => setOver({ ...over, [m.id]: e.target.checked })} /> {tr("The meter started again at zero")}</> : tr("Lower than the last reading")}</label>}</div>); } },
        { label: "Usage", align: "right", cell: (m) => (values[m.id] && Number(values[m.id]) >= Number(m.last_value) ? <span className="tabular-nums">{fmtNumber(Number(values[m.id]) - Number(m.last_value))} {m.unit_of_measure}</span> : "—") },
        { label: "Actions", align: "right", cell: (m) => <Button size="sm" variant="outline" onClick={() => open({ title: "Estimate the reading", submitLabel: "Send for approval", note: "The average of the last periods is used. Someone else has to approve it.", fields: REASON, onSubmit: async (v) => { await apiSend("POST", "/meter-readings/estimate", { ...v, meter_id: m.id, reading_date: day }); setMsg(tr("The request was sent for approval.")); meters.reload(); } })}>{tr("Estimate")}</Button> },
      ]} />
      <div className="sticky bottom-3 z-10 flex justify-end rounded-xl border border-border bg-card/95 p-3 shadow-lg"><Button disabled={busy || !entered.length} onClick={save}>{tr("Save {n} readings", { n: entered.length })}</Button></div>
    </div>
  );
}

function List({ property, review }: { property: string; review: boolean }) {
  const { tr, pick, can } = useAuth();
  const list = useServerList<Reading>("/meter-readings", { property_id: property, to_review: review || null });
  const [dialog, open] = useDialog();
  const ask = (r: Reading, path: "correct" | "review") => open({
    title: path === "correct" ? "Correct the reading" : "The reading is right", submitLabel: path === "correct" ? "Send for approval" : "Confirm", note: path === "correct" ? "Someone else approves. A bill that was already issued is settled by a credit note or an extra invoice." : "Enter the number again as you see it on the meter or the photo.",
    fields: [{ key: "value", label: "Reading", type: "number", required: true }, ...REASON], onSubmit: async (v) => { await apiSend("POST", `/meter-readings/${r.id}/${path}`, v); list.reload(); },
  });
  return <>{dialog}<DataTable<Reading> rows={list.rows} server={list} columns={[
    { label: "Date", cell: (r) => fmtDate(r.reading_date) }, { label: "Unit", cell: (r) => <div className="font-medium">{r.unit_code ?? r.area}<div className="text-xs font-normal text-muted-foreground">{pick(r.utility_en, r.utility_km)} · {r.meter_no}</div></div> },
    { label: "Reading", align: "right", cell: (r) => <div className="tabular-nums">{fmtNumber(r.value)}<div className="text-xs text-muted-foreground">{fmtNumber(r.previous_value)}</div></div> }, { label: "Usage", align: "right", cell: (r) => <span className="tabular-nums">{fmtNumber(r.consumption)} {r.unit_of_measure}</span> },
    { label: "Status", cell: (r) => <div className="flex flex-wrap gap-1"><StatusBadge status={r.status} />{r.kind !== "REGULAR" && <Badge>{r.kind}</Badge>}{!r.reviewed && r.flags.map((f) => <Badge key={f} tone="amber">{f}</Badge>)}</div> },
    { label: "Invoice", cell: (r) => r.invoice_no ?? "—" }, { label: "User", cell: (r) => r.reader ?? "—" },
    { label: "Actions", align: "right", cell: (r) => <div className="flex justify-end gap-1"><DecideButtons p={r.pending_request} open={open} done={list.reload} />
      {r.status === "VALID" && !r.reviewed && can("utilities", "update") && <Button size="sm" onClick={() => ask(r, "review")}>{tr("It is right")}</Button>}
      {r.status === "VALID" && !r.pending_request && r.kind !== "OPENING" && can("utilities", "create") && <Button size="sm" variant="outline" onClick={() => ask(r, "correct")}>{tr("Correct")}</Button>}</div> },
  ]} /></>;
}

export default function MeterReadingsPage() {
  const { tr, can } = useAuth();
  const props = useProperties();
  const [property, setProperty] = useState("");
  const [tab, setTab] = useState<"round" | "review" | "all">(can("utilities", "create") ? "round" : "all");
  const [dialog, open] = useDialog();
  const [checked, setChecked] = useState<{ file: File; r: Checked } | null>(null);
  const [failure, setFailure] = useState("");
  const [tick, setTick] = useState(0);
  const waiting = useData<Reading[]>("/meter-readings?to_review=true&page_size=1");
  const send = async (file: File, commit: boolean) => {
    const form = new FormData();
    form.append("file", file);
    return apiFetch<Checked>(`/meter-readings/import?commit=${commit}`, { method: "POST", body: form, headers: commit ? { "Idempotency-Key": crypto.randomUUID() } : {} });
  };
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title="Meter readings" subtitle="Read, check and correct" icon={Gauge} action={can("utilities", "create") && <>
        <Button variant="outline" onClick={() => downloadFile("/meter-readings/import-template", "meter-readings.xlsx").catch((e) => setFailure(errorText(e)))}><FileDown className="size-4" /> {tr("Template")}</Button>
        <Button variant="outline" onClick={() => open({ title: "Import readings", submitLabel: "Check the file", note: "Nothing is saved before you have seen the result.", fields: [{ key: "file", label: "File", type: "file", required: true, wide: true }], onSubmit: async (v) => setChecked({ file: v.file, r: await send(v.file, false) }) })}><Upload className="size-4" /> {tr("Import")}</Button></>} />
      <Notice>{failure}</Notice>
      {checked && <Notice tone={checked.r.invalid ? "warning" : "success"}><b>{tr("{ok} rows are fine, {bad} have problems", { ok: checked.r.valid, bad: checked.r.invalid })}</b>
        <ul className="mt-1 list-disc pl-5">{checked.r.rows.filter((x) => x.errors?.length).slice(0, 20).map((x) => <li key={x.row}>{tr("Row")} {x.row}: {x.errors.join("; ")}</li>)}</ul>
        <div className="mt-2 flex gap-2">{!checked.r.invalid && checked.r.valid > 0 && <Button size="sm" onClick={() => send(checked.file, true).then(() => { setChecked(null); setTick((n) => n + 1); }).catch((e) => setFailure(errorText(e)))}>{tr("Import")}</Button>}<Button size="sm" variant="outline" onClick={() => setChecked(null)}>{tr("Close")}</Button></div></Notice>}
      <ListCard>
        <FilterBar><Select aria-label={tr("Property")} value={property} onChange={(e) => setProperty(e.target.value)}><option value="">All properties</option>{props.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</Select></FilterBar>
        <Tabs value={tab} onChange={setTab} tabs={[...(can("utilities", "create") ? [{ key: "round" as const, label: "To read" }] : []), { key: "review", label: waiting.data?.length ? "To check •" : "To check" }, { key: "all", label: "All readings" }]} />
        <div className="pt-4" key={tick}>{tab === "round" ? <Round property={property} /> : <List key={tab} property={property} review={tab === "review"} />}</div>
      </ListCard>
    </div>
  );
}
