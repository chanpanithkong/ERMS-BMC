"use client";

import React, { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { Download, Pencil, Plus, Trash2, Users } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, type Field, ListCard, Notice, REASON, StatusBadge, Tabs, useData, useDialog, type Values } from "@/components/form";
import { Badge, Button, Input, Modal, PageHeader, Section } from "@/components/ui";
import { apiFetchPage, apiSend, downloadFile, errorText } from "@/lib/api";
import { fmtDateTime, fmtNumber } from "@/lib/format";

interface Grant { grant_id: string; role_id: string; code: string; name_en: string; name_km: string | null; status: string }
interface Scope { scope_type: "COMPANY" | "BRANCH" | "PROPERTY"; scope_id: string; code: string }
interface UserRow { id: string; username: string; email: string; full_name_en: string; full_name_km: string | null; phone: string | null; status: string; mfa_enabled: boolean; last_login_at: string | null; roles: Grant[]; scopes: Scope[] }
type Perm = { module: string; financial: boolean } & Record<string, boolean | string>;
interface Role { id: string; code: string; name_en: string; name_km: string | null; description: string | null; is_system: boolean; mfa_required: boolean; permissions: Perm[] }

const FLAGS = ["view", "create", "update", "delete", "approve", "reject", "process", "reverse", "cancel", "export", "manage"];
const USER_FIELDS: Field[] = [
  { key: "username", label: "Username", required: true }, { key: "email", label: "E-mail", type: "email", required: true },
  { key: "full_name_en", label: "Full Name (EN)", required: true }, { key: "full_name_km", label: "Full Name (KM)" },
  { key: "phone", label: "Phone", placeholder: "012345678" },
];

