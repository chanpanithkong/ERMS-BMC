// Navigation config — the ONLY file to edit when adding modules to the sidebar (SRS Section 14.3).
// Labels are English source strings; Khmer comes from lib/locales/km.json via tr().
// `module` must match a key in backend app/core/rbac.py MODULES.
import type { LucideIcon } from "lucide-react";
import { Banknote, Bell, BookOpen, Building2, Car, CalendarCheck, CalendarClock, CheckCheck, ClipboardCheck, DoorOpen, FileBarChart, FileSignature, Gauge, HandCoins, LayoutDashboard, ReceiptText, ScrollText, Settings, ShieldCheck, Users, UserSquare2, Wallet, Wrench, Zap } from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  module: string;
  /** Needed right on the module; "view" when left out. */
  action?: string;
  /** Shown only when this setting is on. */
  setting?: "assets_enabled" | "portal_enabled";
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
      { href: "/units", label: "Units", icon: DoorOpen, module: "units" },
      { href: "/tenants", label: "Tenants", icon: UserSquare2, module: "tenants" },
      { href: "/agreements", label: "Agreements", icon: FileSignature, module: "agreements" },
      { href: "/inspections", label: "Inspections", icon: ClipboardCheck, module: "inspections" },
      { href: "/assets", label: "Vehicles and equipment", icon: Car, module: "units", setting: "assets_enabled" },
      { href: "/renewals", label: "Renewals", icon: CalendarClock, module: "agreements" },
    ],
  },
  {
    key: "operations",
    label: "Operations",
    items: [
      { href: "/maintenance", label: "Maintenance", icon: Wrench, module: "maintenance" },
      { href: "/meter-readings", label: "Meter readings", icon: Gauge, module: "utilities" },
      { href: "/utilities", label: "Utilities", icon: Zap, module: "utilities" },
    ],
  },
  {
    key: "finance",
    label: "Finance",
    items: [
      { href: "/payments/new", label: "Collect Payment", icon: HandCoins, module: "payments", action: "create" },
      { href: "/invoices", label: "Invoices", icon: ReceiptText, module: "invoices" },
      { href: "/billing-runs", label: "Billing Run", icon: CalendarCheck, module: "invoices", action: "process" },
      { href: "/payments", label: "Payments", icon: Banknote, module: "payments" },
      { href: "/deposits", label: "Deposits", icon: ShieldCheck, module: "deposits" },
      { href: "/expenses", label: "Expenses", icon: Wallet, module: "expenses" },
      { href: "/accounting", label: "Accounting", icon: BookOpen, module: "journals" },
      { href: "/reports", label: "Reports", icon: FileBarChart, module: "reports" },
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
  { href: "/payments/new", label: "Collect Payment", module: "payments" },
  { href: "/invoices/new", label: "New Invoice", module: "invoices" },
  { href: "/agreements/new", label: "New Agreement", module: "agreements" },
  { href: "/tenants?create=1", label: "New Tenant", module: "tenants" },
  { href: "/properties?create=1", label: "New Property", module: "properties" },
  { href: "/maintenance?create=1", label: "New request", module: "maintenance" },
  { href: "/expenses?create=1", label: "New expense", module: "expenses" },
  { href: "/units?create=1", label: "New Unit", module: "units" },
  { href: "/users?create=1", label: "New User", module: "users" },
];

// Global search (Ctrl+K): a query starting with a document prefix jumps to that list page.
export const SEARCH_PREFIX_ROUTES: { prefix: string; href: string }[] = [{ prefix: "T-", href: "/tenants" }, { prefix: "AG-", href: "/agreements" }, { prefix: "INV-", href: "/invoices" }, { prefix: "PAY-", href: "/payments" }, { prefix: "RC-", href: "/payments" }, { prefix: "MR-", href: "/maintenance" }, { prefix: "WO-", href: "/maintenance" }, { prefix: "EX-", href: "/expenses" }];
// Fallback list page for free-text searches.
export const SEARCH_FALLBACK_ROUTE = "/tenants";
