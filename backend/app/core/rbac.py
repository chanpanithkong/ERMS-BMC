"""Role & permission catalogue (SRS Section 5.3, reviewed by hand).

Flags: V=view C=create U=update D=delete A=approve J=reject P=process(post/issue/start)
       R=reverse X=cancel/void E=export/print M=manage
Every flag is explicit: there is no super-user role and M does not imply other flags, because
administration must never imply financial access (BR-SEC-002).
Module keys must match require_permission(...) in app/api/v1 and `module` in frontend/src/lib/nav.ts.
Keys of later phases are already here so that role grants are classified correctly from day one.
"""
import re
from typing import Dict, List, Tuple

CORE_MODULES: List[str] = [
    "dashboard", "users", "roles", "approvals", "approval_limits", "audit",
    "settings", "finance_settings", "org", "notifications", "reports",
]

BUSINESS_MODULES: List[str] = [
    # Phase 1
    "properties", "tenants", "tenant_details", "tenant_sensitive", "tenant_notes",
    "documents", "documents_sensitive",
    # Phase 2-5 (permission keys only until the module is built)
    "units", "agreements", "rent_schedules", "invoices", "credit_notes", "payments",
    "payment_reversals", "refunds", "deposits", "utilities", "maintenance", "inspections",
    "expenses", "journals",
    # __BUSINESS_MODULES__
]

MODULES: List[str] = CORE_MODULES + BUSINESS_MODULES

# FR-AUTH-008: any flag other than view/export on these needs Owner or GM approval to take effect.
FINANCIAL_MODULES = {"credit_notes", "payments", "payment_reversals", "refunds", "deposits", "journals"}

# Role code -> (Name EN, Name KM, Description)
ROLE_DEFINITIONS: Dict[str, Tuple[str, str, str]] = {
    "SYSADMIN": ("System Administrator", "អ្នកគ្រប់គ្រងប្រព័ន្ធ", "Users, roles, configuration, integrations, backups"),
    "OWNER": ("Business Owner", "ម្ចាស់អាជីវកម្ម", "Oversight, highest approvals, period reopening"),
    "GM": ("General Manager", "អគ្គនាយក", "All properties operationally; approvals above Property Manager limits"),
    "PROPMGR": ("Property Manager", "អ្នកគ្រប់គ្រងអចលនទ្រព្យ", "Assigned properties: units, tenants, agreements, approvals within limits"),
    "RENTOFF": ("Rental Officer", "មន្ត្រីជួល", "Register tenants, prepare agreements, renewals, move-ins"),
    "ACCT": ("Accountant", "គណនេយ្យករ", "Billing, allocation, deposits, expenses, journals, reconciliation, reports"),
    "CASHIER": ("Cashier", "បេឡាករ", "Record payments, issue receipts, cashier session"),
    "MAINT": ("Maintenance Officer", "មន្ត្រីថែទាំ", "Assigned work orders: status, materials, costs"),
    "INSPECT": ("Property Inspector", "អ្នកត្រួតពិនិត្យអចលនទ្រព្យ", "Inspections, meter readings, condition records"),
    "AUDITOR": ("Auditor", "សវនករ", "Read-only access to records and audit logs"),
    "READONLY": ("Read-only User", "អ្នកប្រើសម្រាប់មើលតែប៉ុណ្ណោះ", "View permitted non-sensitive data"),
}

# Approval chain, lowest to highest. Requests above a user's limit move up this list (BR-SEC-003).
APPROVER_CHAIN: List[str] = ["PROPMGR", "GM", "OWNER"]

