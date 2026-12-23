"use client";

import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import { ArrowDown, ArrowUp, ArrowUpDown, Check, ChevronDown, ChevronLeft, ChevronRight, Search, X } from "lucide-react";
import { useAuth } from "@/components/auth-provider";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export type TooltipSide = "top" | "bottom" | "left" | "right";

export function Tooltip({
  content,
  side = "top",
  delay = 140,
  className,
  children,
}: {
  content?: React.ReactNode;
  side?: TooltipSide;
  delay?: number;
  className?: string;
  children: React.ReactElement;
}) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number; visible: boolean }>({
    top: 0,
    left: 0,
    visible: false,
  });
  const targetRef = useRef<HTMLElement | null>(null);
  const tipRef = useRef<HTMLDivElement | null>(null);
  const timerRef = useRef<number | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const hide = useCallback(() => {
    clearTimer();
    setOpen(false);
    setCoords((prev) => (prev.visible ? { ...prev, visible: false } : prev));
  }, [clearTimer]);

  const showSoon = useCallback(
    (el: HTMLElement) => {
      targetRef.current = el;
      clearTimer();
      timerRef.current = window.setTimeout(() => {
        setOpen(true);
      }, delay);
    },
    [clearTimer, delay]
  );

  useEffect(() => clearTimer, [clearTimer]);

  useEffect(() => {
    if (!open) return;
    const onScrollOrResize = () => hide();
    window.addEventListener("scroll", onScrollOrResize, true);
    window.addEventListener("resize", onScrollOrResize);
    return () => {
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
    };
  }, [open, hide]);

  useLayoutEffect(() => {
    if (!open || !targetRef.current || !tipRef.current) return;
    const rect = targetRef.current.getBoundingClientRect();
    const tipRect = tipRef.current.getBoundingClientRect();
    const gap = 8;
    const pad = 8;

    let placement = side;
    if (side === "top" && rect.top < tipRect.height + gap + pad) placement = "bottom";
    else if (side === "bottom" && window.innerHeight - rect.bottom < tipRect.height + gap + pad) placement = "top";
    else if (side === "left" && rect.left < tipRect.width + gap + pad) placement = "right";
    else if (side === "right" && window.innerWidth - rect.right < tipRect.width + gap + pad) placement = "left";

    let top = 0;
    let left = 0;
    if (placement === "top" || placement === "bottom") {
      top = placement === "top" ? rect.top - tipRect.height - gap : rect.bottom + gap;
      left = rect.left + rect.width / 2 - tipRect.width / 2;
      left = Math.max(pad, Math.min(left, window.innerWidth - tipRect.width - pad));
      top = Math.max(pad, Math.min(top, window.innerHeight - tipRect.height - pad));
    } else {
      left = placement === "left" ? rect.left - tipRect.width - gap : rect.right + gap;
      top = rect.top + rect.height / 2 - tipRect.height / 2;
      top = Math.max(pad, Math.min(top, window.innerHeight - tipRect.height - pad));
      left = Math.max(pad, Math.min(left, window.innerWidth - tipRect.width - pad));
    }

    setCoords({ top, left, visible: true });
  }, [open, side, content]);

  if (content === undefined || content === null || content === "") {
    return children;
  }

  const childProps = (children.props ?? {}) as Record<string, unknown>;
  const isDisabled = Boolean(childProps.disabled);

  const handlers = {
    onMouseEnter: (e: React.MouseEvent<HTMLElement>) => {
      showSoon(e.currentTarget);
      if (typeof childProps.onMouseEnter === "function") (childProps.onMouseEnter as (ev: React.MouseEvent<HTMLElement>) => void)(e);
    },
    onMouseLeave: (e: React.MouseEvent<HTMLElement>) => {
      hide();
      if (typeof childProps.onMouseLeave === "function") (childProps.onMouseLeave as (ev: React.MouseEvent<HTMLElement>) => void)(e);
    },
    onFocus: (e: React.FocusEvent<HTMLElement>) => {
      targetRef.current = e.currentTarget;
      clearTimer();
      setOpen(true);
      if (typeof childProps.onFocus === "function") (childProps.onFocus as (ev: React.FocusEvent<HTMLElement>) => void)(e);
    },
    onBlur: (e: React.FocusEvent<HTMLElement>) => {
      hide();
      if (typeof childProps.onBlur === "function") (childProps.onBlur as (ev: React.FocusEvent<HTMLElement>) => void)(e);
    },
    onPointerDown: (e: React.PointerEvent<HTMLElement>) => {
      hide();
      if (typeof childProps.onPointerDown === "function") (childProps.onPointerDown as (ev: React.PointerEvent<HTMLElement>) => void)(e);
    },
  };

  const trigger = isDisabled ? (
    <span
      className={cn(
        "inline-flex shrink-0",
        typeof childProps.className === "string" && childProps.className.includes("w-full") && "w-full"
      )}
      onMouseEnter={(e) => showSoon(e.currentTarget)}
      onMouseLeave={hide}
      onPointerDown={hide}
    >
      {children}
    </span>
  ) : (
    React.cloneElement(children, handlers as Partial<unknown>)
  );

  const portal =
    open && typeof document !== "undefined"
      ? createPortal(
          <div
            ref={tipRef}
            role="tooltip"
            style={{ top: coords.top, left: coords.left }}
            className={cn(
              "pointer-events-none fixed z-[100] max-w-xs rounded-lg border border-white/10 bg-slate-900 px-2.5 py-1.5 text-[11px] font-medium leading-snug text-white shadow-lg transition-opacity duration-100 dark:border-border dark:bg-popover dark:text-popover-foreground khmer-safe",
              coords.visible ? "opacity-100" : "opacity-0",
              className
            )}
          >
            {content}
          </div>,
          document.body
        )
      : null;

  return (
    <>
      {trigger}
      {portal}
    </>
  );
}

