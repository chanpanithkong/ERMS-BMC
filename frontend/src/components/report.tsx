"use client";

// Tables whose columns come from the server: reports and dashboards.
import React from "react";
import { useAuth } from "@/components/auth-provider";
import { Money } from "@/components/finance";
import { StatusBadge } from "@/components/form";
import { cn } from "@/components/ui";
import { fmtDate, fmtNumber } from "@/lib/format";

export interface Bi { en: string; km: string }
export interface ReportColumn { key: string; en: string; km: string; type: "t" | "b" | "c" | "d" | "m" | "n" | "i" | "p" }
export type ReportRow = Record<string, string | number | Bi | null | undefined>;
export interface ReportTotal { currency: string; values: Record<string, string | number | null> }

export function ReportTable({ columns, rows, totals = [], currency }: { columns: ReportColumn[]; rows: ReportRow[]; totals?: ReportTotal[]; currency?: string }) {
  const { tr, pick, t } = useAuth();
  const cell = (c: ReportColumn, v: ReportRow[string], cur?: string) => {
    if (v === null || v === undefined || v === "") return "";
    if (typeof v === "object") return pick(v.en, v.km);
    if (c.type === "m") return <Money v={v} c={cur === "KHR" ? "KHR" : undefined} />;
    if (c.type === "d") return <span className="whitespace-nowrap">{fmtDate(String(v))}</span>;
    if (c.type === "c") return <StatusBadge status={String(v)} />;
    if (c.type === "p") return `${fmtNumber(v, 1)}%`;
    return c.type === "n" || c.type === "i" ? fmtNumber(v) : v;
  };
  const right = (c: ReportColumn) => "mnip".includes(c.type) && "text-right tabular-nums";
  return <div className="overflow-x-auto"><table className="w-full text-left text-sm">
    <thead><tr className="border-b border-border text-xs font-semibold text-muted-foreground">{columns.map((c) => <th key={c.key} className={cn("px-2 py-2 khmer-safe", right(c))}>{pick(c.en, c.km)}</th>)}</tr></thead>
    <tbody className="divide-y divide-border">
      {rows.map((r, i) => <tr key={i} className={cn("hover:bg-muted/40", r._ && "bg-muted/40 font-semibold")}>{columns.map((c) => <td key={c.key} className={cn("px-2 py-2 khmer-safe", right(c))}>{cell(c, r[c.key], String(r.currency ?? currency ?? ""))}</td>)}</tr>)}
      {!rows.length && <tr><td colSpan={columns.length} className="py-10 text-center text-muted-foreground khmer-safe">{t.common.empty}</td></tr>}
    </tbody>
    {!!totals.length && <tfoot>{totals.map((x) => <tr key={x.currency} className="border-t-2 border-border font-semibold">{columns.map((c, i) => <td key={c.key} className={cn("px-2 py-2 khmer-safe", right(c))}>{i === 0 && x.values[c.key] === undefined ? `${tr("Total")} ${x.currency}` : cell(c, x.values[c.key], x.currency)}</td>)}</tr>)}</tfoot>}
  </table></div>;
}
