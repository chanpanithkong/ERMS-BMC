"use client";

import {
  Area,
  AreaChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { fmtNumber } from "@/lib/format";

const C = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"];

interface TipProps {
  active?: boolean;
  payload?: { name?: string; value?: number; color?: string }[];
  label?: string;
}

function ChartTip({ active, payload, label, currency = true }: TipProps & { currency?: boolean }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs text-popover-foreground shadow-lg">
      {label && <p className="mb-1.5 font-semibold text-foreground">{label}</p>}
      <div className="space-y-1">
        {payload.map((p, i) => (
          <p key={i} className="flex items-center gap-3">
            <span className="size-2 shrink-0 rounded-full" style={{ background: p.color }} />
            <span className="text-muted-foreground">{p.name}</span>
            <span className="ml-auto font-mono font-semibold tabular-nums">
              {currency ? `$${fmtNumber(p.value, 2)}` : String(p.value ?? 0)}
            </span>
          </p>
        ))}
      </div>
    </div>
  );
}

export function TrendChart({
  data,
  series,
}: {
  data: Record<string, string | number>[];
  series: { key: string; label: string }[];
}) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-4 text-xs">
        {series.map((s, i) => (
          <div key={s.key} className="inline-flex items-center gap-2 rounded-full border border-border bg-muted/40 px-2.5 py-1">
            <span className="size-2 rounded-full" style={{ background: C[i % C.length] }} />
            <span className="font-medium text-foreground khmer-safe">{s.label}</span>
          </div>
        ))}
      </div>
      <div className="h-64 w-full">
        <ResponsiveContainer>
          <AreaChart data={data} margin={{ left: 4, right: 8, top: 8 }}>
            <defs>
              {series.map((s, i) => (
                <linearGradient key={s.key} id={`app-g-${s.key}`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor={C[i]} stopOpacity={0.32} />
                  <stop offset="95%" stopColor={C[i]} stopOpacity={0.02} />
                </linearGradient>
              ))}
            </defs>
            <CartesianGrid vertical={false} stroke="var(--border)" strokeDasharray="3 3" />
            <XAxis dataKey="month" tickLine={false} axisLine={false} tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} />
            <YAxis
              tickLine={false}
              axisLine={false}
              width={56}
              tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
              tickFormatter={(v) => `$${Intl.NumberFormat(undefined, { notation: "compact" }).format(v)}`}
            />
            <Tooltip content={<ChartTip />} />
            {series.map((s, i) => (
              <Area
                key={s.key}
                type="monotone"
                dataKey={s.key}
                name={s.label}
                stroke={C[i]}
                strokeWidth={2.25}
                dot={false}
                activeDot={{ r: 4, strokeWidth: 2, stroke: "var(--card)" }}
                fill={`url(#app-g-${s.key})`}
              />
            ))}
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function Donut({
  data,
  centre,
  sub,
  format = String,
}: {
  data: { name: string; value: number; color?: string }[];
  centre: string;
  sub: string;
  format?: (value: number) => string;
}) {
  const empty = data.every((d) => d.value === 0);
  const total = data.reduce((sum, d) => sum + (Number(d.value) || 0), 0);
  const colored = data.map((d, i) => ({
    ...d,
    color: d.color || C[i % C.length],
    pct: total > 0 ? Math.round(((Number(d.value) || 0) / total) * 100) : 0,
  }));
  return (
    <div className="flex flex-col items-center gap-5 2xl:flex-row">
      <div className="relative size-44 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie
              data={empty ? [{ name: "none", value: 1, color: "var(--border)" }] : colored}
              dataKey="value"
              nameKey="name"
              innerRadius={56}
              outerRadius={78}
              paddingAngle={empty ? 0 : 2.5}
              stroke="none"
              isAnimationActive={false}
            >
              {(empty ? [{ color: "var(--border)" }] : colored).map((d, i) => (
                <Cell key={i} fill={d.color} />
              ))}
            </Pie>
            {!empty && <Tooltip content={<ChartTip currency={false} />} />}
          </PieChart>
        </ResponsiveContainer>
        <div className="pointer-events-none absolute inset-0 grid place-items-center px-4 text-center">
          <div>
            <p className="text-base font-bold tracking-tight tabular-nums text-foreground">{centre}</p>
            <p className="text-[11px] font-medium text-muted-foreground">{sub}</p>
          </div>
        </div>
      </div>
      <ul className="w-full min-w-0 flex-1 space-y-3 text-xs">
        {colored.map((d) => (
          <li key={d.name} className="space-y-1">
            <div className="flex items-center gap-2">
              <span className="size-2.5 shrink-0 rounded-sm" style={{ background: d.color }} />
              <span className="truncate font-medium text-foreground khmer-safe">{d.name}</span>
              <span className="ml-auto font-mono font-semibold tabular-nums text-foreground">{format(d.value)}</span>
              <span className="w-9 text-right font-mono text-[11px] text-muted-foreground tabular-nums">{d.pct}%</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
              <div className="h-full rounded-full transition-all" style={{ width: `${d.pct}%`, background: d.color }} />
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
