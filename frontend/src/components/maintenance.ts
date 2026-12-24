import { choices, type Pending } from "@/components/finance";

export const PRIORITIES = choices("LOW", "NORMAL", "HIGH", "URGENT");
export interface MaintenanceOptions { categories: { id: string; name_en: string; name_km: string | null }[]; contractors: { id: string; name: string; services: string | null }[]; staff: { id: string; username: string; name: string; role: string }[] }
export interface Ticket {
  id: string; request_no: string; title: string; description: string; status: string; priority: string; is_emergency: boolean; source: string; property_code: string; property_en: string; property_km: string | null; unit_id: string | null; unit_code: string | null; tenant_id: string | null; tenant_en: string | null; tenant_km: string | null; agreement_id: string | null; agreement_no: string | null;
  category_id: string; category_en: string; category_km: string | null; currency: string; estimated_cost: string | null; approved_cost: string | null; responsibility: string | null; tenant_share_pct: string; responsibility_basis: string | null; costs_status: string; tenant_charge: string | null; tenant_charge_status: string | null; created_at: string; row_version: number;
}
export interface Order {
  id: string; request_id: string; work_order_no: string; status: string; due_date: string; visit_on: string | null; visit_time: string | null; instructions: string | null; parts_expected_on: string | null; labour_cost: string; materials_cost: string; actual_cost: string; vendor_invoice_no: string | null; summary: string | null; completed_at: string | null; verified_at: string | null; verified_by: string | null;
  assignee_id: string | null; assignee: string | null; contractor: string | null; overdue: boolean; row_version: number; title: string; request_no: string; unit_code: string | null; property_code: string;
}
export interface TicketDetail extends Ticket { created_by: string | null; reviewed_by: string | null; actual_cost: string; cost_ceiling: string | null; work_orders: Order[]; tenant_invoice_id: string | null; tenant_invoice_no: string | null; tenant_invoice_status: string | null; expense_id: string | null; expense_no: string | null; pending_request: Pending | null; history: { id: string; from_status: string | null; to_status: string; note: string | null; by: string | null; created_at: string }[] }
export interface OrderDetail extends Order { request: Ticket; cost_ceiling: string | null; is_mine: boolean; materials: { id: string; description: string; quantity: string; unit_cost: string; amount: string }[] }
