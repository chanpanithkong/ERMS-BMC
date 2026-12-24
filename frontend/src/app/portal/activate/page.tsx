"use client";

import React, { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { Notice } from "@/components/form";
import { PortalCard } from "@/components/portal-shell";
import { TokenPassword } from "@/components/token-password";

function Activate() {
  const { tr } = useAuth();
  const [token] = useState(useSearchParams().get("token") ?? "");
  return <PortalCard title="Set password">
    {token ? <TokenPassword token={token} endpoint="/portal/auth/password" done="Your password is set. You can sign in now." /> : <Notice>{tr("Open the link from the e-mail.")}</Notice>}
    <Link href="/portal/login" className="text-xs text-primary underline khmer-safe">{tr("Back to Sign In")}</Link>
  </PortalCard>;
}

export default function PortalActivate() {
  return <Suspense fallback={null}><Activate /></Suspense>;
}
