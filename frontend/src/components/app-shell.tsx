"use client";

import React, { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Building2,
  Check,
  PanelLeft,
  ChevronDown,
  ChevronRight,
  Search,
  Plus,
  Bell,
  LogOut,
  Sun,
  Moon,
  Maximize2,
  Minimize2,
  ArrowRight,
  Coins,
  UserCheck,
} from "lucide-react";
import { NAV_GROUPS, QUICK_ACTIONS, SEARCH_FALLBACK_ROUTE, SEARCH_PREFIX_ROUTES } from "@/lib/nav";
import { isPublic, type BranchOption, useAuth } from "@/components/auth-provider";
import { apiFetch, apiSend } from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { cn, Modal, Tooltip } from "@/components/ui";

const CONTROL = "h-10 rounded-full border border-border bg-card shadow-[0_1px_2px_0_rgb(0_0_0/0.04)]";

const ACCENTS: Record<string, string> = {
  emerald: "oklch(0.47 0.095 168)",
  blue: "oklch(0.5 0.16 255)",
  violet: "oklch(0.5 0.18 295)",
  amber: "oklch(0.55 0.13 60)",
  rose: "oklch(0.52 0.17 12)",
  slate: "oklch(0.42 0.04 255)",
};

const TEXT_SIZES = [
  { id: "sm", label: "Small" },
  { id: "md", label: "Default" },
  { id: "lg", label: "Large" },
  { id: "xl", label: "Extra large" },
] as const;

const textListeners = new Set<() => void>();
const subscribeText = (fn: () => void) => {
  textListeners.add(fn);
  return () => {
    textListeners.delete(fn);
  };
};
const readText = () => (typeof document !== "undefined" ? document.documentElement.getAttribute("data-text") ?? "md" : "md");
const subscribeFullscreen = (fn: () => void) => {
  document.addEventListener("fullscreenchange", fn);
  return () => document.removeEventListener("fullscreenchange", fn);
};
const noopSubscribe = () => () => {};

function savePref(k: string, v: string) {
  try {
    localStorage.setItem(k, v);
  } catch {
    // ignore
  }
}
function loadPref(k: string): string | null {
  try {
    return localStorage.getItem(k);
  } catch {
    return null;
  }
}

function setAppearance(k: "theme" | "accent" | "text", v: string) {
  const el = document.documentElement;
  if ((k === "accent" && v === "emerald") || (k === "text" && v === "md")) {
    el.removeAttribute(`data-${k}`);
  } else {
    el.setAttribute(`data-${k}`, v);
  }
  savePref(`app.${k}`, v);
  textListeners.forEach((fn) => fn());
}

