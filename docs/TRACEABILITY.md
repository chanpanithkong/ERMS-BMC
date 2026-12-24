# Traceability: ERMS (RMS-RENT-SRS-001)

`done`: built and tested. `partial`: the note says what is missing. `todo`: not built.

| Phase | done | partial | todo |
|---|---|---|---|
| 1 | 49 | 2 | 0 |
| 2 | 28 | 0 | 0 |
| 3 | 52 | 0 | 1 |
| 4 | 45 | 0 | 0 |
| 5 | 41 | 0 | 0 |
| 6 | 16 | 0 | 0 |

The modules belong to the phases as in SRS chapter 23.

## Acceptance criteria

| ID | Criterion | Tests | Status |
|---|---|---|---|
| AC-01 | Users act only within their scope and permissions | `test_at_auth_01…`, `test_property_scope_is_narrower_than_branch`, `test_every_endpoint_needs_sign_in`, `test_document_scope_and_retention` | Met |
| AC-02 | Financial permissions are separated from administration | `test_at_auth_02…`, `test_administrator_cannot_widen_a_role_alone` | Met |
| AC-03 | No overlapping agreements for a unit | `test_no_overlap`, `test_shared_rooms_count_beds`, `test_concurrency` (parallel requests on PostgreSQL) | Met |
| AC-04 | Signed agreements cannot be changed, only amended | `test_active_agreement_is_immutable`, `test_amend_units_term_and_conversion` | Met |
| AC-15 | Critical actions are audited, logs show tampering | `test_tc_sec_003…`, `test_audit_content_search_and_export`, `test_concurrency` | Met |
| AC-05 | Recurring invoices are never duplicated | `test_run_creates_each_invoice_once`, `test_two_runs_at_once` (PostgreSQL) | Met |
| AC-06 | Rent calculations match examples E1 to E15 | `test_billing`, `test_invoices`, `test_payments` | Met |
| AC-07 | Payments are recorded once and fully explained | `test_same_key_pays_once`, `test_two_payments_at_once_never_overpay`, `test_e10…` | Met |
| AC-08 | Payments are never deleted; reversals keep originals | `test_reversal_needs_someone_else_and_reopens` | Met |
| AC-09 | Issued invoices are only corrected by documents | `test_issued_invoice_cannot_change`, `test_e15…`, `test_cancel_issued…` | Met |
| AC-10 | Deposits and advance rent are liabilities | `test_deposit_is_a_liability`, `test_advance_rent_pays_the_next_invoice` | Met |
| AC-11 | Deductions and refunds are approved by another user | `test_settlement_1200_less_386`, `test_partial_approval_and_dispute` | Met |
| AC-12 | Utility charges can be recalculated | `test_worked_examples`, `test_reading_rules_and_billing_once` | Met |
| AC-13 | Shared costs allocate exactly | `test_shared_cost` | Met |
| AC-14 | No new letting before the move-out is complete | `test_move_out_locks_the_unit_until_done` | Met |
| AC-16 | Posted journals balance | `test_journals_are_immutable_and_balanced`, `test_manual_journal…` | Met |
| AC-17 | Subledgers agree with the ledger | `test_aging_equals_the_control_account`, daily check | Met |
| AC-18 | Reports agree with each other and the ledger | `test_figures_agree_between_reports`, `test_dashboard_equals_the_reports` | Met |
| AC-19 | Khmer and English documents render correctly | Rendered and looked at | **Open**: review by a native speaker |
| AC-20 | Performance targets under workload W1 | none | **Open**: no load test was done |

## Choices made where the SRS is open or contradicts itself

- Lists use `page` and `page_size`, not cursors.
- A draft agreement holds no units; they are held from the submission (D-05).
- Short-term agreements end on the check-out day and are billed by nights; other agreements use calendar months unless changed (D-02).
- The due day is a day of the first month of each period, and never before the charge begins.
- The start of an agreement without the deposit or advance rent needs the General Manager or Owner.
- Every request that moves money needs an `Idempotency-Key`; the same key never counts twice.
- Late or doubtful online payments wait for the accountant; nothing is allocated by itself.
- The tenant portal has its own accounts, by invitation to an e-mail address that is already on file.
- Owner statements (D-15) and the advanced analytics of chapter 23 are not built: the SRS names them without requirements and puts D-15 out of release 1.
- Edits of companies, branches, properties and tenants need `If-Match` with the record version; an old version gives 409 VERSION_CONFLICT.
- A tenant belongs to the branch that registered it, until agreements link it to properties.
- There is no role that may do everything. The administrator has no access to tenants.
- When the first company is created, existing owners and administrators get access to it. Access to later companies is given by hand.
- Demo approval limits and the rate of 4,100 are examples.

