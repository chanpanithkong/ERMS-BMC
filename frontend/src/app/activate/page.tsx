"use client";

import React, { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { Notice } from "@/components/form";
import { PublicCard, TokenPassword } from "@/components/token-password";

function Activate() {
  const { tr } = useAuth();
  const params = useSearchParams();
  const [token] = useState(params.get("token") ?? "");
  return (
    <PublicCard title="Activate your account">
      {token ? <TokenPassword token={token} endpoint="/auth/activate" done="Your account is active. You can sign in now." />
        : <Notice>{tr("Open the link from your invitation e-mail to activate your account.")}</Notice>}
    </PublicCard>
  );
}

export default function ActivatePage() {
  return <Suspense fallback={null}><Activate /></Suspense>;
}
