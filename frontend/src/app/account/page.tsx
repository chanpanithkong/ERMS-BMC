"use client";

import React, { useState } from "react";
import { MonitorSmartphone, ShieldCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { DataTable, Details, Notice, useData, useDialog } from "@/components/form";
import { PASSWORD_HINT } from "@/components/token-password";
import { Badge, Button, PageHeader, Section, Select } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";

interface Session { id: string; created_at: string; last_seen_at: string; ip_address: string | null; user_agent: string | null; current: boolean }
interface Login { id: string; created_at: string; success: boolean; failure_reason: string | null; ip_address: string | null }

/** "Chrome · Windows" from a browser's user-agent text; the full text stays in the tooltip. */
function deviceName(ua: string | null) {
  if (!ua) return "—";
  const browser = [["Edg/", "Edge"], ["OPR/", "Opera"], ["Firefox/", "Firefox"], ["Chrome/", "Chrome"], ["Safari/", "Safari"]].find(([k]) => ua.includes(k))?.[1];
  const system = [["Android", "Android"], ["iPhone", "iPhone"], ["iPad", "iPad"], ["Windows", "Windows"], ["Mac OS", "macOS"], ["Linux", "Linux"]].find(([k]) => ua.includes(k))?.[1];
  return [browser, system].filter(Boolean).join(" · ") || ua.slice(0, 40);
}

export default function AccountPage() {
  const { user, tr, lang, setLang, pick, refreshProfile } = useAuth();
  const sessions = useData<Session[]>("/auth/sessions");
  const logins = useData<Login[]>("/auth/login-history");
  const [dialog, open] = useDialog();
  const [secret, setSecret] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  if (!user) return null;

  const password = [{ key: "password", label: "Password", type: "password" as const, required: true, wide: true }];
  const revoke = async (s: Session) => {
    setError("");
    try {
      await apiSend("DELETE", `/auth/sessions/${s.id}`);
      sessions.reload();
    } catch (e) {
      setError(errorText(e));
    }
  };

  return (
    <div className="space-y-5">
      {dialog}
      <PageHeader title="My Account" subtitle={`${pick(user.full_name_en, user.full_name_km)} · ${pick(user.role_name_en, user.role_name_km)}`} />
      {user.mfa_setup_required && <Notice tone="warning">{tr("Your role requires two-step sign-in. Turn it on below to continue.")}</Notice>}
      <Notice tone="success">{msg}</Notice>
      <Notice>{error}</Notice>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Section title="Profile" actions={
          <Button size="sm" variant="outline" onClick={() => open({
            title: "Change Password", note: PASSWORD_HINT,
            fields: [
              { key: "current_password", label: "Current password", type: "password", required: true },
              { key: "new_password", label: "New password", type: "password", required: true },
            ],
            onSubmit: async (v) => { await apiSend("POST", "/auth/change-password", v); setMsg(tr("Password changed. Other devices were signed out.")); sessions.reload(); },
          })}>{tr("Change Password")}</Button>
        }>
          <Details items={[["Username", user.username], ["E-mail", user.email], ["Phone", user.phone]]} />
          <div className="mt-4 max-w-xs text-xs font-medium text-muted-foreground khmer-safe">
            {tr("Interface Language")}
            <Select aria-label={tr("Interface Language")} value={lang} onChange={(e) => setLang(e.target.value as "en" | "km")}>
              <option value="en">English</option>
              <option value="km">ខ្មែរ</option>
            </Select>
          </div>
        </Section>
        <Section title="Two-step sign-in" description="A 6-digit code from an authenticator app, in addition to the password." actions={<ShieldCheck className="size-5 text-primary" />}>
          <div className="space-y-3">
            <Badge dot tone={user.mfa_enabled ? "emerald" : "slate"}>{user.mfa_enabled ? "On" : "Off"}</Badge>
            {secret && !user.mfa_enabled && (
              <div className="space-y-1 rounded-lg border border-border bg-muted/40 p-3 text-sm khmer-safe">
                <p>{tr("Add an account in your authenticator app with this key, then enter the code it shows.")}</p>
                <p className="font-mono text-base font-semibold tracking-wider break-all select-all">{secret.match(/.{1,4}/g)?.join(" ")}</p>
                <Button size="sm" onClick={() => open({
                  title: "Enter the code", submitLabel: "Turn on", fields: [{ key: "code", label: "Authenticator Code (6 digits)", required: true, wide: true }],
                  onSubmit: async (v) => { await apiSend("POST", "/auth/mfa/enable", v); setSecret(""); await refreshProfile(); setMsg(tr("Two-step sign-in is on.")); },
                })}>{tr("Enter the code")}</Button>
              </div>
            )}
            <div>
              {user.mfa_enabled ? (
                <Button size="sm" variant="outline" onClick={() => open({ title: "Turn off two-step sign-in", submitLabel: "Turn off", danger: true, fields: password, onSubmit: async (v) => { await apiSend("POST", "/auth/mfa/disable", v); await refreshProfile(); } })}>{tr("Turn off")}</Button>
              ) : !secret && (
                <Button size="sm" onClick={() => open({ title: "Set up two-step sign-in", submitLabel: "Continue", fields: password, onSubmit: async (v) => setSecret((await apiSend<{ secret: string }>("POST", "/auth/mfa/setup", v)).secret) })}>{tr("Set up")}</Button>
              )}
            </div>
          </div>
        </Section>
      </div>
      <Section title="Signed-in devices" actions={<MonitorSmartphone className="size-5 text-primary" />}>
        <DataTable<Session> rows={sessions.data} columns={[
          { label: "Device", cell: (s) => <span className="whitespace-nowrap" title={s.user_agent ?? ""}>{deviceName(s.user_agent)}</span> },
          { label: "IP", cell: (s) => <span className="font-mono text-xs">{s.ip_address}</span> },
          { label: "Signed in", cell: (s) => fmtDateTime(s.created_at) },
          { label: "Last activity", cell: (s) => fmtDateTime(s.last_seen_at) },
          { label: "Actions", align: "right", cell: (s) => s.current ? <Badge tone="emerald">This device</Badge> : <Button size="sm" variant="outline" onClick={() => revoke(s)}>{tr("Sign out")}</Button> },
        ]} />
      </Section>
      <Section title="Recent sign-ins">
        <DataTable<Login> rows={logins.data} size={5} columns={[
          { label: "Time", cell: (l) => fmtDateTime(l.created_at) },
          { label: "Result", cell: (l) => <Badge tone={l.success ? "emerald" : "rose"}>{l.success ? "Successful" : l.failure_reason ?? "Failed"}</Badge> },
          { label: "IP", cell: (l) => <span className="font-mono text-xs">{l.ip_address}</span> },
        ]} />
      </Section>
    </div>
  );
}