## Requirements

### Phase 1

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-AUTH-001 | Must | Sign in and sign out | /login | AT-AUTH-101 | test_auth | done | A replaced refresh token is accepted for 10 more seconds, so a reloaded page is not signed out. Later use ends the session. |
| FR-AUTH-002 | Must | Password storage and policy | /login, /reset-password, /activate, /account, /users | AT-AUTH-102 | test_auth | done |  |
| FR-AUTH-003 | Must | Password reset | /login, /reset-password, /activate, /account, /users | AT-AUTH-103 | test_auth | done |  |
| FR-AUTH-004 | Must | User activation and deactivation | /login, /reset-password, /activate, /account, /users | AT-AUTH-104 | test_auth | done |  |
| FR-AUTH-005 | Must | Roles and permissions | /users, /approvals | AT-AUTH-105 | test_auth | done |  |
| FR-AUTH-006 | Must | Company, branch and property scope | all | AT-AUTH-01 | test_auth, test_documents_audit, test_tenants, test_units, test_agreements | done |  |
| FR-AUTH-007 | Must | Approval limits | /users, /approvals | AT-AUTH-03 | test_auth, test_agreements, test_payments, test_expenses | done | The answer is 200 with outcome ROUTED (SRS error table says 403 LIMIT_EXCEEDED, AT-AUTH-03 says the request moves on). |
| FR-AUTH-008 | Must | Separation of administration and finance | /users, /approvals | AT-AUTH-02 | test_auth | done |  |
| FR-AUTH-009 | Must | Session management | /login, /reset-password, /activate, /account, /users | AT-AUTH-106 | test_auth | done |  |
| FR-AUTH-010 | Must | Failed sign-in protection | /login, /reset-password, /activate, /account, /users | AT-AUTH-107 | test_auth | done |  |
| FR-AUTH-011 | Should | Optional multi-factor authentication | /login, /reset-password, /activate, /account, /users | AT-AUTH-108 | test_auth | done |  |
| FR-AUTH-012 | Must | Server-side authorisation | all | AT-AUTH-01 | test_auth, test_documents_audit, test_tenants, test_units, test_agreements | done |  |
| FR-AUTH-013 | Should | Access review | /users | AT-AUTH-109 | test_auth | done |  |
| FR-ORG-001 | Must | Company profile | /settings | AT-ORG-101 | test_org_properties | done | The logo is a document of category Company logo. |
| FR-ORG-002 | Must | Branch management | /settings | AT-ORG-102 | test_org_properties | done |  |
| FR-ORG-003 | Must | Currencies | /settings | AT-ORG-103 | test_org_properties | done |  |
| FR-ORG-004 | Must | Exchange rates | /settings | AT-ORG-01 | test_org_properties, test_payments | done | Rates are append-only with source and date. The payment keeps its rate. |
| FR-ORG-005 | Must | Document numbering | /settings | AT-ORG-104 | test_org_properties, test_concurrency, test_agreements | done | Patterns are versioned. Tenant and agreement numbers are issued. |
| FR-ORG-006 | Must | Tax and fee codes | /settings | AT-ORG-02 | test_org_properties | done | No tax rate is preset. |
| FR-ORG-007 | Must | Cambodian address structure | /settings | AT-ORG-105 | test_org_properties | done |  |
| FR-ORG-008 | Must | Localisation settings | /settings | AT-ORG-106 | test_org_properties | done |  |
| FR-ORG-009 | Must | Document templates | /settings | AT-ORG-107 | test_org_properties, test_agreements | partial | Agreement texts are versioned templates. The layout of invoices, receipts and statements is fixed (Appendix C). |
| FR-ORG-010 | Must | Rental term defaults | /settings | AT-ORG-108 | test_org_properties, test_agreements | done | New agreements start with the defaults of the company or property. |
| FR-TEN-001 | Must | Individual tenant registration | /tenants, /tenants/[id] | AT-TEN-101 | test_tenants | done |  |
| FR-TEN-002 | Must | Business tenant registration | /tenants, /tenants/[id] | AT-TEN-102 | test_tenants | done |  |
| FR-TEN-003 | Must | Tenant code generation | /tenants | AT-TEN-103 | test_tenants, test_concurrency | done |  |
| FR-TEN-004 | Must | Contacts and addresses | /tenants, /tenants/[id] | AT-TEN-104 | test_tenants | done |  |
| FR-TEN-005 | Must | Identification information | /tenants, /tenants/[id] | AT-TEN-02 | test_tenants | done |  |
| FR-TEN-006 | Should | Emergency contacts and representatives | /tenants, /tenants/[id] | AT-TEN-105 | test_tenants | done |  |
| FR-TEN-007 | Must | Co-tenants, guarantors and relationships | /tenants/[id], /agreements/new | AT-TEN-106 | test_tenants, test_agreements | done |  |
| FR-TEN-008 | Must | Duplicate detection | /tenants | AT-TEN-01 | test_tenants | done | Going on in spite of a match needs the tenants approve permission and a reason. A match outside the user's branches is reported without the name. |
| FR-TEN-009 | Must | Tenant status | /tenants/[id] | AT-TEN-107 | test_tenants, test_leases | done |  |
| FR-TEN-010 | Must | Rental, payment and deposit history | /tenants/[id] | AT-TEN-108 | test_payments, test_deposits | done |  |
| FR-TEN-011 | Must | Tenant documents | /tenants, /tenants/[id] | AT-TEN-109 | test_tenants | done |  |
| FR-TEN-012 | Should | Internal notes and complaints | /tenants, /tenants/[id] | AT-TEN-110 | test_tenants | done |  |
| FR-TEN-013 | Must | Multiple units per tenant | /tenants/[id] | AT-TEN-111 | test_agreements | done |  |
| FR-DOC-001 | Must | Document categories | Documents tabs | AT-DOC-101 | test_documents_audit | done |  |
| FR-DOC-002 | Must | Attachments and metadata | Documents tabs | AT-DOC-102 | test_documents_audit | done |  |
| FR-DOC-003 | Must | Versioning | Documents tabs | AT-DOC-103 | test_documents_audit | done |  |
| FR-DOC-004 | Must | Access restrictions | Documents tabs | AT-DOC-01 | test_documents_audit | done |  |
| FR-DOC-005 | Must | Download permissions and signed URLs | Documents tabs | AT-DOC-104 | test_documents_audit | done |  |
| FR-DOC-006 | Must | Audit history | Documents tabs | AT-DOC-01 | test_documents_audit | done |  |
| FR-DOC-007 | Must | File validation and scanning | Documents tabs | AT-DOC-02 | test_documents_audit | done | Scanning needs a ClamAV server (CLAMAV_HOST). Tested with a stand-in, not with a real ClamAV. |
| FR-DOC-008 | Should | Retention policies | /audit-logs, /settings | AT-DOC-105 | test_documents_audit | partial | Retention per category, legal hold and a list of documents that are due. Nothing is deleted automatically: that is decision D-20. |
| FR-DOC-009 | Must | No public access | Documents tabs | AT-DOC-106 | test_documents_audit | done |  |
| FR-AUD-001 | Must | Audited actions | /audit-logs | AT-AUD-01 | test_documents_audit, and the tests of each module | done |  |
| FR-AUD-002 | Must | Audit record content | /audit-logs | AT-AUD-01 | test_documents_audit | done |  |
| FR-AUD-003 | Must | Tamper protection | /audit-logs | AT-AUD-02 | test_documents_audit | done |  |
| FR-AUD-004 | Must | No sensitive values | /audit-logs | AT-AUD-101 | test_documents_audit | done |  |
| FR-AUD-005 | Must | Audit search and export | /audit-logs | AT-AUD-102 | test_documents_audit | done |  |
| FR-AUD-006 | Should | Control exceptions report | /audit-logs, /reports | AT-AUD-103 | test_documents_audit, test_reports | done | RPT-48. |

