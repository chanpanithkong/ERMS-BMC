# Traceability: ERMS (RMS-RENT-SRS-001)

`done`: built and tested. `partial`: built as far as the finished phases allow, the note says what is missing. `todo`: not started.

| Phase | done | partial | todo |
|---|---|---|---|
| 1 | 43 | 8 | 0 |
| 2 | 24 | 4 | 0 |
| 3 | 8 | 1 | 44 |
| 4 | 2 | 4 | 39 |
| 5 | 0 | 1 | 40 |
| 6 | 0 | 2 | 14 |

The modules belong to the phases as in SRS chapter 23; an item of a later phase can already be partly built.

## Acceptance criteria

| ID | Criterion | Tests | Status |
|---|---|---|---|
| AC-01 | Users act only within their scope and permissions | `test_at_auth_01…`, `test_property_scope_is_narrower_than_branch`, `test_every_endpoint_needs_sign_in`, `test_document_scope_and_retention` | Met for the modules built |
| AC-02 | Financial permissions are separated from administration | `test_at_auth_02…`, `test_administrator_cannot_widen_a_role_alone` | Met |
| AC-03 | No overlapping agreements for a unit | `test_no_overlap`, `test_shared_rooms_count_beds`, `test_concurrency` (parallel requests on PostgreSQL) | Met |
| AC-04 | Signed agreements cannot be changed, only amended | `test_active_agreement_is_immutable`, `test_amend_units_term_and_conversion` | Met |
| AC-15 | Critical actions are audited, logs show tampering | `test_tc_sec_003…`, `test_audit_content_search_and_export`, `test_concurrency` | Met for the actions built |

## Choices made where the SRS is open or contradicts itself