export function Card({
  className,
  interactive = false,
  children,
}: {
  className?: string;
  interactive?: boolean;
  children: React.ReactNode;
}) {
  return (
    <div
      data-slot="card"
      className={cn(
        "rounded-xl border border-border bg-card text-card-foreground shadow-[0_1px_2px_0_rgb(0_0_0/0.04)]",
        interactive && "transition-all hover:-translate-y-px hover:border-primary/30 hover:shadow-md",
        className
      )}
    >
      {children}
    </div>
  );
}

export function StatCard({
  label,
  value,
  subvalue,
  footer,
  icon,
  accent = "emerald",
}: {
  label: string;
  value: React.ReactNode;
  subvalue?: React.ReactNode;
  footer?: React.ReactNode;
  icon: React.ReactNode;
  accent?: "emerald" | "gold" | "info" | "success" | "danger" | "warning" | "blue" | "amber" | "rose" | "indigo";
}) {
  const { tr } = useAuth();
  const ringMap: Record<string, string> = {
    emerald: "bg-accent text-primary",
    default: "bg-accent text-primary",
    gold: "bg-gold/15 text-gold-foreground",
    amber: "bg-gold/15 text-gold-foreground",
    info: "bg-info-soft text-info",
    blue: "bg-info-soft text-info",
    indigo: "bg-info-soft text-info",
    success: "bg-success-soft text-success",
    warning: "bg-warning-soft text-warning",
    danger: "bg-danger-soft text-danger",
    rose: "bg-danger-soft text-danger",
  };
  return (
    <Card
      interactive
      className="relative h-full overflow-hidden bg-gradient-to-b from-card to-muted/30 p-4"
    >
      <div className="flex items-start justify-between gap-3">
        <p className="text-[13px] font-medium text-muted-foreground khmer-safe">{tr(label)}</p>
        <span className={cn("grid size-8 shrink-0 place-items-center rounded-lg", ringMap[accent] ?? ringMap.emerald)}>
          {icon}
        </span>
      </div>
      <div className="mt-2 text-[1.65rem] font-semibold tracking-tight text-foreground tabular-nums">{value}</div>
      {subvalue && <p className="mt-0.5 text-xs font-medium text-muted-foreground tabular-nums khmer-safe">{typeof subvalue === "string" ? tr(subvalue) : subvalue}</p>}
      {footer && <div className="mt-2 border-t border-border/60 pt-2 text-xs text-muted-foreground">{footer}</div>}
    </Card>
  );
}