DEFAULT_RBAC_MATRIX: Dict[str, Dict[str, str]] = {
    "SYSADMIN": {
        "dashboard": "V", "users": "VCU", "roles": "VCU", "approvals": "V", "audit": "VE", "settings": "VU",
        "finance_settings": "V", "org": "VCU", "notifications": "VU", "reports": "V", "properties": "VCU",
        "documents": "V", "units": "V",
    },
    "OWNER": {
        "dashboard": "VE", "users": "VAE", "roles": "VA", "approvals": "VAJ", "approval_limits": "VCUD", "audit": "VE",
        "settings": "VU", "finance_settings": "VCU", "org": "VCU", "notifications": "VU", "reports": "VE",
        "properties": "VCUDAE", "tenants": "VCUDAE", "tenant_details": "VU", "tenant_sensitive": "VU",
        "tenant_notes": "VCU", "documents": "VCUDE", "documents_sensitive": "VCUD",
        "units": "VCUDAE", "agreements": "VCUAJPXE", "rent_schedules": "VCUAJ", "invoices": "VCUPXE",
        "credit_notes": "VCAJXE", "payments": "VCPE", "payment_reversals": "VCAJ", "refunds": "VCAJ",
        "deposits": "VCUAJPE", "utilities": "VCUPE", "maintenance": "VCUAJPE", "inspections": "VCUPE",
        "expenses": "VCUAJPE", "journals": "VCAJPRE",
    },
    "GM": {
        "dashboard": "VE", "users": "VA", "roles": "VA", "approvals": "VAJ", "approval_limits": "V", "audit": "V",
        "settings": "VU", "finance_settings": "V", "org": "V", "notifications": "VU", "reports": "VE",
        "properties": "VCUDAE", "tenants": "VCUDAE", "tenant_details": "VU", "tenant_sensitive": "VU",
        "tenant_notes": "VCU", "documents": "VCUDE", "documents_sensitive": "VCUD",
        "units": "VCUDAE", "agreements": "VCUAJPXE", "rent_schedules": "VCUAJ", "invoices": "VPE",
        "credit_notes": "VCAJ", "payments": "VC", "payment_reversals": "VAJ", "refunds": "VAJ",
        "deposits": "VCUAJ", "utilities": "VCU", "maintenance": "VCUAJPE", "inspections": "VCUPE",
        "expenses": "VCUAJ", "journals": "V",
    },
    "PROPMGR": {
        "dashboard": "V", "approvals": "VAJ", "notifications": "VU", "reports": "VE",
        "properties": "VCU", "tenants": "VCUAE", "tenant_details": "VU", "tenant_sensitive": "VU",
        "tenant_notes": "VCU", "documents": "VCUD", "documents_sensitive": "VCU",
        "units": "VCU", "agreements": "VCUAJP", "rent_schedules": "VCUAJ", "invoices": "V", "credit_notes": "V",
        "deposits": "V", "utilities": "VCU", "maintenance": "VCUAJP", "inspections": "VCUP", "expenses": "VC",
    },
    "RENTOFF": {
        "dashboard": "V", "notifications": "VU", "reports": "V", "properties": "V",
        "tenants": "VCUE", "tenant_details": "VU", "tenant_sensitive": "VU", "tenant_notes": "VCU",
        "documents": "VCU", "documents_sensitive": "VCU", "units": "V", "agreements": "VCU", "rent_schedules": "VC",
        "maintenance": "VC", "inspections": "VC",
    },
    "ACCT": {
        "dashboard": "V", "finance_settings": "VCU", "org": "V", "notifications": "VU", "reports": "VE", "properties": "V",
        "tenants": "VE", "tenant_details": "V", "documents": "VC", "units": "V", "rent_schedules": "V",
        "invoices": "VCUPXE", "credit_notes": "VCAE", "payments": "VCUPE", "payment_reversals": "VC", "refunds": "VC",
        "deposits": "VCU", "utilities": "VCUPE", "maintenance": "V", "inspections": "V", "expenses": "VCUPE",
        "journals": "VCPRE",
    },
    "CASHIER": {
        "dashboard": "V", "notifications": "VU", "reports": "V", "properties": "V", "tenants": "V", "documents": "V",
        "units": "V", "payments": "VCP",
    },
    "MAINT": {
        "dashboard": "V", "notifications": "VU", "properties": "V", "documents": "VC", "units": "V",
        "maintenance": "VU", "expenses": "VC",
    },
    "INSPECT": {
        "dashboard": "V", "notifications": "VU", "properties": "V", "tenants": "V", "documents": "VC", "units": "V",
        "utilities": "VC", "maintenance": "VP", "inspections": "VCUP", "deposits": "V",
    },
    "AUDITOR": {
        "dashboard": "V", "users": "VE", "roles": "V", "approvals": "V", "approval_limits": "V", "audit": "VE",
        "settings": "V", "finance_settings": "V", "org": "V", "notifications": "VU", "reports": "VE",
        **{m: "V" for m in (
            "properties", "tenants", "tenant_details", "documents", "units", "agreements", "rent_schedules", "invoices",
            "credit_notes", "payments", "payment_reversals", "refunds", "deposits", "utilities", "maintenance",
            "inspections", "expenses", "journals")},
    },
    "READONLY": {
        "dashboard": "V", "notifications": "VU", "reports": "V", "properties": "V", "tenants": "V", "units": "V",
        "maintenance": "V",
    },
}

FLAG_COLUMNS: Dict[str, str] = {
    "V": "can_view", "C": "can_create", "U": "can_update", "D": "can_delete", "A": "can_approve", "J": "can_reject",
    "P": "can_process", "R": "can_reverse", "X": "can_cancel", "E": "can_export", "M": "can_manage",
}
PERMISSION_FLAGS: List[str] = list(FLAG_COLUMNS.values())
HARMLESS_FLAGS = {"can_view", "can_export"}


def is_financial(module: str, flag: str) -> bool:
    return module in FINANCIAL_MODULES and flag not in HARMLESS_FLAGS


def parse_flags(flag_str: str) -> dict[str, bool]:
    """Accepts "V,C,U" or compact SRS form "VCU"; dashes/blank mean no access."""
    flags = set(re.sub(r"[^VCUDAJPRXEM]", "", (flag_str or "").upper()))
    return {col: letter in flags for letter, col in FLAG_COLUMNS.items()}
