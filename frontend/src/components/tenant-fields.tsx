"use client";

import { useAuth } from "@/components/auth-provider";
import type { Address, Field } from "@/components/form";

export interface TenantRow { id: string; tenant_code: string; tenant_type: string; name_en: string; name_km: string | null; phone?: string | null; branch_code: string; status: string; created_at: string }

export const ID_FIELDS: Field[] = [
  { key: "id_type", label: "ID type", type: "select", required: true, options: ["NATIONAL_ID", "PASSPORT", "RESIDENCE_CARD", "DRIVING_LICENCE", "OTHER"].map((v) => ({ value: v, label: v })) },
  { key: "id_number", label: "ID number", required: true },
  { key: "issuing_country", label: "Issuing country", required: true },
  { key: "expiry_date", label: "Expiry date", type: "date" },
];

/** Fields of the tenant record itself. The type cannot change after registration. */
export function useTenantFields(fixedType?: string): Field[] {
  const { settings } = useAuth();
  const business = (v: { tenant_type?: string }) => (fixedType ?? v.tenant_type) === "BUSINESS";
  const person = (v: { tenant_type?: string }) => !business(v);
  return [
    { key: "name_en", label: "Name (EN)", required: true },
    { key: "name_km", label: "Name (KM)" },
    { key: "registration_no", label: "Registration no.", required: true, when: business },
    { key: "trading_name_en", label: "Trading name (EN)", when: business },
    { key: "trading_name_km", label: "Trading name (KM)", when: business },
    { key: "tax_identifier", label: "Tax identifier" },
    ...(settings?.collect_gender ? [{ key: "gender", label: "Gender", type: "select" as const, when: person, options: ["MALE", "FEMALE", "OTHER"].map((v) => ({ value: v, label: v })) }] : []),
    ...(settings?.collect_date_of_birth ? [{ key: "date_of_birth", label: "Date of birth", type: "date" as const, when: person }] : []),
    { key: "nationality", label: "Nationality", when: person },
    { key: "preferred_lang", label: "Preferred language", type: "select", required: true, options: [{ value: "km", label: "ខ្មែរ" }, { value: "en", label: "English" }] },
  ];
}

export interface Contact { id: string; contact_type: string; label: string | null; value: string; is_primary: boolean }
export interface TenantProfile extends TenantRow {
  trading_name_en: string | null; trading_name_km: string | null; preferred_lang: string; row_version: number; registration_no?: string | null; tax_identifier?: string | null;
  gender?: string | null; date_of_birth?: string | null; nationality?: string | null; contacts?: Contact[];
  addresses?: { id: string; address_type: string; address: Address }[];
  relationships?: { id: string; relation_type: string; related_tenant_id: string | null; name: string; phone: string | null; email: string | null; details: string | null }[];
  identifications?: { id: string; id_type: string; number_masked: string; issuing_country: string; expiry_date: string | null }[];
  notes?: { id: string; kind: string; category: string; note_date: string; body: string; status: string; author: string | null }[];
}