export function Section({
  title,
  description,
  actions,
  children,
  className,
  flush = false,
}: {
  title: string;
  description?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
  flush?: boolean;
}) {
  const { tr } = useAuth();
  return (
    <Card className={cn("overflow-hidden", className)}>
      <div className="flex flex-wrap items-start justify-between gap-2 px-5 pt-4 pb-3">
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold tracking-tight text-foreground khmer-safe">{tr(title)}</h2>
          {description && <p className="mt-0.5 text-xs text-muted-foreground khmer-safe">{tr(description)}</p>}
        </div>
        {actions}
      </div>
      <div className={cn(flush ? "border-t border-border" : "px-5 pb-5")}>{children}</div>
    </Card>
  );
}

export function Button({
  variant = "primary",
  size = "md",
  className,
  tooltip,
  tooltipSide = "top",
  title,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "outline" | "danger" | "ghost";
  size?: "sm" | "md" | "lg";
  tooltip?: React.ReactNode;
  tooltipSide?: TooltipSide;
}) {
  const variants = {
    primary: "border border-primary bg-primary text-primary-foreground shadow-sm hover:bg-primary/90",
    secondary: "border border-primary bg-primary text-primary-foreground shadow-sm hover:bg-primary/90",
    outline: "border border-input bg-background text-foreground shadow-sm hover:bg-accent hover:text-accent-foreground hover:border-primary/40",
    danger: "border border-destructive bg-destructive text-white shadow-sm hover:bg-destructive/90",
    ghost: "border border-border bg-secondary text-secondary-foreground shadow-sm hover:bg-accent hover:text-accent-foreground hover:border-primary/30",
  };
  const sizes = {
    sm: "h-8 px-3 text-xs",
    md: "h-9 px-3.5 text-sm",
    lg: "min-h-[48px] px-5 text-sm",
  };
  const tipContent = tooltip ?? title;
  const resolvedAriaLabel = props["aria-label"] ?? (typeof tipContent === "string" ? tipContent : undefined);
  const btn = (
    <button
      className={cn(
        "inline-flex cursor-pointer items-center justify-center gap-2 rounded-lg font-medium transition-all active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50",
        variants[variant],
        sizes[size],
        className
      )}
      aria-label={resolvedAriaLabel}
      {...props}
    />
  );
  if (!tipContent) return btn;
  return (
    <Tooltip content={tipContent} side={tooltipSide}>
      {btn}
    </Tooltip>
  );
}

export function Input({ className, placeholder, ...props }: React.ComponentProps<"input">) {
  const { tr } = useAuth();
  return (
    <input
      data-slot="input"
      placeholder={placeholder ? tr(placeholder) : undefined}
      className={cn(
        "flex h-9 w-full min-w-0 rounded-lg border border-input bg-card px-3 py-1.5 text-sm text-foreground shadow-sm transition-colors placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/25 focus-visible:outline-none disabled:opacity-50",
        className
      )}
      {...props}
    />
  );
}

interface ParsedOption {
  value: string;
  label: string;
  disabled: boolean;
  group?: string;
}

function flattenNodeText(node: React.ReactNode): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(flattenNodeText).join("");
  if (React.isValidElement(node)) {
    return flattenNodeText((node.props as { children?: React.ReactNode })?.children);
  }
  return "";
}

function extractSelectOptions(children: React.ReactNode, group?: string): ParsedOption[] {
  const out: ParsedOption[] = [];
  React.Children.forEach(children, (child) => {
    if (!React.isValidElement(child)) return;
    const props = (child.props ?? {}) as {
      value?: string | number;
      label?: string;
      disabled?: boolean;
      children?: React.ReactNode;
    };
    if (child.type === React.Fragment) {
      out.push(...extractSelectOptions(props.children, group));
    } else if (child.type === "optgroup") {
      out.push(...extractSelectOptions(props.children, props.label || group));
    } else if (child.type === "option") {
      const text = flattenNodeText(props.children);
      const val = props.value !== undefined ? String(props.value) : text;
      out.push({
        value: val,
        label: text || val,
        disabled: Boolean(props.disabled),
        group,
      });
    } else if (props.children) {
      out.push(...extractSelectOptions(props.children, group));
    }
  });
  return out;
}