- Lists use `page` and `page_size`, not cursors.
- A draft agreement holds no units; they are held from the submission (D-05).
- Short-term agreements end on the check-out day and are billed by nights; other agreements use calendar months unless changed (D-02).
- The due day is a day of the first month of each period, and never before the charge begins.
- The start of an agreement without the deposit or advance rent needs the General Manager or Owner.
- `Idempotency-Key` starts with payments in Phase 3.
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
| FR-AUTH-007 | Must | Approval limits | /users, /approvals | AT-AUTH-03 | test_auth, test_agreements | partial | Limits and routing work, also for rent discounts. Refunds start in Phase 3. The answer is 200 with outcome ROUTED (SRS error table says 403 LIMIT_EXCEEDED, AT-AUTH-03 says the request moves on). |
| FR-AUTH-008 | Must | Separation of administration and finance | /users, /approvals | AT-AUTH-02 | test_auth | done |  |
| FR-AUTH-009 | Must | Session management | /login, /reset-password, /activate, /account, /users | AT-AUTH-106 | test_auth | done |  |
| FR-AUTH-010 | Must | Failed sign-in protection | /login, /reset-password, /activate, /account, /users | AT-AUTH-107 | test_auth | done |  |
| FR-AUTH-011 | Should | Optional multi-factor authentication | /login, /reset-password, /activate, /account, /users | AT-AUTH-108 | test_auth | done |  |
| FR-AUTH-012 | Must | Server-side authorisation | all | AT-AUTH-01 | test_auth, test_documents_audit, test_tenants, test_units, test_agreements | done |  |
| FR-AUTH-013 | Should | Access review | /users | AT-AUTH-109 | test_auth | done |  |
| FR-ORG-001 | Must | Company profile | /settings | AT-ORG-101 | test_org_properties | done | The logo is a document of category Company logo. |
| FR-ORG-002 | Must | Branch management | /settings | AT-ORG-102 | test_org_properties | done |  |
| FR-ORG-003 | Must | Currencies | /settings | AT-ORG-103 | test_org_properties | done |  |
| FR-ORG-004 | Must | Exchange rates | /settings | AT-ORG-01 | test_org_properties | partial | Rates are append-only with source and date. Storing the rate on a payment (AT-ORG-01) starts in Phase 3. |
| FR-ORG-005 | Must | Document numbering | /settings | AT-ORG-104 | test_org_properties, test_concurrency, test_agreements | done | Patterns are versioned. Tenant and agreement numbers are issued. |
| FR-ORG-006 | Must | Tax and fee codes | /settings | AT-ORG-02 | test_org_properties | done | No tax rate is preset. |
| FR-ORG-007 | Must | Cambodian address structure | /settings | AT-ORG-105 | test_org_properties | done |  |
| FR-ORG-008 | Must | Localisation settings | /settings | AT-ORG-106 | test_org_properties | done |  |
| FR-ORG-009 | Must | Document templates | /settings | AT-ORG-107 | test_org_properties, test_agreements | partial | Agreements are printed from the versioned templates. Invoices and receipts follow in Phase 3. |
| FR-ORG-010 | Must | Rental term defaults | /settings | AT-ORG-108 | test_org_properties, test_agreements | done | New agreements start with the defaults of the company or property. |
| FR-TEN-001 | Must | Individual tenant registration | /tenants, /tenants/[id] | AT-TEN-101 | test_tenants | done |  |
| FR-TEN-002 | Must | Business tenant registration | /tenants, /tenants/[id] | AT-TEN-102 | test_tenants | done |  |
| FR-TEN-003 | Must | Tenant code generation | /tenants | AT-TEN-103 | test_tenants, test_concurrency | done |  |
| FR-TEN-004 | Must | Contacts and addresses | /tenants, /tenants/[id] | AT-TEN-104 | test_tenants | done |  |
| FR-TEN-005 | Must | Identification information | /tenants, /tenants/[id] | AT-TEN-02 | test_tenants | done |  |
| FR-TEN-006 | Should | Emergency contacts and representatives | /tenants, /tenants/[id] | AT-TEN-105 | test_tenants | done |  |
| FR-TEN-007 | Must | Co-tenants, guarantors and relationships | /tenants/[id], /agreements/new | AT-TEN-106 | test_tenants, test_agreements | done |  |
| FR-TEN-008 | Must | Duplicate detection | /tenants | AT-TEN-01 | test_tenants | done | Going on in spite of a match needs the tenants approve permission and a reason. A match outside the user's branches is reported without the name. |
| FR-TEN-009 | Must | Tenant status | /tenants/[id] | AT-TEN-107 | test_tenants, test_agreements | partial | Prospect, Active, Inactive and Flagged. Former starts with move-out in Phase 4. |
| FR-TEN-010 | Must | Rental, payment and deposit history | /tenants/[id] | AT-TEN-108 | test_agreements | partial | Agreements and units; invoices, payments, balances and deposits follow in Phase 3. |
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
| FR-AUD-001 | Must | Audited actions | /audit-logs | AT-AUD-01 | test_documents_audit, test_agreements | partial | Every action built so far is audited. Invoices and payments follow with their modules. |
| FR-AUD-002 | Must | Audit record content | /audit-logs | AT-AUD-01 | test_documents_audit | done |  |
| FR-AUD-003 | Must | Tamper protection | /audit-logs | AT-AUD-02 | test_documents_audit | done |  |
| FR-AUD-004 | Must | No sensitive values | /audit-logs | AT-AUD-101 | test_documents_audit | done |  |
| FR-AUD-005 | Must | Audit search and export | /audit-logs | AT-AUD-102 | test_documents_audit | done |  |
| FR-AUD-006 | Should | Control exceptions report | /audit-logs | AT-AUD-103 | test_documents_audit | partial | Blocked attempts, approvals and after-hours actions; financial exceptions follow in Phase 3. |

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
| FR-PROP-011 | Should | Inspection and maintenance history | /units/[id] | AT-PROP-108 | test_inspections | partial | Move-in inspections and status history are shown; maintenance starts in Phase 4. |
| FR-PROP-012 | Should | Unit retirement | /units, /units/[id] | AT-PROP-109 | test_units | done |  |
| FR-PROP-013 | Should | Unit import | /units, /units/[id] | AT-PROP-110 | test_units | done |  |
| FR-AGR-001 | Must | Draft agreement | /agreements, /agreements/new | AT-AGR-101 | test_agreements | done |  |
| FR-AGR-002 | Must | Agreement numbering | /agreements/[id] | AT-AGR-102 | test_agreements, test_concurrency | done |  |
| FR-AGR-003 | Must | Multiple units and tenants | /agreements, /agreements/new | AT-AGR-04 | test_agreements | done |  |
| FR-AGR-004 | Must | Commercial terms | /agreements/new | AT-AGR-103 | test_agreements | done | Utility arrangements are a text until utilities exist (Phase 4). |
| FR-AGR-005 | Must | Availability validation | /agreements/new | AT-AGR-104 | test_agreements, test_concurrency | done | A draft holds no units; they are held from the submission (D-05, to be confirmed). |
| FR-AGR-006 | Must | Approval workflow | /approvals | AT-AGR-105 | test_agreements | done | Goes to the General Manager or Owner: discount above the limit, deposit below the default, rent-free period, more than 36 months, flagged tenant. |
| FR-AGR-007 | Must | Agreement document generation | /agreements/[id] | AT-AGR-106 | test_agreements | done | The built-in text is a sample; a lawyer has to check it (A-07, V-01). |
| FR-AGR-008 | Must | Signing and acknowledgement | /agreements/[id] | AT-AGR-107 | test_agreements | done | Signed copy or acknowledgement. Whether an electronic signature is valid is open (V-08). |
| FR-AGR-009 | Must | Activation | /agreements/funds | AT-AGR-03 | test_agreements | done | Until Phase 3, deposits and advance rent are recorded with a receipt number under Deposits and advance rent. The billing schedule is calculated from the terms; invoices follow in Phase 3. |
| FR-AGR-010 | Must | Status control | /agreements, /agreements/new | AT-AGR-02 | test_agreements | done |  |
| FR-AGR-011 | Must | Executed versions preserved | /agreements, /agreements/new | AT-AGR-01 | test_agreements | done |  |
| FR-AGR-012 | Must | Amendment workflow | /agreements, /agreements/new | AT-AGR-01 | test_agreements | done |  |
| FR-AGR-013 | Must | Cancellation before commencement | /agreements/[id] | AT-AGR-108 | test_agreements | partial | Cancellation with approval releases the units. Paying back received money starts in Phase 3. |
| FR-AGR-014 | Must | Contract history | /agreements/[id] | AT-AGR-109 | test_agreements | partial | Versions, amendments, approvals and documents; renewals start in Phase 4. |
| FR-AGR-015 | Must | End-of-term handling | /agreements | AT-AGR-110 | test_agreements | partial | Agreements that end are flagged; extension and month-to-month are amendments. Renewal and move-out start in Phase 4. |

