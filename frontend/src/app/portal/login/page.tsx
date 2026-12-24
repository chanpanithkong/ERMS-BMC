"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { Notice } from "@/components/form";
import { PortalCard } from "@/components/portal-shell";
import { Button, Input } from "@/components/ui";
import { errorText } from "@/lib/api";
import { portalSend } from "@/lib/portal";

export default function PortalLogin() {
  const { tr } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [forgot, setForgot] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      if (forgot) { await portalSend("POST", "/auth/forgot", { email }); setSent(true); return; }
      await portalSend("POST", "/auth/login", { email, password });
      router.replace("/portal");
    } catch (ex) { setError(errorText(ex)); }
  };
  return <PortalCard title="Tenant portal"><form onSubmit={submit} className="space-y-3">
    <Input type="email" aria-label={tr("Email")} placeholder="Email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
    {!forgot && <Input type="password" aria-label={tr("Password")} placeholder="Password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />}
    <Notice>{error}</Notice>{sent && <Notice tone="success">{tr("If this address has an account, a link is on its way.")}</Notice>}
    <Button type="submit" className="w-full">{tr(forgot ? "Send a link" : "Sign in")}</Button>
    <button type="button" className="text-xs text-primary underline khmer-safe" onClick={() => { setForgot(!forgot); setSent(false); setError(""); }}>{tr(forgot ? "Back to Sign In" : "Forgot password?")}</button>
    <p className="text-xs text-muted-foreground khmer-safe">{tr("Accounts are opened by the rental office.")}</p>
  </form></PortalCard>;
}