export function Select({
  className,
  children,
  value,
  defaultValue,
  onChange,
  disabled,
  required,
  compact = false,
  searchable,
  "aria-label": ariaLabel,
  id,
  name,
  ...rest
}: React.ComponentProps<"select"> & { compact?: boolean; searchable?: boolean }) {
  const { tr } = useAuth();
  const [open, setOpen] = useState(false);
  const [internalVal, setInternalVal] = useState(
    defaultValue !== undefined ? String(defaultValue) : ""
  );
  const [search, setSearch] = useState("");
  const [coords, setCoords] = useState<{ top: number; left: number; width: number; ready: boolean }>({
    top: 0,
    left: 0,
    width: 180,
    ready: false,
  });

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);
  const searchRef = useRef<HTMLInputElement | null>(null);

  const options = useMemo(() => extractSelectOptions(children), [children]);
  const isControlled = value !== undefined;
  const currentValue = isControlled
    ? String(value ?? "")
    : internalVal || (options[0]?.value ?? "");

  const selectedOption = useMemo(
    () => options.find((o) => o.value === currentValue) ?? null,
    [options, currentValue]
  );

  const showSearch = searchable ?? options.length >= 8;
  const filteredOptions = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return options;
    return options.filter(
      (o) =>
        o.label.toLowerCase().includes(q) ||
        tr(o.label).toLowerCase().includes(q) ||
        o.value.toLowerCase().includes(q) ||
        (o.group || "").toLowerCase().includes(q)
    );
  }, [options, search, tr]);

  const updatePosition = useCallback(() => {
    if (!triggerRef.current) return;
    const rect = triggerRef.current.getBoundingClientRect();
    const minW = compact ? Math.max(rect.width, 96) : Math.max(rect.width, 200);
    const width = Math.min(Math.max(rect.width, minW), window.innerWidth - 16);
    const estHeight = Math.min(options.length * 36 + (showSearch ? 52 : 16), 300);
    const spaceBelow = window.innerHeight - rect.bottom - 8;
    const spaceAbove = rect.top - 8;
    const openUp = spaceBelow < Math.min(estHeight, 220) && spaceAbove > spaceBelow;
    const menuHeight = menuRef.current?.getBoundingClientRect().height ?? estHeight;
    const top = openUp
      ? Math.max(8, rect.top - menuHeight - 6)
      : Math.min(window.innerHeight - menuHeight - 8, rect.bottom + 6);
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    setCoords({ top, left, width, ready: true });
  }, [compact, options.length, showSearch]);

  useLayoutEffect(() => {
    if (!open) {
      setCoords((prev) => (prev.ready ? { ...prev, ready: false } : prev));
      return;
    }
    updatePosition();
    const raf = window.requestAnimationFrame(() => {
      updatePosition();
      if (showSearch) searchRef.current?.focus();
    });
    return () => window.cancelAnimationFrame(raf);
  }, [open, updatePosition, showSearch, filteredOptions.length]);

  useEffect(() => {
    if (!open) return;
    const onMouseDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (triggerRef.current?.contains(target) || menuRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    const onScrollOrResize = (e: Event) => {
      if (e.target instanceof Node && menuRef.current?.contains(e.target)) return;
      updatePosition();
    };
    window.addEventListener("mousedown", onMouseDown);
    window.addEventListener("keydown", onKeyDown, true);
    window.addEventListener("scroll", onScrollOrResize, true);
    window.addEventListener("resize", onScrollOrResize);
    return () => {
      window.removeEventListener("mousedown", onMouseDown);
      window.removeEventListener("keydown", onKeyDown, true);
      window.removeEventListener("scroll", onScrollOrResize, true);
      window.removeEventListener("resize", onScrollOrResize);
    };
  }, [open, updatePosition]);

  const handleSelect = (nextVal: string) => {
    if (!isControlled) setInternalVal(nextVal);
    if (onChange) {
      const syntheticEvent = {
        target: { value: nextVal, name: name || "", id: id || "" },
        currentTarget: { value: nextVal, name: name || "", id: id || "" },
      } as unknown as React.ChangeEvent<HTMLSelectElement>;
      onChange(syntheticEvent);
    }
    setOpen(false);
    setSearch("");
  };

  const displayLabel = selectedOption ? tr(selectedOption.label) : (options[0] ? tr(options[0].label) : tr("Select..."));
  const isPlaceholder = currentValue === "" && selectedOption?.value === "";

  const portal =
    open && typeof document !== "undefined"
      ? createPortal(
          <div
            ref={menuRef}
            role="listbox"
            aria-label={ariaLabel || name || "Options"}
            style={{
              top: coords.top,
              left: coords.left,
              width: coords.width,
            }}
            className={cn(
              "fixed z-[130] overflow-hidden rounded-xl border border-border bg-popover text-popover-foreground shadow-xl transition-opacity duration-75",
              coords.ready ? "opacity-100" : "opacity-0"
            )}
          >
            {showSearch && (
              <div className="border-b border-border bg-muted/30 p-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
                  <input
                    ref={searchRef}
                    type="text"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder={tr("Search options...")}
                    className="h-8 w-full rounded-lg border border-input bg-card pl-8 pr-2.5 text-xs text-foreground placeholder:text-muted-foreground focus-visible:border-ring focus-visible:outline-none khmer-safe"
                  />
                </div>
              </div>
            )}
            <div className="max-h-64 overflow-y-auto p-1.5 space-y-0.5">
              {filteredOptions.length === 0 ? (
                <div className="px-3 py-4 text-center text-xs text-muted-foreground khmer-safe">{tr("No matching options")}</div>
              ) : (
                filteredOptions.map((opt, idx) => {
                  const selected = opt.value === currentValue;
                  const showGroup = opt.group && (idx === 0 || filteredOptions[idx - 1]?.group !== opt.group);
                  return (
                    <React.Fragment key={`${opt.value}-${idx}`}>
                      {showGroup && (
                        <div className="px-2.5 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground">
                          {opt.group}
                        </div>
                      )}
                      <button
                        type="button"
                        role="option"
                        aria-selected={selected}
                        disabled={opt.disabled}
                        onClick={() => !opt.disabled && handleSelect(opt.value)}
                        className={cn(
                          "flex w-full cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-45",
                          compact ? "text-xs py-1.5" : "text-xs sm:text-[13px]",
                          selected
                            ? "bg-accent text-accent-foreground font-semibold"
                            : "text-foreground hover:bg-muted/65"
                        )}
                      >
                        <span className="min-w-0 flex-1 truncate khmer-safe">{tr(opt.label)}</span>
                        {selected && <Check className="size-3.5 shrink-0 text-primary" />}
                      </button>
                    </React.Fragment>
                  );
                })
              )}
            </div>
          </div>,
          document.body
        )
      : null;

  return (
    <div className={cn("relative w-full", className)}>
      {required && (
        <select
          tabIndex={-1}
          aria-hidden="true"
          name={name}
          required={required}
          value={currentValue}
          onChange={() => {}}
          className="pointer-events-none absolute inset-0 h-full w-full opacity-0"
        >
          {children}
        </select>
      )}
      <button
        ref={triggerRef}
        id={id}
        type="button"
        disabled={disabled}
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        data-slot="select"
        onClick={() => {
          if (disabled) return;
          setSearch("");
          setOpen((v) => !v);
        }}
        className={cn(
          "relative z-10 flex w-full cursor-pointer items-center justify-between gap-2 border border-input bg-card text-left shadow-sm transition-colors hover:border-primary/40 hover:bg-accent/30 focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/25 focus-visible:outline-none disabled:cursor-not-allowed disabled:opacity-50",
          compact ? "h-7 rounded-md pl-2.5 pr-2 text-xs" : "h-9 rounded-lg px-3 text-sm",
          open && "border-ring ring-2 ring-ring/25",
          isPlaceholder ? "text-muted-foreground" : "text-foreground"
        )}
        {...(rest as React.ButtonHTMLAttributes<HTMLButtonElement>)}
      >
        <span className="min-w-0 flex-1 truncate khmer-safe">{displayLabel}</span>
        <ChevronDown
          className={cn(
            "shrink-0 text-muted-foreground transition-transform duration-150",
            compact ? "size-3" : "size-4",
            open && "rotate-180 text-foreground"
          )}
        />
      </button>
      {portal}
    </div>
  );
}