### Phase 3

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-PRC-001 | Must | Billing frequencies | /agreements/new | AT-PRC-101 | test_billing, test_agreements | partial | Daily, weekly, monthly, quarterly and annual; custom periods are not built. |
| FR-PRC-002 | Must | Fixed rent | /agreements/new, /agreements/[id] | AT-PRC-102 | test_billing, test_agreements | done |  |
| FR-PRC-003 | Could | Variable rent |  | AT-PRC-103 |  | todo |  |
| FR-PRC-004 | Must | Rent increases and escalation | /agreements/new, /agreements/[id] | AT-PRC-01 | test_billing, test_agreements | done |  |
| FR-PRC-005 | Must | Promotions, discounts and rent-free periods | /agreements/new, /agreements/[id] | AT-PRC-104 | test_billing, test_agreements | done |  |
| FR-PRC-006 | Must | Proration | /agreements/new, /agreements/[id] | AT-PRC-105 | test_billing, test_agreements | done |  |
| FR-PRC-007 | Must | Additional recurring charges | /agreements/new, /agreements/[id] | AT-PRC-106 | test_billing, test_agreements | done |  |
| FR-PRC-008 | Must | Due dates and month-end | /agreements/new, /agreements/[id] | AT-PRC-02 | test_billing, test_agreements | done |  |
| FR-PRC-009 | Must | Versioned schedules | /agreements/new, /agreements/[id] | AT-PRC-107 | test_billing, test_agreements | done |  |
| FR-PRC-010 | Must | No silent rewriting of issued invoices |  | AT-PRC-03 |  | todo |  |
| FR-PRC-011 | Must | Retroactive adjustments |  | AT-PRC-03 |  | todo |  |
| FR-PRC-012 | Should | Schedule preview | /agreements/new, /agreements/[id] | AT-PRC-108 | test_billing, test_agreements | done |  |
| FR-BILL-001 | Must | Recurring invoice generation |  | AT-BILL-01 |  | todo |  |
| FR-BILL-002 | Must | Batch preview and validation |  | AT-BILL-02 |  | todo |  |
| FR-BILL-003 | Must | Duplicate prevention |  | AT-BILL-01 |  | todo |  |
| FR-BILL-004 | Must | Manual invoices |  | AT-BILL-101 |  | todo |  |
| FR-BILL-005 | Must | Invoice types |  | AT-BILL-102 |  | todo |  |
| FR-BILL-006 | Must | Invoice content |  | AT-BILL-103 |  | todo |  |
| FR-BILL-007 | Must | Invoice numbering on issue |  | AT-BILL-104 |  | todo |  |
| FR-BILL-008 | Must | Backend calculation |  | AT-BILL-105 |  | todo |  |
| FR-BILL-009 | Must | Credit notes |  | AT-BILL-03 |  | todo |  |
| FR-BILL-010 | Must | Controlled cancellation |  | AT-BILL-04 |  | todo |  |
| FR-BILL-011 | Must | Overdue status and late fees |  | AT-BILL-106 |  | todo |  |
| FR-BILL-012 | Must | Invoice printing |  | AT-BILL-107 |  | todo |  |
| FR-BILL-013 | Must | Invoice history |  | AT-BILL-108 |  | todo |  |
| FR-BILL-014 | Must | Outstanding balance tracking |  | AT-BILL-109 |  | todo |  |
| FR-BILL-015 | Must | Accounting posting on issue |  | AT-BILL-110 |  | todo |  |
| FR-PAY-001 | Must | Record payment |  | AT-PAY-101 |  | todo |  |
| FR-PAY-002 | Must | Payment methods |  | AT-PAY-102 |  | todo |  |
| FR-PAY-003 | Must | Partial and full payment |  | AT-PAY-01 |  | todo |  |
| FR-PAY-004 | Must | Payment allocation |  | AT-PAY-02 |  | todo |  |
| FR-PAY-005 | Must | Configurable allocation order |  | AT-PAY-02 |  | todo |  |
| FR-PAY-006 | Must | Advance and unallocated payments |  | AT-PAY-103 |  | todo |  |
| FR-PAY-007 | Must | Overpayment handling |  | AT-PAY-104 |  | todo |  |
| FR-PAY-008 | Must | Duplicate submission prevention |  | AT-PAY-03 |  | todo |  |
| FR-PAY-009 | Must | Receipts |  | AT-PAY-01 |  | todo |  |
| FR-PAY-010 | Must | Payment reversal |  | AT-PAY-04 |  | todo |  |
| FR-PAY-011 | Must | No deletion of finalized payments |  | AT-PAY-04 |  | todo |  |
| FR-PAY-012 | Must | Refund request |  | AT-PAY-105 |  | todo |  |
| FR-PAY-013 | Must | Currency handling |  | AT-PAY-106 |  | todo |  |
| FR-PAY-014 | Must | Cashier sessions and daily reconciliation |  | AT-PAY-107 |  | todo |  |
| FR-PAY-015 | Must | Payment posting |  | AT-PAY-04 |  | todo |  |
| FR-DEP-001 | Must | Deposit requirement |  | AT-DEP-101 |  | todo |  |
| FR-DEP-002 | Must | Deposit receipt |  | AT-DEP-01 |  | todo |  |
| FR-DEP-003 | Must | Deposit balance |  | AT-DEP-01 |  | todo |  |
| FR-DEP-004 | Must | Deduction proposals |  | AT-DEP-02 |  | todo |  |
| FR-DEP-005 | Must | Deduction and refund approval |  | AT-DEP-02, AT-DEP-03 |  | todo |  |
| FR-DEP-006 | Must | Settlement statement |  | AT-DEP-03 |  | todo |  |
| FR-DEP-007 | Must | Refund processing |  | AT-DEP-102 |  | todo |  |
| FR-DEP-008 | Must | Renewal and transfer |  | AT-DEP-103 |  | todo |  |
| FR-DEP-009 | Must | Advance rent |  | AT-DEP-104 |  | todo |  |
| FR-DEP-010 | Must | Deposit history and reconciliation |  | AT-DEP-105 |  | todo |  |
| FR-DEP-011 | Should | Excess deductions |  | AT-DEP-106 |  | todo |  |

