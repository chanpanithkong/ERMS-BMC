"use client";

import React, { use, useRef, useState } from "react";
import Link from "next/link";
import { Camera, ClipboardCheck, Download, Plus, Trash2 } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DocumentsPanel } from "@/components/documents-panel";
import { Details, type Field, FieldInput, Notice, REASON, StatusBadge, useData, useDialog, type Values } from "@/components/form";
import { choices } from "@/components/unit-fields";
import { Button, cn, Input, PageHeader, Section } from "@/components/ui";
import { apiFetch, apiSend, downloadFile, errorText } from "@/lib/api";
import { fmtDate, fmtDateTime, fmtNumber, today } from "@/lib/format";

interface Item { before: { condition: string | null; quantity: number | null; notes: string | null; photos: string[] } | null; id: string; section: "CONDITION" | "INVENTORY"; area_en: string | null; area_km: string | null; name_en: string; name_km: string | null; required: boolean; expected_quantity: number | null; condition: string | null; quantity: number | null; notes: string | null; photos: string[] }
interface Inspection {
  inspection_type: "MOVE_IN" | "MOVE_OUT" | "ROUTINE"; move_in_id: string | null; previous_readings: Values[]; key_returns: Values[]; waivers: { id: string; step: string; status: string; reason: string }[];
  id: string; status: string; row_version: number; unit_id: string; unit_code: string; property_code: string; agreement_id: string; agreement_no: string | null; agreement_status: string; activation_block: string | null; tenant_en: string | null; tenant_km: string | null;
  scheduled_on: string; scheduled_time: string | null; inspector: string | null; move_in_date: string | null; remarks: string | null; acknowledged_by: string | null; acknowledged_on: string | null; completed_by: string | null; completed_at: string | null; cancel_reason: string | null;
  electricity_meter: string | null; water_meter: string | null; items: Item[]; readings: Values[]; keys: Values[]; notes: { id: string; body: string; author: string | null; created_at: string }[]; missing: { code: string; message_en: string; message_km: string; item_id: string | null }[];
}
const KEY_FIELDS: Field[] = [
  { key: "key_type", label: "Type", type: "select", required: true, options: choices("KEY", "CARD", "REMOTE") }, { key: "description", label: "Description", required: true },
  { key: "quantity_issued", label: "Quantity", type: "number", required: true }, { key: "issued_on", label: "Date", type: "date", required: true },
];

/** The tenant signs with a finger or the mouse. */
function SignaturePad({ onSave, busy }: { onSave: (png: Blob) => void; busy: boolean }) {
  const { tr } = useAuth();
  const canvas = useRef<HTMLCanvasElement | null>(null);
  const [drawn, setDrawn] = useState(false);
  const point = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    return [((e.clientX - box.left) * e.currentTarget.width) / box.width, ((e.clientY - box.top) * e.currentTarget.height) / box.height] as const;
  };
  const clear = () => { const c = canvas.current; c?.getContext("2d")?.clearRect(0, 0, c.width, c.height); setDrawn(false); };
  return (
    <div className="space-y-2">
      <canvas ref={canvas} width={800} height={260} aria-label={tr("Signature of the tenant")} className="w-full max-w-xl touch-none rounded-lg border border-input bg-white"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); const g = e.currentTarget.getContext("2d"); if (g) { g.lineWidth = 3; g.lineCap = "round"; g.strokeStyle = "#0f172a"; g.beginPath(); g.moveTo(...point(e)); } }}
        onPointerMove={(e) => { if (!e.buttons) return; const g = e.currentTarget.getContext("2d"); if (g) { g.lineTo(...point(e)); g.stroke(); setDrawn(true); } }} />
      <div className="flex gap-2">
        <Button type="button" variant="outline" onClick={clear}>{tr("Clear")}</Button>
        <Button type="button" disabled={!drawn || busy} onClick={() => canvas.current?.toBlob((b) => b && onSave(b), "image/png")}>{tr("Save signature")}</Button>
      </div>
    </div>
  );
}

