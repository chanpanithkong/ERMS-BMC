"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { DoorOpen, Download, Plus, Upload } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, FilterBar, FormModal, ListCard, Notice, useServerList } from "@/components/form";
import { type Unit, unitBody, useUnitColumns, useUnitFields } from "@/components/unit-fields";
import { Button, Input, Modal, PageHeader, Select } from "@/components/ui";
import { apiFetch, apiSend, downloadFile, errorText } from "@/lib/api";

interface Checked { rows: { id?: string; row: number; code: string; property_code: string; unit_type_code: string; size: string; base_price: string; errors: string[] }[]; valid: number; invalid: number; imported: number }

function ImportDialog({ onClose, onDone }: { onClose: () => void; onDone: (n: number) => void }) {
  const { tr } = useAuth();
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<Checked | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (commit: boolean) => {
    if (!file) return;
    setBusy(true);
    setError("");
    try {
      const body = new FormData();
      body.append("file", file);
      const r = await apiFetch<Checked>(`/units/import?commit=${commit}`, { method: "POST", body });
      if (r.imported) onDone(r.imported); else setResult(r);
    } catch (e) {
      setError(errorText(e));
    }
    setBusy(false);
  };
  return (
    <Modal open onClose={onClose} title="Import units" maxWidth="max-w-4xl">
      <div className="space-y-4">
        <p className="text-sm text-muted-foreground khmer-safe">{tr("Use the template. The file is checked first; units are saved only when every row is correct.")}</p>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="outline" onClick={() => downloadFile("/units/import-template", "units-import.csv").catch((e) => setError(errorText(e)))}><Download className="size-4" /> {tr("Template")}</Button>
          <Input type="file" accept=".csv,.xlsx" aria-label={tr("File")} className="max-w-xs" onChange={(e) => { setFile(e.target.files?.[0] ?? null); setResult(null); }} />
          <Button type="button" disabled={!file || busy} onClick={() => send(false)}>{tr("Check file")}</Button>
        </div>
        <Notice>{error}</Notice>
        {result && <>
          <Notice tone={result.invalid ? "warning" : "success"}>{tr("{ok} rows are correct, {bad} have problems.", { ok: result.valid, bad: result.invalid })}</Notice>
          <DataTable rows={result.rows} columns={[
            { label: "Row", cell: (r) => r.row }, { label: "Code", cell: (r) => r.code }, { label: "Property", cell: (r) => r.property_code }, { label: "Unit type", cell: (r) => r.unit_type_code },
            { label: "Size", cell: (r) => r.size }, { label: "Base price", cell: (r) => r.base_price }, { label: "Problems", cell: (r) => r.errors.length ? <span className="text-danger">{r.errors.join("; ")}</span> : tr("OK") },
          ]} />
          <div className="flex justify-end"><Button type="button" disabled={busy || result.invalid > 0} onClick={() => send(true)}>{tr("Import {n} units", { n: result.valid })}</Button></div>
        </>}
      </div>
    </Modal>
  );
}