### Phase 4

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-UTIL-001 | Must | Utility types |  | AT-UTIL-101 |  | todo |  |
| FR-UTIL-002 | Must | Meters |  | AT-UTIL-102 |  | todo |  |
| FR-UTIL-003 | Must | Meter readings |  | AT-UTIL-02 |  | todo |  |
| FR-UTIL-004 | Must | Reading validation |  | AT-UTIL-01 |  | todo |  |
| FR-UTIL-005 | Must | Meter replacement and correction |  | AT-UTIL-103 |  | todo |  |
| FR-UTIL-006 | Must | Configurable rates |  | AT-UTIL-104 |  | todo |  |
| FR-UTIL-007 | Must | Meter-based charges |  | AT-UTIL-02 |  | todo |  |
| FR-UTIL-008 | Must | Fixed charges |  | AT-UTIL-105 |  | todo |  |
| FR-UTIL-009 | Must | Shared-cost allocation |  | AT-UTIL-03 |  | todo |  |
| FR-UTIL-010 | Must | Utility invoicing |  | AT-UTIL-106 |  | todo |  |
| FR-UTIL-011 | Must | Utility payment tracking |  | AT-UTIL-107 |  | todo |  |
| FR-UTIL-012 | Should | Reading import |  | AT-UTIL-108 |  | todo |  |
| FR-MNT-001 | Must | Maintenance requests |  | AT-MNT-101 |  | todo |  |
| FR-MNT-002 | Must | Responsibility classification |  | AT-MNT-02 |  | todo |  |
| FR-MNT-003 | Must | Approval of costs |  | AT-MNT-01 |  | todo |  |
| FR-MNT-004 | Must | Work orders and assignment |  | AT-MNT-102 |  | todo |  |
| FR-MNT-005 | Should | Contractors |  | AT-MNT-103 |  | todo |  |
| FR-MNT-006 | Must | Status tracking |  | AT-MNT-104 |  | todo |  |
| FR-MNT-007 | Should | Materials and actual costs |  | AT-MNT-105 |  | todo |  |
| FR-MNT-008 | Should | Completion and verification |  | AT-MNT-106 |  | todo |  |
| FR-MNT-009 | Should | Tenant notification |  | AT-MNT-107 |  | todo |  |
| FR-MNT-010 | Must | Cost linkage |  | AT-MNT-02 |  | todo |  |
| FR-MNT-011 | Could | Preventive maintenance |  | AT-MNT-108 |  | todo |  |
| FR-MNT-012 | Should | Maintenance history |  | AT-MNT-109 |  | todo |  |
| FR-INS-001 | Must | Move-in checklist | /inspections | AT-INS-101 | test_inspections | done | Move-in; the move-out part follows in Phase 4. |
| FR-INS-002 | Must | Tenant acknowledgement | /inspections/[id] | AT-INS-102 | test_inspections | partial | Move-in only; move-out in Phase 4. |
| FR-INS-003 | Must | Key handover records | /inspections/[id] | AT-INS-103 | test_inspections | partial | Keys issued; returned keys in Phase 4. |
| FR-INS-004 | Should | Inspection scheduling | /inspections | AT-INS-104 | test_inspections | partial | In-app notice to the inspector and an e-mail to the tenant when an address is known; not tested with a real mail server. |
| FR-INS-005 | Must | Condition and damage recording | /inspections/[id] | AT-INS-105 | test_inspections | partial | Condition, notes and photos; the comparison at move-out follows in Phase 4. |
| FR-INS-006 | Must | Final readings and charges |  | AT-INS-02 |  | todo |  |
| FR-INS-007 | Must | Final settlement |  | AT-INS-02 |  | todo |  |
| FR-INS-008 | Must | Unit availability control |  | AT-INS-01 |  | todo |  |
| FR-INS-009 | Must | Preserved records | /inspections | AT-INS-106 | test_inspections | done | Move-in; the move-out part follows in Phase 4. |
| FR-INS-010 | Must | Approval of damage deductions |  | AT-INS-107 |  | todo |  |
| FR-REN-001 | Must | Expiry alerts |  | AT-REN-101 |  | todo |  |
| FR-REN-002 | Must | Renewal offers and rent adjustment proposals |  | AT-REN-102 |  | todo |  |
| FR-REN-003 | Must | Renewal generation |  | AT-REN-01 |  | todo |  |
| FR-REN-004 | Must | Extension |  | AT-REN-103 |  | todo |  |
| FR-REN-005 | Must | Notice recording |  | AT-REN-104 |  | todo |  |
| FR-REN-006 | Must | Early termination |  | AT-REN-02 |  | todo |  |
| FR-REN-007 | Must | Termination approval |  | AT-REN-105 |  | todo |  |
| FR-REN-008 | Must | Final billing |  | AT-REN-02 |  | todo |  |
| FR-REN-009 | Must | Agreement closure |  | AT-REN-106 |  | todo |  |
| FR-REN-010 | Should | Unit transfer |  | AT-REN-107 |  | todo |  |
| FR-REN-011 | Must | No automatic termination |  | AT-REN-03 |  | todo |  |