### Phase 2

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-PROP-001 | Must | Property register | /properties | AT-PROP-101 | test_org_properties | done |  |
| FR-PROP-002 | Should | Buildings and floors | /properties/[id] | AT-PROP-102 | test_org_properties, test_units | done |  |
| FR-PROP-003 | Must | Unit register | /units, /units/[id] | AT-PROP-103 | test_units | done | Unit codes are unique in the company. A new unit is Unavailable until it is released for letting. |
| FR-PROP-004 | Must | Configurable unit types and attributes | /settings | AT-PROP-104 | test_units | done | Capacity above 1 lets several agreements share a unit (beds). |
| FR-PROP-005 | Must | Unit status control | /units, /units/[id] | AT-PROP-02 | test_units | done |  |
| FR-PROP-006 | Must | No overlapping occupancy | /agreements | AT-PROP-01 | test_agreements, test_concurrency | done | Locks in the application and, on PostgreSQL, a database constraint. |
| FR-PROP-007 | Must | Availability search | /units, /units/[id] | AT-PROP-105 | test_units | done |  |
| FR-PROP-008 | Should | Unit inventory | /units, /units/[id] | AT-PROP-106 | test_units | done |  |
| FR-PROP-009 | Should | Photographs and documents | /properties/[id], /units/[id] | AT-PROP-107 | test_documents_audit, test_units | done |  |
| FR-PROP-010 | Must | Base price history | /units, /units/[id] | AT-PROP-03 | test_units | done |  |
| FR-PROP-011 | Should | Inspection and maintenance history | /units/[id] | AT-PROP-108 | test_inspections, test_maintenance | done |  |
| FR-PROP-012 | Should | Unit retirement | /units, /units/[id] | AT-PROP-109 | test_units | done |  |
| FR-PROP-013 | Should | Unit import | /units, /units/[id] | AT-PROP-110 | test_units | done |  |
| FR-AGR-001 | Must | Draft agreement | /agreements, /agreements/new | AT-AGR-101 | test_agreements | done |  |
| FR-AGR-002 | Must | Agreement numbering | /agreements/[id] | AT-AGR-102 | test_agreements, test_concurrency | done |  |
| FR-AGR-003 | Must | Multiple units and tenants | /agreements, /agreements/new | AT-AGR-04 | test_agreements | done |  |
| FR-AGR-004 | Must | Commercial terms | /agreements/new | AT-AGR-103 | test_agreements | done | The text describes who pays; prices and meters are under Utilities. |
| FR-AGR-005 | Must | Availability validation | /agreements/new | AT-AGR-104 | test_agreements, test_concurrency | done | A draft holds no units; they are held from the submission (D-05, to be confirmed). |
| FR-AGR-006 | Must | Approval workflow | /approvals | AT-AGR-105 | test_agreements | done | Goes to the General Manager or Owner: discount above the limit, deposit below the default, rent-free period, more than 36 months, flagged tenant. |
| FR-AGR-007 | Must | Agreement document generation | /agreements/[id] | AT-AGR-106 | test_agreements | done | The built-in text is a sample; a lawyer has to check it (A-07, V-01). |
| FR-AGR-008 | Must | Signing and acknowledgement | /agreements/[id] | AT-AGR-107 | test_agreements | done | Signed copy or acknowledgement. Whether an electronic signature is valid is open (V-08). |
| FR-AGR-009 | Must | Activation | /agreements/[id] | AT-AGR-03 | test_deposits, test_invoices | done | Deposit and advance rent are requested by invoices. |
| FR-AGR-010 | Must | Status control | /agreements, /agreements/new | AT-AGR-02 | test_agreements | done |  |
| FR-AGR-011 | Must | Executed versions preserved | /agreements, /agreements/new | AT-AGR-01 | test_agreements | done |  |
| FR-AGR-012 | Must | Amendment workflow | /agreements, /agreements/new | AT-AGR-01 | test_agreements | done |  |
| FR-AGR-013 | Must | Cancellation before commencement | /agreements/[id] | AT-AGR-108 | test_agreement_changes, test_payments | done |  |
| FR-AGR-014 | Must | Contract history | /agreements/[id], /renewals | AT-AGR-109 | test_leases, test_agreement_changes | done |  |
| FR-AGR-015 | Must | End-of-term handling | /agreements/[id], /renewals | AT-AGR-110 | test_leases, test_agreement_changes | done |  |

