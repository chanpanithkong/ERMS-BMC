"use client";

import React, { useState } from "react";
import { Send } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, Notice, StatusBadge, useData, useDialog } from "@/components/form";
import { Button, Section } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

interface Account { id: string; email: string; status: string; last_login_at: string | null }

/** Who may sign in to the tenant portal for this tenant. */
export function PortalAccess({ tenantId, emails }: { tenantId: string; emails: string[] }) {
  const { tr, can } = useAuth();
  const base = `/tenants/${tenantId}/portal-accounts`;
  const { data, error, reload } = useData<{ enabled: boolean; accounts: Account[] }>(base);
  const [dialog, open] = useDialog();
  const [problem, setProblem] = useState("");
  const edit = can("tenants", "update");
  const act = (a: Account, what: string) => { setProblem(""); apiSend("POST", `${base}/${a.id}/${what}`).then(reload).catch((e) => setProblem(errorText(e))); };
  return <Section title="Portal access" description="The tenant sees their own invoices, payments and repairs." actions={edit && data?.enabled && <Button size="sm" onClick={() => open({ title: "Invite to the portal", submitLabel: "Send", note: tr("The address must be one of the contacts of the tenant."),
    fields: [{ key: "email", label: "Email", type: "select", required: true, options: emails.map((e) => ({ value: e, label: e })) }], onSubmit: async (v) => { await apiSend("POST", base, v); reload(); } })}><Send className="size-3.5" /> {tr("Invite")}</Button>}>
    {dialog}<Notice>{error || problem}</Notice>{data && !data.enabled && <Notice tone="warning">{tr("The tenant portal is switched off in the settings.")}</Notice>}
    <DataTable<Account> rows={data?.accounts ?? null} columns={[{ label: "Email", cell: (a) => a.email }, { label: "Status", cell: (a) => <StatusBadge status={a.status} /> }, { label: "Last sign-in", cell: (a) => a.last_login_at && fmtDateTime(a.last_login_at) },
      { label: "Actions", align: "right", cell: (a) => edit && <span className="flex justify-end gap-1">{a.status === "INVITED" && <Button size="sm" variant="outline" onClick={() => act(a, "resend")}>{tr("Send again")}</Button>}
        <Button size="sm" variant="outline" onClick={() => act(a, a.status === "SUSPENDED" ? "resume" : "suspend")}>{tr(a.status === "SUSPENDED" ? "Unblock" : "Block")}</Button></span> }]} /></Section>;
}