export default function InspectionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const { tr, can, pick, lang } = useAuth();
  const { data: i, error, reload } = useData<Inspection>(`/inspections/${id}`);
  const categories = useData<{ id: string; code: string }[]>("/documents/categories");
  const [items, setItems] = useState<Record<string, Partial<Item>>>({});
  const [other, setOther] = useState<Values>({}); // move_in_date, remarks, readings, keys as edited here
  const [signer, setSigner] = useState<string | null>(null);
  const [failure, setFailure] = useState("");
  const [busy, setBusy] = useState(false);
  const [dialog, open] = useDialog();
  if (!i) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted-foreground khmer-safe">{tr("Loading data...")}</p>;

  const base = `/inspections/${id}`;
  const live = ["SCHEDULED", "IN_PROGRESS"].includes(i.status);
  const edit = live && can("inspections", "create");
  const dirty = Object.keys(items).length > 0 || Object.keys(other).length > 0;
  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setFailure("");
    try { await action(); } catch (e) { setFailure(errorText(e)); }
    reload();
    setBusy(false);
  };
  const change = (item: Item, values: Partial<Item>) => setItems({ ...items, [item.id]: { ...items[item.id], ...values } });
  const out = i.inspection_type === "MOVE_OUT", inn = i.inspection_type === "MOVE_IN";
  const title = { MOVE_IN: "Move-in", MOVE_OUT: "Move-out", ROUTINE: "Routine inspection" }[i.inspection_type];
  const returns: Values[] = other.key_returns ?? i.key_returns;
  const readings: Values[] = i.inspection_type === "ROUTINE" ? [] : other.readings ?? [
    ...([["ELECTRICITY", i.electricity_meter], ["WATER", i.water_meter]] as const).filter(([u, m]) => m || i.readings.some((r) => r.utility === u))
      .map(([utility, meter_no]) => i.readings.find((r) => r.utility === utility) ?? { utility, meter_no, reading: "", read_on: today() }),
  ];
  const keys: Values[] = other.keys ?? i.keys;
  const save = () => run(async () => {
    const body: Values = Object.fromEntries(["move_in_date", "remarks"].filter((k) => k in other).map((k) => [k, other[k] || null]));
    if (Object.keys(items).length) body.items = Object.entries(items).map(([itemId, v]) => ({ id: itemId, ...v }));
    if (other.readings) body.readings = readings.filter((r) => r.reading !== "" && r.reading !== null).map((r) => ({ utility: r.utility, meter_no: r.meter_no, reading: r.reading, read_on: r.read_on }));
    if (other.keys) body.keys = keys.map((k) => ({ key_type: k.key_type, description: k.description, quantity_issued: k.quantity_issued, issued_on: k.issued_on }));
    if (other.key_returns) body.key_returns = returns.map((k) => ({ id: k.id, quantity_returned: k.quantity_returned || 0, returned_on: k.returned_on || null }));
    await apiSend("PATCH", base, body, i.row_version);
    setItems({});
    setOther({});
  });
  const upload = async (file: Blob, name: string, category: string) => {
    const form = new FormData();
    for (const [k, v] of Object.entries({ entity_type: "INSPECTION", entity_id: id, category_id: categories.data?.find((c) => c.code === category)?.id ?? "", title: name })) form.append(k, v);
    form.append("file", file, name);
    return (await apiFetch<{ id: string }>("/documents", { method: "POST", body: form })).id;
  };
  const photo = (item: Item, file?: File) => file && run(async () => apiSend("POST", `${base}/photos`, { attachment_id: await upload(file, file.name, "PHOTO"), item_id: item.id }));
  const acknowledge = (method: string, file: Blob, name: string) => run(async () => apiSend("POST", `${base}/acknowledge`, { name: signer ?? pick(i.tenant_en ?? "", i.tenant_km), method, acknowledged_on: today(), attachment_id: await upload(file, name, "INSPECTION") }));

  const itemCard = (x: Item) => {
    const v = { ...x, ...items[x.id] };
    const gap = i.missing.some((m) => m.item_id === x.id) && !items[x.id];
    return (
      <li key={x.id} className={cn("space-y-2 rounded-lg border p-3", gap ? "border-warning/50" : "border-border")}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-medium khmer-safe">{pick(x.name_en, x.name_km)}{x.required && <span className="text-danger"> *</span>}{x.area_en && <span className="ml-2 text-xs font-normal text-muted-foreground">{pick(x.area_en, x.area_km)}</span>}</div>
          {!edit && v.condition && <StatusBadge status={v.condition} />}
        </div>
        {x.before && <p className={cn("text-xs khmer-safe", v.condition && x.before.condition && v.condition !== x.before.condition ? "font-medium text-warning" : "text-muted-foreground")}>{tr("At the move-in")}: {x.before.condition ? tr(x.before.condition) : "—"}{x.before.quantity !== null && ` · ${x.before.quantity}`}{x.before.notes && ` · ${x.before.notes}`}{x.before.photos.length > 0 && ` · ${tr("{n} photos", { n: x.before.photos.length })}`}</p>}
        {edit && <div role="group" aria-label={tr("Condition")} className="grid grid-cols-4 gap-1">{["GOOD", "FAIR", "DAMAGED", "MISSING"].map((c) => (
          <button key={c} type="button" aria-pressed={v.condition === c} onClick={() => change(x, { condition: c })} className={cn("min-h-10 cursor-pointer rounded-lg border px-1 text-xs font-medium khmer-safe", v.condition === c ? "border-primary bg-primary text-primary-foreground" : "border-input bg-card hover:bg-accent")}>{tr(c)}</button>))}</div>}
        {x.section === "INVENTORY" && <label className="flex items-center gap-2 text-xs text-muted-foreground khmer-safe">{tr("Quantity")} ({tr("expected")}: {x.expected_quantity})
          {edit ? <Input inputMode="numeric" className="w-20" value={v.quantity ?? ""} onChange={(e) => change(x, { quantity: e.target.value.replace(/\D/g, "") === "" ? null : Number(e.target.value.replace(/\D/g, "")) })} /> : <b>{v.quantity ?? "—"}</b>}</label>}
        <div className="flex flex-wrap items-center gap-2">
          {edit ? <Input aria-label={tr("Notes")} placeholder="Notes" className="min-w-40 flex-1" value={v.notes ?? ""} onChange={(e) => change(x, { notes: e.target.value || null })} /> : v.notes && <p className="flex-1 text-sm">{v.notes}</p>}
          {edit && <label className="inline-flex h-9 cursor-pointer items-center gap-2 rounded-lg border border-input px-3 text-sm hover:bg-accent khmer-safe"><Camera className="size-4" /> {tr("Photo")}<input type="file" accept="image/jpeg,image/png" capture="environment" className="sr-only" disabled={busy} onChange={(e) => { photo(x, e.target.files?.[0]); e.target.value = ""; }} /></label>}
          {x.photos.length > 0 && <span className="text-xs text-success">{tr("{n} photos", { n: x.photos.length })}</span>}
        </div>
      </li>
    );
  };
  const inventory = i.items.filter((x) => x.section === "INVENTORY");
  return (
    <div className="space-y-5 pb-20">
      {dialog}
      <PageHeader title={`${tr(title)} ${i.unit_code}`} subtitle={`${i.property_code} · ${pick(i.tenant_en ?? "—", i.tenant_km)}`} icon={ClipboardCheck} action={<>
        <StatusBadge status={i.status} />
        <Button variant="outline" onClick={() => downloadFile(`${base}/report`, `${i.inspection_type.toLowerCase()}-${i.unit_code}.pdf`).catch((e) => setFailure(errorText(e)))}><Download className="size-4" /> PDF</Button>
        {edit && <Button variant="outline" onClick={() => open({ title: "Cancel the inspection", danger: true, submitLabel: "Cancel the inspection", fields: REASON, onSubmit: async (v) => { await apiSend("POST", `${base}/cancel`, v); reload(); } })}>{tr("Cancel the inspection")}</Button>}
        {i.status === "COMPLETED" && can("inspections", "create") && <Button variant="outline" onClick={() => open({ title: "New note", submitLabel: "Add", fields: [{ key: "body", label: "Text", type: "textarea", required: true }], onSubmit: async (v) => { await apiSend("POST", `${base}/notes`, v); reload(); } })}>{tr("Add a note")}</Button>}
      </>} />
      <Notice>{failure}</Notice>
      {i.cancel_reason && <Notice tone="warning">{i.cancel_reason}</Notice>}
      <Section title="Overview"><Details items={[
        ["Agreement", can("agreements") ? <Link className="text-primary hover:underline" href={`/agreements/${i.agreement_id}`}>{i.agreement_no}</Link> : i.agreement_no], ["Planned for", `${fmtDate(i.scheduled_on)} ${i.scheduled_time ?? ""}`], ["Inspector", i.inspector],
        ...(i.inspection_type === "ROUTINE" ? [] : [[out ? "Move-out date" : "Move-in date", edit ? <Input type="date" aria-label={tr(out ? "Move-out date" : "Move-in date")} value={other.move_in_date ?? i.move_in_date ?? ""} onChange={(e) => setOther({ ...other, move_in_date: e.target.value })} /> : fmtDate(i.move_in_date)]] as [string, React.ReactNode][]),
        ...(i.move_in_id ? [["Compared with", <Link key="c" className="text-primary hover:underline" href={`/inspections/${i.move_in_id}`}>{tr("Move-in")}</Link>]] as [string, React.ReactNode][] : []),
        ...(i.acknowledged_by ? [["Acknowledged by", `${i.acknowledged_by} · ${fmtDate(i.acknowledged_on)}`]] as [string, React.ReactNode][] : []), ...(i.completed_at ? [["Completed by", `${i.completed_by} · ${fmtDateTime(i.completed_at)}`]] as [string, React.ReactNode][] : []),
      ]} /></Section>
      <Section title="Condition"><ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">{i.items.filter((x) => x.section === "CONDITION").map(itemCard)}</ul></Section>
      {inventory.length > 0 && <Section title="Inventory"><ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">{inventory.map(itemCard)}</ul></Section>}
      {readings.length > 0 && <Section title={out ? "Final meter readings" : "Opening meter readings"}><div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{readings.map((r, n) => (
        <div key={r.utility} className="grid grid-cols-2 gap-2 rounded-lg border border-border p-3">
          <div className="col-span-2 text-sm font-medium khmer-safe">{tr(r.utility)} <span className="text-xs font-normal text-muted-foreground">{r.meter_no}</span>{i.previous_readings.filter((p) => p.utility === r.utility).map((p) => <span key={p.id} className="ml-2 text-xs font-normal text-muted-foreground">{tr("At the move-in")}: {fmtNumber(p.reading)}</span>)}</div>
          {([["reading", "Reading", "number"], ["read_on", "Date", "date"]] as const).map(([k, l, type]) => <label key={k} className="text-xs text-muted-foreground khmer-safe">{tr(l)}<FieldInput f={{ key: k, label: l, type, disabled: !edit }} value={r[k]} onChange={(x) => setOther({ ...other, readings: readings.map((o, m) => (m === n ? { ...o, [k]: x } : o)) })} /></label>)}
        </div>))}</div></Section>}
      {out && returns.length > 0 && <Section title="Key return"><ul className="space-y-2">{returns.map((k, n) => (
        <li key={k.id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border p-3 text-sm"><span className="khmer-safe">{tr(k.key_type)} · {k.description}</span>
          <label className="flex items-center gap-2 text-xs text-muted-foreground khmer-safe">{tr("Returned")} {edit ? <Input inputMode="numeric" className="w-16" value={k.quantity_returned} onChange={(e) => setOther({ ...other, key_returns: returns.map((o, m) => (m === n ? { ...o, quantity_returned: e.target.value.replace(/\D/g, "") } : o)) })} /> : <b>{k.quantity_returned}</b>} / {k.quantity_issued}</label></li>))}</ul></Section>}
      {i.waivers.length > 0 && <Section title="Steps left out"><ul className="space-y-2 text-sm">{i.waivers.map((w) => <li key={w.id} className="flex flex-wrap items-center gap-2"><StatusBadge status={w.status} /> {tr(w.step)}: {w.reason}</li>)}</ul></Section>}
      {inn && <Section title="Keys" actions={edit && <Button size="sm" variant="outline" onClick={() => setOther({ ...other, keys: [...keys, { key_type: "KEY", quantity_issued: "1", issued_on: today() }] })}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
        <div className="space-y-3">{keys.length === 0 && <p className="text-sm text-muted-foreground khmer-safe">{tr("None")}</p>}{keys.map((k, n) => (
          <div key={n} className="grid grid-cols-2 items-end gap-2 md:grid-cols-5">
            {KEY_FIELDS.map((f) => <label key={f.key} className="text-xs text-muted-foreground khmer-safe">{tr(f.label)}<FieldInput f={{ ...f, disabled: !edit }} value={k[f.key]} onChange={(x) => setOther({ ...other, keys: keys.map((o, m) => (m === n ? { ...o, [f.key]: x } : o)) })} /></label>)}
            {edit && <Button variant="outline" aria-label={tr("Remove")} className="justify-self-start" onClick={() => setOther({ ...other, keys: keys.filter((_, m) => m !== n) })}><Trash2 className="size-4 text-danger" /></Button>}
          </div>))}</div>
      </Section>}
      {(edit || i.remarks) && <Section title="Remarks">{edit ? <FieldInput f={{ key: "remarks", label: "Remarks", type: "textarea" }} value={other.remarks ?? i.remarks} onChange={(x) => setOther({ ...other, remarks: x })} /> : <p className="text-sm whitespace-pre-wrap">{i.remarks}</p>}</Section>}
      {edit && i.inspection_type !== "ROUTINE" && !i.acknowledged_by && <Section title="Acknowledgement of the tenant" description="Save everything first. A later change removes the acknowledgement.">
        {dirty ? <Notice tone="warning">{tr("Save your changes before the tenant signs.")}</Notice> : <div className="space-y-3">
          <label className="block max-w-xl text-xs text-muted-foreground khmer-safe">{tr("Signed by")}<Input value={signer ?? pick(i.tenant_en ?? "", i.tenant_km)} onChange={(e) => setSigner(e.target.value)} /></label>
          <SignaturePad busy={busy} onSave={(png) => acknowledge("SIGNATURE", png, "signature.png")} />
          <label className="block max-w-xl text-xs text-muted-foreground khmer-safe">{tr("Or upload the signed form")}<Input type="file" accept=".pdf,.jpg,.jpeg,.png" disabled={busy} onChange={(e) => { const f = e.target.files?.[0]; if (f) acknowledge("SIGNED_FORM", f, f.name); }} /></label>
          {out && <Button variant="outline" onClick={() => open({ title: "The tenant does not sign", note: "A witness confirms it with their name.", submitLabel: "Save", initial: { method: "ABSENT", acknowledged_on: today() }, fields: [{ key: "method", label: "Reason", type: "select", required: true, options: choices("ABSENT", "REFUSED") }, { key: "name", label: "Witness", required: true }, { key: "acknowledged_on", label: "Date", type: "date", required: true }], onSubmit: async (v) => { await apiSend("POST", `${base}/acknowledge`, v); reload(); } })}>{tr("The tenant does not sign")}</Button>}
        </div>}
      </Section>}
      {i.notes.length > 0 && <Section title="Notes after completion"><ul className="space-y-2 text-sm">{i.notes.map((n) => <li key={n.id}><span className="text-xs text-muted-foreground">{fmtDateTime(n.created_at)} · {n.author}</span><p className="whitespace-pre-wrap">{n.body}</p></li>)}</ul></Section>}
      {can("documents") && <DocumentsPanel key={i.row_version + i.items.reduce((n, x) => n + x.photos.length, 0)} entityType="INSPECTION" entityId={id} />}
      {edit && i.missing.length > 0 && !dirty && <Notice tone="warning"><b>{tr("Still to do")}</b><ul className="mt-1 list-disc pl-5">{i.missing.map((m, n) => <li key={n}>{lang === "km" ? m.message_km : m.message_en}</li>)}</ul>{out && <Button size="sm" variant="outline" className="mt-2" onClick={() => open({ title: "Leave a step out", note: "The General Manager decides.", submitLabel: "Send for approval", fields: [{ key: "step", label: "Step", type: "select", required: true, options: choices("KEYS", "READING", "ACKNOWLEDGEMENT") }, ...REASON], onSubmit: async (v) => { await apiSend("POST", `${base}/waive`, { steps: [v.step], reason: v.reason }); reload(); } })}>{tr("Leave a step out")}</Button>}</Notice>}
      {edit && <div className="sticky bottom-3 z-10 flex justify-end gap-2 rounded-xl border border-border bg-card/95 p-3 shadow-lg">
        <Button variant={dirty ? "primary" : "outline"} disabled={!dirty || busy} onClick={save}>{tr("Save")}</Button>
        <Button disabled={dirty || busy || i.missing.length > 0} onClick={() => open({ title: out ? "Complete the move-out" : inn ? "Complete the move-in" : "Complete the inspection", submitLabel: "Complete", note: out ? "The record is locked and the unit goes to maintenance or becomes free." : inn ? "The record is locked and the unit becomes Occupied." : "The record is locked.", fields: [], onSubmit: async () => { await apiSend("POST", `${base}/complete`); reload(); } })}>{tr(out ? "Complete the move-out" : inn ? "Complete the move-in" : "Complete the inspection")}</Button>
      </div>}
    </div>
  );
}
