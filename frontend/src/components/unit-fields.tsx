"use client";

import { useAuth } from "@/components/auth-provider";
import { type Column, type Field, StatusBadge, useData, type Values } from "@/components/form";
import { fmtNumber } from "@/lib/format";

export interface Attribute { id: string; key: string; name_en: string; name_km: string | null; data_type: "TEXT" | "NUMBER" | "BOOLEAN" | "CHOICE" | "DATE"; unit_label: string | null; required: boolean; options: string[]; is_active: boolean; value?: string | null }
export interface UnitType { id: string; code: string; name_en: string; name_km: string | null; capacity: number; is_active: boolean; attributes: Attribute[] }
export interface PropertyOption { id: string; code: string; name_en: string; name_km: string | null; branch_id: string; buildings: { id: string; code: string; name_en: string; name_km: string | null }[] }
export interface Unit {
  id: string; code: string; property_id: string; property_code: string; property_name_en: string; property_name_km: string | null; building_id: string | null; building_code: string | null; floor: string | null;
  unit_type_id: string; type_name_en: string; type_name_km: string | null; capacity: number; size: string; size_unit: string; furnishing: string; base_price: string; price_period: string; currency: string;
  default_deposit: string; electricity_meter: string | null; water_meter: string | null; status: string; notes: string | null; row_version: number;
}

export const choices = (...values: string[]) => values.map((v) => ({ value: v, label: v }));
export const FREQUENCIES = choices("DAILY", "WEEKLY", "MONTHLY", "QUARTERLY", "ANNUAL");
/** Custom contractual periods need the General Manager. */
export const CHARGE_FREQUENCIES = [...FREQUENCIES, ...choices("MONTHS_2", "MONTHS_4", "MONTHS_5", "MONTHS_6", "MONTHS_18", "MONTHS_24")];

/** Attribute fields carry the type in their key, so only those of the chosen type show. */
const key = (typeId: string, k: string) => `attr:${typeId}:${k}`;

export function useUnitFields() {
  const { pick, tr } = useAuth();
  const types = useData<UnitType[]>("/unit-types").data ?? [];
  const properties = useData<PropertyOption[]>("/units/options").data ?? [];
  const attributes = types.flatMap((t) => t.attributes.filter((a) => a.is_active).map((a): Field => ({
    key: key(t.id, a.key), label: pick(a.name_en, a.name_km) + (a.unit_label ? ` (${a.unit_label})` : ""), hint: a.required ? "Needed before the unit can be let" : undefined,
    type: a.data_type === "NUMBER" ? "number" : a.data_type === "TEXT" ? "text" : a.data_type === "DATE" ? "date" : "select",
    options: a.data_type === "BOOLEAN" ? [{ value: "true", label: tr("Yes") }, { value: "false", label: tr("No") }] : choices(...a.options), when: (v) => v.unit_type_id === t.id,
  })));
  const common: Field[] = [
    { key: "building_id", label: "Building", type: "select", options: (v) => (properties.find((p) => p.id === v.property_id)?.buildings ?? []).map((b) => ({ value: b.id, label: `${b.code} · ${pick(b.name_en, b.name_km)}` })) },
    { key: "floor", label: "Floor" },
    { key: "size", label: "Size", type: "number", required: true },
    { key: "size_unit", label: "Size unit", type: "select", required: true, options: choices("SQM", "SQFT") },
    { key: "furnishing", label: "Furnishing", type: "select", required: true, options: choices("UNFURNISHED", "PARTLY", "FURNISHED") },
    { key: "default_deposit", label: "Default deposit", type: "number", required: true },
    { key: "electricity_meter", label: "Electricity meter no." },
    { key: "water_meter", label: "Water meter no." },
    ...attributes,
    { key: "notes", label: "Notes", type: "textarea" },
  ];
  const create: Field[] = [
    { key: "property_id", label: "Property", type: "select", required: true, options: properties.map((p) => ({ value: p.id, label: `${p.code} · ${pick(p.name_en, p.name_km)}` })) },
    { key: "unit_type_id", label: "Unit type", type: "select", required: true, options: types.filter((t) => t.is_active).map((t) => ({ value: t.id, label: pick(t.name_en, t.name_km) })) },
    { key: "code", label: "Code", required: true, placeholder: "A-101" },
    { key: "base_price", label: "Base price", type: "number", required: true },
    { key: "price_period", label: "Price per", type: "select", required: true, options: FREQUENCIES },
    { key: "currency", label: "Currency", required: true },
    ...common,
  ];
  return { types, properties, create, edit: common };
}

/** Form values → API body: the attr:… keys become `attributes`. */
export function unitBody(values: Values): Values {
  const out: Values = { attributes: {} };
  for (const [k, v] of Object.entries(values)) if (k.startsWith("attr:")) out.attributes[k.split(":")[2]] = v; else out[k] = v;
  return out;
}

export const unitValues = (u: Unit & { attributes: Attribute[] }): Values => ({ ...u, ...Object.fromEntries(u.attributes.map((a) => [key(u.unit_type_id, a.key), a.value])) });

export function useUnitColumns(): Column<Unit>[] {
  const { pick, tr } = useAuth();
  return [
    { label: "Code", sort: "code", cell: (u) => <span className="whitespace-nowrap font-mono text-xs font-semibold">{u.code}</span> },
    { label: "Property", cell: (u) => <div>{u.property_code}{u.building_code && ` / ${u.building_code}`}{u.floor && <span className="text-xs text-muted-foreground"> · {tr("Floor")} {u.floor}</span>}</div> },
    { label: "Type", cell: (u) => pick(u.type_name_en, u.type_name_km) },
    { label: "Size", sort: "size", align: "right", cell: (u) => <span className="whitespace-nowrap tabular-nums">{fmtNumber(u.size)} {u.size_unit === "SQM" ? "m²" : "ft²"}</span> },
    { label: "Base price", sort: "base_price", align: "right", cell: (u) => <span className="whitespace-nowrap tabular-nums">{fmtNumber(u.base_price, 2)} {u.currency}<span className="block text-xs text-muted-foreground">{tr(u.price_period)}</span></span> },
    { label: "Status", sort: "status", cell: (u) => <StatusBadge status={u.status} /> },
  ];
}
