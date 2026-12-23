"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, CheckCircle2, KeyRound } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Notice } from "@/components/form";
import { Button, Card, Input } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";

export const PASSWORD_HINT = "At least 12 characters with upper and lower case letters, a digit and a symbol.";

export function PublicCard({ title, children }: { title: string; children: React.ReactNode }) {
  const { tr } = useAuth();
  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-md space-y-5 p-6">
        <div className="flex items-center gap-2.5">
          <div className="grid size-9 place-items-center rounded-lg bg-primary/10 text-primary"><KeyRound className="size-4" /></div>
          <div>
            <h1 className="text-lg font-semibold khmer-safe">{tr(title)}</h1>
            <p className="text-xs text-muted-foreground khmer-safe">{tr("Rental Management System")}</p>
          </div>
        </div>
        {children}
        <div className="border-t border-border pt-3 text-xs">
          <Link href="/login" className="inline-flex items-center gap-1.5 text-muted-foreground hover:text-foreground khmer-safe"><ArrowLeft className="size-3.5" /> {tr("Back to Sign In")}</Link>
        </div>
      </Card>
    </div>
  );
}

/** Sets a password with the single-use link from an e-mail. */
export function TokenPassword({ token, endpoint, done }: { token: string; endpoint: string; done: string }) {
  const { tr } = useAuth();
  const [pw, setPw] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [ok, setOk] = useState(false);
  // Keep the token out of the browser history once it is in memory.
  useEffect(() => { if (token) window.history.replaceState(null, "", window.location.pathname); }, [token]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (pw !== again) return setError(tr("The passwords do not match."));
    setError("");
    try {
      await apiSend("POST", endpoint, { token, new_password: pw });
      setOk(true);
    } catch (ex) {
      setError(errorText(ex));
    }
  };
  if (ok) return <div className="space-y-3 py-2 text-center"><CheckCircle2 className="mx-auto size-10 text-success" /><p className="text-sm font-medium khmer-safe">{tr(done)}</p></div>;
  return (
    <form onSubmit={submit} className="space-y-3">
      <Input type="password" aria-label={tr("New password")} autoComplete="new-password" placeholder="New password" value={pw} onChange={(e) => setPw(e.target.value)} required />
      <Input type="password" aria-label={tr("Repeat password")} autoComplete="new-password" placeholder="Repeat password" value={again} onChange={(e) => setAgain(e.target.value)} required />
      <p className="text-xs text-muted-foreground khmer-safe">{tr(PASSWORD_HINT)}</p>
      <Notice>{error}</Notice>
      <Button type="submit" className="w-full">{tr("Set password")}</Button>
    </form>
  );
}
