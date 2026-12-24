"use client";

import React, { createContext, useContext, useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Bell, Home, LogOut, ReceiptText, Settings, Wallet, Wrench } from "lucide-react";
import { useAuth } from "@/components/auth-provider";
import { Notice } from "@/components/form";
import { Badge, Button, Card, cn } from "@/components/ui";
import { portalSend, type PortalMe, usePortal } from "@/lib/portal";

const LINKS = [
  { href: "/portal", label: "Home", icon: Home }, { href: "/portal/invoices", label: "Invoices", icon: ReceiptText }, { href: "/portal/payments", label: "Payments", icon: Wallet },
  { href: "/portal/requests", label: "Repairs", icon: Wrench }, { href: "/portal/messages", label: "Messages", icon: Bell }, { href: "/portal/settings", label: "Settings", icon: Settings },
];
const Ctx = createContext<{ me: PortalMe; reload: () => Promise<void> } | null>(null);
export function usePortalMe() {
  const c = useContext(Ctx);
  if (!c) throw new Error("usePortalMe must be used inside PortalShell");
  return c;
}

export function LanguageSwitch() {
  const { lang, setLang } = useAuth();
  return <div className="flex gap-1">{(["en", "km"] as const).map((l) => <Button key={l} size="sm" variant={lang === l ? "primary" : "outline"} onClick={() => setLang(l)}>{l === "en" ? "English" : "ខ្មែរ"}</Button>)}</div>;
}

export function PortalCard({ title, children }: { title: string; children: React.ReactNode }) {
  const { tr } = useAuth();
  return <div className="flex min-h-screen items-center justify-center bg-background p-4"><Card className="w-full max-w-md space-y-5 p-6">
    <div className="flex items-start justify-between gap-3"><h1 className="text-lg font-semibold khmer-safe">{tr(title)}</h1><LanguageSwitch /></div>{children}
  </Card></div>;
}

export function PortalShell({ children }: { children: React.ReactNode }) {
  const { t, tr, pick } = useAuth();
  const path = usePathname();
  const router = useRouter();
  const { data: me, error, reload } = usePortal<PortalMe>("/me");
  useEffect(() => { void reload(); }, [path, reload]); // the balance and unread count change on other pages
  useEffect(() => {
    const out = () => router.replace("/portal/login");
    window.addEventListener("portal:signed-out", out);
    return () => window.removeEventListener("portal:signed-out", out);
  }, [router]);
  if (!me) return <div className="mx-auto max-w-md p-6 text-center text-sm text-muted-foreground khmer-safe">{error ? <Notice>{error}</Notice> : t.common.loading}</div>;
  const leave = () => portalSend("POST", "/auth/logout").catch(() => undefined).then(() => router.replace("/portal/login"));
  return <Ctx.Provider value={{ me, reload }}><div className="min-h-screen bg-background">
    <header className="border-b border-border bg-card"><div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 p-4">
      <div><div className="font-semibold khmer-safe">{pick(me.company_en, me.company_km)}</div><div className="text-xs text-muted-foreground khmer-safe">{pick(me.name_en, me.name_km)} · {me.tenant_code}</div></div>
      <div className="flex items-center gap-2"><LanguageSwitch /><Button size="sm" variant="outline" onClick={leave}><LogOut className="size-3.5" /> {tr("Sign out")}</Button></div>
    </div><nav aria-label={tr("Tenant portal")} className="mx-auto flex max-w-5xl gap-1 overflow-x-auto px-2">
      {LINKS.map(({ href, label, icon: Icon }) => <Link key={href} href={href} aria-current={path === href ? "page" : undefined} className={cn("flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2.5 text-sm khmer-safe", path === href ? "border-primary font-medium text-foreground" : "border-transparent text-muted-foreground hover:text-foreground")}>
        <Icon className="size-4" /> {tr(label)}{href === "/portal/messages" && me.unread > 0 && <Badge tone="rose">{String(me.unread)}</Badge>}</Link>)}
    </nav></header>
    <main className="mx-auto max-w-5xl space-y-5 p-4">{children}</main>
  </div></Ctx.Provider>;
}