export function Badge({
  tone = "slate",
  dot = false,
  className,
  children,
}: {
  tone?: "slate" | "blue" | "emerald" | "amber" | "rose" | "indigo" | "gold";
  dot?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  const { tr } = useAuth();
  const tones = {
    slate: "bg-secondary text-secondary-foreground border-border",
    blue: "bg-info-soft text-info border-info/25",
    indigo: "bg-accent text-accent-foreground border-primary/25",
    emerald: "bg-success-soft text-success border-success/25",
    amber: "bg-warning-soft text-warning border-warning/30",
    rose: "bg-danger-soft text-danger border-danger/25",
    gold: "bg-gold/15 text-gold-foreground border-gold/30",
  };
  const dotColors = {
    slate: "bg-muted-foreground",
    blue: "bg-info",
    indigo: "bg-primary",
    emerald: "bg-success",
    amber: "bg-warning",
    rose: "bg-danger",
    gold: "bg-gold",
  };
  const label = typeof children === "string" ? tr(children) : children;
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1.5 rounded-full border px-2 text-[11px] font-medium whitespace-nowrap khmer-safe",
        tones[tone],
        className
      )}
    >
      {dot && <span className={cn("size-1.5 rounded-full", dotColors[tone])} />}
      {label}
    </span>
  );
}