/** Roles, branch access and sessions of one user. Every change is saved at once. */
function AccessModal({ user, roles, onClose, onChange }: { user: UserRow; roles: Role[]; onClose: () => void; onChange: () => void }) {
  const { tr, pick, can, branches } = useAuth();
  const companies = useData<{ id: string; code: string; legal_name_en: string; legal_name_km: string | null }[]>(can("org") ? "/companies" : null);
  const [properties, setProperties] = useState<{ id: string; code: string; name_en: string; name_km: string | null }[]>([]);
  const sessions = useData<{ id: string }[]>(can("users", "update") ? `/users/${user.id}/sessions` : null);
  const [dialog, open] = useDialog();
  const [error, setError] = useState("");
  const [picked, setPicked] = useState(() => new Set(user.scopes.map((s) => `${s.scope_type}:${s.scope_id}`)));
  useEffect(() => {
    if (can("properties")) apiFetchPage<{ id: string; code: string; name_en: string; name_km: string | null }>("/properties?page_size=100").then((r) => setProperties(r.data)).catch(() => undefined);
  }, [can]);

  const edit = can("users", "update");
  const run = (action: () => Promise<unknown>) => { setError(""); action().then(onChange).catch((e) => setError(errorText(e))); };
  const choices = [
    ...(companies.data ?? []).map((c) => ({ key: `COMPANY:${c.id}`, group: "Company", text: `${c.code} · ${pick(c.legal_name_en, c.legal_name_km)}` })),
    ...branches.map((b) => ({ key: `BRANCH:${b.id}`, group: "Branch", text: `${b.code} · ${pick(b.name_en, b.name_km)}` })),
    ...properties.map((p) => ({ key: `PROPERTY:${p.id}`, group: "Property", text: `${p.code} · ${pick(p.name_en, p.name_km)}` })),
  ];
  const known = new Set(choices.map((c) => c.key));
  // Access the editor cannot see is listed too, so that saving never drops it silently.
  for (const s of user.scopes) if (!known.has(`${s.scope_type}:${s.scope_id}`)) choices.push({ key: `${s.scope_type}:${s.scope_id}`, group: s.scope_type, text: s.code });
  const free = roles.filter((r) => !user.roles.some((g) => g.role_id === r.id));

  return (
    <Modal open onClose={onClose} title={`${tr("Access")} · ${user.username}`} maxWidth="max-w-3xl">
      {dialog}
      <div className="space-y-6">
        <Notice>{error}</Notice>
        <div>
          <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-semibold khmer-safe">{tr("Roles")}</h3>
            {edit && free.length > 0 && <Button size="sm" onClick={() => open({
              title: "Add role", submitLabel: "Add", note: "A role with financial permissions takes effect after the General Manager or Business Owner approves it.",
              fields: [{ key: "role_id", label: "Role", type: "select", required: true, options: free.map((r) => ({ value: r.id, label: pick(r.name_en, r.name_km) })) }, { key: "reason", label: "Reason", type: "textarea" }],
              onSubmit: async (v) => { await apiSend("POST", `/users/${user.id}/roles`, v); onChange(); },
            })}><Plus className="size-3.5" /> {tr("Add role")}</Button>}
          </div>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {user.roles.map((g) => (
              <li key={g.grant_id} className="flex items-center gap-3 px-3 py-2 text-sm khmer-safe">{pick(g.name_en, g.name_km)} <StatusBadge status={g.status} />
                {edit && <Button className="ml-auto" size="sm" variant="outline" tooltip={tr("Remove")} onClick={() => open({ title: "Remove role?", danger: true, submitLabel: "Remove", fields: [], note: pick(g.name_en, g.name_km), onSubmit: async () => { await apiSend("DELETE", `/users/${user.id}/roles/${g.role_id}`); onChange(); } })}><Trash2 className="size-3.5 text-danger" /></Button>}
              </li>
            ))}
            {user.roles.length === 0 && <li className="px-3 py-3 text-sm text-muted-foreground khmer-safe">{tr("No role yet")}</li>}
          </ul>
        </div>
        <div>
          <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-semibold khmer-safe">{tr("Branch and property access")}</h3>
            {edit && <Button size="sm" onClick={() => run(() => apiSend("PUT", `/users/${user.id}/scopes`, { scopes: [...picked].map((k) => ({ scope_type: k.split(":")[0], scope_id: k.split(":")[1] })) }))}>{tr("Save access")}</Button>}
          </div>
          <div className="grid max-h-56 grid-cols-1 gap-1 overflow-y-auto rounded-lg border border-border p-3 sm:grid-cols-2">
            {choices.map((c) => (
              <label key={c.key} className="flex items-center gap-2 text-sm khmer-safe">
                <input type="checkbox" disabled={!edit} checked={picked.has(c.key)} onChange={(e) => { const next = new Set(picked); if (e.target.checked) next.add(c.key); else next.delete(c.key); setPicked(next); }} />
                <span className="text-xs text-muted-foreground">{tr(c.group)}</span> {c.text}
              </label>
            ))}
          </div>
          <p className="mt-1 text-xs text-muted-foreground khmer-safe">{tr("Company access includes all its branches; branch access includes all its properties.")}</p>
        </div>
        {edit && (
          <div className="flex items-center justify-between text-sm khmer-safe">
            <span>{tr("Active sessions")}: <b>{sessions.data?.length ?? 0}</b></span>
            <Button size="sm" variant="outline" disabled={!sessions.data?.length} onClick={() => run(async () => { await apiSend("POST", `/users/${user.id}/sessions/revoke`); sessions.reload(); })}>{tr("Sign out everywhere")}</Button>
          </div>
        )}
      </div>
    </Modal>
  );
}

