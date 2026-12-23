import km from "@/lib/locales/km.json";

export type Lang = "en" | "km";

const KM = km as Record<string, string>;
let current: Lang = "en";

export function setCurrentLang(l: Lang) {
  current = l;
  if (typeof document !== "undefined") {
    document.documentElement.lang = l;
  }
}

export function getCurrentLang(): Lang {
  return current;
}

// Codes from the API that need more than "Sentence case" in English.
const CODE_EN: Record<string, string> = {
  OWNER: "Business Owner", GM: "General Manager", PROPMGR: "Property Manager", RENTOFF: "Rental Officer", ACCT: "Accountant",
  DAYS_30: "30-day month", CO_TENANT: "Co-tenant", INVALID_CREDS: "Wrong username or password", INVALID_MFA: "Wrong code",
  FIXED_TERM: "Fixed-term", MONTH_TO_MONTH: "Month-to-month", SHORT_TERM: "Short-term", RENT_FREE: "Rent-free", MOVE_IN: "Move-in", BOOLEAN: "Yes or no", CHARGE: "Amount of a charge", END_CHARGE: "End a charge", TO_MONTH_TO_MONTH: "Change to month-to-month",
  ANNIVERSARY: "From the start day", CALENDAR: "Calendar months", PRIMARY_TENANT: "Primary tenant", DEPOSIT_REQUIRED: "Deposit, or the reason for none", RENEWAL_TERMS: "Renewal text", ESCALATION_TERMS: "Rent increase text", SERVICE_CHARGES: "Service charge text", TAX_TREATMENT: "Tax text",
  DEPOSIT_BELOW_DEFAULT: "Deposit below the default", RENT_FREE_PERIOD: "Rent-free period", LONG_TERM: "Longer than 36 months", TENANT_FLAGGED: "Flagged tenant", EXPIRING: "Ends soon", END_REACHED: "End date passed",
  ACTIVATION_BLOCKED_START_DATE: "Start date not reached", ACTIVATION_BLOCKED_DEPOSIT: "Deposit not received", ACTIVATION_BLOCKED_ADVANCE: "Advance rent not received", AGREEMENT_WAIVER: "Start without payment", AGREEMENT_AMENDMENT: "Amendment", AGREEMENT_CANCEL: "Cancellation", UNIT_PRICE: "Base price", UNIT_RETIRE: "Retire unit",
};

/** NATIONAL_ID -> National id. Only for codes the Khmer file knows, so other capitals stay as typed. */
function codeInEnglish(code: string): string {
  if (CODE_EN[code]) return CODE_EN[code];
  if (!/^[A-Z][A-Z0-9_]{3,}$/.test(code) || !(code in KM)) return code;
  return code.charAt(0) + code.slice(1).toLowerCase().replaceAll("_", " ");
}

export function translate(
  text: string,
  lang: Lang = current,
  vars?: Record<string, string | number | null | undefined>
): string {
  let out = text;
  if (lang === "km") {
    const normalized = text.trim().toUpperCase().replace(/\s+/g, "_");
    out = KM[text] ?? KM[text.trim()] ?? KM[normalized] ?? text;
  } else {
    out = codeInEnglish(text);
  }
  if (vars) {
    out = out.replace(/\{(\w+)\}/g, (m, k) => (vars[k] ?? m) + "");
  }
  return out;
}

export function tStatus(status: string, lang: Lang = current): string {
  const key = status.toUpperCase();
  if (lang === "km" && KM[key]) {
    return KM[key];
  }
  return codeInEnglish(status).replaceAll("_", " ");
}

export const DICTIONARY = {
  en: {
    appTitle: "ERMS",
    appSubtitle: "Rental Management System",
    searchPlaceholder: "Search or jump to a page (Ctrl+K)...",
    quickCreate: "Quick Create",
    logout: "Sign Out",
    nav: { dashboard: "Dashboard" },
    common: {
      add: "Add New",
      save: "Save",
      cancel: "Cancel",
      search: "Search...",
      loading: "Loading data...",
      empty: "No records found",
      actions: "Actions",
      status: "Status",
      exportPdf: "Export PDF",
      exportExcel: "Export Excel (.xlsx)",
      totalUsd: "Total (USD)",
      totalKhr: "Total (KHR)",
    },
  },
  km: {
    appTitle: "ERMS",
    appSubtitle: "ប្រព័ន្ធគ្រប់គ្រងការជួល",
    searchPlaceholder: "ស្វែងរក ឬលោតទៅទំព័រ (Ctrl+K)...",
    quickCreate: "បង្កើតថ្មី",
    logout: "ចាកចេញ",
    nav: { dashboard: "ផ្ទាំងគ្រប់គ្រង" },
    common: {
      add: "បន្ថែមថ្មី",
      save: "រក្សាទុក",
      cancel: "បោះបង់",
      search: "ស្វែងរក...",
      loading: "កំពុងផ្ទុកទិន្នន័យ...",
      empty: "មិនមានទិន្នន័យ",
      actions: "សកម្មភាព",
      status: "ស្ថានភាព",
      exportPdf: "ទាញយក PDF",
      exportExcel: "ទាញយក Excel (.xlsx)",
      totalUsd: "សរុប (ដុល្លារ)",
      totalKhr: "សរុប (រៀល)",
    },
  },
} as const;
