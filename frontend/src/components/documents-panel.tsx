"use client";

import React from "react";
import { Download, Lock, LockOpen, RefreshCw, Trash2, Upload } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Button, Section } from "@/components/ui";
import { DataTable, Notice, REASON, StatusBadge, useData, useDialog, type Values } from "@/components/form";
import { apiFetch, apiSend, errorText } from "@/lib/api";
import { fmtDate, fmtDateTime } from "@/lib/format";

interface Version { id: string; version_no: number; file_name: string; size_bytes: number; scan_status: string; uploaded_by: string | null; created_at: string }
interface Doc { id: string; title: string; category_en: string; category_km: string | null; classification: string; document_date: string | null; expiry_date: string | null; current_version: number; legal_hold: boolean; versions: Version[] }
interface Category { id: string; code: string; name_en: string; name_km: string | null; classification: string; is_active: boolean }

export function DocumentsPanel({ entityType, entityId }: { entityType: "COMPANY" | "PROPERTY" | "TENANT" | "UNIT" | "AGREEMENT" | "INSPECTION" | "MAINTENANCE" | "WORK_ORDER" | "EXPENSE" | "JOURNAL" | "ASSET_BOOKING"; entityId: string }) {
  const { tr, can, pick, settings } = useAuth();
  const docs = useData<Doc[]>(`/documents?entity_type=${entityType}&entity_id=${entityId}`);
  const cats = useData<Category[]>("/documents/categories");
  const [dialog, open] = useDialog();
  const [error, setError] = React.useState("");

  const run = (action: () => Promise<unknown>) => { setError(""); action().catch((e) => setError(errorText(e))); };
  const download = (d: Doc, version: number) => run(async () => {
    const { url } = await apiSend<{ url: string }>("POST", `/documents/${d.id}/download?version=${version}`);
    window.location.assign(url); // served as an attachment, so the page stays open
  });
  const upload = async (path: string, v: Values) => {
    const form = new FormData();
    for (const [k, x] of Object.entries(v)) if (x !== null) form.append(k, x);
    await apiFetch(path, { method: "POST", body: form });
    docs.reload();
  };
  const file = { key: "file", label: "File", type: "file" as const, required: true, wide: true };
  const limit = tr("PDF, JPG, PNG, DOCX or XLSX, up to {n} MB", { n: settings?.max_upload_mb ?? 10 });
  const sensitive = (d: Doc, action: string) => d.classification !== "RESTRICTED" || can("documents_sensitive", action);

  return (
    <Section title="Documents" description="Private files. Every upload, download, replacement and deletion is logged."
      actions={can("documents", "create") && (
        <Button size="sm" onClick={() => open({
          title: "Upload document", submitLabel: "Upload", note: limit,
          fields: [
            { key: "category_id", label: "Category", type: "select", required: true, options: (cats.data ?? []).filter((c) => c.is_active && (c.classification !== "RESTRICTED" || can("documents_sensitive", "create"))).map((c) => ({ value: c.id, label: pick(c.name_en, c.name_km) })) },
            { key: "title", label: "Title", required: true },
            { key: "document_date", label: "Document date", type: "date" },
            { key: "expiry_date", label: "Expiry date", type: "date" },
            file,
          ],
          onSubmit: (v) => upload("/documents", { ...v, entity_type: entityType, entity_id: entityId }),
        })}><Upload className="size-3.5" /> {tr("Upload")}</Button>
      )}>
      {dialog}
      <Notice>{error || docs.error}</Notice>
      <DataTable<Doc> rows={docs.data} columns={[
        { label: "Title", cell: (d) => <div><div className="font-medium">{d.title}</div><div className="text-xs text-muted-foreground">{pick(d.category_en, d.category_km)}{d.legal_hold && ` · ${tr("Legal hold")}`}</div></div> },
        { label: "Classification", cell: (d) => <StatusBadge status={d.classification} /> },
        { label: "Dates", cell: (d) => <span className="text-xs tabular-nums">{fmtDate(d.document_date)}{d.expiry_date && ` → ${fmtDate(d.expiry_date)}`}</span> },
        { label: "Versions", cell: (d) => (
          <ul className="space-y-1 text-xs">
            {d.versions.map((v) => (
              <li key={v.id}><button type="button" className="cursor-pointer text-left text-primary hover:underline" onClick={() => download(d, v.version_no)}>
                <Download className="mr-1 inline size-3" />v{v.version_no} · {v.file_name}</button>
                <span className="text-muted-foreground"> · {Math.max(1, Math.round(v.size_bytes / 1024))} KB · {v.uploaded_by} · {fmtDateTime(v.created_at)}</span></li>
            ))}
          </ul>) },
        { label: "Actions", align: "right", cell: (d) => (
          <div className="flex justify-end gap-1">
            {can("documents", "update") && sensitive(d, "update") && <Button size="sm" variant="outline" tooltip={tr("Replace with a new version")} onClick={() => open({ title: "Replace with a new version", submitLabel: "Upload", note: limit, fields: [file], onSubmit: (v) => upload(`/documents/${d.id}/versions`, v) })}><RefreshCw className="size-3.5" /></Button>}
            {can("documents", "delete") && sensitive(d, "update") && <Button size="sm" variant="outline" tooltip={tr(d.legal_hold ? "Release legal hold" : "Set legal hold")} onClick={() => open({ title: d.legal_hold ? "Release legal hold" : "Set legal hold", fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/documents/${d.id}/legal-hold`, { ...v, legal_hold: !d.legal_hold }); docs.reload(); } })}>{d.legal_hold ? <LockOpen className="size-3.5" /> : <Lock className="size-3.5" />}</Button>}
            {can("documents", "delete") && sensitive(d, "delete") && !d.legal_hold && <Button size="sm" variant="outline" tooltip={tr("Delete document")} onClick={() => open({ title: "Delete document", danger: true, submitLabel: "Delete", fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/documents/${d.id}/delete`, v); docs.reload(); } })}><Trash2 className="size-3.5 text-danger" /></Button>}
          </div>) },
      ]} />
    </Section>
  );
}