### Phase 5

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-DSH-001 | Should | Management dashboard | / | AT-DSH-01 | test_foundation | partial | Properties, units, occupancy, agreements, move-ins, tenants, approvals. Money figures follow. |
| FR-DSH-002 | Should | Property Manager dashboard |  | AT-DSH-101 |  | todo |  |
| FR-DSH-003 | Should | Cashier dashboard |  | AT-DSH-102 |  | todo |  |
| FR-DSH-004 | Must | Defined metric sources |  | AT-DSH-01 |  | todo |  |
| FR-DSH-005 | Must | Distinguish income measures |  | AT-DSH-02 |  | todo |  |
| FR-DSH-006 | Should | Drill-down |  | AT-DSH-103 |  | todo |  |
| FR-EXP-001 | Must | Expense recording |  | AT-EXP-01 |  | todo |  |
| FR-EXP-002 | Must | Expense categories |  | AT-EXP-101 |  | todo |  |
| FR-EXP-003 | Must | Expense approval |  | AT-EXP-102 |  | todo |  |
| FR-EXP-004 | Must | Expense payment |  | AT-EXP-103 |  | todo |  |
| FR-EXP-005 | Should | Vendors |  | AT-EXP-104 |  | todo |  |
| FR-EXP-006 | Should | Shared cost allocation |  | AT-EXP-105 |  | todo |  |
| FR-EXP-007 | Should | Budgets |  | AT-EXP-106 |  | todo |  |
| FR-EXP-008 | Should | Budget versus actual |  | AT-EXP-107 |  | todo |  |
| FR-EXP-009 | Could | Capital vs operating |  | AT-EXP-108 |  | todo |  |
| FR-EXP-010 | Should | Property financial summary |  | AT-EXP-02 |  | todo |  |
| FR-ACC-001 | Must | Chart of accounts |  | AT-ACC-101 |  | todo |  |
| FR-ACC-002 | Must | Automatic journal posting |  | AT-ACC-01 |  | todo |  |
| FR-ACC-003 | Must | Account mapping |  | AT-ACC-102 |  | todo |  |
| FR-ACC-004 | Must | Balanced journals |  | AT-ACC-02 |  | todo |  |
| FR-ACC-005 | Must | Immutable posted journals |  | AT-ACC-103 |  | todo |  |
| FR-ACC-006 | Must | Manual journals |  | AT-ACC-02 |  | todo |  |
| FR-ACC-007 | Must | Accounts receivable subledger |  | AT-ACC-104 |  | todo |  |
| FR-ACC-008 | Must | Deposit and advance rent liabilities |  | AT-ACC-03 |  | todo |  |
| FR-ACC-009 | Must | Revenue recognition |  | AT-ACC-105 |  | todo |  |
| FR-ACC-010 | Should | Bank accounts and reconciliation |  | AT-ACC-106 |  | todo |  |
| FR-ACC-011 | Must | General ledger and trial balance |  | AT-ACC-03 |  | todo |  |
| FR-ACC-012 | Should | Financial statements |  | AT-ACC-107 |  | todo |  |
| FR-ACC-013 | Must | Accounting period closing |  | AT-ACC-108 |  | todo |  |
| FR-ACC-014 | Should | Write-off |  | AT-ACC-109 |  | todo |  |
| FR-ACC-015 | Should | External accounting export |  | AT-ACC-110 |  | todo |  |
| FR-RPT-001 | Must | Property reports |  | AT-RPT-101 |  | todo |  |
| FR-RPT-002 | Must | Tenant reports |  | AT-RPT-102 |  | todo |  |
| FR-RPT-003 | Must | Rental income reports |  | AT-RPT-103 |  | todo |  |
| FR-RPT-004 | Must | Deposit reports |  | AT-RPT-104 |  | todo |  |
| FR-RPT-005 | Must | Utility reports |  | AT-RPT-105 |  | todo |  |
| FR-RPT-006 | Should | Expense reports |  | AT-RPT-106 |  | todo |  |
| FR-RPT-007 | Must | Financial reports |  | AT-RPT-01 |  | todo |  |
| FR-RPT-008 | Must | Report definition elements |  | AT-RPT-01 |  | todo |  |
| FR-RPT-009 | Must | Exports |  | AT-RPT-107 |  | todo |  |
| FR-RPT-010 | Must | Export control |  | AT-RPT-02 |  | todo |  |