### Phase 3

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-PRC-001 | Must | Billing frequencies | /agreements/new | AT-PRC-101 | test_billing, test_agreement_changes | done | Custom periods are every N months (2 to 60) and always need the General Manager. The form offers 2, 4, 5, 6, 18 and 24. |
| FR-PRC-002 | Must | Fixed rent | /agreements/new, /agreements/[id] | AT-PRC-102 | test_billing, test_agreements | done |  |
| FR-PRC-003 | Could | Variable rent |  | AT-PRC-103 |  | todo | Not built (priority Could). Until then: a manual invoice for the variable part. |
| FR-PRC-004 | Must | Rent increases and escalation | /agreements/new, /agreements/[id] | AT-PRC-01 | test_billing, test_agreements | done |  |
| FR-PRC-005 | Must | Promotions, discounts and rent-free periods | /agreements/new, /agreements/[id] | AT-PRC-104 | test_billing, test_agreements | done |  |
| FR-PRC-006 | Must | Proration | /agreements/new, /agreements/[id] | AT-PRC-105 | test_billing, test_agreements | done |  |
| FR-PRC-007 | Must | Additional recurring charges | /agreements/new, /agreements/[id] | AT-PRC-106 | test_billing, test_agreements | done |  |
| FR-PRC-008 | Must | Due dates and month-end | /agreements/new, /agreements/[id] | AT-PRC-02 | test_billing, test_agreements | done |  |
| FR-PRC-009 | Must | Versioned schedules | /agreements/new, /agreements/[id] | AT-PRC-107 | test_billing, test_agreements | done |  |
| FR-PRC-010 | Must | No silent rewriting of issued invoices | /invoices/[id] | AT-PRC-03 | test_invoices, test_agreement_changes | done |  |
| FR-PRC-011 | Must | Retroactive adjustments | /invoices/[id] | AT-PRC-03 | test_invoices, test_agreement_changes | done |  |
| FR-PRC-012 | Should | Schedule preview | /agreements/new, /agreements/[id] | AT-PRC-108 | test_billing, test_agreements | done |  |
| FR-BILL-001 | Must | Recurring invoice generation | /billing-runs | AT-BILL-01 | test_invoices (parallel runs on PostgreSQL) | done |  |
| FR-BILL-002 | Must | Batch preview and validation | /billing-runs | AT-BILL-02 | test_invoices (parallel runs on PostgreSQL) | done |  |
| FR-BILL-003 | Must | Duplicate prevention | /billing-runs | AT-BILL-01 | test_invoices (parallel runs on PostgreSQL) | done |  |
| FR-BILL-004 | Must | Manual invoices | /invoices, /invoices/[id] | AT-BILL-101 | test_invoices | done |  |
| FR-BILL-005 | Must | Invoice types | /invoices, /invoices/[id] | AT-BILL-102 | test_invoices | done |  |
| FR-BILL-006 | Must | Invoice content | /invoices, /invoices/[id] | AT-BILL-103 | test_invoices | done |  |
| FR-BILL-007 | Must | Invoice numbering on issue | /invoices, /invoices/[id] | AT-BILL-104 | test_invoices | done |  |
| FR-BILL-008 | Must | Backend calculation | /invoices, /invoices/[id] | AT-BILL-105 | test_invoices | done |  |
| FR-BILL-009 | Must | Credit notes | /invoices, /invoices/[id] | AT-BILL-03 | test_invoices | done |  |
| FR-BILL-010 | Must | Controlled cancellation | /invoices, /invoices/[id] | AT-BILL-04 | test_invoices | done |  |
| FR-BILL-011 | Must | Overdue status and late fees | /invoices, /invoices/[id] | AT-BILL-106 | test_invoices | done |  |
| FR-BILL-012 | Must | Invoice printing | /invoices/[id] | AT-BILL-107 | test_invoices | done | Khmer print checked by eye; a native speaker still has to read it (AC-19). |
| FR-BILL-013 | Must | Invoice history | /invoices, /invoices/[id] | AT-BILL-108 | test_invoices | done |  |
| FR-BILL-014 | Must | Outstanding balance tracking | /invoices, /invoices/[id] | AT-BILL-109 | test_invoices | done |  |
| FR-BILL-015 | Must | Accounting posting on issue | /invoices, /invoices/[id] | AT-BILL-110 | test_invoices | done |  |
| FR-PAY-001 | Must | Record payment | /payments | AT-PAY-101 | test_payments | done |  |
| FR-PAY-002 | Must | Payment methods | /payments | AT-PAY-102 | test_payments, test_portal | done | Online payment: a simulated provider and an adapter for a hosted payment page. Not tested with a real provider (DP-02). |
| FR-PAY-003 | Must | Partial and full payment | /payments | AT-PAY-01 | test_payments | done |  |
| FR-PAY-004 | Must | Payment allocation | /payments | AT-PAY-02 | test_payments | done |  |
| FR-PAY-005 | Must | Configurable allocation order | /payments | AT-PAY-02 | test_payments | done |  |
| FR-PAY-006 | Must | Advance and unallocated payments | /payments | AT-PAY-103 | test_payments | done |  |
| FR-PAY-007 | Must | Overpayment handling | /payments | AT-PAY-104 | test_payments | done |  |
| FR-PAY-008 | Must | Duplicate submission prevention | /payments | AT-PAY-03 | test_payments | done |  |
| FR-PAY-009 | Must | Receipts | /payments | AT-PAY-01 | test_payments | done |  |
| FR-PAY-010 | Must | Payment reversal | /payments | AT-PAY-04 | test_payments | done |  |
| FR-PAY-011 | Must | No deletion of finalized payments | /payments | AT-PAY-04 | test_payments | done |  |
| FR-PAY-012 | Must | Refund request | /payments | AT-PAY-105 | test_payments | done |  |
| FR-PAY-013 | Must | Currency handling | /payments | AT-PAY-106 | test_payments | done |  |
| FR-PAY-014 | Must | Cashier sessions and daily reconciliation | /payments | AT-PAY-107 | test_payments | done |  |
| FR-PAY-015 | Must | Payment posting | /payments | AT-PAY-04 | test_payments | done |  |
| FR-DEP-001 | Must | Deposit requirement | /deposits | AT-DEP-101 | test_deposits, test_leases | done |  |
| FR-DEP-002 | Must | Deposit receipt | /deposits | AT-DEP-01 | test_deposits, test_leases | done |  |
| FR-DEP-003 | Must | Deposit balance | /deposits | AT-DEP-01 | test_deposits, test_leases | done |  |
| FR-DEP-004 | Must | Deduction proposals | /deposits | AT-DEP-02 | test_deposits, test_leases | done |  |
| FR-DEP-005 | Must | Deduction and refund approval | /deposits | AT-DEP-02, AT-DEP-03 | test_deposits, test_leases | done |  |
| FR-DEP-006 | Must | Settlement statement | /deposits | AT-DEP-03 | test_deposits, test_leases | done |  |
| FR-DEP-007 | Must | Refund processing | /deposits | AT-DEP-102 | test_deposits, test_leases | done |  |
| FR-DEP-008 | Must | Renewal and transfer | /deposits | AT-DEP-103 | test_deposits, test_leases | done |  |
| FR-DEP-009 | Must | Advance rent | /deposits | AT-DEP-104 | test_deposits, test_leases | done |  |
| FR-DEP-010 | Must | Deposit history and reconciliation | /deposits | AT-DEP-105 | test_deposits, test_leases | done |  |
| FR-DEP-011 | Should | Excess deductions | /deposits | AT-DEP-106 | test_deposits, test_leases | done |  |