function DisplaySettings({ tr }: { tr: (s: string) => string }) {
  const size = useSyncExternalStore(subscribeText, readText, () => "md");
  const full = useSyncExternalStore(subscribeFullscreen, () => !!document.fullscreenElement, () => false);
  const fsSupported = useSyncExternalStore(noopSubscribe, () => !!document.fullscreenEnabled, () => false);
  const [theme, setTheme] = useState(() => loadPref("app.theme") ?? "light");
  const [accent, setAccent] = useState(() => loadPref("app.accent") ?? "emerald");

  const seg = "flex rounded-lg border border-border bg-muted/40 p-0.5";
  const opt = (on: boolean) =>
    cn(
      "flex h-6 cursor-pointer items-center gap-1 rounded-md px-2 text-xs font-medium transition-colors",
      on ? "bg-card text-foreground shadow-sm ring-1 ring-border" : "text-muted-foreground hover:text-foreground"
    );

  return (
    <div className="space-y-2 px-3.5 py-2.5">
      <p className="text-[10.5px] font-semibold tracking-wider text-muted-foreground uppercase">{tr("Display")}</p>
      <div className="flex items-center justify-between gap-3">
        <span className="text-[13px] text-muted-foreground">{tr("Theme")}</span>
        <div className={seg}>
          {([
            ["light", "Light", Sun],
            ["dark", "Dark", Moon],
          ] as const).map(([v, l, I]) => (
            <Tooltip key={v} content={tr(`Use ${l} theme`)} side="top">
              <button
                type="button"
                aria-pressed={theme === v}
                className={opt(theme === v)}
                onClick={() => {
                  setAppearance("theme", v);
                  setTheme(v);
                }}
              >
                <I className="size-3.5" />
                {tr(l)}
              </button>
            </Tooltip>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-3">
        <span className="text-[13px] text-muted-foreground">{tr("Accent")}</span>
        <div className="flex gap-1.5">
          {Object.entries(ACCENTS).map(([v, c]) => (
            <Tooltip key={v} content={tr(`${v.charAt(0).toUpperCase() + v.slice(1)} accent`)} side="top">
              <button
                type="button"
                aria-label={`${v} accent`}
                onClick={() => {
                  setAppearance("accent", v);
                  setAccent(v);
                }}
                className={cn(
                  "size-4 cursor-pointer rounded-full ring-offset-2 ring-offset-popover transition-shadow",
                  accent === v && "ring-2 ring-foreground/60"
                )}
                style={{ background: c }}
              />
            </Tooltip>
          ))}
        </div>
      </div>
      <div className="flex items-center justify-between gap-3">
        <span className="text-[13px] text-muted-foreground">{tr("Text size")}</span>
        <div className={seg}>
          {TEXT_SIZES.map((t2) => (
            <Tooltip key={t2.id} content={tr(t2.label)} side="top">
              <button
                type="button"
                aria-pressed={size === t2.id}
                aria-label={tr(t2.label)}
                className={opt(size === t2.id)}
                onClick={() => setAppearance("text", t2.id)}
              >
                <span style={{ fontSize: { sm: 11, md: 12.5, lg: 14, xl: 15.5 }[t2.id] }}>A</span>
              </button>
            </Tooltip>
          ))}
        </div>
      </div>
      {fsSupported && (
        <div className="flex items-center justify-between gap-3">
          <span className="text-[13px] text-muted-foreground">{tr("Full screen")}</span>
          <Tooltip content={full ? tr("Exit fullscreen") : tr("Enter fullscreen")} side="top">
            <button
              type="button"
              className={cn(opt(full), "border border-border")}
              onClick={() =>
                void (full ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => undefined)
              }
            >
              {full ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}
              {full ? tr("Exit") : tr("Enter")}
            </button>
          </Tooltip>
        </div>
      )}
    </div>
  );
}

interface AlertItem {
  id: string;
  severity: "CRITICAL" | "WARNING" | "INFO";
  title: string;
  subtitle: string;
  href: string;
}

function useDismissPopover(open: boolean, onClose: () => void) {
  const ref = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!open) return;
    const onMouseDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("mousedown", onMouseDown);
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("mousedown", onMouseDown);
      window.removeEventListener("keydown", onKeyDown);
    };
  }, [open, onClose]);
  return ref;
}

