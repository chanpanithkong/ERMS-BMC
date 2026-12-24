"use client";

// Small selects used by the operations pages.
import { useAuth } from "@/components/auth-provider";
import { useData } from "@/components/form";

export interface PropertyRow { id: string; code: string; name_en: string; name_km: string | null; company_id: string; branch_id: string }
export interface UnitRow { id: string; code: string; status: string; property_id: string }

/** Properties of the chosen branch, as select options. */
export function useProperties() {
  const { activeBranchId, pick } = useAuth();
  const { data } = useData<PropertyRow[]>(`/properties?page_size=200${activeBranchId ? `&branch_id=${activeBranchId}` : ""}`);
  const rows = data ?? [];
  return { rows, options: rows.map((p) => ({ value: p.id, label: `${p.code} · ${pick(p.name_en, p.name_km)}` })) };
}

/** All units the user may see; filter by the chosen property in the form. */
export function useUnits(active = true) {
  const { data } = useData<UnitRow[]>(active ? "/units?page_size=200" : null);
  const rows = data ?? [];
  return { rows, of: (propertyId?: string | null) => rows.filter((u) => !propertyId || u.property_id === propertyId).map((u) => ({ value: u.id, label: u.code })) };
}