### Phase 4

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-UTIL-001 | Must | Utility types | /utilities, /meter-readings | AT-UTIL-101 | test_utilities | done |  |
| FR-UTIL-002 | Must | Meters | /utilities, /meter-readings | AT-UTIL-102 | test_utilities | done |  |
| FR-UTIL-003 | Must | Meter readings | /utilities, /meter-readings | AT-UTIL-02 | test_utilities | done |  |
| FR-UTIL-004 | Must | Reading validation | /utilities, /meter-readings | AT-UTIL-01 | test_utilities | done |  |
| FR-UTIL-005 | Must | Meter replacement and correction | /utilities, /meter-readings | AT-UTIL-103 | test_utilities | done |  |
| FR-UTIL-006 | Must | Configurable rates | /utilities, /meter-readings | AT-UTIL-104 | test_utilities | done |  |
| FR-UTIL-007 | Must | Meter-based charges | /utilities, /meter-readings | AT-UTIL-02 | test_utilities | done |  |
| FR-UTIL-008 | Must | Fixed charges | /utilities, /meter-readings | AT-UTIL-105 | test_utilities | done |  |
| FR-UTIL-009 | Must | Shared-cost allocation | /utilities, /meter-readings | AT-UTIL-03 | test_utilities | done |  |
| FR-UTIL-010 | Must | Utility invoicing | /utilities, /meter-readings | AT-UTIL-106 | test_utilities | done |  |
| FR-UTIL-011 | Must | Utility payment tracking | /utilities, /meter-readings | AT-UTIL-107 | test_utilities | done |  |
| FR-UTIL-012 | Should | Reading import | /utilities, /meter-readings | AT-UTIL-108 | test_utilities | done |  |
| FR-MNT-001 | Must | Maintenance requests | /maintenance | AT-MNT-101 | test_maintenance | done |  |
| FR-MNT-002 | Must | Responsibility classification | /maintenance | AT-MNT-02 | test_maintenance | done |  |
| FR-MNT-003 | Must | Approval of costs | /maintenance | AT-MNT-01 | test_maintenance | done |  |
| FR-MNT-004 | Must | Work orders and assignment | /maintenance | AT-MNT-102 | test_maintenance | done |  |
| FR-MNT-005 | Should | Contractors | /maintenance | AT-MNT-103 | test_maintenance | done |  |
| FR-MNT-006 | Must | Status tracking | /maintenance | AT-MNT-104 | test_maintenance | done |  |
| FR-MNT-007 | Should | Materials and actual costs | /maintenance | AT-MNT-105 | test_maintenance | done |  |
| FR-MNT-008 | Should | Completion and verification | /maintenance | AT-MNT-106 | test_maintenance | done |  |
| FR-MNT-009 | Should | Tenant notification | /maintenance | AT-MNT-107 | test_maintenance, test_messaging | done |  |
| FR-MNT-010 | Must | Cost linkage | /maintenance | AT-MNT-02 | test_maintenance | done |  |
| FR-MNT-011 | Could | Preventive maintenance | /maintenance | AT-MNT-108 | test_maintenance | done |  |
| FR-MNT-012 | Should | Maintenance history | /maintenance | AT-MNT-109 | test_maintenance | done |  |
| FR-INS-001 | Must | Move-in checklist | /inspections/[id] | AT-INS-101 | test_inspections, test_leases | done |  |
| FR-INS-002 | Must | Tenant acknowledgement | /inspections/[id] | AT-INS-102 | test_inspections, test_leases | done |  |
| FR-INS-003 | Must | Key handover records | /inspections/[id] | AT-INS-103 | test_inspections, test_leases | done |  |
| FR-INS-004 | Should | Inspection scheduling | /inspections | AT-INS-104 | test_inspections, test_messaging | done |  |
| FR-INS-005 | Must | Condition and damage recording | /inspections/[id] | AT-INS-105 | test_inspections, test_leases | done |  |
| FR-INS-006 | Must | Final readings and charges | /inspections/[id] | AT-INS-02 | test_inspections, test_leases | done |  |
| FR-INS-007 | Must | Final settlement | /inspections/[id] | AT-INS-02 | test_inspections, test_leases | done |  |
| FR-INS-008 | Must | Unit availability control | /inspections/[id] | AT-INS-01 | test_inspections, test_leases | done |  |
| FR-INS-009 | Must | Preserved records | /inspections/[id] | AT-INS-106 | test_inspections, test_leases | done |  |
| FR-INS-010 | Must | Approval of damage deductions | /inspections/[id] | AT-INS-107 | test_inspections, test_leases | done |  |
| FR-REN-001 | Must | Expiry alerts | /renewals, /agreements/[id] | AT-REN-101 | test_leases | done |  |
| FR-REN-002 | Must | Renewal offers and rent adjustment proposals | /renewals, /agreements/[id] | AT-REN-102 | test_leases | done |  |
| FR-REN-003 | Must | Renewal generation | /renewals, /agreements/[id] | AT-REN-01 | test_leases | done |  |
| FR-REN-004 | Must | Extension | /renewals, /agreements/[id] | AT-REN-103 | test_leases | done |  |
| FR-REN-005 | Must | Notice recording | /renewals, /agreements/[id] | AT-REN-104 | test_leases | done |  |
| FR-REN-006 | Must | Early termination | /renewals, /agreements/[id] | AT-REN-02 | test_leases | done |  |
| FR-REN-007 | Must | Termination approval | /renewals, /agreements/[id] | AT-REN-105 | test_leases | done |  |
| FR-REN-008 | Must | Final billing | /renewals, /agreements/[id] | AT-REN-02 | test_leases | done |  |
| FR-REN-009 | Must | Agreement closure | /renewals, /agreements/[id] | AT-REN-106 | test_leases | done |  |
| FR-REN-010 | Should | Unit transfer | /renewals, /agreements/[id] | AT-REN-107 | test_leases | done |  |
| FR-REN-011 | Must | No automatic termination | /renewals, /agreements/[id] | AT-REN-03 | test_leases | done |  |