export function statusTone(status: string): "slate" | "blue" | "emerald" | "amber" | "rose" | "indigo" {
  const s = status.toUpperCase();
  if (["PAID", "DELIVERED", "APPROVED", "COMPLETED", "RECEIVED", "READY_FOR_PICKUP", "PASS", "POSTED", "ACTIVE", "RESOLVED"].includes(s)) return "emerald";
  if (["IN_PROGRESS", "CONFIRMED", "CHECKED_IN", "SENT", "CONVERTED", "PROSPECT", "INVITED", "CONFIDENTIAL"].includes(s)) return "blue";
  if (["WAITING_FOR_PARTS", "PENDING_APPROVAL", "PARTIAL", "PARTIAL_RECEIVED", "ON_HOLD", "QUALITY_INSPECTION", "ATTENTION", "PENDING_SUPERVISOR_APPROVAL", "PENDING", "ROUTED", "OPEN"].includes(s)) return "amber";
  if (["CANCELLED", "REJECTED", "OVERDUE", "UNPAID", "NO_SHOW", "FAIL", "FLAGGED", "RESTRICTED", "DENIED"].includes(s)) return "rose";
  return "slate";
}

// Open dialogs, topmost last: Escape closes only the top one.
const openModals: symbol[] = [];

export function Modal({
  open,
  onClose,
  title,
  children,
  maxWidth = "max-w-2xl",
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: React.ReactNode;
  maxWidth?: string;
}) {
  const { tr } = useAuth();
  const closeRef = useRef(onClose);
  useEffect(() => {
    closeRef.current = onClose;
  });
  useEffect(() => {
    if (!open) return;
    const me = Symbol();
    openModals.push(me);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && openModals.at(-1) === me) closeRef.current();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      openModals.splice(openModals.indexOf(me), 1);
    };
  }, [open]);
  if (!open || typeof document === "undefined") return null;
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-sm">
      <div role="dialog"
        aria-modal="true"
        aria-label={tr(title)}
        className={cn("w-full rounded-xl border border-border bg-card text-card-foreground shadow-xl max-h-[90vh] flex flex-col overflow-hidden", maxWidth)}>
        <div className="flex items-center justify-between border-b border-border bg-muted/50 px-6 py-4">
          <h3 className="text-lg font-semibold khmer-safe">{tr(title)}</h3>
          <Tooltip content={tr("Close (Esc)")} side="left">
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="grid size-8 cursor-pointer place-items-center rounded-lg border border-border bg-card text-muted-foreground shadow-sm transition-colors hover:bg-accent hover:text-foreground"
            >
              <X className="size-4" />
            </button>
          </Tooltip>
        </div>
        <div className="overflow-y-auto p-6">{children}</div>
      </div>
    </div>,
    document.body
  );
}

