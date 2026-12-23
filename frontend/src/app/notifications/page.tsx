"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { CheckCheck } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { apiFetch } from "@/lib/api";
import { fmtDateTime } from "@/lib/format";
import { Badge, Button, Card, PageHeader } from "@/components/ui";

interface Item {
  id: string;
  severity: "CRITICAL" | "WARNING" | "INFO";
  title: string;
  message: string;
  href?: string;
  is_read: boolean;
  created_at: string;
}

const TONE = { CRITICAL: "rose", WARNING: "amber", INFO: "blue" } as const;

export default function NotificationsPage() {
  const { tr, t } = useAuth();
  const [items, setItems] = useState<Item[]>([]);
  const load = useCallback(async () => {
    const d = await apiFetch<{ items: Item[] }>("/notifications");
    setItems(d.items);
  }, []);
  useEffect(() => {
    load().catch(() => undefined);
  }, [load]);

  return (
    <div className="space-y-5">
      <PageHeader
        title={tr("Notifications")}
        subtitle={tr("System alerts, approvals and reminders")}
        action={
          <Button variant="outline" onClick={async () => { await apiFetch("/notifications/read-all", { method: "POST" }); await load(); }}>
            <CheckCheck className="h-4 w-4" /> {tr("Mark all read")}
          </Button>
        }
      />
      <Card className="divide-y divide-border">
        {items.map((n) => (
          <div key={n.id} className={`flex items-start justify-between gap-4 p-4 ${n.is_read ? "opacity-60" : ""}`}>
            <div>
              <div className="flex items-center gap-2">
                <Badge tone={TONE[n.severity]} dot>{n.severity}</Badge>
                <span className="font-medium">{n.title}</span>
              </div>
              <p className="mt-1 text-sm text-muted-foreground">{n.message}</p>
              <p className="mt-1 text-xs text-muted-foreground">{fmtDateTime(n.created_at)}</p>
            </div>
            <div className="flex shrink-0 gap-2">
              {n.href && <Link className="text-sm text-primary underline" href={n.href}>{tr("Open")}</Link>}
              {!n.is_read && (
                <Button size="sm" variant="ghost" onClick={async () => { await apiFetch(`/notifications/${n.id}/read`, { method: "POST" }); await load(); }}>
                  {tr("Mark read")}
                </Button>
              )}
            </div>
          </div>
        ))}
        {items.length === 0 && <div className="p-8 text-center text-sm text-muted-foreground">{t.common.empty}</div>}
      </Card>
    </div>
  );
}
