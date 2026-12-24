// Dates and numbers in the configured format (FR-ORG-008). Times are always shown in the business time zone.
let dateFormat = "DD/MM/YYYY";
let numberFormat = "1,234.56";
let timeZone = "Asia/Phnom_Penh";

export function setFormats(f: { date_format?: string; number_format?: string; timezone?: string }) {
  dateFormat = f.date_format || dateFormat;
  numberFormat = f.number_format || numberFormat;
  timeZone = f.timezone || timeZone;
}

/** "2026-12-23" (a calendar date, no time zone involved). */
export function fmtDate(iso?: string | null): string {
  if (!iso) return "—";
  if (iso.includes("T")) return fmtDateTime(iso).split(" ")[0]; // a moment, not a day: use the business time zone
  const [y, m, d] = iso.slice(0, 10).split("-");
  return dateFormat.replace("YYYY", y).replace("MM", m).replace("DD", d);
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return "—";
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-GB", { timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false })
      .formatToParts(new Date(iso)).map((x) => [x.type, x.value])
  );
  return `${fmtDate(`${p.year}-${p.month}-${p.day}`)} ${p.hour}:${p.minute}`;
}

/** Today in the business time zone, as YYYY-MM-DD. */
export function today(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone }).format(new Date());
}

/** Formats a decimal string without passing it through floating point. */
export function fmtNumber(value: string | number | null | undefined, minDecimals = 0): string {
  if (value === null || value === undefined || value === "") return "—";
  const [int, frac = ""] = String(value).replace(/^-(?=[0.]*$)/, "").split(".");
  const [group, dot] = numberFormat === "1.234,56" ? [".", ","] : [",", "."];
  const decimals = frac.replace(/0+$/, "").padEnd(minDecimals, "0");
  return int.replace(/\B(?=(\d{3})+(?!\d))/g, group) + (decimals ? dot + decimals : "");
}