export function PageHeader({
  title,
  subtitle,
  action,
  icon: Icon,
}: {
  title: string;
  subtitle?: string;
  action?: React.ReactNode;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  const { tr } = useAuth();
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="flex items-center gap-3 min-w-0">
        {Icon && (
          <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-accent text-primary">
            <Icon className="size-5" />
          </span>
        )}
        <div className="min-w-0">
          <h1 className="truncate text-2xl font-semibold tracking-tight text-foreground khmer-safe">{tr(title)}</h1>
          {subtitle && <p className="mt-1 max-w-3xl text-sm text-muted-foreground khmer-safe">{tr(subtitle)}</p>}
        </div>
      </div>
      {action && <div className="flex flex-wrap items-center gap-2">{action}</div>}
    </div>
  );
}

function _readSortVal(item: unknown, path: string): unknown {
  if (item == null) return null;
  if (Array.isArray(item)) {
    const idx = Number(path);
    return Number.isInteger(idx) ? item[idx] : null;
  }
  if (typeof item === "object") {
    let cur: unknown = item;
    for (const part of path.split(".")) {
      if (cur == null || typeof cur !== "object") return null;
      cur = (cur as Record<string, unknown>)[part];
    }
    return cur;
  }
  return item;
}

function _compareSortVals(a: unknown, b: unknown): number {
  const aEmpty = a === null || a === undefined || a === "";
  const bEmpty = b === null || b === undefined || b === "";
  if (aEmpty && bEmpty) return 0;
  if (aEmpty) return 1;
  if (bEmpty) return -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  if (typeof a === "boolean" && typeof b === "boolean") return Number(a) - Number(b);
  const aNum = typeof a === "string" && /^-?\d+(\.\d+)?$/.test(a.trim()) ? Number(a) : NaN;
  const bNum = typeof b === "string" && /^-?\d+(\.\d+)?$/.test(b.trim()) ? Number(b) : NaN;
  if (!Number.isNaN(aNum) && !Number.isNaN(bNum)) return aNum - bNum;
  return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
}

export interface SortPaginationHandle {
  sortKey: string | null;
  sortDir: "asc" | "desc";
  toggleSort: (key: string) => void;
}

export function usePagination<T>(items: T[], defaultPageSize = 10) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(defaultPageSize);
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");

  const toggleSort = useCallback(
    (key: string) => {
      setPage(1);
      if (sortKey === key) {
        if (sortDir === "asc") {
          setSortDir("desc");
        } else {
          setSortKey(null);
          setSortDir("asc");
        }
      } else {
        setSortKey(key);
        setSortDir("asc");
      }
    },
    [sortKey, sortDir]
  );

  const sortedItems = useMemo(() => {
    if (!sortKey) return items;
    const copy = [...items];
    copy.sort((a, b) => {
      const av = _readSortVal(a, sortKey);
      const bv = _readSortVal(b, sortKey);
      const aEmpty = av === null || av === undefined || av === "";
      const bEmpty = bv === null || bv === undefined || bv === "";
      if (aEmpty && bEmpty) return 0;
      if (aEmpty) return 1;
      if (bEmpty) return -1;
      const cmp = _compareSortVals(av, bv);
      return sortDir === "asc" ? cmp : -cmp;
    });
    return copy;
  }, [items, sortKey, sortDir]);

  const totalItems = sortedItems.length;
  const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));

  useEffect(() => {
    if (page > totalPages) setPage(totalPages);
  }, [page, totalPages]);

  const pagedItems = useMemo(() => {
    const start = (page - 1) * pageSize;
    return sortedItems.slice(start, start + pageSize);
  }, [sortedItems, page, pageSize]);

  return { page, setPage, pageSize, setPageSize, totalPages, totalItems, pagedItems, sortKey, sortDir, toggleSort };
}