### Phase 5

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-DSH-001 | Should | Management dashboard | / | AT-DSH-01 | test_reports | done |  |
| FR-DSH-002 | Should | Property Manager dashboard | / | AT-DSH-101 | test_reports | done |  |
| FR-DSH-003 | Should | Cashier dashboard | / | AT-DSH-102 | test_reports | done |  |
| FR-DSH-004 | Must | Defined metric sources | / | AT-DSH-01 | test_reports | done |  |
| FR-DSH-005 | Must | Distinguish income measures | / | AT-DSH-02 | test_reports | done |  |
| FR-DSH-006 | Should | Drill-down | / | AT-DSH-103 | test_reports | done |  |
| FR-EXP-001 | Must | Expense recording | /expenses | AT-EXP-01 | test_expenses | done |  |
| FR-EXP-002 | Must | Expense categories | /expenses | AT-EXP-101 | test_expenses | done |  |
| FR-EXP-003 | Must | Expense approval | /expenses | AT-EXP-102 | test_expenses | done |  |
| FR-EXP-004 | Must | Expense payment | /expenses | AT-EXP-103 | test_expenses | done |  |
| FR-EXP-005 | Should | Vendors | /expenses | AT-EXP-104 | test_expenses | done |  |
| FR-EXP-006 | Should | Shared cost allocation | /expenses | AT-EXP-105 | test_expenses | done |  |
| FR-EXP-007 | Should | Budgets | /expenses | AT-EXP-106 | test_expenses | done |  |
| FR-EXP-008 | Should | Budget versus actual | /expenses | AT-EXP-107 | test_expenses | done |  |
| FR-EXP-009 | Could | Capital vs operating | /expenses | AT-EXP-108 | test_expenses, test_ledger | done | The capitalisation policy needs the accountant. |
| FR-EXP-010 | Should | Property financial summary | /reports | AT-EXP-02 | test_reports | done |  |
| FR-ACC-001 | Must | Chart of accounts | /accounting | AT-ACC-101 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-002 | Must | Automatic journal posting | /accounting | AT-ACC-01 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-003 | Must | Account mapping | /accounting | AT-ACC-102 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-004 | Must | Balanced journals | /accounting | AT-ACC-02 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-005 | Must | Immutable posted journals | /accounting | AT-ACC-103 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-006 | Must | Manual journals | /accounting | AT-ACC-02 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-007 | Must | Accounts receivable subledger | /accounting | AT-ACC-104 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-008 | Must | Deposit and advance rent liabilities | /accounting | AT-ACC-03 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-009 | Must | Revenue recognition | /accounting | AT-ACC-105 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-010 | Should | Bank accounts and reconciliation | /accounting | AT-ACC-106 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-011 | Must | General ledger and trial balance | /accounting | AT-ACC-03 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-012 | Should | Financial statements | /accounting | AT-ACC-107 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-013 | Must | Accounting period closing | /accounting | AT-ACC-108 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-014 | Should | Write-off | /accounting | AT-ACC-109 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-ACC-015 | Should | External accounting export | /accounting | AT-ACC-110 | test_ledger, test_deposits | done | The chart of accounts and the statements are a starting point; the accountant has to confirm them (V-06). |
| FR-RPT-001 | Must | Property reports | /reports | AT-RPT-101 | test_reports | done |  |
| FR-RPT-002 | Must | Tenant reports | /reports | AT-RPT-102 | test_reports | done |  |
| FR-RPT-003 | Must | Rental income reports | /reports | AT-RPT-103 | test_reports | done |  |
| FR-RPT-004 | Must | Deposit reports | /reports | AT-RPT-104 | test_reports | done |  |
| FR-RPT-005 | Must | Utility reports | /reports | AT-RPT-105 | test_reports | done |  |
| FR-RPT-006 | Should | Expense reports | /reports | AT-RPT-106 | test_reports | done |  |
| FR-RPT-007 | Must | Financial reports | /reports | AT-RPT-01 | test_reports | done |  |
| FR-RPT-008 | Must | Report definition elements | /reports | AT-RPT-01 | test_reports | done | Every report runs in every format; the main figures are compared with each other and with the ledger. |
| FR-RPT-009 | Must | Exports | /reports | AT-RPT-107 | test_reports | done |  |
| FR-RPT-010 | Must | Export control | /reports | AT-RPT-02 | test_reports | done |  |

