"use client";

import React, { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { Notice } from "@/components/form";
import { PublicCard, TokenPassword } from "@/components/token-password";
import { Button, Input } from "@/components/ui";
import { apiSend, errorText } from "@/lib/api";

function Reset() {
  const { tr } = useAuth();
  const params = useSearchParams();
  const [token] = useState(params.get("token") ?? "");
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const request = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await apiSend("POST", "/auth/password-reset", { email });
      setSent(true);
    } catch (ex) {
      setError(errorText(ex));
    }
  };
  return (
    <PublicCard title="Reset Password">
      {token ? <TokenPassword token={token} endpoint="/auth/password-reset/confirm" done="Password has been reset successfully." />
        : sent ? <Notice tone="success">{tr("If the address belongs to an account, a reset link was sent.")}</Notice>
        : (
          <form onSubmit={request} className="space-y-3">
            <Input type="email" aria-label={tr("E-mail")} placeholder="E-mail" value={email} onChange={(e) => setEmail(e.target.value)} required />
            <Notice>{error}</Notice>
            <Button type="submit" className="w-full">{tr("Send reset link")}</Button>
          </form>
        )}
    </PublicCard>
  );
}

export default function ResetPasswordPage() {
  return <Suspense fallback={null}><Reset /></Suspense>;
}