export function Th({
  sortKey,
  pager,
  align = "left",
  className,
  children,
}: {
  sortKey?: string;
  pager?: SortPaginationHandle;
  align?: "left" | "right" | "center";
  className?: string;
  children: React.ReactNode;
}) {
  const { tr } = useAuth();
  const alignCls = align === "right" ? "text-right" : align === "center" ? "text-center" : "text-left";
  const label = typeof children === "string" ? tr(children) : children;
  if (!sortKey || !pager) {
    return <th className={cn("py-3 px-2 khmer-safe", alignCls, className)}>{label}</th>;
  }
  const active = pager.sortKey === sortKey;
  const Icon = active ? (pager.sortDir === "asc" ? ArrowUp : ArrowDown) : ArrowUpDown;
  const tipText = !active
    ? tr("Click to sort ascending")
    : pager.sortDir === "asc"
    ? tr("Sorted ascending — click for descending")
    : tr("Sorted descending — click to clear sort");
  return (
    <th className={cn("py-3 px-2 select-none khmer-safe", alignCls, className)}>
      <Tooltip content={tipText} side="top">
        <button
          type="button"
          onClick={() => pager.toggleSort(sortKey)}
          className={cn(
            "inline-flex cursor-pointer items-center gap-1 uppercase transition-colors hover:text-foreground",
            align === "right" && "flex-row-reverse",
            active && "text-primary font-bold"
          )}
        >
          <span>{label}</span>
          <Icon className={cn("size-3 shrink-0", active ? "opacity-100" : "opacity-45")} />
        </button>
      </Tooltip>
    </th>
  );
}

export function PaginationBar({
  page,
  totalPages,
  totalItems,
  pageSize,
  onPageChange,
  onPageSizeChange,
}: {
  page: number;
  totalPages: number;
  totalItems: number;
  pageSize: number;
  onPageChange: (p: number) => void;
  onPageSizeChange?: (s: number) => void;
}) {
  const { tr } = useAuth();
  const start = totalItems === 0 ? 0 : (page - 1) * pageSize + 1;
  const end = Math.min(totalItems, page * pageSize);

  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-border pt-3 text-xs text-muted-foreground">
      <span className="tabular-nums khmer-safe">
        <b className="font-semibold text-foreground">{start}–{end}</b> {tr("of")}{" "}
        <b className="font-semibold text-foreground">{totalItems}</b> {tr("records")}
      </span>
      <div className="flex items-center gap-2">
        {onPageSizeChange && (
          <div className="flex items-center gap-1.5 khmer-safe">
            <span>{tr("Rows")}:</span>
            <Tooltip content={tr("Rows per page")} side="top">
              <div className="w-[68px]">
                <Select
                  compact
                  searchable={false}
                  aria-label={tr("Rows per page")}
                  value={String(pageSize)}
                  onChange={(e) => {
                    onPageSizeChange(Number(e.target.value));
                    onPageChange(1);
                  }}
                >
                  {[10, 25, 50].map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </Select>
              </div>
            </Tooltip>
          </div>
        )}
        <span className="tabular-nums khmer-safe">
          {tr("Page")} {page} {tr("of")} {totalPages}
        </span>
        <div className="flex items-center gap-1">
          <Tooltip content={tr("Previous page")} side="top">
            <button
              type="button"
              disabled={page <= 1}
              onClick={() => onPageChange(page - 1)}
              aria-label="Previous page"
              className="grid size-7 cursor-pointer place-items-center rounded-md border border-input bg-background text-foreground shadow-sm transition-colors hover:bg-accent hover:border-primary/40 disabled:pointer-events-none disabled:opacity-45"
            >
              <ChevronLeft className="size-3.5" />
            </button>
          </Tooltip>
          <Tooltip content={tr("Next page")} side="top">
            <button
              type="button"
              disabled={page >= totalPages}
              onClick={() => onPageChange(page + 1)}
              aria-label="Next page"
              className="grid size-7 cursor-pointer place-items-center rounded-md border border-input bg-background text-foreground shadow-sm transition-colors hover:bg-accent hover:border-primary/40 disabled:pointer-events-none disabled:opacity-45"
            >
              <ChevronRight className="size-3.5" />
            </button>
          </Tooltip>
        </div>
      </div>
    </div>
  );
}