### Phase 6

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-NTF-001 | Must | Rent due and overdue reminders | /notifications | AT-NTF-01 | test_messaging | done |  |
| FR-NTF-002 | Must | Agreement expiry and renewal deadlines | /notifications | AT-NTF-101 | test_messaging | done |  |
| FR-NTF-003 | Should | Deposit settlement notices | /notifications | AT-NTF-102 | test_messaging | done |  |
| FR-NTF-004 | Should | Maintenance and inspection updates | /notifications | AT-NTF-103 | test_messaging | done |  |
| FR-NTF-005 | Should | Move-in and move-out dates | /notifications | AT-NTF-104 | test_messaging | done |  |
| FR-NTF-006 | Must | Pending approvals | /notifications | AT-NTF-105 | test_messaging | done |  |
| FR-NTF-007 | Should | Unpaid utility bills | /notifications | AT-NTF-106 | test_messaging | done |  |
| FR-NTF-008 | Must | Channels | /notifications | AT-NTF-107 | test_messaging | done | In-app, e-mail, SMS gateway and Telegram. The last three are not tested with a real server or provider (DP-04). |
| FR-NTF-009 | Must | Bilingual templates | /notifications | AT-NTF-01 | test_messaging | done |  |
| FR-NTF-010 | Must | Delivery status and retries | /notifications | AT-NTF-01, AT-NTF-02 | test_messaging | done |  |
| FR-NTF-011 | Should | Configurable rules | /notifications | AT-NTF-108 | test_messaging | done |  |
| FR-AST-001 | Could | Asset attributes | /assets | AT-AST-101 | test_assets | done | Switched on under Settings. |
| FR-AST-002 | Could | Date-time bookings | /assets | AT-AST-102 | test_assets | done | Switched on under Settings. |
| FR-AST-003 | Could | Check-out and check-in inspections | /assets | AT-AST-01 | test_assets | done | Switched on under Settings. |
| FR-AST-004 | Could | Usage-based charges | /assets | AT-AST-01 | test_assets | done | Switched on under Settings. |
| FR-AST-005 | Could | Insurance and document expiry | /assets | AT-AST-103 | test_assets | done | Switched on under Settings. |