function PermissionsModal({ role, onClose, onSaved }: { role: Role; onClose: () => void; onSaved: (msg: string) => void }) {
  const { tr, can, pick } = useAuth();
  const [perms, setPerms] = useState<Perm[]>(role.permissions);
  const [error, setError] = useState("");
  const edit = can("roles", "update");
  const save = async () => {
    setError("");
    try {
      const body = { permissions: perms.map(({ financial: _financial, ...p }) => p) };
      const r = await apiSend<{ applied: number; pending: string[] }>("PUT", `/roles/${role.id}/permissions`, body);
      onSaved(r.pending.length ? `${tr("Saved. Waiting for approval")}: ${r.pending.join(", ")}` : tr("Saved."));
    } catch (e) {
      setError(errorText(e));
    }
  };
  return (
    <Modal open onClose={onClose} title={`${tr("Permissions")} · ${pick(role.name_en, role.name_km)}`} maxWidth="max-w-5xl">
      <div className="space-y-3">
        <Notice>{error}</Notice>
        <div className="max-h-[60vh] overflow-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-xs text-muted-foreground khmer-safe"><th className="px-2 py-2 text-left">{tr("Module")}</th>{FLAGS.map((f) => <th key={f} className="px-1 py-2 text-center">{tr(f)}</th>)}</tr></thead>
            <tbody className="divide-y divide-border">
              {perms.map((p, i) => (
                <tr key={p.module}>
                  <td className="px-2 py-1.5 font-mono text-xs">{p.module} {p.financial && <Badge tone="gold">Financial</Badge>}</td>
                  {FLAGS.map((f) => (
                    <td key={f} className="px-1 py-1.5 text-center">
                      <input type="checkbox" aria-label={`${p.module} ${f}`} disabled={!edit} checked={Boolean(p[`can_${f}`])} onChange={(e) => setPerms(perms.map((x, j) => (j === i ? { ...x, [`can_${f}`]: e.target.checked } : x)))} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-muted-foreground khmer-safe">{tr("Removals apply at once. Financial permissions, and any you do not hold yourself, wait for approval.")}</p>
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>{tr(edit ? "Cancel" : "Close")}</Button>{edit && <Button onClick={save}>{tr("Save")}</Button>}</div>
      </div>
    </Modal>
  );
}

function UsersTab({ creating, onCreated }: { creating: boolean; onCreated: () => void }) {
  const { tr, can, pick, branches, user: me } = useAuth();
  const users = useData<UserRow[]>("/users");
  const roles = useData<Role[]>(can("roles") ? "/roles" : null);
  const [q, setQ] = useState("");
  const [accessId, setAccessId] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [dialog, open] = useDialog();
  const rows = users.data?.filter((u) => [u.username, u.email, u.full_name_en, u.full_name_km, ...u.roles.map((r) => r.name_en)].join(" ").toLowerCase().includes(q.toLowerCase())) ?? null;
  const access = users.data?.find((u) => u.id === accessId);

  useEffect(() => {
    if (!creating || !roles.data) return;
    open({
      title: "New User", submitLabel: "Create and invite", note: "The user receives an e-mail with a link to set a password.",
      fields: [...USER_FIELDS,
        { key: "preferred_lang", label: "Preferred language", type: "select", required: true, options: [{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ" }] },
        { key: "role_id", label: "Role", type: "select", options: roles.data.map((r) => ({ value: r.id, label: pick(r.name_en, r.name_km) })) },
        { key: "branch_id", label: "Branch", type: "select", options: branches.map((b) => ({ value: b.id, label: `${b.code} · ${pick(b.name_en, b.name_km)}` })) }],
      initial: { preferred_lang: "en" },
      onSubmit: async ({ role_id, branch_id, ...v }: Values) => {
        await apiSend("POST", "/users", { ...v, role_ids: role_id ? [role_id] : [], scopes: branch_id ? [{ scope_type: "BRANCH", scope_id: branch_id }] : [] });
        setMsg(tr("The user was created and invited."));
        users.reload();
      },
    });
    onCreated();
  }, [creating, roles.data, open, onCreated, branches, pick, tr, users]);

  return (
    <ListCard>
      {dialog}
      {access && <AccessModal key={access.id} user={access} roles={roles.data ?? []} onClose={() => setAccessId("")} onChange={users.reload} />}
      <div className="mb-4 space-y-3"><Notice>{error || users.error}</Notice><Notice tone="success">{msg}</Notice>
        <Input className="max-w-md" aria-label={tr("Search")} placeholder="Search name, username, e-mail or role..." value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <DataTable<UserRow> rows={rows} columns={[
        { label: "Username", sort: "username", cell: (u) => <span className="font-mono text-xs font-semibold">{u.username}</span> },
        { label: "Name", sort: "full_name_en", cell: (u) => <div><div className="font-medium">{pick(u.full_name_en, u.full_name_km)}</div><div className="text-xs text-muted-foreground">{u.email}</div></div> },
        { label: "Roles", cell: (u) => <div className="flex flex-wrap gap-1">{u.roles.map((g) => <Badge key={g.grant_id} tone={g.status === "ACTIVE" ? "indigo" : "amber"}>{pick(g.name_en, g.name_km) + (g.status === "ACTIVE" ? "" : ` (${tr("PENDING")})`)}</Badge>)}</div> },
        { label: "Access", cell: (u) => <span className="text-xs">{u.scopes.map((s) => s.code).join(", ") || "—"}</span> },
        { label: "Status", sort: "status", cell: (u) => <StatusBadge status={u.status} /> },
        { label: "Last sign-in", sort: "last_login_at", cell: (u) => <span className="text-xs tabular-nums">{fmtDateTime(u.last_login_at)}</span> },
        { label: "Actions", align: "right", cell: (u) => (
          <div className="flex justify-end gap-1">
            <Button size="sm" variant="outline" onClick={() => setAccessId(u.id)}>{tr("Access")}</Button>
            {can("users", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => open({ title: "Edit User", fields: USER_FIELDS.map((f) => (f.key === "username" ? { ...f, disabled: true } : f)), initial: u, onSubmit: async (v) => { await apiSend("PATCH", `/users/${u.id}`, v); users.reload(); } })}><Pencil className="size-3.5" /></Button>}
            {can("users", "create") && u.status === "INVITED" && <Button size="sm" variant="outline" onClick={() => { setError(""); apiSend("POST", `/users/${u.id}/invite`).then(() => setMsg(tr("Invitation sent again."))).catch((e) => setError(errorText(e))); }}>{tr("Resend invitation")}</Button>}
            {can("users", "update") && u.id !== me?.id && (() => { const off = u.status !== "INACTIVE"; return <Button size="sm" variant="outline" onClick={() => open({ title: off ? "Deactivate user" : "Reactivate user", danger: off, fields: REASON, onSubmit: async (v) => { await apiSend("POST", `/users/${u.id}/${off ? "deactivate" : "reactivate"}`, v); users.reload(); } })}>{tr(off ? "Deactivate" : "Reactivate")}</Button>; })()}
          </div>) },
      ]} />
    </ListCard>
  );
}

function RolesTab() {
  const { tr, can, pick } = useAuth();
  const roles = useData<Role[]>("/roles");
  const [editing, setEditing] = useState<Role | null>(null);
  const [msg, setMsg] = useState("");
  const [dialog, open] = useDialog();
  const names: Field[] = [{ key: "name_en", label: "Name (EN)", required: true }, { key: "name_km", label: "Name (KM)" }, { key: "description", label: "Description", type: "textarea" }];
  return (
    <Section title="Roles" actions={can("roles", "create") && <Button size="sm" onClick={() => open({ title: "New role", fields: [{ key: "code", label: "Code", required: true }, ...names], onSubmit: async (v) => { await apiSend("POST", "/roles", v); roles.reload(); } })}><Plus className="size-3.5" /> {tr("New role")}</Button>}>
      {dialog}
      {editing && <PermissionsModal role={editing} onClose={() => setEditing(null)} onSaved={(m) => { setMsg(m); setEditing(null); roles.reload(); }} />}
      <div className="mb-3 space-y-2"><Notice>{roles.error}</Notice><Notice tone="success">{msg}</Notice></div>
      <DataTable<Role> rows={roles.data} size={25} columns={[
        { label: "Role", sort: "name_en", cell: (r) => <div><div className="font-medium">{pick(r.name_en, r.name_km)}</div><div className="font-mono text-xs text-muted-foreground">{r.code}</div></div> },
        { label: "Description", cell: (r) => <span className="text-xs text-muted-foreground">{r.description}</span> },
        { label: "Two-step sign-in", cell: (r) => <Badge tone={r.mfa_required ? "emerald" : "slate"}>{r.mfa_required ? "Required" : "Optional"}</Badge> },
        { label: "Actions", align: "right", cell: (r) => <div className="flex justify-end gap-1">
          <Button size="sm" variant="outline" onClick={() => setEditing(r)}>{tr("Permissions")}</Button>
          {can("roles", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => open({ title: "Edit role", fields: [...names, { key: "mfa_required", label: "Require two-step sign-in", type: "checkbox" }], initial: r, onSubmit: async (v) => { await apiSend("PATCH", `/roles/${r.id}`, v); roles.reload(); } })}><Pencil className="size-3.5" /></Button>}
        </div> },
      ]} />
    </Section>
  );
}

interface Limit { id: string; limit_type: string; amount: string | null; target: string; target_type: string; role_id: string | null; user_id: string | null }
function LimitsTab() {
  const { tr, can, pick } = useAuth();
  const limits = useData<{ types: { code: string; label: string }[]; items: Limit[] }>("/approval-limits");
  const roles = useData<Role[]>("/roles");
  const users = useData<UserRow[]>("/users");
  const [dialog, open] = useDialog();
  const label = (code: string) => tr(limits.data?.types.find((t) => t.code === code)?.label ?? code);
  const save = (l?: Limit) => open({
    title: l ? "Edit approval limit" : "New approval limit", note: "A limit for a user replaces the limit of the role. Leave the amount empty for no limit.",
    fields: [
      { key: "limit_type", label: "Type", type: "select", required: true, disabled: !!l, options: limits.data?.types.map((t) => ({ value: t.code, label: t.label })) },
      { key: "target", label: "Role or user", type: "select", required: true, disabled: !!l, options: [...(roles.data ?? []).map((r) => ({ value: `role_id:${r.id}`, label: pick(r.name_en, r.name_km) })), ...(users.data ?? []).map((u) => ({ value: `user_id:${u.id}`, label: `@${u.username}` }))] },
      { key: "amount", label: "Limit", type: "number" },
    ],
    initial: l && { limit_type: l.limit_type, target: l.role_id ? `role_id:${l.role_id}` : `user_id:${l.user_id}`, amount: l.amount },
    onSubmit: async (v) => {
      const target: string = v.target ?? (l!.role_id ? `role_id:${l!.role_id}` : `user_id:${l!.user_id}`);
      await apiSend("PUT", "/approval-limits", { limit_type: v.limit_type ?? l!.limit_type, amount: v.amount, [target.split(":")[0]]: target.split(":")[1] });
      limits.reload();
    },
  });
  return (
    <Section title="Approval limits" description="Requests above a limit move to the next approver." actions={can("approval_limits", "update") && <Button size="sm" onClick={() => save()}><Plus className="size-3.5" /> {tr("Add")}</Button>}>
      {dialog}
      <Notice>{limits.error}</Notice>
      <DataTable<Limit> rows={limits.data?.items ?? null} size={25} columns={[
        { label: "Type", sort: "limit_type", cell: (l) => label(l.limit_type) }, { label: "Role or user", sort: "target", cell: (l) => l.target_type === "USER" ? `@${l.target}` : l.target },
        { label: "Limit", align: "right", cell: (l) => <span className="tabular-nums">{l.amount === null ? tr("No limit") : fmtNumber(l.amount, 2)}</span> },
        { label: "Actions", align: "right", cell: (l) => <div className="flex justify-end gap-1">
          {can("approval_limits", "update") && <Button size="sm" variant="outline" tooltip={tr("Edit")} onClick={() => save(l)}><Pencil className="size-3.5" /></Button>}
          {can("approval_limits", "delete") && <Button size="sm" variant="outline" tooltip={tr("Remove")} onClick={() => open({ title: "Remove limit?", danger: true, submitLabel: "Remove", fields: [], note: `${label(l.limit_type)} · ${l.target}`, onSubmit: async () => { await apiSend("DELETE", `/approval-limits/${l.id}`); limits.reload(); } })}><Trash2 className="size-3.5 text-danger" /></Button>}
        </div> },
      ]} />
    </Section>
  );
}

interface ReviewRow { id?: string; username: string; full_name: string; status: string; roles: string[]; scopes: string[]; financial: string[]; mfa: boolean; last_sign_in: string | null }
function ReviewTab() {
  const { tr, can } = useAuth();
  const review = useData<{ period: string; confirmed: boolean; rows: ReviewRow[]; history: { period: string; reviewer: string; comment: string | null; confirmed_at: string }[] }>("/access-review");
  const [dialog, open] = useDialog();
  const [error, setError] = useState("");
  const d = review.data;
  return (
    <Section title="Access review" description="Every quarter, check who has access to what and confirm it." actions={<div className="flex items-center gap-2">
      {d && <Badge tone={d.confirmed ? "emerald" : "amber"}>{`${d.period} · ${tr(d.confirmed ? "Confirmed" : "Not confirmed")}`}</Badge>}
      {can("users", "export") && <Button size="sm" variant="outline" onClick={() => { setError(""); downloadFile("/access-review/export", "access_review.xlsx").catch((e) => setError(errorText(e))); }}><Download className="size-3.5" /> Excel</Button>}
      {can("users", "approve") && d && !d.confirmed && <Button size="sm" onClick={() => open({ title: "Confirm access review", submitLabel: "Confirm", fields: [{ key: "comment", label: "Comment", type: "textarea" }], onSubmit: async (v) => { await apiSend("POST", "/access-review/confirm", v); review.reload(); } })}>{tr("Confirm")}</Button>}
    </div>}>
      {dialog}
      <Notice>{error || review.error}</Notice>
      <DataTable<ReviewRow> rows={d?.rows ?? null} size={25} columns={[
        { label: "User", sort: "username", cell: (r) => <div>{r.username}<div className="text-xs text-muted-foreground">{r.full_name}</div></div> }, { label: "Status", cell: (r) => <StatusBadge status={r.status} /> },
        { label: "Roles", cell: (r) => r.roles.join(", ") }, { label: "Access", cell: (r) => <span className="text-xs">{r.scopes.join(", ")}</span> },
        { label: "Financial permissions", cell: (r) => <span className="text-xs">{r.financial.join(", ") || "—"}</span> }, { label: "Two-step sign-in", cell: (r) => tr(r.mfa ? "On" : "Off") }, { label: "Last sign-in", cell: (r) => fmtDateTime(r.last_sign_in) },
      ]} />
      {!!d?.history.length && <ul className="mt-4 text-xs text-muted-foreground khmer-safe">{d.history.map((h) => <li key={h.period}>{h.period} · {tr("Confirmed")} · {h.reviewer} · {fmtDateTime(h.confirmed_at)} {h.comment}</li>)}</ul>}
    </Section>
  );
}

function UsersInner() {
  const { tr, can } = useAuth();
  const params = useSearchParams();
  const [tab, setTab] = useState<"users" | "roles" | "limits" | "review">("users");
  const [creating, setCreating] = useState(false);
  const created = useCallback(() => setCreating(false), []);
  useEffect(() => { if (params.get("create") === "1" && can("users", "create")) setCreating(true); }, [params, can]);
  return (
    <div className="space-y-5">
      <PageHeader title="Users & Roles" subtitle="Accounts, roles, branch access and approval limits" icon={Users} action={tab === "users" && can("users", "create") && <Button onClick={() => setCreating(true)}><Plus className="size-4" /> {tr("New User")}</Button>} />
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "users", label: "Users" }, ...(can("roles") ? [{ key: "roles" as const, label: "Roles" }] : []), ...(can("approval_limits") ? [{ key: "limits" as const, label: "Approval limits" }] : []), { key: "review", label: "Access review" }]} />
      {tab === "users" && <UsersTab creating={creating} onCreated={created} />}
      {tab === "roles" && <RolesTab />}
      {tab === "limits" && <LimitsTab />}
      {tab === "review" && <ReviewTab />}
    </div>
  );
}

export default function UsersPage() {
  return <Suspense fallback={null}><UsersInner /></Suspense>;
}
