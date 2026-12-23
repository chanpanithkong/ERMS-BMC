// Navigation config — the ONLY file to edit when adding modules to the sidebar (SRS Section 14.3).
// Labels are English source strings; Khmer comes from lib/locales/km.json via tr().
// `module` must match a key in backend app/core/rbac.py MODULES.
import type { LucideIcon } from "lucide-react";
import { Bell, Building2, CheckCheck, LayoutDashboard, ScrollText, Settings, Users, UserSquare2 } from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  module: string;
}

export interface NavGroup {
  key: string;
  label: string;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    key: "main",
    label: "Main",
    items: [
      { href: "/", label: "Dashboard", icon: LayoutDashboard, module: "dashboard" },
      { href: "/approvals", label: "Approvals", icon: CheckCheck, module: "approvals" },
      { href: "/notifications", label: "Notifications", icon: Bell, module: "notifications" },
    ],
  },
  {
    key: "rental",
    label: "Rental",
    items: [
      { href: "/properties", label: "Properties", icon: Building2, module: "properties" },
      { href: "/tenants", label: "Tenants", icon: UserSquare2, module: "tenants" },
    ],
  },
  // __MODULE_NAV_GROUPS__
  {
    key: "admin",
    label: "Administration",
    items: [
      { href: "/users", label: "Users & Roles", icon: Users, module: "users" },
      { href: "/settings", label: "Settings", icon: Settings, module: "finance_settings" },
      { href: "/audit-logs", label: "Audit Log", icon: ScrollText, module: "audit" },
    ],
  },
];

// Quick-create menu in the top bar. Pages open their create form when `?create=1` is present.
export const QUICK_ACTIONS: { href: string; label: string; module: string }[] = [
  { href: "/tenants?create=1", label: "New Tenant", module: "tenants" },
  { href: "/properties?create=1", label: "New Property", module: "properties" },
  { href: "/users?create=1", label: "New User", module: "users" },
];

// Global search (Ctrl+K): a query starting with a document prefix jumps to that list page.
export const SEARCH_PREFIX_ROUTES: { prefix: string; href: string }[] = [{ prefix: "T-", href: "/tenants" }];
// Fallback list page for free-text searches.
export const SEARCH_FALLBACK_ROUTE = "/tenants";
