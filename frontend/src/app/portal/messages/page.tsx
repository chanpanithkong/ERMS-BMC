"use client";

import React from "react";
import Link from "next/link";
import { useAuth } from "@/components/auth-provider";
import { Notice } from "@/components/form";
import { usePortalMe } from "@/components/portal-shell";
import { Button, cn, Section } from "@/components/ui";
import { fmtDateTime } from "@/lib/format";
import { portalSend, usePortal } from "@/lib/portal";

interface Message { id: string; subject: string; body: string; href: string | null; created_at: string; is_read: boolean }

export default function PortalMessages() {
  const { tr } = useAuth();
  const { me, reload: refresh } = usePortalMe();
  const { data, error, reload } = usePortal<Message[]>("/messages");
  const read = async () => { await portalSend("POST", "/messages/read"); await Promise.all([reload(), refresh()]); };
  return <Section title="Messages" actions={me.unread > 0 && <Button size="sm" variant="outline" onClick={read}>{tr("Mark all read")}</Button>}><Notice>{error}</Notice>
    <div className="divide-y divide-border">{data?.map((m) => <article key={m.id} className={cn("space-y-1 py-3", m.is_read && "opacity-70")}><h3 className={cn("text-sm khmer-safe", !m.is_read && "font-semibold")}>{m.subject}</h3>
      <p className="whitespace-pre-line text-sm text-muted-foreground khmer-safe">{m.body}</p><div className="flex gap-3 text-xs text-muted-foreground">{fmtDateTime(m.created_at)}{m.href && m.href !== "/portal" && <Link className="text-primary underline" href={m.href}>{tr("Open")}</Link>}</div></article>)}
      {data?.length === 0 && <p className="py-6 text-center text-sm text-muted-foreground khmer-safe">{tr("No messages yet")}</p>}</div>
  </Section>;
}
