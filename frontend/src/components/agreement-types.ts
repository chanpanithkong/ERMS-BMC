import type { Values } from "@/components/form";

export interface Line { unit_id: string | null; charge_code: string; kind: string; description: string | null; amount: string; frequency: string; start_date: string; end_date: string | null }
export interface Bill { period_start: string; period_end: string; due_date: string; total: string; items: (Omit<Line, "start_date" | "end_date"> & { full_amount: string; from: string; to: string; days: number; prorated: boolean })[] }
export interface Conflict { unit_code: string; agreement_id: string | null; agreement_no: string | null; status: string; start: string; end: string | null }
export interface Assessment { missing: string[]; conflicts: Conflict[]; discount_pct: string; reasons: string[]; approver_roles: string[] }
export interface Party { id?: string; tenant_id: string; tenant_code: string; name_en: string; name_km: string | null; tenant_status?: string; role: string; responsibilities: string | null }
export interface Version {
  id: string; version_no: number; version_status: string; effective_from: string; agreement_type: string; start_date: string; end_date: string | null; due_day: number; grace_days: number; notice_days: number;
  proration_method: string; billing_anchor: string; deposit_required: string; advance_rent: string; late_fee_rule: Values | null; terms: Record<string, string | null>; units: { unit_id: string; start: string; end: string | null }[];
  pricing: { charges: Values[]; escalations: Values[]; promotions: Values[]; rent_free: Values[] }; approved_by: string | null; signed_on: string | null; signatory: string | null; sign_method: string | null; content_hash: string | null; template_ref: string | null;
}
export interface Agreement {
  id: string; agreement_no: string | null; agreement_type: string; status: string; currency: string; start_date: string; end_date: string | null; property_id: string; property_code: string; property_name_en: string; property_name_km: string | null;
  tenant_en: string | null; tenant_km: string | null; term_flag: string | null; activation_block: string | null; deposit_waived: boolean; advance_waived: boolean; deposit_received: string; advance_received: string; cancel_reason: string | null;
  internal_notes: string | null; created_by: string | null; row_version: number; current: Version; versions: Version[]; parties: Party[];
  unit_rows: { id: string; unit_id: string; code: string; unit_status: string; floor: string | null; size: string; size_unit: string; occupancy_start: string; occupancy_end: string | null; moved_in_on: string | null }[];
  amendments: { id: string; amendment_no: number; status: string; effective_from: string; reason: string; changes: Values; impact: Impact; created_by: string | null }[];
  requests: { id: string; request_type: string; title: string; status: string; reason: string | null; approver_roles: string[]; requested_by: string | null; created_at: string; history: { action: string; username: string | null; comment: string | null; created_at: string }[] }[];
  pending_request: { id: string; request_type: string; can_decide: boolean } | null;
  inspections: { id: string; unit_code: string | null; status: string; scheduled_on: string; move_in_date: string | null }[];
}
export interface Impact { periods: { period_end: string; before: string; after: string }[]; before_total: string; after_total: string; deposit_before: string; deposit_after: string; retroactive: boolean }
export interface Options { defaults: Values | null; charges: { code: string; name_en: string; name_km: string | null }[]; tax_codes: { id: string; code: string; name_en: string; name_km: string | null }[] }

/** The free texts of a contract: [key, label]. */
export const TERM_TEXTS: [string, string][] = [
  ["renewal_terms", "Renewal"], ["escalation_terms", "Rent increases (text)"], ["utility_arrangements", "Water, electricity and services"], ["maintenance_responsibilities", "Maintenance"],
  ["service_charges", "Service charges"], ["tax_treatment", "Tax treatment"], ["fit_out", "Fit-out"], ["early_termination", "Early termination"], ["no_deposit_reason", "Reason if there is no deposit"], ["other_terms", "Other terms"],
];

export const addDays = (iso: string, days: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