function Units() {
  const { tr, can, pick, activeBranchId } = useAuth();
  const router = useRouter();
  const params = useSearchParams();
  const [f, setF] = useState<Record<string, string>>({ q: params.get("q") ?? "", status: params.get("status") ?? "" });
  const [attr, setAttr] = useState({ key: "", op: "=", value: "" });
  const [dialog, setDialog] = useState<"" | "create" | "import">("");
  const [msg, setMsg] = useState("");
  const fields = useUnitFields();
  const columns = useUnitColumns();
  useEffect(() => { if (params.get("create") === "1") setDialog("create"); }, [params]);
  const attributes = fields.types.find((t) => t.id === f.unit_type_id)?.attributes ?? [];
  const ready = !f.available_to || f.available_from; // the API needs the first day too
  const list = useServerList<Unit>("/units", { ...f, available_to: ready ? f.available_to : "", attr: attr.key && attr.value ? `${attr.key}${attr.op}${attr.value}` : "", branch_id: activeBranchId });
  const input = (key: string, props: React.ComponentProps<"input">) => <Input {...props} aria-label={tr(props["aria-label"] ?? props.placeholder ?? "")} value={f[key] ?? ""} onChange={(e) => setF({ ...f, [key]: e.target.value })} />;
  const select = (key: string, all: string, options: { value: string; label: string }[]) => (
    <Select aria-label={tr(all)} value={f[key] ?? ""} onChange={(e) => { setF({ ...f, [key]: e.target.value }); if (key === "unit_type_id") setAttr({ key: "", op: "=", value: "" }); }}>
      <option value="">{tr(all)}</option>{options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
    </Select>
  );
  const chosen = attributes.find((a) => a.key === attr.key);
  return (
    <div className="space-y-5">
      <PageHeader title="Units" subtitle="Rentable units, their prices and availability" icon={DoorOpen} action={can("units", "create") && <>
        <Button variant="outline" onClick={() => setDialog("import")}><Upload className="size-4" /> {tr("Import")}</Button>
        <Button onClick={() => setDialog("create")}><Plus className="size-4" /> {tr("New Unit")}</Button>
      </>} />
      <Notice tone="success">{msg}</Notice>
      <ListCard>
        <FilterBar>
          {input("q", { placeholder: "Search unit or property..." })}
          {select("property_id", "All properties", fields.properties.map((p) => ({ value: p.id, label: `${p.code} · ${pick(p.name_en, p.name_km)}` })))}
          {select("unit_type_id", "All types", fields.types.map((t) => ({ value: t.id, label: pick(t.name_en, t.name_km) })))}
          {select("status", "All statuses", ["AVAILABLE", "RESERVED", "OCCUPIED", "UNDER_MAINTENANCE", "UNAVAILABLE", "RETIRED"].map((s) => ({ value: s, label: s })))}
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Free from")}{input("available_from", { type: "date", "aria-label": "Free from" })}</label>
          <label className="text-xs text-muted-foreground khmer-safe">{tr("Free until")}{input("available_to", { type: "date", "aria-label": "Free until", min: f.available_from })}</label>
          <div className="grid grid-cols-2 gap-2 self-end">{input("min_price", { placeholder: "Lowest price", inputMode: "decimal" })}{input("max_price", { placeholder: "Highest price", inputMode: "decimal" })}</div>
          <div className="grid grid-cols-2 gap-2 self-end">{input("min_size", { placeholder: "Smallest size", inputMode: "decimal" })}{input("max_size", { placeholder: "Largest size", inputMode: "decimal" })}</div>
          {attributes.length > 0 && <>
            <Select aria-label={tr("Attribute")} value={attr.key} onChange={(e) => setAttr({ key: e.target.value, op: attributes.find((a) => a.key === e.target.value)?.data_type === "NUMBER" ? ">=" : "=", value: "" })}>
              <option value="">Any attribute</option>{attributes.map((a) => <option key={a.key} value={a.key}>{pick(a.name_en, a.name_km)}</option>)}
            </Select>
            {chosen && (chosen.data_type === "NUMBER" || chosen.data_type === "TEXT"
              ? <Input aria-label={tr("Value")} placeholder={chosen.data_type === "NUMBER" ? "At least" : "Value"} value={attr.value} onChange={(e) => setAttr({ ...attr, value: e.target.value.replace(chosen.data_type === "NUMBER" ? /[^0-9.]/g : /$^/, "") })} />
              : <Select aria-label={tr("Value")} value={attr.value} onChange={(e) => setAttr({ ...attr, value: e.target.value })}><option value="">—</option>{(chosen.data_type === "BOOLEAN" ? [["true", tr("Yes")], ["false", tr("No")]] : chosen.options.map((o) => [o, o])).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>)}
          </>}
        </FilterBar>
        <DataTable<Unit> rows={list.rows} server={list} onRow={(u) => router.push(`/units/${u.id}`)} columns={columns} />
      </ListCard>
      <FormModal open={dialog === "create"} onClose={() => setDialog("")} title="New Unit" maxWidth="max-w-3xl" fields={fields.create} note="A new unit is Unavailable until you release it for letting."
        initial={{ size_unit: "SQM", furnishing: "UNFURNISHED", price_period: "MONTHLY", currency: "USD", default_deposit: "0", property_id: params.get("property") }}
        onSubmit={async (v) => router.push(`/units/${(await apiSend<Unit>("POST", "/units", unitBody(v))).id}`)} />
      {dialog === "import" && <ImportDialog onClose={() => setDialog("")} onDone={(n) => { setDialog(""); setMsg(tr("{n} units imported. Release each one when it is ready to let.", { n })); list.reload(); }} />}
    </div>
  );
}

export default function UnitsPage() {
  return <Suspense fallback={null}><Units /></Suspense>;
}
