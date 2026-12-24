"use client";

import React, { useState } from "react";
import { useAuth } from "@/components/auth-provider";
import { Details, FieldInput, Notice } from "@/components/form";
import { usePortalMe } from "@/components/portal-shell";
import { Section } from "@/components/ui";
import { errorText } from "@/lib/api";
import { portalSend } from "@/lib/portal";

export default function PortalSettings() {
  const { tr } = useAuth();
  const { me, reload } = usePortalMe();
  const [error, setError] = useState("");
  const change = (v: object) => portalSend("PATCH", "/me", v).then(reload).catch((e) => setError(errorText(e)));
  return <Section title="Settings"><Notice>{error}</Notice><div className="space-y-4">
    <Details items={[["Email", me.email]]} />
    <label className="block max-w-xs text-xs font-medium text-muted-foreground khmer-safe">{tr("Language of messages and documents")}<FieldInput f={{ key: "l", label: "Language of messages and documents", type: "select", required: true, options: [{ value: "en", label: "English" }, { value: "km", label: "ខ្មែរ" }] }} value={me.language} onChange={(language) => change({ language })} /></label>
    <label className="flex items-start gap-2 text-sm khmer-safe"><input type="checkbox" className="mt-1" checked={me.essential_only} onChange={(e) => change({ essential_only: e.target.checked })} /><span>{tr("Only necessary messages")}<span className="block text-xs text-muted-foreground">{tr("Overdue invoices, deposits, inspections and move-out are always sent.")}</span></span></label>
    <p className="text-xs text-muted-foreground khmer-safe">{tr("To change your contact details, ask the rental office.")}</p>
  </div></Section>;
}