function NotificationsDropdown({
  tr,
  can,
}: {
  tr: (s: string) => string;
  can: (module: string, action?: string) => boolean;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [readIds, setReadIds] = useState<Record<string, boolean>>({});
  const containerRef = useDismissPopover(open, React.useCallback(() => setOpen(false), []));

  const loadAlerts = React.useCallback(async () => {
    const collected: AlertItem[] = [];
    try {
      const persisted = await apiFetch<{ items: { id: string; severity: "CRITICAL" | "WARNING" | "INFO"; title: string; message: string; href: string; is_read: boolean }[] }>(
        "/notifications?unread_only=true"
      );
      for (const n of persisted.items.slice(0, 20)) {
        collected.push({
          id: n.id,
          severity: n.severity,
          title: n.title,
          subtitle: n.message,
          href: n.href || "/notifications",
        });
      }
    } catch {
      // ignore non-critical alert fetch failures
    }
    setAlerts(collected);
  }, [can, tr]);

  useEffect(() => {
    loadAlerts();
  }, [loadAlerts, pathname]);

  const unreadCount = alerts.filter((a) => !readIds[a.id]).length;
  const markAllRead = () => {
    const next: Record<string, boolean> = {};
    for (const a of alerts) next[a.id] = true;
    setReadIds(next);
    void apiSend("POST", "/notifications/read-all").catch(() => undefined);
  };

  const dotTone: Record<AlertItem["severity"], string> = {
    CRITICAL: "bg-danger",
    WARNING: "bg-warning",
    INFO: "bg-primary",
  };

  return (
    <div className="relative" ref={containerRef}>
      <Tooltip
        content={unreadCount > 0 ? `${unreadCount} ${tr("unread notifications")}` : tr("Notifications")}
        side="bottom"
      >
        <button
          type="button"
          onClick={() => {
            const next = !open;
            setOpen(next);
            if (next) loadAlerts();
          }}
          aria-label={tr("Notifications")}
          className={cn(
            CONTROL,
            "relative grid size-10 shrink-0 cursor-pointer place-items-center text-muted-foreground transition-colors hover:bg-accent hover:text-foreground",
            open && "bg-accent text-foreground"
          )}
        >
          <Bell className="size-[18px]" />
          {unreadCount > 0 && (
            <span className="absolute -top-1 -right-1 grid h-5 min-w-5 place-items-center rounded-full bg-danger px-1 text-[10px] leading-none font-bold text-white ring-2 ring-background">
              {unreadCount > 99 ? "99+" : unreadCount}
            </span>
          )}
        </button>
      </Tooltip>

      {open && (
        <div
          className="absolute right-0 z-50 mt-2 w-80 overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-xl"
        >
          <div className="flex items-center justify-between border-b border-border px-3.5 py-2.5">
            <p className="text-sm font-semibold khmer-safe">
              {tr("Notifications")}
              {unreadCount > 0 && (
                <span className="ml-1.5 rounded-full bg-danger-soft px-1.5 py-px text-[11px] font-semibold text-danger">
                  {unreadCount}
                </span>
              )}
            </p>
            {unreadCount > 0 && (
              <button
                type="button"
                onClick={markAllRead}
                className="cursor-pointer text-xs font-medium text-primary hover:underline khmer-safe"
              >
                {tr("Mark all read")}
              </button>
            )}
          </div>

          <div className="max-h-80 overflow-y-auto divide-y divide-border">
            {alerts.length === 0 ? (
              <p className="px-3.5 py-8 text-center text-sm text-muted-foreground khmer-safe">
                {tr("You are all caught up.")}
              </p>
            ) : (
              alerts.map((a) => {
                const isRead = !!readIds[a.id];
                return (
                  <button
                    key={a.id}
                    type="button"
                    onClick={() => {
                      setReadIds((prev) => ({ ...prev, [a.id]: true }));
                      void apiSend("POST", `/notifications/${a.id}/read`).catch(() => undefined);
                      setOpen(false);
                      router.push(a.href);
                    }}
                    className="flex w-full cursor-pointer items-start gap-2.5 px-3.5 py-2.5 text-left transition-colors hover:bg-muted/50"
                  >
                    <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", isRead ? "bg-border" : dotTone[a.severity])} />
                    <span className="min-w-0 flex-1">
                      <span className={cn("block truncate text-sm khmer-safe", !isRead && "font-semibold")}>{a.title}</span>
                      <span className="block truncate text-xs text-muted-foreground">{a.subtitle}</span>
                    </span>
                  </button>
                );
              })
            )}
          </div>

          <Link
            href="/notifications"
            onClick={() => setOpen(false)}
            className="block border-t border-border bg-muted/40 px-3.5 py-2 text-center text-xs font-medium text-primary hover:bg-muted khmer-safe"
          >
            {tr("View all alerts")}
          </Link>
        </div>
      )}
    </div>
  );
}

function BranchSwitcher({
  branches,
  activeBranchId,
  lang,
  onChange,
  tr,
}: {
  branches: BranchOption[];
  activeBranchId: string;
  lang: string;
  onChange: (id: string) => void;
  tr: (key: string) => string;
}) {
  const [open, setOpen] = useState(false);
  const containerRef = useDismissPopover(open, React.useCallback(() => setOpen(false), []));

  const selected = branches.find((b) => b.id === activeBranchId) ?? null;
  const branchName = (b: BranchOption) => (lang === "km" && b.name_km ? b.name_km : b.name_en);

  return (
    <div className="relative" ref={containerRef}>
      <Tooltip content={tr("Switch Active Branch Filter")} side="bottom">
        <button
          type="button"
          aria-label="Active Branch"
          aria-haspopup="listbox"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className={cn(
            CONTROL,
            "inline-flex cursor-pointer items-center gap-2 px-3 text-xs font-medium transition-colors hover:bg-accent/60 hover:border-primary/35",
            open && "border-primary/40 bg-accent/60",
            selected && "border-primary/30 bg-accent/40 text-foreground"
          )}
        >
          <Building2 className={cn("size-3.5 shrink-0", selected ? "text-primary" : "text-muted-foreground")} />
          {selected ? (
            <>
              <span className="rounded-md bg-primary/12 px-1.5 py-0.5 font-mono text-[10px] font-bold text-primary">
                {selected.code}
              </span>
              <span className="hidden max-w-28 truncate font-medium text-foreground khmer-safe xl:inline">
                {branchName(selected)}
              </span>
            </>
          ) : (
            <span className="hidden truncate text-foreground khmer-safe md:inline">{tr("All Branches")}</span>
          )}
          <ChevronDown
            className={cn(
              "size-3.5 shrink-0 text-muted-foreground transition-transform duration-150",
              open && "rotate-180 text-foreground"
            )}
          />
        </button>
      </Tooltip>

      {open && (
        <div
          role="listbox"
          aria-label={tr("Active Branch")}
          className="absolute right-0 z-50 mt-2 w-72 overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-xl"
        >
          <div className="flex items-center justify-between border-b border-border bg-muted/40 px-3.5 py-2.5">
            <div>
              <p className="text-xs font-semibold text-foreground khmer-safe">{tr("Active Branch Scope")}</p>
              <p className="text-[11px] text-muted-foreground khmer-safe">{tr("Show records of one branch only")}</p>
            </div>
            <span className="rounded-full bg-card px-2 py-0.5 font-mono text-[10px] font-semibold text-muted-foreground ring-1 ring-border">
              {branches.length}
            </span>
          </div>

          <div className="max-h-72 overflow-y-auto p-1.5 space-y-0.5">
            <button
              type="button"
              role="option"
              aria-selected={!activeBranchId}
              onClick={() => {
                onChange("");
                setOpen(false);
              }}
              className={cn(
                "flex w-full cursor-pointer items-center justify-between gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition-colors",
                !activeBranchId
                  ? "bg-accent text-accent-foreground font-semibold"
                  : "text-foreground hover:bg-muted/60"
              )}
            >
              <span className="flex min-w-0 items-center gap-2.5">
                <span className="grid size-7 shrink-0 place-items-center rounded-lg border border-border bg-card text-muted-foreground">
                  <Building2 className="size-3.5" />
                </span>
                <span className="min-w-0">
                  <span className="block truncate font-medium khmer-safe">{tr("All Branches")}</span>
                  <span className="block truncate text-[11px] font-normal text-muted-foreground khmer-safe">
                    {tr("Combined multi-branch overview")}
                  </span>
                </span>
              </span>
              {!activeBranchId && <Check className="size-4 shrink-0 text-primary" />}
            </button>

            <div className="my-1 h-px bg-border" />

            {branches.map((b) => {
              const isSelected = activeBranchId === b.id;
              return (
                <button
                  key={b.id}
                  type="button"
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => {
                    onChange(b.id);
                    setOpen(false);
                  }}
                  className={cn(
                    "flex w-full cursor-pointer items-center justify-between gap-2.5 rounded-lg px-2.5 py-2 text-left text-xs transition-colors",
                    isSelected
                      ? "bg-accent text-accent-foreground font-semibold"
                      : "text-foreground hover:bg-muted/60"
                  )}
                >
                  <span className="flex min-w-0 items-center gap-2.5">
                    <span
                      className={cn(
                        "grid h-7 min-w-11 shrink-0 place-items-center rounded-lg border px-1.5 font-mono text-[10px] font-bold",
                        isSelected
                          ? "border-primary/30 bg-primary text-primary-foreground"
                          : "border-border bg-card text-foreground"
                      )}
                    >
                      {b.code}
                    </span>
                    <span className="min-w-0">
                      <span className="block truncate font-medium khmer-safe">{branchName(b)}</span>
                      {b.name_km && lang !== "km" && (
                        <span className="block truncate text-[11px] font-normal text-muted-foreground khmer-safe">
                          {b.name_km}
                        </span>
                      )}
                    </span>
                  </span>
                  {isSelected && <Check className="size-4 shrink-0 text-primary" />}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, lang, setLang, settings, pick, branches, activeBranchId, setActiveBranchId, t, tr, can, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [narrow, setNarrow] = useState(false);
  const [phone, setPhone] = useState(false); // on a phone the menu is a drawer over the page
  const [drawer, setDrawer] = useState(false);
  const collapsed = narrow && !phone;
  const [closedSections, setClosedSections] = useState<Record<string, boolean>>({});
  const [cmdOpen, setCmdOpen] = useState(false);
  const [cmdQuery, setCmdQuery] = useState("");
  const [quickOpen, setQuickOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const quickRef = useDismissPopover(quickOpen, React.useCallback(() => setQuickOpen(false), []));
  const userMenuRef = useDismissPopover(userMenuOpen, React.useCallback(() => setUserMenuOpen(false), []));

  const navGroups = useMemo(
    () => NAV_GROUPS.map((g) => ({ ...g, label: tr(g.label), items: g.items.map((it) => ({ ...it, label: tr(it.label) })) })),
    [tr]
  );

  useEffect(() => {
    setNarrow(loadPref("app.sidebar") === "collapsed");
    try {
      setClosedSections(JSON.parse(loadPref("app.sections") || "{}"));
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const media = window.matchMedia("(max-width: 767px)");
    const sync = () => setPhone(media.matches);
    sync();
    media.addEventListener("change", sync);
    return () => media.removeEventListener("change", sync);
  }, []);

  useEffect(() => setDrawer(false), [pathname, phone]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((v) => !v);
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  if (isPublic(pathname)) {
    return <>{children}</>;
  }

  if (loading || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-sidebar text-muted-foreground">
        <div className="flex items-center gap-2.5 text-sm font-medium">
          <div className="size-4 animate-spin rounded-full border-2 border-primary border-t-transparent" />
          <span>{t.common.loading}</span>
        </div>
      </div>
    );
  }

  const toggleSidebar = () => {
    if (phone) return setDrawer((v) => !v);
    savePref("app.sidebar", narrow ? "open" : "collapsed");
    setNarrow(!narrow);
  };

  const toggleSection = (key: string) =>
    setClosedSections((s) => {
      const n = { ...s, [key]: !s[key] };
      savePref("app.sections", JSON.stringify(n));
      return n;
    });

  const visibleGroups = navGroups
    .map((g) => ({
      ...g,
      items: g.items.filter((it) => (!it.setting || settings?.[it.setting]) && !user.mfa_setup_required && can(it.module, it.action ?? "view")),
    }))
    .filter((g) => g.items.length > 0);

  const allAllowedItems = visibleGroups.flatMap((g) => g.items.map((it) => ({ ...it, section: g.label })));
  const current = [...allAllowedItems]
    .sort((a, b) => b.href.length - a.href.length)
    .find((i) => (i.href === "/" ? pathname === "/" : pathname === i.href || pathname.startsWith(i.href + "/")));
  const filteredCmdItems = allAllowedItems.filter((i) => i.label.toLowerCase().includes(cmdQuery.toLowerCase()));
  const initials = user.full_name_en
    .split(/\s+/)
    .map((p) => p[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  const handleSearchJump = (e: React.FormEvent) => {
    e.preventDefault();
    const q = cmdQuery.trim();
    if (!q) return;
    setCmdOpen(false);
    const pref = SEARCH_PREFIX_ROUTES.find((r) => q.toUpperCase().startsWith(r.prefix.toUpperCase()));
    if (pref) router.push(`${pref.href}?q=${encodeURIComponent(q)}`);
    else if (filteredCmdItems.length > 0 && !q.includes(" ")) router.push(filteredCmdItems[0].href);
    else router.push(`${SEARCH_FALLBACK_ROUTE}?q=${encodeURIComponent(q)}`);
  };

  return (
    <div className="flex min-h-screen bg-sidebar">
      {/* Left Sidebar (PSMS-BMS Style) */}
      {drawer && <button type="button" aria-label={tr("Close")} className="no-print fixed inset-0 z-40 cursor-default bg-black/40 md:hidden" onClick={() => setDrawer(false)} />}
      <aside
        data-slot="sidebar"
        className={cn(
          "no-print top-0 h-dvh shrink-0 flex-col text-sidebar-foreground transition-[width] duration-200 max-md:fixed max-md:left-0 max-md:z-50 max-md:bg-sidebar max-md:shadow-xl md:sticky md:flex",
          drawer ? "flex" : "max-md:hidden",
          collapsed ? "w-[4rem]" : "w-[17rem]"
        )}
      >
        <div className={cn("flex h-16 shrink-0 items-center border-b border-sidebar-border px-3", collapsed && "justify-center px-0")}>
          <Link href="/" className="flex min-w-0 items-center gap-3 rounded-lg">
            <span className="relative grid size-9 shrink-0 place-items-center rounded-xl bg-gradient-to-br from-primary to-primary/75 text-primary-foreground shadow-sm ring-1 ring-primary/20">
              <Building2 className="size-4" />
              <span className="absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full border-2 border-sidebar bg-gold" aria-hidden />
            </span>
            {!collapsed && (
              <span className="min-w-0 leading-tight">
                <span className="block text-[15px] font-semibold tracking-tight text-foreground khmer-safe">ERMS</span>
                <span className="block truncate text-[11px] text-muted-foreground khmer-safe">{t.appSubtitle}</span>
              </span>
            )}
          </Link>
        </div>

        <nav className="scrollbar-thin flex-1 overflow-y-auto px-2 pt-3 pb-3">
          {visibleGroups.map((s) => {
            const open = collapsed || !closedSections[s.key] || s.items.some((i) => i.href === current?.href);
            return (
              <div key={s.key} className="mt-3 first:mt-1">
                {collapsed ? (
                  <div className="mx-2 mb-1 h-px bg-sidebar-border first:hidden" />
                ) : (
                  <button
                    type="button"
                    onClick={() => toggleSection(s.key)}
                    className="flex w-full cursor-pointer items-center justify-between rounded-md px-2.5 py-1.5 text-xs font-semibold tracking-wider text-muted-foreground uppercase hover:text-foreground khmer-safe"
                  >
                    {s.label}
                    <ChevronRight className={cn("size-3 transition-transform", open && "rotate-90")} />
                  </button>
                )}
                {open && (
                  <ul className="mt-1 space-y-1">
                    {s.items.map((item) => {
                      const active = current?.href === item.href;
                      const Icon = item.icon;
                      return (
                        <li key={item.href}>
                          <Tooltip content={collapsed ? item.label : undefined} side="right">
                            <Link
                              href={item.href}
                              aria-label={item.label}
                              className={cn(
                                "group relative flex h-10 items-center gap-3 rounded-lg px-3 text-[0.9rem] transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground khmer-safe",
                                active && "bg-card font-medium text-foreground shadow-[0_1px_2px_0_rgb(0_0_0/0.06)] ring-1 ring-sidebar-border hover:bg-card",
                                collapsed && "justify-center px-0"
                              )}
                            >
                              <Icon className={cn("size-[18px] shrink-0 text-muted-foreground group-hover:text-sidebar-accent-foreground", active && "text-primary")} />
                              {!collapsed && <span className="flex-1 truncate">{item.label}</span>}
                            </Link>
                          </Tooltip>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            );
          })}
        </nav>

        {/* Bottom Identity Card */}
        {!collapsed && (
          <div className="p-2 pt-1">
            <div className="rounded-xl border border-sidebar-border bg-background/70 px-3 py-2.5 shadow-[0_1px_2px_0_rgb(0_0_0/0.04)]">
              <div className="flex min-w-0 items-center gap-2">
                <span className="min-w-0 truncate text-sm font-semibold text-foreground khmer-safe">
                  {lang === "km" && user.full_name_km ? user.full_name_km : user.full_name_en}
                </span>
                <span className="ml-auto shrink-0 rounded-md bg-sidebar-accent px-1.5 py-0.5 text-[10.5px] font-medium whitespace-nowrap text-sidebar-accent-foreground khmer-safe">
                  {lang === "km" && user.role_name_km ? user.role_name_km : user.role_name_en}
                </span>
              </div>
              <div className="mt-2.5 flex items-baseline gap-2 border-t border-sidebar-border pt-2 text-xs">
                {(() => {
                  const br = branches.find((b) => b.id === activeBranchId) ?? (branches.length === 1 ? branches[0] : undefined);
                  return (
                    <>
                      <span className="min-w-0 flex-1 truncate text-sidebar-foreground khmer-safe">
                        {br ? (lang === "km" && br.name_km ? br.name_km : br.name_en) : tr("All Branches")}
                      </span>
                      <span className="shrink-0 font-mono text-[10.5px] text-muted-foreground">{br?.code ?? ""}</span>
                    </>
                  );
                })()}
              </div>
            </div>
          </div>
        )}
      </aside>

      {/* Floating Main App Canvas */}
      <div className="flex min-w-0 flex-1 flex-col py-2 pr-2 max-md:p-0">
        <div className="flex min-h-[calc(100vh-1rem)] flex-1 flex-col overflow-clip rounded-xl border border-border bg-background shadow-[0_1px_3px_0_rgb(0_0_0/0.05)]">
          {/* Header with Pill Controls */}
          <header className="no-print sticky top-0 z-30 flex h-14 shrink-0 items-center gap-2 border-b border-border bg-background/90 px-3 backdrop-blur lg:px-4">
            <Tooltip content={collapsed ? tr("Expand sidebar") : tr("Collapse sidebar")} side="bottom">
              <button
                type="button"
                onClick={toggleSidebar}
                className="grid size-8 cursor-pointer place-items-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground"
                aria-label="Toggle sidebar"
              >
                <PanelLeft className="size-4" />
              </button>
            </Tooltip>
            <div className="mx-1 h-4 w-px bg-border" />

            <nav className="hidden max-w-60 min-w-0 shrink items-center gap-1.5 text-sm xl:flex">
              <span className="hidden whitespace-nowrap text-muted-foreground 2xl:inline">
                {current?.section ?? "ERMS"}
              </span>
              <ChevronRight className="hidden size-3.5 shrink-0 text-muted-foreground 2xl:block" />
              <span className="truncate font-medium text-foreground khmer-safe">{current?.label ?? t.nav.dashboard}</span>
            </nav>

            <div className="hidden min-w-0 flex-1 justify-center px-2 lg:flex">
              <Tooltip content={tr("Global Search & Navigation (Ctrl+K)")} side="bottom">
                <button
                  type="button"
                  onClick={() => setCmdOpen(true)}
                  className={cn(CONTROL, "flex w-full max-w-md cursor-pointer items-center gap-2.5 px-3.5 text-sm text-muted-foreground transition-colors hover:bg-accent/40")}
                >
                  <Search className="size-4 shrink-0" />
                  <span className="flex-1 truncate text-left text-xs">{t.searchPlaceholder}</span>
                  <kbd className="hidden rounded-md border border-border bg-muted/60 px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground xl:block">
                    Ctrl K
                  </kbd>
                </button>
              </Tooltip>
            </div>
            <div className="flex-1 lg:hidden" />

            <div className="flex shrink-0 items-center gap-2">
              {/* Quick Create Pill */}
              <div className={cn("relative", !QUICK_ACTIONS.some((a) => can(a.module, "create")) && "hidden")} ref={quickRef}>
                <Tooltip content={tr("Quick Create")} side="bottom">
                  <button
                    type="button"
                    aria-haspopup="menu"
                    aria-expanded={quickOpen}
                    onClick={() => setQuickOpen(!quickOpen)}
                    className={cn(CONTROL, "flex cursor-pointer items-center gap-1.5 border-primary bg-primary px-3.5 text-xs font-semibold text-primary-foreground transition-colors hover:bg-primary/90")}
                  >
                    <Plus className="size-3.5" />
                    <span className="hidden sm:inline khmer-safe">{t.quickCreate}</span>
                    <ChevronDown className={cn("size-3 opacity-85 transition-transform duration-150", quickOpen && "rotate-180")} />
                  </button>
                </Tooltip>
                {quickOpen && (
                  <div
                    role="menu"
                    className="absolute right-0 z-50 mt-2 w-60 overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-xl"
                  >
                    <div className="border-b border-border bg-muted/40 px-3.5 py-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                      {tr("Quick Actions")}
                    </div>
                    <div className="p-1.5 space-y-0.5">
                      {QUICK_ACTIONS.filter((a) => can(a.module, "create")).map((a) => (
                        <Link key={a.href} href={a.href} onClick={() => setQuickOpen(false)} className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-xs font-medium text-foreground transition-colors hover:bg-accent">
                          <Plus className="size-3.5 text-muted-foreground" />
                          <span className="khmer-safe">{tr(a.label)}</span>
                        </Link>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* Branch Switcher Popover (FR-136) */}
              {branches.length > 0 && (
                <BranchSwitcher
                  branches={branches}
                  activeBranchId={activeBranchId}
                  lang={lang}
                  onChange={setActiveBranchId}
                  tr={tr}
                />
              )}

              {/* Active FX Rate Pill */}
              {settings?.exchange_rate_khr && (
              <Tooltip content={tr("Active USD to KHR Exchange Rate")} side="bottom">
                <span className={cn(CONTROL, "hidden items-center gap-2 pr-3.5 pl-3 whitespace-nowrap xl:flex border-success/25 bg-success-soft text-success")}>
                  <Coins className="size-3.5" />
                  <span className="text-xs font-semibold tabular-nums">$1 = ៛{fmtNumber(settings.exchange_rate_khr)}</span>
                </span>
              </Tooltip>
              )}

              {/* Language Switch Pill */}
              <div role="group" aria-label="Interface language" className={cn(CONTROL, "hidden items-center gap-0.5 p-1 sm:flex")}>
                {(["en", "km"] as const).map((l) => (
                  <Tooltip key={l} content={l === "en" ? "Switch to English" : "ប្ដូរទៅភាសាខ្មែរ"} side="bottom">
                    <button
                      type="button"
                      aria-pressed={lang === l}
                      onClick={() => setLang(l)}
                      className={cn(
                        "h-8 cursor-pointer rounded-full px-3 text-xs font-semibold transition-colors",
                        lang === l
                          ? "bg-primary text-primary-foreground shadow-sm"
                          : "text-muted-foreground hover:bg-accent hover:text-foreground"
                      )}
                    >
                      {l === "en" ? "EN" : <span lang="km" className="text-[13px] leading-none">ខ្មែរ</span>}
                    </button>
                  </Tooltip>
                ))}
              </div>

              {/* Notifications Dropdown */}
              <NotificationsDropdown tr={tr} can={can} />

              {/* User Menu + Display Preferences */}
              <div className="relative" ref={userMenuRef}>
                <Tooltip content={tr("Account, Theme & Display Preferences")} side="bottom">
                  <button
                    type="button"
                    aria-haspopup="menu"
                    aria-expanded={userMenuOpen}
                    onClick={() => setUserMenuOpen(!userMenuOpen)}
                    className={cn(CONTROL, "flex shrink-0 cursor-pointer items-center gap-2.5 pl-1 pr-1 transition-colors xl:pr-3 hover:bg-accent/60 hover:border-primary/35", userMenuOpen && "border-primary/40 bg-accent/60")}
                  >
                  <span className="relative grid size-8 shrink-0 place-items-center rounded-full bg-gradient-to-br from-primary to-primary/70 text-xs font-semibold text-primary-foreground">
                    {initials}
                    <span className="absolute -right-0.5 -bottom-0.5 size-2.5 rounded-full bg-success ring-2 ring-card" />
                  </span>
                  <span className="hidden max-w-44 min-w-0 text-left leading-tight xl:block">
                    <span className="block truncate text-sm font-semibold text-foreground khmer-safe">
                      {lang === "km" && user.full_name_km ? user.full_name_km : user.full_name_en}
                    </span>
                    <span className="block truncate text-xs text-muted-foreground khmer-safe">{pick(user.role_name_en, user.role_name_km)}</span>
                  </span>
                  <ChevronDown className={cn("hidden size-4 text-muted-foreground transition-transform duration-150 xl:block", userMenuOpen && "rotate-180 text-foreground")} />
                </button>
                </Tooltip>

                {userMenuOpen && (
                  <div
                    role="menu"
                    className="absolute right-0 z-50 mt-2 w-72 overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-xl"
                  >
                    <div className="flex items-center gap-3 bg-gradient-to-br from-primary/10 via-primary/5 to-transparent px-3.5 py-3">
                      <span className="grid size-10 shrink-0 place-items-center rounded-full bg-gradient-to-br from-primary to-primary/70 text-sm font-semibold text-primary-foreground">
                        {initials}
                      </span>
                      <div className="min-w-0 leading-tight">
                        <p className="truncate text-sm font-semibold text-foreground khmer-safe">{pick(user.full_name_en, user.full_name_km)}</p>
                        <p className="mt-0.5 truncate text-xs text-muted-foreground">@{user.username} · {pick(user.role_name_en, user.role_name_km)}</p>
                      </div>
                    </div>
                    <div className="h-px bg-border" />
                    <div className="flex items-center justify-between gap-3 border-t border-border px-4 py-3 sm:hidden">
                      <span className="text-[13px] text-muted-foreground khmer-safe">{tr("Language")}</span>
                      <button type="button" onClick={() => setLang(lang === "en" ? "km" : "en")} className="h-9 cursor-pointer rounded-lg border border-input px-3 text-sm font-medium hover:bg-accent">{lang === "en" ? <span lang="km">ខ្មែរ</span> : "English"}</button>
                    </div>
                    <DisplaySettings tr={tr} />
                    <div className="h-px bg-border" />
                    <div className="p-1.5 space-y-0.5">
                      <Link
                        href="/account"
                        onClick={() => setUserMenuOpen(false)}
                        className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-foreground hover:bg-accent"
                      >
                        <UserCheck className="size-4 text-primary" />
                        <span>{tr("My Account")}</span>
                      </Link>
                      <button
                        type="button"
                        onClick={logout}
                        className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-danger hover:bg-danger-soft"
                      >
                        <LogOut className="size-4" />
                        <span>{t.logout}</span>
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </header>

          <main className="scrollbar-thin flex-1 overflow-x-clip px-4 py-6 lg:px-8">
            <div key={activeBranchId || "all"} className="mx-auto w-full max-w-[1500px]">{children}</div>
          </main>
        </div>
      </div>

      {/* Ctrl+K Command Palette */}
      <Modal open={cmdOpen} onClose={() => setCmdOpen(false)} title={tr("Global Search & Quick Navigation")} maxWidth="max-w-lg">
        <form onSubmit={handleSearchJump} className="space-y-3">
          <div className="relative">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-muted-foreground" />
            <input
              autoFocus
              value={cmdQuery}
              onChange={(e) => setCmdQuery(e.target.value)}
              placeholder={tr("Tenant name, code or phone, or a page name...")}
              className="h-10 w-full rounded-lg border border-input bg-background pl-10 pr-4 text-sm text-foreground focus:border-ring focus:outline-none"
            />
          </div>
          <div className="max-h-64 overflow-y-auto divide-y divide-border">
            {filteredCmdItems.slice(0, 8).map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.href}
                  type="button"
                  onClick={() => {
                    setCmdOpen(false);
                    router.push(item.href);
                  }}
                  className="flex w-full items-center justify-between rounded-lg px-3 py-2.5 text-left text-sm hover:bg-accent"
                >
                  <span className="flex items-center gap-2.5 font-medium">
                    <Icon className="size-4 text-primary" />
                    {item.label}
                  </span>
                  <ArrowRight className="size-3.5 text-muted-foreground" />
                </button>
              );
            })}
          </div>
        </form>
      </Modal>
    </div>
  );
}
