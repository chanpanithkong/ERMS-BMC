"use client";

import React, { useState } from "react";
import { Check, CheckCheck, X } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, ListCard, Notice, StatusBadge, Tabs, useDialog, useServerList } from "@/components/form";
import { Badge, Button, PageHeader } from "@/components/ui";
import { apiSend } from "@/lib/api";
import { fmtDateTime, fmtNumber } from "@/lib/format";

interface Request {
  id: string; request_type: string; title: string; status: string; reason: string | null; amount: string | null; payload: Record<string, unknown>; approver_roles: string[];
  requested_by_name: string | null; decided_by_name: string | null; created_at: string; can_decide: boolean;
  history: { action: string; username: string | null; comment: string | null; created_at: string }[];
}

export default function ApprovalsPage() {
  const { tr, ts, can } = useAuth();
  const [tab, setTab] = useState<"PENDING" | "APPROVED" | "REJECTED" | "ALL">("PENDING");
  const list = useServerList<Request>("/approvals", { status: tab });
  const [dialog, open] = useDialog();
  const [msg, setMsg] = useState("");
  const decide = (r: Request, approve: boolean) => open({
    title: approve ? "Approve request" : "Reject request", submitLabel: approve ? "Approve" : "Reject", danger: !approve, note: <b>{r.title}</b>,
    fields: [{ key: "comment", label: "Comment", type: "textarea", required: !approve }],
    onSubmit: async (v) => {
      const res = await apiSend<{ outcome?: string }>("POST", `/approvals/${r.id}/${approve ? "approve" : "reject"}`, v);
      setMsg(res.outcome === "ROUTED" ? tr("The amount is above your limit. The request moved to the next approver.") : tr("Decision saved."));
      list.reload();
    },
  });
  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title="Approvals" subtitle="Requests that need a decision before they take effect" icon={CheckCheck} />
      <Notice tone="success">{msg}</Notice>
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "PENDING", label: "Waiting" }, { key: "APPROVED", label: "Approved" }, { key: "REJECTED", label: "Rejected" }, { key: "ALL", label: "All" }]} />
      <ListCard>
        <DataTable<Request> rows={list.rows} server={list} columns={[
          { label: "Request", cell: (r) => (
            <div className="max-w-xl">
              <div className="font-medium">{r.title}</div>
              {r.reason && <div className="text-xs text-muted-foreground">{r.reason}</div>}
              {Array.isArray(r.payload.add) && <div className="mt-1 flex flex-wrap gap-1">{(r.payload.add as [string, string][]).map(([m, f]) => <Badge key={m + f} tone="amber">{`${m}.${f.replace("can_", "")}`}</Badge>)}</div>}
              {Array.isArray(r.payload.financial) && r.payload.financial.length > 0 && <div className="mt-1 text-xs text-warning">{tr("Financial permissions")}: {(r.payload.financial as string[]).join(", ")}</div>}
            </div>) },
          { label: "Type", cell: (r) => tr(r.request_type) },
          { label: "Amount", align: "right", cell: (r) => <span className="tabular-nums">{fmtNumber(r.amount, 2)}</span> },
          { label: "Requested by", cell: (r) => <div>{r.requested_by_name}<div className="text-xs text-muted-foreground tabular-nums">{fmtDateTime(r.created_at)}</div></div> },
          { label: "Status", cell: (r) => <div><StatusBadge status={r.status} />{r.status === "PENDING" && <div className="mt-1 text-xs text-muted-foreground">{tr("Waiting for")}: {r.approver_roles.join(", ")}</div>}</div> },
          { label: "History", cell: (r) => <ul className="space-y-0.5 text-xs text-muted-foreground">{r.history.map((h, i) => <li key={i}>{ts(h.action)} · {h.username} · {fmtDateTime(h.created_at)}{h.comment && ` · ${h.comment}`}</li>)}</ul> },
          { label: "Actions", align: "right", cell: (r) => r.can_decide && (
            <div className="flex justify-end gap-1">
              <Button size="sm" onClick={() => decide(r, true)}><Check className="size-3.5" /> {tr("Approve")}</Button>
              {can("approvals", "reject") && <Button size="sm" variant="outline" onClick={() => decide(r, false)}><X className="size-3.5" /> {tr("Reject")}</Button>}
            </div>) },
        ]} />
      </ListCard>
    </div>
  );
}