### Phase 6

| ID | Priority | Title | Page | SRS tests | Test file | Status | Note |
|---|---|---|---|---|---|---|---|
| FR-NTF-001 | Must | Rent due and overdue reminders |  | AT-NTF-01 |  | todo |  |
| FR-NTF-002 | Must | Agreement expiry and renewal deadlines |  | AT-NTF-101 |  | todo |  |
| FR-NTF-003 | Should | Deposit settlement notices |  | AT-NTF-102 |  | todo |  |
| FR-NTF-004 | Should | Maintenance and inspection updates |  | AT-NTF-103 |  | todo |  |
| FR-NTF-005 | Should | Move-in and move-out dates |  | AT-NTF-104 |  | todo |  |
| FR-NTF-006 | Must | Pending approvals | /notifications | AT-NTF-105 | test_auth | partial | Approvers get an in-app notice; there is no escalation after a delay. |
| FR-NTF-007 | Should | Unpaid utility bills |  | AT-NTF-106 |  | todo |  |
| FR-NTF-008 | Must | Channels | /notifications | AT-NTF-107 | test_auth | partial | In-app; e-mail for invitations and password resets only. SMTP not tested with a real server. |
| FR-NTF-009 | Must | Bilingual templates |  | AT-NTF-01 |  | todo |  |
| FR-NTF-010 | Must | Delivery status and retries |  | AT-NTF-01, AT-NTF-02 |  | todo |  |
| FR-NTF-011 | Should | Configurable rules |  | AT-NTF-108 |  | todo |  |
| FR-AST-001 | Could | Asset attributes |  | AT-AST-101 |  | todo |  |
| FR-AST-002 | Could | Date-time bookings |  | AT-AST-102 |  | todo |  |
| FR-AST-003 | Could | Check-out and check-in inspections |  | AT-AST-01 |  | todo |  |
| FR-AST-004 | Could | Usage-based charges |  | AT-AST-01 |  | todo |  |
| FR-AST-005 | Could | Insurance and document expiry |  | AT-AST-103 |  | todo |  |
