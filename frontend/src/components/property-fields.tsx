"use client";

import { useAuth } from "@/components/auth-provider";
import { type Address, type Field, useData, useOptions } from "@/components/form";

export interface Building { id: string; code: string; name_en: string; name_km: string | null; floor_labels: string[]; is_active: boolean }
export interface Property {
  id: string; code: string; name_en: string; name_km: string | null; address: Address; status: string; row_version: number; branch_id: string; branch_code: string;
  property_type_id: string; type_name_en: string; type_name_km: string | null; manager_user_id: string | null; manager_name: string | null; owner_entity: string | null;
  floors: number | null; description: string | null; acquisition_date: string | null; registration_no: string | null; notes: string | null; buildings?: Building[];
}
export interface TypeRow { id: string; code: string; name_en: string; name_km: string | null; is_active: boolean }

export function usePropertyFields(): { fields: Field[]; types: { value: string; label: string }[] } {
  const { branches, pick, can } = useAuth();
  const typeRows = useData<TypeRow[]>("/property-types");
  const managers = useData<{ id: string; name_en: string; name_km: string | null }[]>(can("properties", "update") ? "/property-managers" : null);
  const types = (typeRows.data ?? []).filter((t) => t.is_active).map((t) => ({ value: t.id, label: pick(t.name_en, t.name_km) }));
  const managerOptions = useOptions(managers.data, (m) => m.id, (m) => pick(m.name_en, m.name_km));
  return {
    types,
    fields: [
      { key: "code", label: "Code", required: true, placeholder: "P-01" },
      { key: "property_type_id", label: "Type", type: "select", required: true, options: types },
      { key: "name_en", label: "Name (EN)", required: true },
      { key: "name_km", label: "Name (KM)" },
      { key: "branch_id", label: "Branch", type: "select", required: true, options: branches.map((b) => ({ value: b.id, label: `${b.code} · ${pick(b.name_en, b.name_km)}` })) },
      { key: "manager_user_id", label: "Property manager", type: "select", options: managerOptions },
      { key: "owner_entity", label: "Owner or management entity" },
      { key: "floors", label: "Number of floors", type: "number" },
      { key: "acquisition_date", label: "Acquisition date", type: "date" },
      { key: "registration_no", label: "Registration no." },
      { key: "address", label: "Address", type: "address" },
      { key: "description", label: "Description", type: "textarea" },
      { key: "notes", label: "Notes", type: "textarea" },
    ],
  };
}
