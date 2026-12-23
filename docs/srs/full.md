SOFTWARE REQUIREMENTS SPECIFICATION AND TECHNICAL DESIGN

Rental Management System

Prepared for the Rental Management System Development Project


| Document title | Rental Management System - Software Requirements Specification and Technical Design |
|---|---|
| Document version | 1.0 |
| Document status | Draft for Review |
| Prepared for | Rental Management System Development Project |
| Prepared by | Business Analysis and System Design Team |
| Date | 27 October 2026 |

This document is a draft for review and approval. Assumptions, proposed targets, illustrative values and items requiring verification against current official Cambodian sources are labelled throughout. No legal, tax or regulatory compliance is claimed, and the document does not describe implemented or tested software.


# Document Control


| Item | Detail |
|---|---|
| Document title | Rental Management System - Software Requirements Specification and Technical Design |
| Document identifier | RMS-RENT-SRS-001 |
| Document version | 1.0 |
| Document status | Draft for Review — not approved |
| Prepared for | Rental Management System Development Project |
| Prepared by | Business Analysis and System Design Team |
| Date | 27 October 2026 |
| Classification | Confidential — Project Use |

Version history


| Version | Date | Author | Description |
|---|---|---|---|
| 1.0 | 27 October 2026 | Business Analysis and System Design Team | First complete draft for business-owner, finance, technical and testing review |

The document becomes the approved baseline only after business-owner approval, resolution (or acceptance of the recommended defaults) of the decisions in Section 27.1, and professional verification of the legal and tax items in Section 27.2. Development of application source code should start only after this review.

Approval (pending)


| Role | Name | Decision | Signature | Date |
|---|---|---|---|---|
| Business Owner (Sponsor) |  |  |  |  |
| General Manager |  |  |  |  |
| Accountant |  |  |  |  |
| Property Manager representative |  |  |  |  |
| Development Lead |  |  |  |  |

Statement categories


| Category | Label | Meaning |
|---|---|---|
| Confirmed requirement | C | Stated in the project brief; detailed behaviour still subject to review |
| Proposed requirement | P | Added by the analysis team for completeness or control |
| Assumption | A-nn | Provisional fact used for design (Section 4.1) |
| Recommendation | Recommended | Technology or practice advice |
| Decision requiring business-owner confirmation | D-nn | Open decision with recommended default (Section 27.1) |
| Legal, tax or regulatory item to verify | V-nn | Must be checked against current Cambodian law with qualified professionals (Section 27.2) |
| Illustrative | Illustrative | Example amounts, rates or tariffs — not real or legal values |

Identifier conventions: FR-[MODULE]-nnn, NFR-[CAT]-nnn, BR-[AREA]-nnn, TC-[AREA]-nnn, workflows WF-nn, pages PG-nn, reports RPT-nn, module acceptance tests AT-[MODULE]-nn (planned tests 1nn), overall acceptance criteria AC-nn, objectives BO-nn, risks RK-nn, assumptions A-nn, dependencies DP-nn, decisions D-nn, verification items V-nn. Module codes: AUTH, ORG, DSH, PROP, TEN, AGR, PRC, BILL, PAY, DEP, UTIL, MNT, INS, REN, EXP, ACC, RPT, NTF, DOC, AUD, AST.


# 1. Executive Summary

Rental businesses in Cambodia — apartment and condominium operators, room and dormitory landlords, office and shop-house owners, warehouse operators and vehicle or equipment rental firms — commonly manage leases in documents and spreadsheets, collect rent in cash and by bank transfer with manual receipts, and calculate electricity and water charges by hand. Typical problems are invoices issued twice or not at all, deposits mixed with income, unclear outstanding balances, rent changed without approval, and no reliable view of occupancy or property profitability.

The Rental Management System (RMS) is a web application (Next.js, FastAPI, PostgreSQL) providing one controlled system for properties and units, tenants, agreements, versioned rent schedules, invoicing, payments and receipts, deposits and advance rent, utility billing, maintenance, move-in and move-out inspections, renewals and terminations, expenses, an integrated double-entry ledger (or export to an external accounting system), reports, notifications, documents and audit.

Design principles

Contract and financial history is preserved. Executed agreements, schedules, invoices, payments, deposits and journals are never silently edited or deleted; changes use amendments, credit notes, reversals and adjustments.

No duplicates. Database constraints and idempotent operations prevent duplicate recurring invoices and duplicate payments.

Deposits are not income. Security deposits and advance rent are liabilities until applied, deducted with approval, or refunded.

Configurable, not hard-coded. Rent frequencies, proration, due days, late fees, utility rates, allocation methods, taxes and numbering are configuration; no Cambodian tax rates or legal rules are invented.

Backend authority. Calculations, permissions, approvals and validations are enforced by the FastAPI backend in database transactions, with decimal arithmetic.

Simple for SMEs, extensible for larger operators. One common rental foundation; property-specific and asset-specific features switched on by configuration.

Scope at a glance. 21 modules with 234 requirements (54 Given-When-Then acceptance tests, the rest with planned tests); 48 non-functional requirements; 65 business rules; 20 workflows with Mermaid diagrams; dedicated chapters for billing and payment logic, deposits, utility billing (with worked examples) and accounting entries for 13 events; a PostgreSQL design with ER diagrams and representative DDL; REST API specification; Next.js frontend structure with 32 pages; 48 reports; 34 test cases with manually verified expected values; deployment and operations; a six-phase roadmap; risk register; traceability matrix; acceptance criteria; open decisions and legal verification items.

Recommended MVP (Phases 1–3 plus move-out settlement, detailed in Section 23.7): one company with one or more branches; users, roles and property scope; properties and units (residential and commercial); tenants; agreements with approval, documents and move-in; monthly rent schedules with proration and escalation; batch invoicing with preview; payments, allocation, receipts and reversals; cashier sessions; deposits and advance rent; meter-based and fixed utility charges; move-out inspection and deposit settlement; basic expenses; journal posting to the built-in ledger with receivable aging, deposit and income reports; audit trail; in-app notifications. Deferred: shared-cost allocation (unless needed at go-live), maintenance work orders beyond simple requests, budgets, bank statement reconciliation, full financial statements, email/SMS, tenant portal, online payments, vehicle and equipment rentals, advanced analytics.

Decisions needed first (Section 27.1): built-in ledger versus external accounting system (D-10), billing period anchoring (D-02), proration method (D-03), payment allocation order (D-04), late-fee policy (D-06), refund of unused rent on early move-out (D-08), and currency policy for invoices and receipts (D-01). Legal items to verify include lease formation and termination rules, deposit handling, late-payment charges, rental income and withholding taxes, VAT on commercial rent, invoicing requirements and utility resale tariffs (Section 27.2).


# 2. Business Objectives


| ID | Objective | Indicative measure (to be agreed) |
|---|---|---|
| BO-01 | Register and manage properties and rentable units | Every unit registered with status and attributes; 0 double-let units |
| BO-02 | Maintain tenant and customer information | One record per tenant; duplicates flagged; sensitive data protected |
| BO-03 | Create and manage rental agreements | 100 % of occupied units covered by an approved, executed agreement version |
| BO-04 | Calculate recurring rent and additional charges | Invoices match schedules; verified proration cases pass |
| BO-05 | Track security deposits and advance payments | Deposit subledger reconciles to liability account daily |
| BO-06 | Generate monthly rental invoices | Monthly billing completed in one supervised batch; 0 duplicates |
| BO-07 | Record and reconcile payments | All payments receipted and allocated or held as credit; daily cash reconciled |
| BO-08 | Track outstanding and overdue balances | Aging available daily; reminders sent automatically |
| BO-09 | Manage utility charges | Charges reproducible from readings and rates |
| BO-10 | Record maintenance requests and expenses | Costs approved and linked to property/unit |
| BO-11 | Manage renewals, rent adjustments and terminations | Expiries actioned before end date; full contract history |
| BO-12 | Monitor occupancy and availability | Real-time occupancy by property and type |
| BO-13 | Generate receipts, invoices, contracts and reports | Bilingual documents; defined report catalogue |
| BO-14 | Track rental income, operating expenses and profitability | Accrual-based property results with receivables and deposits shown separately |
| BO-15 | Manage multiple properties and branches | Property-scoped access and consolidated reporting |


# 3. Scope and Out-of-Scope Items


## 3.1 In Scope

Authentication and access control; company, branch and configuration; dashboards; properties, buildings and units; tenants; rental agreements; pricing and recurring charges; invoicing; payments and receipts; deposits and advance rent; utility billing; maintenance; move-in, move-out and inspections; renewal and termination; expenses and budgets; accounting (built-in ledger or export); reports; notifications; documents; audit and internal control; vehicle and equipment rental extension (optional).


## 3.2 Out of Scope (Release 1)

Tenant self-service portal and online payment integration (Phase 6); public listing websites and marketing; tenant screening through external credit bureaus; owner (landlord-investor) portals and owner statements for third-party property management (candidate extension, D-15); payroll; e-filing of taxes; direct integration with utility companies; IoT smart meters; native mobile apps (responsive web instead); application source code (this document precedes development).


## 3.3 Supported Rental Business Types


| Business type | Common foundation used | Type-specific configuration |
|---|---|---|
| Apartments, condominiums | Units, agreements, monthly rent, deposits, utilities, inspections | Bedrooms/bathrooms, furnishing, inventory lists, parking and service charges |
| Houses, villas | Same | Garden/pool maintenance responsibilities; longer terms |
| Rooms, dormitories | Units (rooms or beds), short or monthly terms | Shared occupancy by bed capacity (BR-AGR-002 exception), shared utility allocation, occupant lists |
| Offices, commercial buildings, commercial spaces | Units by floor area | Commercial lease type, escalation, service and common-area charges, guarantors, rent-free fit-out periods, tax treatment (verified) |
| Retail shops, shop houses | Units | Frontage and signage attributes; quarterly billing option |
| Warehouses | Units by area | Loading bays, ceiling height; usage-based utilities |
| Vehicles, equipment, machinery | Rentable units of asset type (module AST) | Date-time bookings, check-out/check-in inspections, usage limits and overage charges, insurance expiry |

Fields and workflows are enabled per unit type and agreement type; businesses that do not need a feature (e.g., utilities, maintenance) can disable it.


## 3.4 Cambodia Localization

Khmer and English UI and documents; USD and KHR with configurable exchange rates (source, effective date, stored on each transaction); Cambodian address structure (village, commune/sangkat, district/khan, province/city); DD/MM/YYYY dates and local number formats; configurable numbering; configurable rental terms; configurable tax and fee codes activated only with verification references; printable bilingual documents using embedded Khmer Unicode fonts.


# 4. Assumptions and Constraints


## 4.1 Assumptions


| ID | Assumption |
|---|---|
| A-01 | Initial deployment for one company with up to 50 properties and 5,000 units (Workload W1); design allows growth to 20,000 units |
| A-02 | Most residential and commercial rents are billed monthly in USD; some tenants pay in KHR |
| A-03 | Staff have reliable internet access; the system is online-only |
| A-04 | Bank transfers are recorded from bank notifications or statements; no bank API in MVP |
| A-05 | Meter readings are taken manually by staff (optionally with phone photos) |
| A-06 | The business uses the built-in ledger as its book of record, or exports journals to an external system (D-10) |
| A-07 | Agreement templates (EN/KM) will be provided or approved by the business and its legal adviser |
| A-08 | One primary tenant is billed per agreement; co-tenants are not billed separately unless configured |
| A-09 | Email service is available; SMS or messaging apps only after provider confirmation (DP-04) |
| A-10 | Historical data migration covers active tenants, agreements, open balances and deposits held, not full transaction history |


## 4.2 Constraints


| ID | Constraint |
|---|---|
| CN-1 | Technology stack: Next.js (App Router), React, TypeScript, Tailwind CSS, shadcn/ui, React Hook Form, Zod, TanStack Table, Recharts; Python, FastAPI, Pydantic, SQLAlchemy, Alembic; PostgreSQL; Git/GitHub; Docker and Docker Compose |
| CN-2 | Modular monolith initially; REST APIs with OpenAPI documentation |
| CN-3 | Business rules, financial calculations, permissions and validation enforced by the backend |
| CN-4 | Database transactions for operations affecting multiple records |
| CN-5 | No floating-point types for money (PostgreSQL NUMERIC, Python Decimal) |
| CN-6 | No invented Cambodian tax rates, statutory requirements or lease, deposit, eviction or termination rules |
| CN-7 | No application source code until the SRS and architecture are reviewed |


# 5. Stakeholders and User Roles


## 5.1 Roles


| Code | Role | Responsibilities | Key restrictions |
|---|---|---|---|
| SYSADMIN | System Administrator | Users, roles, configuration, integrations, backups | No financial transactions by default; cannot grant self permissions; financial grants need Owner/GM approval |
| OWNER | Business Owner | Oversight, highest approvals, period reopening | — |
| GM | General Manager | All properties operationally; approvals above Property Manager limits | Limits set by Owner |
| PROPMGR | Property Manager | Assigned properties: units, tenants, agreements, maintenance, inspections; approvals within limits | Assigned properties only |
| RENTOFF | Rental Officer | Register tenants, prepare agreements, renewals, move-ins | Cannot approve own agreements or rent discounts |
| ACCT | Accountant | Billing, allocation, credit notes (within limit), deposits, expenses, journals, reconciliation, reports | Cannot approve own credit notes, refunds or manual journals |
| CASHIER | Cashier | Record payments, issue receipts, cashier session | Cannot reverse payments, issue refunds or edit receipts |
| MAINT | Maintenance Officer | Assigned work orders: status, materials, costs | Assigned work only |
| INSPECT | Property Inspector | Inspections, meter readings, condition records | Cannot approve deductions |
| AUDITOR | Auditor | Read-only access to records and audit logs | No changes |
| READONLY | Read-only User | View permitted non-sensitive data | No changes; no sensitive data |


## 5.2 Permission Model

Permission = <module>.<resource>.<action> (e.g., billing.invoice.issue, payments.payment.reverse). Grants are scoped by company, branch and property (user_property_access) and limited by approval limits (amount or percentage). Custom roles are composed from the catalogue. All checks are performed by the backend (FR-AUTH-012).


## 5.3 Role–Permission Matrix (proposed default)

Legend: ● allowed · ○ limited (own scope, within limit, request only or view only) · — not allowed.


| Permission | SYSADMIN | OWNER | GM | PROPMGR | RENTOFF | ACCT | CASHIER | MAINT | INSPECT | AUDITOR | READONLY |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Manage users and roles | ● | ○ approve | ○ approve | — | — | — | — | — | — | ○ view | — |
| System configuration | ● technical | ● | ○ | — | — | ○ finance | — | — | — | ○ view | — |
| Properties and units | ○ setup | ● | ● | ● scope | ○ view | ○ view | ○ view | ○ assigned | ○ scope | ○ view | ○ view |
| Tenants (incl. sensitive ID) | — | ● | ● | ● scope | ● scope | ○ no ID | ○ basic | — | ○ basic | ○ view | ○ basic |
| Agreements: prepare | — | ● | ● | ● | ● | — | — | — | — | — | — |
| Agreements: approve / amend / terminate | — | ● | ● | ○ limit | — | — | — | — | — | — | — |
| Rent schedules and discounts | — | ● | ● | ○ limit | ○ request | ○ view | — | — | — | ○ view | — |
| Issue invoices / billing runs | — | ● | ○ | ○ view | — | ● | — | — | — | ○ view | — |
| Credit notes and cancellations | — | ● | ○ limit | ○ request | — | ○ limit | — | — | — | ○ view | — |
| Record payments and receipts | — | ○ | ○ | — | — | ● | ● | — | — | ○ view | — |
| Reverse payments | — | ● approve | ○ approve limit | — | — | ○ request | — | — | — | ○ view | — |
| Deposit deductions and refunds | — | ● | ○ limit | ○ propose | — | ○ prepare | — | — | ○ evidence | ○ view | — |
| Meter readings and utility billing | — | ○ | ○ | ● | — | ● billing | — | — | ● readings | ○ view | — |
| Maintenance requests and work orders | — | ● | ● | ● limit | ○ request | ○ costs | — | ● assigned | ○ verify | ○ view | ○ view |
| Inspections and move-in/out | — | ● | ● | ● | ○ coordinate | ○ settlement | — | — | ● | ○ view | — |
| Expenses | — | ● | ○ limit | ○ request | — | ● record | — | ○ costs | — | ○ view | — |
| Accounting journals and periods | — | ● | ○ | — | — | ● (manual journals need approval) | — | — | — | ○ view | — |
| Reports and exports | ○ technical | ● | ● | ○ scope | ○ operational | ● | ○ cash | — | — | ● | ○ |
| Audit logs | ○ technical | ● | ○ | — | — | — | — | — | — | ● | — |


## 5.4 Preventing Unauthorised Financial and Contract Changes


| Risk | Controls |
|---|---|
| Unauthorised rent changes | Rent is held in versioned schedules; active agreements are read-only; changes only through amendments with approval within discount and change limits (BR-AGR-001, BR-SEC-003); rent below base price flagged and approved; all changes audited; control exceptions report (RPT-48) |
| Unauthorised deposit refunds | Refunds require approval by a different user within refund limits; deductions documented with evidence; settlement statement; refund payout recorded with reference; deposit subledger reconciled to liability (BR-DEP-003, BR-ACC-003) |
| Payment reversals | Cashiers cannot reverse; reversal requested by Accountant and approved by GM/Owner within limits; original kept; reversing journal; reason mandatory (BR-PAY-006) |
| Contract amendments | Amendment workflow with approval chain; executed versions immutable; document regenerated and signed; audit (BR-AGR-001) |
| Silent edits of receipts and invoices | No edit endpoints after issue; database triggers on issued documents; reprints marked as copies (BR-BILL-002) |
| Administrator abuse | Financial permissions separated and approved; no self-grants; access reviews (BR-SEC-002) |

Small businesses with few staff may enable a reduced separation-of-duties mode (D-11): the Owner may approve own requests, but each case is flagged in RPT-48.


# 6. Functional Requirements


## 6.0 Structure, Conventions and Summary

Each module subsection has two parts. (1) Module profile — business purpose, actors, preconditions, main workflow, alternative and exception workflows, validation rules, business rules, expected results, and links to use cases, database entities, API groups, screens and acceptance criteria. These elements apply to every requirement of the module unless a requirement states otherwise, which avoids repeating identical preconditions and workflows for each requirement. (2) Requirements table — for each requirement: ID, name, description including the expected result, primary actor, priority, source (C = confirmed scope from the project brief; P = proposed by the analysis team), specific business rules and acceptance test.

Acceptance tests numbered below 100 are specified in Given-When-Then form in Section 26.2. Tests numbered 101 and above are planned tests derived directly from the requirement text (the expected result is the pass condition) and will be detailed in the test plan. Critical billing, payment, deposit, utility, accounting and access-control tests are specified as test cases TC-AREA-nnn in Section 21.

Primary actor codes (Section 4.1): SYSADMIN, OWNER, GM, PROPMGR, RENTOFF, ACCT, CASHIER, MAINT, INSPECT, AUDITOR, READONLY; System = automated behaviour; All = any authenticated user for their own data.


| Section | Module | Name | Must | Should | Could | Confirmed (C) | Proposed (P) | Total |
|---|---|---|---|---|---|---|---|---|
| 6.1 | AUTH | Authentication, Users and Access Control | 11 | 2 | 0 | 11 | 2 | 13 |
| 6.2 | ORG | Company, Branch and System Configuration | 10 | 0 | 0 | 10 | 0 | 10 |
| 6.3 | DSH | Dashboards | 2 | 4 | 0 | 5 | 1 | 6 |
| 6.4 | PROP | Property and Rentable Unit Management | 7 | 6 | 0 | 11 | 2 | 13 |
| 6.5 | TEN | Tenant and Customer Management | 11 | 2 | 0 | 13 | 0 | 13 |
| 6.6 | AGR | Rental Agreement Management | 15 | 0 | 0 | 15 | 0 | 15 |
| 6.7 | PRC | Rental Pricing and Recurring Charges | 10 | 1 | 1 | 11 | 1 | 12 |
| 6.8 | BILL | Invoicing and Billing | 15 | 0 | 0 | 15 | 0 | 15 |
| 6.9 | PAY | Payment Collection and Receipts | 15 | 0 | 0 | 15 | 0 | 15 |
| 6.10 | DEP | Security Deposit and Advance Rent | 10 | 1 | 0 | 10 | 1 | 11 |
| 6.11 | UTIL | Utility Billing | 11 | 1 | 0 | 11 | 1 | 12 |
| 6.12 | MNT | Maintenance Management | 6 | 5 | 1 | 12 | 0 | 12 |
| 6.13 | INS | Move-In, Move-Out and Inspection | 9 | 1 | 0 | 10 | 0 | 10 |
| 6.14 | REN | Lease Renewal and Termination | 10 | 1 | 0 | 11 | 0 | 11 |
| 6.15 | EXP | Property Expenses and Financial Management | 4 | 5 | 1 | 10 | 0 | 10 |
| 6.16 | ACC | Accounting Integration | 11 | 4 | 0 | 14 | 1 | 15 |
| 6.17 | RPT | Reports and Analytics | 9 | 1 | 0 | 10 | 0 | 10 |
| 6.18 | NTF | Notifications and Reminders | 6 | 5 | 0 | 11 | 0 | 11 |
| 6.19 | DOC | Document Management | 8 | 1 | 0 | 9 | 0 | 9 |
| 6.20 | AUD | Audit and Internal Control | 5 | 1 | 0 | 5 | 1 | 6 |
| 6.21 | AST | Vehicle and Equipment Rental Extension | 0 | 0 | 5 | 4 | 1 | 5 |
|  |  | Total | 185 | 41 | 8 | 223 | 11 | 234 |


## 6.1 Module AUTH: Authentication, Users and Access Control


| Element | Description |
|---|---|
| Module ID and name | AUTH — Authentication, Users and Access Control |
| Business purpose | Ensure only identified, authorised staff use the system, within the companies, branches and properties assigned to them, with financial privileges controlled separately from administration. |
| Actors and user roles | All users; SYSADMIN (accounts, roles); OWNER or GM (approve financial privileges and approval limits) |
| Priority | Must Have |
| Business objectives | BO-15 |
| Preconditions | Initial administrator and owner accounts created by a secure bootstrap procedure; permission catalogue seeded. |
| Main workflow | (1) Administrator creates a user and assigns roles with scope (company, branch, property). (2) Financial permissions and approval limits are approved by the Owner or General Manager. (3) User activates the account and sets a password. (4) User signs in; the backend checks permissions, scope and limits on every request. (5) User signs out or the session expires. |
| Alternative and exception workflows | A1 Password reset by email link; A2 Lockout after repeated failed sign-ins; A3 Optional MFA, recommended mandatory for Owner, GM, Accountant and Administrator roles; Deactivated user: sessions revoked immediately; Administrator tries to grant financial permissions to self: rejected and logged |
| Validation rules | Username and email unique; Password policy (proposed ≥ 12 characters, breached-password check); Role grants cannot exceed the granter’s own permissions |
| Business rules | BR-SEC-001, BR-SEC-002, BR-SEC-003, BR-AUD-001 |
| Expected results | Every action is performed by an authenticated user within the permissions, scope and limits granted. |
| Workflows | — |
| Database entities | users, roles, permissions, user_roles, role_permissions, user_property_access, approval_limits, user_sessions, audit_logs |
| API groups | /api/v1/auth, /api/v1/users, /api/v1/roles |
| Screens | PG-01, PG-02, PG-27 |
| Acceptance criteria | Section 26.2.1: AT-AUTH-01, AT-AUTH-02, AT-AUTH-03 |

Functional requirements — AUTH


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-AUTH-001 | Sign in and sign out | The system shall authenticate users by username or email and password, issue a short-lived access token (proposed 15 minutes) with a rotating refresh token in an HttpOnly Secure cookie, and revoke both on sign-out. Expected result: the user lands on the role dashboard. | All | Must / C | BR-SEC-001 | AT-AUTH-101 |
| FR-AUTH-002 | Password storage and policy | The system shall store passwords as Argon2id hashes, enforce the password policy and prevent reuse of the last 5 passwords. | All | Must / C | — | AT-AUTH-102 |
| FR-AUTH-003 | Password reset | The system shall send single-use reset links valid for 30 minutes without disclosing whether an account exists, and revoke sessions after a reset. | All | Must / C | — | AT-AUTH-103 |
| FR-AUTH-004 | User activation and deactivation | The system shall activate users through invitation links and deactivate users immediately, revoking sessions and keeping all history. | SYSADMIN | Must / C | BR-AUD-001 | AT-AUTH-104 |
| FR-AUTH-005 | Roles and permissions | The system shall provide the 11 default roles and allow custom roles built from the permission catalogue. | SYSADMIN | Must / C | BR-SEC-002 | AT-AUTH-105 |
| FR-AUTH-006 | Company, branch and property scope | The system shall restrict each user’s data and actions to assigned companies, branches and properties; out-of-scope records are not returned. | System | Must / C | BR-SEC-001 | AT-AUTH-01 |
| FR-AUTH-007 | Approval limits | The system shall store approval limits per user or role (rent discount %, credit note amount, refund amount, deposit deduction amount, expense amount, write-off amount) and route requests above the limit to the next approver. | OWNER | Must / C | BR-SEC-003 | AT-AUTH-03 |
| FR-AUTH-008 | Separation of administration and finance | The system shall require Owner or GM approval before financial permissions (payments, reversals, refunds, credit notes, journal posting) take effect, including for administrators. | OWNER | Must / C | BR-SEC-002 | AT-AUTH-02 |
| FR-AUTH-009 | Session management | The system shall enforce idle (30 minutes) and absolute (12 hours) timeouts and let users and administrators view and revoke sessions. | All | Must / C | — | AT-AUTH-106 |
| FR-AUTH-010 | Failed sign-in protection | The system shall lock accounts after 5 failed attempts in 15 minutes and rate-limit sign-in by account and IP address. | All | Must / C | — | AT-AUTH-107 |
| FR-AUTH-011 | Optional multi-factor authentication | The system shall support TOTP MFA, configurable as mandatory per role. | All | Should / P | — | AT-AUTH-108 |
| FR-AUTH-012 | Server-side authorisation | The system shall check permission, scope, approval limit and record state in the backend for every request; the interface only hides unavailable actions. | System | Must / C | BR-SEC-001 | AT-AUTH-01 |
| FR-AUTH-013 | Access review | The system shall produce a quarterly user access report (users, roles, scopes, financial permissions, last sign-in) and record the reviewer’s confirmation. | OWNER | Should / P | BR-SEC-002 | AT-AUTH-109 |


## 6.2 Module ORG: Company, Branch and System Configuration


| Element | Description |
|---|---|
| Module ID and name | ORG — Company, Branch and System Configuration |
| Business purpose | Configure companies, branches, currencies, exchange rates, numbering, tax and fee settings, languages and document templates used by all other modules. |
| Actors and user roles | OWNER, GM (approve); SYSADMIN (technical settings); ACCT (currencies, rates, tax settings) |
| Priority | Must Have |
| Business objectives | BO-15 |
| Preconditions | Company created at installation. |
| Main workflow | (1) Configure company profile (EN/KM), base currency and accounting currency. (2) Create branches and assign properties. (3) Configure currencies, exchange-rate source and daily or monthly rates. (4) Configure document numbering sequences. (5) Configure tax and fee codes (rates entered only after verification). (6) Configure templates for invoices, receipts, agreements and statements in English and Khmer. |
| Alternative and exception workflows | A1 Additional company in the same installation; A2 Branch closure after properties are moved; Changing a numbering pattern after documents were issued: new sequence version starts; old numbers unchanged |
| Validation rules | Codes unique per company; Exchange rate > 0 with effective date; Tax code activation requires verification reference |
| Business rules | BR-BILL-006, BR-PAY-007, BR-BILL-008 |
| Expected results | All documents and calculations use configured, effective-dated settings. |
| Workflows | — |
| Database entities | companies, branches, currencies, exchange_rates, document_sequences, tax_codes, fee_codes, document_templates, system_settings |
| API groups | /api/v1/companies, /api/v1/branches, /api/v1/exchange-rates, /api/v1/settings |
| Screens | PG-28 |
| Acceptance criteria | Section 26.2.2: AT-ORG-01, AT-ORG-02 |

Functional requirements — ORG


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-ORG-001 | Company profile | The system shall maintain company legal and trading names in English and Khmer, registration and tax identifiers where applicable, address, logo, base currency and fiscal year. | OWNER | Must / C | — | AT-ORG-101 |
| FR-ORG-002 | Branch management | The system shall maintain branches with code, names, address, manager and the properties they manage. | OWNER | Must / C | — | AT-ORG-102 |
| FR-ORG-003 | Currencies | The system shall support USD and KHR (and further currencies if configured) with symbol, minor-unit precision (USD 2, KHR 0) and cash rounding increment. | ACCT | Must / C | BR-PAY-007 | AT-ORG-103 |
| FR-ORG-004 | Exchange rates | The system shall store exchange rates with source, effective date and entering user; rates used on each transaction are stored with the transaction. | ACCT | Must / C | BR-PAY-007 | AT-ORG-01 |
| FR-ORG-005 | Document numbering | The system shall configure numbering sequences for agreements, invoices, credit notes, receipts, payments, refunds and journals by company, branch or property and year. | SYSADMIN | Must / C | BR-BILL-006 | AT-ORG-104 |
| FR-ORG-006 | Tax and fee codes | The system shall configure tax codes (rate, base, inclusive or exclusive, effective dates, verification reference, status) and fee codes; no tax rate is pre-loaded. | ACCT | Must / C | BR-BILL-008 | AT-ORG-02 |
| FR-ORG-007 | Cambodian address structure | The system shall store addresses as house number, street, village, commune/sangkat, district/khan, province/city and optional postcode, in English and Khmer. | SYSADMIN | Must / C | — | AT-ORG-105 |
| FR-ORG-008 | Localisation settings | The system shall configure default language, date format (default DD/MM/YYYY), number format and time zone (Asia/Phnom_Penh). | SYSADMIN | Must / C | — | AT-ORG-106 |
| FR-ORG-009 | Document templates | The system shall manage versioned templates (EN, KM, bilingual) for agreements, invoices, receipts, credit notes, deposit statements and notices. | GM | Must / C | — | AT-ORG-107 |
| FR-ORG-010 | Rental term defaults | The system shall configure default grace period, late-fee rule, notice period, due day and proration method per company or property, used as defaults in agreements. | GM | Must / C | BR-PRC-002 | AT-ORG-108 |


## 6.3 Module DSH: Dashboards


| Element | Description |
|---|---|
| Module ID and name | DSH — Dashboards |
| Business purpose | Give management, property managers and cashiers role-specific dashboards with defined calculations, separating invoiced income, cash collected, receivables and accounting revenue. |
| Actors and user roles | OWNER, GM, PROPMGR, CASHIER, ACCT |
| Priority | Should Have |
| Business objectives | BO-12, BO-14 |
| Preconditions | Data available; user scope known. |
| Main workflow | (1) User opens the dashboard. (2) Backend selects widgets by role and scope. (3) Metrics calculated from defined sources (Section 20.1). (4) User drills down to underlying lists. |
| Alternative and exception workflows | A1 Filter by property, branch and period; A2 Currency display in USD or KHR (converted at period-end rate, labelled); Widget timeout: shows “temporarily unavailable” without failing the page |
| Validation rules | Widgets requiring financial permission hidden otherwise |
| Business rules | BR-RPT-001, BR-SEC-001 |
| Expected results | Dashboard figures equal the corresponding report figures for the same filters. |
| Workflows | — |
| Database entities | (read) rentable_units, rental_agreements, invoices, payments, security_deposits, maintenance_requests, journal_lines |
| API groups | /api/v1/dashboards/{type} |
| Screens | PG-03 |
| Acceptance criteria | Section 26.2.3: AT-DSH-01, AT-DSH-02 |

Metric definitions and sources are given in Section 20.1. Key distinctions: invoiced rental income = rent lines on issued invoices for the period; collected cash = payments received in the period (any invoice, any period); outstanding receivables = unpaid balances of issued invoices; accounting revenue = revenue recognised in posted journals for the period (Section 13).

Functional requirements — DSH


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-DSH-001 | Management dashboard | The system shall show total properties, rentable units, occupied, vacant and under-maintenance units, occupancy rate, monthly rental revenue (invoiced), rent collected, outstanding rent, overdue invoices, deposits held, upcoming expirations, renewals due, maintenance requests and expenses, operating expenses, property-level revenue and profitability indicators. | OWNER | Should / C | BR-RPT-001 | AT-DSH-01 |
| FR-DSH-002 | Property Manager dashboard | The system shall show assigned properties, occupied and vacant units, upcoming move-ins and move-outs, expiring agreements, overdue tenant accounts, open maintenance requests and pending approvals. | PROPMGR | Should / C | BR-SEC-001 | AT-DSH-101 |
| FR-DSH-003 | Cashier dashboard | The system shall show payments received today, outstanding invoices, recent receipts, unallocated payments, refund requests and cash reconciliation status. | CASHIER | Should / C | — | AT-DSH-102 |
| FR-DSH-004 | Defined metric sources | The system shall calculate each metric from the source and formula defined in Section 20.1 and show the definition in a tooltip. | System | Must / C | BR-RPT-001 | AT-DSH-01 |
| FR-DSH-005 | Distinguish income measures | The system shall label invoiced income, cash collected, receivables and accounting revenue separately and never combine them in one figure. | System | Must / C | BR-RPT-001 | AT-DSH-02 |
| FR-DSH-006 | Drill-down | The system shall open the underlying list for each metric within the user’s scope. | All | Should / P | — | AT-DSH-103 |


## 6.4 Module PROP: Property and Rentable Unit Management


| Element | Description |
|---|---|
| Module ID and name | PROP — Property and Rentable Unit Management |
| Business purpose | Register properties, buildings and rentable units (rooms, apartments, offices, shops, warehouses, vehicles, equipment) with configurable attributes, controlled status and full history. |
| Actors and user roles | PROPMGR, RENTOFF (maintain); GM (approve retirement, base price changes); INSPECT (inspection history) |
| Priority | Must Have |
| Business objectives | BO-01, BO-12 |
| Preconditions | Company and branch configured; property and unit types configured. |
| Main workflow | (1) Create property with code, type, address, owner or management entity, manager and documents. (2) Optionally create buildings and floors. (3) Create units with type, size, configurable attributes, base price, default deposit, meters and inventory. (4) Units start as Unavailable until ready, then become Available. (5) Status changes follow allowed transitions and are recorded with reason. |
| Alternative and exception workflows | A1 Bulk import of units; A2 Unit retired with history kept; A3 Asset units (vehicles, equipment) with asset-specific attributes (Section 6.21); Status change to Available blocked while move-out checks are incomplete (BR-INS-001); Retiring a unit with an active or scheduled agreement: blocked |
| Validation rules | Property and unit codes unique within company; Size and occupancy positive; Base price ≥ 0 in configured currency; Required attributes per unit type present |
| Business rules | BR-PROP-001, BR-PROP-002, BR-PROP-003, BR-AGR-002, BR-INS-001 |
| Expected results | Every unit has a known status, attributes and history; availability for booking is reliable. |
| Workflows | WF-01 |
| Database entities | properties, property_types, buildings, rentable_units, unit_types, unit_attribute_definitions, unit_attribute_values, unit_status_history, unit_inventory_items, attachments |
| API groups | /api/v1/properties, /api/v1/units |
| Screens | PG-04, PG-05, PG-06, PG-07 |
| Acceptance criteria | Section 26.2.4: AT-PROP-01, AT-PROP-02, AT-PROP-03 |

Unit statuses and transitions.


| From → To | Allowed when | Effect on booking and contracts |
|---|---|---|
| Unavailable → Available | Unit ready, required data present | Can be reserved and included in agreements |
| Available → Reserved | Reservation or agreement in Pending Approval/Approved/Awaiting Signature | Other agreements for overlapping dates blocked |
| Reserved → Available | Reservation expired or agreement cancelled | Released |
| Reserved/Available → Occupied | Agreement Active and move-in completed | Billing per agreement |
| Occupied → Available | Move-out completed (inspection, keys, final readings) | Can be re-let |
| Available/Occupied → Under Maintenance | Work order requires closure; for Occupied, only if tenant temporarily relocated or by agreement | New bookings blocked for the maintenance window |
| Under Maintenance → Available / Occupied | Work order completed and verified | Restored |
| Any (no active or future agreement) → Retired | GM approval | Excluded from availability; history retained |

Occupancy is derived from agreements and move-in/move-out records; the status field is maintained by the system from those events and by authorised manual changes. Configurable attributes: each unit type defines attributes (e.g., bedrooms, bathrooms, maximum occupancy, furnishing, floor area for offices, frontage for shops, ceiling height and loading bays for warehouses, plate number and VIN for vehicles, serial number for equipment) with data type, required flag and validation.

Functional requirements — PROP


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-PROP-001 | Property register | The system shall maintain properties with code, name (EN/KM), type, address, owner or management entity, property manager, number of floors, description, status, acquisition or registration information where relevant, documents and notes. | PROPMGR | Must / C | BR-PROP-001 | AT-PROP-101 |
| FR-PROP-002 | Buildings and floors | The system shall optionally group units into buildings and floors within a property. | PROPMGR | Should / C | — | AT-PROP-102 |
| FR-PROP-003 | Unit register | The system shall maintain units with code, property, building, floor, unit type, size, configurable attributes, furnishing status, base rental price, default deposit requirement, availability status, meter references and notes. | PROPMGR | Must / C | BR-PROP-001 | AT-PROP-103 |
| FR-PROP-004 | Configurable unit types and attributes | The system shall let administrators define unit types and their attributes (type, unit, required, validation) for residential, commercial and asset rentals. | SYSADMIN | Must / C | — | AT-PROP-104 |
| FR-PROP-005 | Unit status control | The system shall change unit status only through allowed transitions, recording previous and new status, reason, user and time. | PROPMGR | Must / C | BR-PROP-002 | AT-PROP-02 |
| FR-PROP-006 | No overlapping occupancy | The system shall prevent two active, scheduled or approved agreements from covering the same unit for overlapping dates. | System | Must / C | BR-AGR-002 | AT-PROP-01 |
| FR-PROP-007 | Availability search | The system shall search units available for a date range by property, type, size, price and attributes. | RENTOFF | Must / C | BR-AGR-002 | AT-PROP-105 |
| FR-PROP-008 | Unit inventory | The system shall record furniture and equipment items per unit with condition and quantity, used in move-in and move-out inspections. | PROPMGR | Should / C | — | AT-PROP-106 |
| FR-PROP-009 | Photographs and documents | The system shall attach photographs and documents to properties and units with access controls. | PROPMGR | Should / C | BR-DOC-001 | AT-PROP-107 |
| FR-PROP-010 | Base price history | The system shall keep base rental price history with effective dates; base price changes do not change existing agreements. | GM | Must / C | BR-PRC-001 | AT-PROP-03 |
| FR-PROP-011 | Inspection and maintenance history | The system shall show inspection and maintenance history per unit. | PROPMGR | Should / C | — | AT-PROP-108 |
| FR-PROP-012 | Unit retirement | The system shall retire units only with GM approval and only when no active or future agreement exists. | GM | Should / P | BR-PROP-003 | AT-PROP-109 |
| FR-PROP-013 | Unit import | The system shall import units from CSV/XLSX with validation and preview. | PROPMGR | Should / P | — | AT-PROP-110 |


## 6.5 Module TEN: Tenant and Customer Management


| Element | Description |
|---|---|
| Module ID and name | TEN — Tenant and Customer Management |
| Business purpose | Maintain a single record for each individual or business tenant, with contacts, representatives, co-tenants and guarantors, protected identification data and full rental and payment history. |
| Actors and user roles | RENTOFF (register, maintain); PROPMGR (approve sensitive changes); CASHIER, ACCT (view balances) |
| Priority | Must Have |
| Business objectives | BO-02 |
| Preconditions | Tenant code scheme configured. |
| Main workflow | (1) Rental Officer registers a tenant as individual or business. (2) System generates tenant code and checks for duplicates. (3) Officer records contacts, addresses, representatives and documents. (4) Tenant becomes Active; related persons linked. (5) History accumulates from agreements, invoices, payments and deposits. |
| Alternative and exception workflows | A1 Business tenant with several authorised representatives; A2 Possible duplicate shown for review; no automatic merge; A3 Tenant blacklisted or flagged (internal note, permission-restricted); Suspected duplicate: requires confirmation by Property Manager to create; Deactivation blocked while active agreements or balances exist |
| Validation rules | Required fields by tenant type; Phone and email formats; Identification number format per document type (if collected) |
| Business rules | BR-TEN-001, BR-TEN-002, BR-TEN-003, BR-SEC-004 |
| Expected results | Each tenant has one authoritative record; sensitive identification is visible only to authorised users. |
| Workflows | WF-02 |
| Database entities | tenants, tenant_contacts, tenant_addresses, tenant_documents, tenant_relationships, tenant_notes |
| API groups | /api/v1/tenants |
| Screens | PG-08, PG-09 |
| Acceptance criteria | Section 26.2.5: AT-TEN-01, AT-TEN-02 |

Relationships. Tenant = party to the agreement (individual or business). Co-tenant = additional party to the same agreement, jointly responsible as stated in the agreement (joint-liability treatment to be confirmed, V-02). Guarantor = person or business guaranteeing obligations, linked to an agreement with guarantee details. Authorised contact/representative = person who may act for a business tenant or receive notices, without being a party. Occupant = person living in a residential unit who is not a party (optional, for occupancy limits). One agreement has one primary tenant and zero or more co-tenants and guarantors (agreement_tenants with role).

Duplicate detection (configurable rules): same identification number; same phone; same email; same name (normalised EN/KM) and date of birth; same business registration number. Matches are shown with a score; users choose “create anyway” (with reason) or open the existing record. Records are never merged automatically; a supervised merge function may be added later (D-14).

Functional requirements — TEN


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-TEN-001 | Individual tenant registration | The system shall register individual tenants with names in English and Khmer, gender and date of birth only if enabled, nationality, contact details, address and preferred language. | RENTOFF | Must / C | BR-TEN-001 | AT-TEN-101 |
| FR-TEN-002 | Business tenant registration | The system shall register business tenants with legal and trading names, registration number, tax identifier where applicable, business address and authorised representatives. | RENTOFF | Must / C | BR-TEN-001 | AT-TEN-102 |
| FR-TEN-003 | Tenant code generation | The system shall generate unique tenant codes from a configured pattern. | System | Must / C | BR-TEN-001 | AT-TEN-103 |
| FR-TEN-004 | Contacts and addresses | The system shall store multiple contacts (phone, email, messaging handles) and addresses (residential, business, billing) per tenant. | RENTOFF | Must / C | — | AT-TEN-104 |
| FR-TEN-005 | Identification information | The system shall store identification type, number (encrypted), issuing country, expiry and document copy where required, visible only to users with sensitive-data permission. | RENTOFF | Must / C | BR-SEC-004 | AT-TEN-02 |
| FR-TEN-006 | Emergency contacts and representatives | The system shall store emergency contacts for individuals and authorised representatives for businesses. | RENTOFF | Should / C | — | AT-TEN-105 |
| FR-TEN-007 | Co-tenants, guarantors and relationships | The system shall link tenants, co-tenants, guarantors and authorised contacts to agreements with roles. | RENTOFF | Must / C | BR-AGR-003 | AT-TEN-106 |
| FR-TEN-008 | Duplicate detection | The system shall check configurable duplicate rules on create and update, show possible matches and require confirmation with reason to proceed; it shall not merge automatically. | RENTOFF | Must / C | BR-TEN-002 | AT-TEN-01 |
| FR-TEN-009 | Tenant status | The system shall maintain tenant status (Prospect, Active, Former, Inactive, Flagged) derived from agreements and manual flags with reason. | PROPMGR | Must / C | — | AT-TEN-107 |
| FR-TEN-010 | Rental, payment and deposit history | The system shall show agreements, units, invoices, payments, balances and deposit history for each tenant. | All | Must / C | — | AT-TEN-108 |
| FR-TEN-011 | Tenant documents | The system shall store tenant documents with classification and access control. | RENTOFF | Must / C | BR-DOC-001 | AT-TEN-109 |
| FR-TEN-012 | Internal notes and complaints | The system shall record internal notes and complaints with category, date and status, visible to authorised staff only. | PROPMGR | Should / C | BR-SEC-004 | AT-TEN-110 |
| FR-TEN-013 | Multiple units per tenant | The system shall allow a tenant to hold several agreements and units concurrently. | RENTOFF | Must / C | — | AT-TEN-111 |


## 6.6 Module AGR: Rental Agreement Management


| Element | Description |
|---|---|
| Module ID and name | AGR — Rental Agreement Management |
| Business purpose | Create, approve, sign, activate, amend, renew and terminate rental agreements covering one or more units and tenants, preserving every executed version. |
| Actors and user roles | RENTOFF (prepare); PROPMGR, GM (approve by limits); tenant (sign/acknowledge); System (activation, expiry status) |
| Priority | Must Have |
| Business objectives | BO-03, BO-11 |
| Preconditions | Tenant and units exist; units available for the dates; templates configured. |
| Main workflow | (1) Rental Officer drafts an agreement: type, tenant(s), units, dates, rent schedule, deposit, advance rent, due day, grace, late-fee rule, utilities, maintenance responsibilities, renewal and escalation terms, notice period. (2) System validates availability, required fields and pricing rules. (3) Submit for approval; approvers act within limits. (4) Agreement document generated (EN/KM) and sent for signature. (5) Signed copy uploaded or acknowledgement recorded. (6) Agreement becomes Scheduled (future start) or Active on start date after deposit/advance conditions are met. (7) Amendments, renewals and terminations create new versions. |
| Alternative and exception workflows | A1 Cancellation before commencement; A2 Multi-unit commercial lease; A3 Month-to-month rolling agreement; Rent below base price beyond the user’s discount limit: higher approval; Deposit not received by activation date: activation blocked unless waived by authorised approver |
| Validation rules | End date ≥ start date for fixed-term; no end date for month-to-month; Units available for the whole period; Rent > 0 unless rent-free period defined; Due day 1–31 (adjusted to month-end); Required fields per agreement type |
| Business rules | BR-AGR-001, BR-AGR-002, BR-AGR-003, BR-AGR-004, BR-AGR-005, BR-AGR-006, BR-SEC-003 |
| Expected results | Every rental relationship is governed by an approved agreement version; executed versions are immutable. |
| Workflows | WF-03, WF-12, WF-13, WF-14 |
| Database entities | rental_agreements, agreement_versions, agreement_units, agreement_tenants, agreement_amendments, agreement_documents, approval_requests |
| API groups | /api/v1/agreements, /api/v1/agreements/{agreement_id}/submit, /approve, /activate, /amend, /renew, /terminate, /cancel |
| Screens | PG-10, PG-11 |
| Acceptance criteria | Section 26.2.6: AT-AGR-01, AT-AGR-02, AT-AGR-03, AT-AGR-04 |

Agreement types and required fields.


| Type | Required fields (in addition to tenant, units, rent, currency) | Typical frequency |
|---|---|---|
| Fixed-term lease (residential) | Start and end date, deposit, due day, notice period, renewal terms | Monthly |
| Month-to-month rental | Start date, notice period, due day, deposit | Monthly (rolling) |
| Short-term rental | Start and end date-time, daily/weekly rate, deposit or pre-payment | Daily/weekly, often paid in advance |
| Commercial lease | Start and end date, escalation terms, service and common-area charges, tax treatment (verified), fit-out/rent-free periods, guarantor | Monthly or quarterly |
| Vehicle or equipment rental | Start/end date-time, asset condition, usage limits (km/hours), insurance responsibility, deposit | Daily/weekly/monthly |

Statuses and transitions.


| Status | Meaning | Next statuses | Business effect |
|---|---|---|---|
| Draft | Being prepared | Pending Approval, Cancelled | No unit hold (optional tentative hold, D-05) |
| Pending Approval | Submitted | Approved, Draft (returned), Cancelled | Units Reserved |
| Approved | Terms approved | Awaiting Signature, Cancelled | Units Reserved |
| Awaiting Signature | Document sent | Scheduled, Active, Cancelled | Units Reserved |
| Scheduled | Signed; start date in future | Active, Cancelled (before commencement) | Units Reserved; deposit and advance may be invoiced |
| Active | In force | Expiring (system flag), Renewed, Terminated, Expired | Billing schedule runs; units Occupied after move-in |
| Expiring | Active and within the configured alert window (e.g., 60 days) — an indicator, not a legal status | Renewed, Terminated, Expired, Active (if extended) | Alerts |
| Renewed | Superseded by a renewal agreement version | — (history) | Billing continues under renewal |
| Terminated | Ended early by approved termination | — | Final billing and settlement |
| Expired | Reached end date without renewal, after move-out or confirmation | — | Final billing and settlement |
| Cancelled | Withdrawn before commencement | — | Units released; any deposit handled per policy |

The system never terminates or expires an agreement automatically only because a reminder date passed (BR-AGR-006); at end date it flags the agreement for confirmation (hold-over handling, D-07).

Functional requirements — AGR


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-AGR-001 | Draft agreement | The system shall create a draft agreement with type, primary tenant, co-tenants, guarantors, units, dates and all commercial terms. | RENTOFF | Must / C | BR-AGR-001 | AT-AGR-101 |
| FR-AGR-002 | Agreement numbering | The system shall assign unique agreement numbers at approval from a configured sequence. | System | Must / C | BR-BILL-006 | AT-AGR-102 |
| FR-AGR-003 | Multiple units and tenants | The system shall allow one agreement to cover several units, each with its own rent and dates within the agreement period, and several tenants with roles. | RENTOFF | Must / C | BR-AGR-003 | AT-AGR-04 |
| FR-AGR-004 | Commercial terms | The system shall record rent amount, frequency, deposit requirement, advance rent, due day, grace period, late-payment rule, utility arrangements, maintenance responsibilities, renewal conditions, escalation terms and notice period. | RENTOFF | Must / C | BR-PRC-002 | AT-AGR-103 |
| FR-AGR-005 | Availability validation | The system shall validate that all units are available for the agreement period before submission and again at approval. | System | Must / C | BR-AGR-002 | AT-AGR-104 |
| FR-AGR-006 | Approval workflow | The system shall route agreements to approvers by rules (discount vs base price, deposit waiver, rent-free period, term length) and record decisions. | PROPMGR | Must / C | BR-SEC-003 | AT-AGR-105 |
| FR-AGR-007 | Agreement document generation | The system shall generate the agreement from a versioned template in English, Khmer or bilingual form. | RENTOFF | Must / C | — | AT-AGR-106 |
| FR-AGR-008 | Signing and acknowledgement | The system shall record signature by upload of the signed copy or electronic acknowledgement with date and signatory; electronic signature validity to be confirmed (V-08). | RENTOFF | Must / C | — | AT-AGR-107 |
| FR-AGR-009 | Activation | The system shall activate agreements on the start date when signature and required deposit/advance conditions are met (or waived with approval), and generate the billing schedule. | System | Must / C | BR-AGR-004 | AT-AGR-03 |
| FR-AGR-010 | Status control | The system shall change agreement status only through action endpoints that validate allowed transitions. | System | Must / C | BR-AGR-005 | AT-AGR-02 |
| FR-AGR-011 | Executed versions preserved | The system shall store each executed agreement version (terms and document) immutably; amendments create new versions. | System | Must / C | BR-AGR-001 | AT-AGR-01 |
| FR-AGR-012 | Amendment workflow | The system shall change rent, duration, deposit, units or other terms of an active agreement only through an approved amendment with effective date and reason. | RENTOFF | Must / C | BR-AGR-001, BR-PRC-001 | AT-AGR-01 |
| FR-AGR-013 | Cancellation before commencement | The system shall cancel agreements before commencement with reason and approval, releasing units and handling received amounts per policy. | PROPMGR | Must / C | BR-DEP-004 | AT-AGR-108 |
| FR-AGR-014 | Contract history | The system shall show the full history of versions, amendments, renewals, approvals and documents. | All | Must / C | — | AT-AGR-109 |
| FR-AGR-015 | End-of-term handling | The system shall flag agreements reaching their end date for renewal, extension, month-to-month conversion or move-out, without automatic termination. | System | Must / C | BR-AGR-006 | AT-AGR-110 |


## 6.7 Module PRC: Rental Pricing and Recurring Charges


| Element | Description |
|---|---|
| Module ID and name | PRC — Rental Pricing and Recurring Charges |
| Business purpose | Define versioned rental schedules and recurring charges (rent, service, parking, common area, internet, other fees) with increases, promotions, rent-free periods, discounts and proration, from which invoices are generated. |
| Actors and user roles | RENTOFF (prepare); PROPMGR, GM (approve); ACCT (review); System (schedule generation) |
| Priority | Must Have |
| Business objectives | BO-04 |
| Preconditions | Agreement approved; charge codes and proration defaults configured. |
| Main workflow | (1) Agreement approval creates schedule version 1 with charge lines (code, amount, frequency, start, end, proration method, tax code). (2) System computes billing periods and due dates. (3) Escalations, promotions and rent-free periods are applied as dated schedule lines. (4) Amendments create a new schedule version effective from a date. (5) Invoice generation reads the schedule version effective for each billing period. |
| Alternative and exception workflows | A1 Variable rent entered per period (e.g., turnover-based) with approval; A2 Retroactive amendment creating adjustment lines in the next invoice; Amendment affecting issued invoices: adjustment proposal (credit note or additional charge) instead of rewriting |
| Validation rules | No overlapping lines for the same charge and unit; Proration method defined; Discount within user limit; Effective date not before last issued invoice period unless retroactive flag and approval |
| Business rules | BR-PRC-001, BR-PRC-002, BR-PRC-003, BR-PRC-004, BR-BILL-002 |
| Expected results | Each invoice line can be traced to a schedule version and charge line. |
| Workflows | WF-05, WF-12 |
| Database entities | rental_schedules, rental_schedule_versions, schedule_charge_lines, charge_codes |
| API groups | /api/v1/rental-schedules, /api/v1/agreements/{agreement_id}/schedule |
| Screens | PG-11 |
| Acceptance criteria | Section 26.2.7: AT-PRC-01, AT-PRC-02, AT-PRC-03 |

Detailed billing logic, proration formulas, month-end and leap-year rules and worked examples are in Section 10.

Functional requirements — PRC


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-PRC-001 | Billing frequencies | The system shall support daily, weekly, monthly, quarterly, annual and custom contractual periods (custom only with approval). | RENTOFF | Must / C | — | AT-PRC-101 |
| FR-PRC-002 | Fixed rent | The system shall define fixed rent per unit and period with currency. | RENTOFF | Must / C | — | AT-PRC-102 |
| FR-PRC-003 | Variable rent | The system shall support variable rent entered per period (e.g., based on turnover or usage) with approval before invoicing. | ACCT | Could / C | BR-SEC-003 | AT-PRC-103 |
| FR-PRC-004 | Rent increases and escalation | The system shall apply scheduled increases (fixed amount, percentage, or new amount) on defined dates as new schedule lines. | RENTOFF | Must / C | BR-PRC-001 | AT-PRC-01 |
| FR-PRC-005 | Promotions, discounts and rent-free periods | The system shall define promotional rates, discounts and rent-free periods with start and end dates, within approval limits. | RENTOFF | Must / C | BR-SEC-003 | AT-PRC-104 |
| FR-PRC-006 | Proration | The system shall prorate charges for partial periods using the configured method (actual days in month by default; 30-day basis as alternative). | System | Must / C | BR-PRC-002 | AT-PRC-105 |
| FR-PRC-007 | Additional recurring charges | The system shall support service, parking, common-area, internet and other configured recurring charges per unit or agreement. | RENTOFF | Must / C | — | AT-PRC-106 |
| FR-PRC-008 | Due dates and month-end | The system shall calculate due dates from the due day, using the last day of the month when the due day does not exist in that month. | System | Must / C | BR-PRC-003 | AT-PRC-02 |
| FR-PRC-009 | Versioned schedules | The system shall version schedules; each version has effective dates, reason and approver, and earlier versions remain readable. | System | Must / C | BR-PRC-001 | AT-PRC-107 |
| FR-PRC-010 | No silent rewriting of issued invoices | The system shall not change issued invoices when schedules change; differences for issued periods are proposed as credit notes or additional invoice lines. | System | Must / C | BR-BILL-002 | AT-PRC-03 |
| FR-PRC-011 | Retroactive adjustments | The system shall calculate the difference for issued periods when an amendment is retroactive and propose adjustment documents for approval. | ACCT | Must / C | BR-PRC-004 | AT-PRC-03 |
| FR-PRC-012 | Schedule preview | The system shall preview the next 12 billing periods with amounts and due dates before approval. | RENTOFF | Should / P | — | AT-PRC-108 |


## 6.8 Module BILL: Invoicing and Billing


| Element | Description |
|---|---|
| Module ID and name | BILL — Invoicing and Billing |
| Business purpose | Generate, issue, correct and track invoices for rent, utilities, services, deposits and advance rent, with duplicate prevention and controlled corrections. |
| Actors and user roles | ACCT, RENTOFF (prepare, issue); PROPMGR, GM (approve credit notes and cancellations by limit); System (batch generation, overdue status) |
| Priority | Must Have |
| Business objectives | BO-06, BO-08 |
| Preconditions | Agreements active or scheduled with schedule versions; numbering and tax codes configured. |
| Main workflow | (1) Accountant selects billing period and scope and runs a preview. (2) System lists proposed invoices, warnings and exclusions (already invoiced, suspended, missing data). (3) User confirms; invoices created as Draft or Issued per setting. (4) Issued invoices receive numbers, are posted to accounting and become due on the due date. (5) Invoices become Overdue after due date plus grace period. |
| Alternative and exception workflows | A1 Manual invoice (one-off charges); A2 Deposit request and advance rent invoices; A3 Credit note after issue; A4 Cancellation of an issued, unpaid, unposted-period invoice under controlled conditions; Duplicate period detected: line excluded and listed; Invoice already paid or in a closed period: corrections only by credit note or adjustment invoice |
| Validation rules | One recurring invoice line per agreement, unit, charge code and billing period; Totals calculated by the backend; Issue date within an open accounting period |
| Business rules | BR-BILL-001, BR-BILL-002, BR-BILL-003, BR-BILL-004, BR-BILL-005, BR-BILL-006, BR-BILL-007, BR-BILL-008 |
| Expected results | Each billing period is invoiced exactly once per agreement and charge; corrections are traceable documents. |
| Workflows | WF-05, WF-08 |
| Database entities | invoices, invoice_lines, credit_notes, credit_note_lines, billing_runs, document_sequences |
| API groups | /api/v1/invoices, /api/v1/billing-runs, /api/v1/invoices/{invoice_id}/issue, /cancel, /api/v1/credit-notes |
| Screens | PG-12, PG-13, PG-14 |
| Acceptance criteria | Section 26.2.8: AT-BILL-01, AT-BILL-02, AT-BILL-03, AT-BILL-04 |

Invoice statuses. Draft → Issued → Partially Paid → Paid; Issued/Partially Paid → Overdue (system, after due date + grace); Issued (unpaid) → Cancelled (controlled: approval, before accounting period close, reason; cancellation posts a reversing journal); Issued/Partially Paid/Paid → Credited (fully offset by credit notes). Overdue is a derived condition shown as status when outstanding > 0 and today > due date + grace.

Corrections after payment or posting. Invoices are never edited after issue. Over-billing → credit note (linked, approved within limit), which reduces the outstanding amount or, if already paid, creates tenant credit available for allocation or refund. Under-billing → additional invoice referencing the original. Cancellation is allowed only for issued invoices with no payment allocation and in an open period; otherwise credit note.

Functional requirements — BILL


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-BILL-001 | Recurring invoice generation | The system shall generate invoices for a billing period from schedule versions of active agreements, grouped per agreement (configurable: per tenant). | ACCT | Must / C | BR-BILL-001 | AT-BILL-01 |
| FR-BILL-002 | Batch preview and validation | The system shall preview batch generation showing invoices, totals, warnings and exclusions before creation, and create nothing until confirmed. | ACCT | Must / C | BR-BILL-001 | AT-BILL-02 |
| FR-BILL-003 | Duplicate prevention | The system shall prevent more than one recurring line per agreement, unit, charge code and billing period, using a database unique constraint and idempotent billing runs. | System | Must / C | BR-BILL-001 | AT-BILL-01 |
| FR-BILL-004 | Manual invoices | The system shall create manual invoices for one-off charges with charge codes, quantities, prices, discounts and tax codes. | ACCT | Must / C | BR-BILL-004 | AT-BILL-101 |
| FR-BILL-005 | Invoice types | The system shall support rent, utility, service charge, deposit request, advance rent, late fee and other invoice types. | ACCT | Must / C | — | AT-BILL-102 |
| FR-BILL-006 | Invoice content | The system shall include invoice number, tenant, agreement, property and unit, billing period, issue and due dates, line items with basis and quantity, unit price, discounts, configured taxes, total, amount paid, outstanding and status. | System | Must / C | BR-BILL-008 | AT-BILL-103 |
| FR-BILL-007 | Invoice numbering on issue | The system shall assign invoice numbers at issue from a gap-controlled sequence under lock. | System | Must / C | BR-BILL-006 | AT-BILL-104 |
| FR-BILL-008 | Backend calculation | The system shall calculate line amounts, discounts, taxes, rounding and totals in the backend with decimal arithmetic. | System | Must / C | BR-BILL-004 | AT-BILL-105 |
| FR-BILL-009 | Credit notes | The system shall issue credit notes referencing an invoice and lines, with reason and approval within limits. | ACCT | Must / C | BR-BILL-002, BR-SEC-003 | AT-BILL-03 |
| FR-BILL-010 | Controlled cancellation | The system shall cancel only issued, unallocated invoices in an open accounting period, with reason and approval, posting a reversing entry. | ACCT | Must / C | BR-BILL-003 | AT-BILL-04 |
| FR-BILL-011 | Overdue status and late fees | The system shall mark invoices overdue after due date plus grace and, where the agreement defines a late-fee rule, propose late-fee invoices for review (no automatic issue unless configured). | System | Must / C | BR-BILL-007 | AT-BILL-106 |
| FR-BILL-012 | Invoice printing | The system shall print invoices as PDF in English, Khmer or bilingual form, with copies marked on reprint. | All | Must / C | — | AT-BILL-107 |
| FR-BILL-013 | Invoice history | The system shall show invoice history including issue, payments, credit notes, reminders and status changes. | All | Must / C | BR-AUD-001 | AT-BILL-108 |
| FR-BILL-014 | Outstanding balance tracking | The system shall maintain invoice outstanding = total − allocated payments − credit notes, and tenant balances as the sum of outstanding invoices less unallocated credit. | System | Must / C | BR-PAY-003 | AT-BILL-109 |
| FR-BILL-015 | Accounting posting on issue | The system shall post a balanced journal entry when an invoice is issued, in the same transaction. | System | Must / C | BR-ACC-001 | AT-BILL-110 |


## 6.9 Module PAY: Payment Collection and Receipts


| Element | Description |
|---|---|
| Module ID and name | PAY — Payment Collection and Receipts |
| Business purpose | Record payments by method and currency, allocate them to invoices, issue receipts, handle advance, unallocated and overpayments, refunds and reversals, and reconcile daily collections. |
| Actors and user roles | CASHIER (record, receipts); ACCT (allocate, reconcile, reverse with approval); PROPMGR, GM (approve reversals and refunds by limit) |
| Priority | Must Have |
| Business objectives | BO-07, BO-08 |
| Preconditions | Tenant exists; payment methods and cash drawers configured; cashier session open for cash. |
| Main workflow | (1) Cashier selects tenant and sees outstanding invoices. (2) Enters amount, currency, method, date and reference. (3) System proposes allocation by configured order; cashier may adjust. (4) Payment saved with idempotency key; receipt number assigned; journal posted. (5) Receipt printed or sent. (6) End of day: cashier closes session and reconciliation is reviewed. |
| Alternative and exception workflows | A1 Partial payment; A2 One payment for several invoices; several payments for one invoice; A3 Advance or unallocated payment held as tenant credit; A4 Bank transfer recorded from bank statement; A5 Card or electronic payment if integrated (confirmation required); Repeated submission with same idempotency key: original result returned; Electronic payment not confirmed: payment Pending, no receipt |
| Validation rules | Amount > 0; Allocation total ≤ payment amount (converted); Allocation per invoice ≤ invoice outstanding; Bank reference unique per bank account (warning if repeated); Currency conversion uses stored rate |
| Business rules | BR-PAY-001, BR-PAY-002, BR-PAY-003, BR-PAY-004, BR-PAY-005, BR-PAY-006, BR-PAY-007, BR-PAY-008 |
| Expected results | Every payment is recorded once, fully explained by allocations or credit, receipted, posted and reconcilable. |
| Workflows | WF-06, WF-07, WF-18 |
| Database entities | payments, payment_allocations, receipts, cashier_sessions, refunds, tenant_credits |
| API groups | /api/v1/payments, /api/v1/payments/{payment_id}/allocate, /api/v1/payments/{payment_id}/reverse, /api/v1/refunds, /api/v1/cashier-sessions |
| Screens | PG-15, PG-16, PG-31 |
| Acceptance criteria | Section 26.2.9: AT-PAY-01, AT-PAY-02, AT-PAY-03, AT-PAY-04 |

Allocation logic, worked examples and reversal rules are detailed in Section 10.6 to 10.9.

Functional requirements — PAY


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-PAY-001 | Record payment | The system shall record payments with payment number, tenant, date, amount, currency, method, bank or transaction reference, cashier, branch and notes. | CASHIER | Must / C | BR-PAY-001 | AT-PAY-101 |
| FR-PAY-002 | Payment methods | The system shall support cash, bank transfer, card (if integrated), approved electronic payment services and other configured methods; external payments are completed only on confirmation. | CASHIER | Must / C | BR-PAY-008 | AT-PAY-102 |
| FR-PAY-003 | Partial and full payment | The system shall accept partial and full payments and update invoice status accordingly. | CASHIER | Must / C | BR-PAY-003 | AT-PAY-01 |
| FR-PAY-004 | Payment allocation | The system shall allocate a payment across one or more invoices and an invoice across several payments, storing each allocation amount. | CASHIER | Must / C | BR-PAY-002 | AT-PAY-02 |
| FR-PAY-005 | Configurable allocation order | The system shall propose allocation by configured order (default: oldest due date first; within an invoice, fees and penalties, then utilities, then rent — configurable) and allow authorised manual allocation. | System | Must / C | BR-PAY-002 | AT-PAY-02 |
| FR-PAY-006 | Advance and unallocated payments | The system shall hold unallocated amounts as tenant credit (liability) and allow later allocation to invoices. | ACCT | Must / C | BR-PAY-004 | AT-PAY-103 |
| FR-PAY-007 | Overpayment handling | The system shall treat overpayments as tenant credit, to be allocated to future invoices or refunded after approval. | ACCT | Must / C | BR-PAY-004 | AT-PAY-104 |
| FR-PAY-008 | Duplicate submission prevention | The system shall require an idempotency key for payment creation and return the original result on repeated requests; it shall warn on a repeated bank reference. | System | Must / C | BR-PAY-005 | AT-PAY-03 |
| FR-PAY-009 | Receipts | The system shall issue a receipt with a unique number for each completed payment and print it in English, Khmer or bilingual form; reprints are marked as copies. | CASHIER | Must / C | BR-BILL-006 | AT-PAY-01 |
| FR-PAY-010 | Payment reversal | The system shall reverse payments (e.g., bounced transfer, recording error) only through an approved reversal that keeps the original payment, removes allocations, reopens invoices and posts a reversing journal. | ACCT | Must / C | BR-PAY-006, BR-SEC-003 | AT-PAY-04 |
| FR-PAY-011 | No deletion of finalized payments | The system shall not delete completed payments or receipts. | System | Must / C | BR-PAY-006 | AT-PAY-04 |
| FR-PAY-012 | Refund request | The system shall create refund requests for tenant credit or overpayment, requiring approval within limits and recording payout method and reference. | ACCT | Must / C | BR-SEC-003 | AT-PAY-105 |
| FR-PAY-013 | Currency handling | The system shall accept payments in USD or KHR, convert at the stored rate to invoice currency, and record conversion rounding differences. | System | Must / C | BR-PAY-007 | AT-PAY-106 |
| FR-PAY-014 | Cashier sessions and daily reconciliation | The system shall track cashier sessions with opening float, cash received by currency, expected and counted cash, variance and manager review. | CASHIER | Must / C | BR-PAY-009 | AT-PAY-107 |
| FR-PAY-015 | Payment posting | The system shall post a balanced journal for each payment, allocation change and reversal in the same transaction. | System | Must / C | BR-ACC-001 | AT-PAY-04 |


## 6.10 Module DEP: Security Deposit and Advance Rent


| Element | Description |
|---|---|
| Module ID and name | DEP — Security Deposit and Advance Rent |
| Business purpose | Manage deposits and advance rent as liabilities separate from rental income, with documented, approved deductions and refunds and settlement statements. |
| Actors and user roles | CASHIER (receive); ACCT (manage, reconcile); PROPMGR (propose deductions); GM, OWNER (approve by limit) |
| Priority | Must Have |
| Business objectives | BO-05 |
| Preconditions | Agreement with deposit requirement; deposit and advance rent liability accounts configured. |
| Main workflow | (1) Deposit request invoice issued from agreement. (2) Payment allocated to deposit request creates deposit receipt transaction (liability increases). (3) Deposit held per tenant, agreement and currency. (4) At move-out, deductions proposed with evidence. (5) Deductions approved; settlement statement produced. (6) Refund approved and paid; deposit closed. |
| Alternative and exception workflows | A1 Renewal: deposit carried to the renewal agreement; A2 Transfer to another unit or new agreement; A3 Top-up when rent increases (if agreement requires); A4 Partial refund approval; Unpaid rent at move-out: deduction applied to invoices only after approval; Dispute: settlement held with status Disputed |
| Validation rules | Deduction total ≤ deposit balance (excess becomes a receivable invoice); Each deduction has category, amount, reason and evidence; Refund amount = balance − approved deductions |
| Business rules | BR-DEP-001, BR-DEP-002, BR-DEP-003, BR-DEP-004, BR-DEP-005, BR-ACC-002 |
| Expected results | Deposit balances always equal the sum of deposit transactions and reconcile to the liability account. |
| Workflows | WF-15, WF-16, WF-20 |
| Database entities | security_deposits, deposit_transactions, deposit_deductions, deposit_refunds, advance_rent_balances |
| API groups | /api/v1/deposits, /api/v1/deposits/{deposit_id}/deductions, /settlement, /refund, /transfer |
| Screens | PG-17 |
| Acceptance criteria | Section 26.2.10: AT-DEP-01, AT-DEP-02, AT-DEP-03 |

Scenario handling and accounting treatment are detailed in Section 11.

Functional requirements — DEP


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-DEP-001 | Deposit requirement | The system shall record the deposit requirement (amount, currency, due date) from the agreement and issue a deposit request. | RENTOFF | Must / C | BR-DEP-001 | AT-DEP-101 |
| FR-DEP-002 | Deposit receipt | The system shall record deposit receipts as deposit transactions and post them to the deposit liability account, not to income. | CASHIER | Must / C | BR-DEP-001, BR-ACC-002 | AT-DEP-01 |
| FR-DEP-003 | Deposit balance | The system shall calculate deposit balance per tenant, agreement and currency as the sum of transactions (receipts, top-ups, transfers, deductions, refunds). | System | Must / C | BR-DEP-002 | AT-DEP-01 |
| FR-DEP-004 | Deduction proposals | The system shall record proposed deductions (damage, outstanding rent, utilities, cleaning, other authorised) with amount, reason, evidence and link to inspection or invoice. | PROPMGR | Must / C | BR-DEP-003 | AT-DEP-02 |
| FR-DEP-005 | Deduction and refund approval | The system shall require approval within limits for all deductions and refunds, including partial approvals, with documented reasons. | GM | Must / C | BR-DEP-003, BR-SEC-003 | AT-DEP-02, AT-DEP-03 |
| FR-DEP-006 | Settlement statement | The system shall generate a deposit settlement statement (EN/KM) showing deposit received, deductions with reasons, applied invoices, refund due or amount owed by tenant. | ACCT | Must / C | — | AT-DEP-03 |
| FR-DEP-007 | Refund processing | The system shall record refund payment method, date, reference and payer, and post the refund journal. | ACCT | Must / C | BR-ACC-002 | AT-DEP-102 |
| FR-DEP-008 | Renewal and transfer | The system shall carry a deposit to a renewal agreement or transfer it to another agreement for the same tenant with approval, recording paired transactions. | ACCT | Must / C | BR-DEP-004 | AT-DEP-103 |
| FR-DEP-009 | Advance rent | The system shall hold advance rent as a liability and apply it to invoices of the periods it covers, recognising revenue only for those periods. | System | Must / C | BR-DEP-005 | AT-DEP-104 |
| FR-DEP-010 | Deposit history and reconciliation | The system shall show deposit history and reconcile total deposit balances to the liability account balance. | ACCT | Must / C | BR-ACC-003 | AT-DEP-105 |
| FR-DEP-011 | Excess deductions | The system shall create a receivable invoice when approved deductions exceed the deposit balance. | ACCT | Should / P | — | AT-DEP-106 |


## 6.11 Module UTIL: Utility Billing


| Element | Description |
|---|---|
| Module ID and name | UTIL — Utility Billing |
| Business purpose | Bill electricity, water, internet, gas, waste and shared services by meter reading, fixed charge or shared-cost allocation, with configurable rates and controlled corrections. |
| Actors and user roles | PROPMGR, INSPECT (readings); ACCT (rates, billing); GM (approve corrections, rate changes) |
| Priority | Must Have |
| Business objectives | BO-09 |
| Preconditions | Utility types, meters and rates configured; agreements define utility arrangements. |
| Main workflow | (1) Readings captured for each meter for the period (with photo evidence where required). (2) System validates readings and calculates consumption. (3) Rates applied (flat, tiered, fixed) to produce utility charges. (4) Shared costs allocated by the configured method. (5) Utility lines added to invoices (combined or separate utility invoices). (6) Payments tracked as for other invoices. |
| Alternative and exception workflows | A1 Meter replacement with closing and opening readings; A2 Estimated reading when meter inaccessible (flagged, approval); A3 Correction of a billed reading via credit note or adjustment; Lower reading: rejected with option to start correction or replacement workflow; Rate not active for the period: billing blocked |
| Validation rules | Current reading ≥ previous reading unless replacement or rollover workflow; Reading date within the period and after previous reading date; Consumption above configured threshold (e.g., 3× average) flagged for review |
| Business rules | BR-UTIL-001, BR-UTIL-002, BR-UTIL-003, BR-UTIL-004, BR-BILL-001 |
| Expected results | Utility charges are reproducible from readings, rates and allocation methods. |
| Workflows | WF-09, WF-10 |
| Database entities | utility_types, utility_meters, meter_readings, utility_rates, utility_rate_tiers, shared_cost_pools, shared_cost_allocations, utility_bills, utility_bill_lines |
| API groups | /api/v1/utilities, /api/v1/meter-readings, /api/v1/utility-rates, /api/v1/shared-costs |
| Screens | PG-18, PG-19 |
| Acceptance criteria | Section 26.2.11: AT-UTIL-01, AT-UTIL-02, AT-UTIL-03 |

Rate structures, shared allocation methods, rounding and worked examples are in Section 12.

Functional requirements — UTIL


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-UTIL-001 | Utility types | The system shall configure utilities (electricity, water, internet, gas, waste, shared services, other) with unit of measure and billing method. | ACCT | Must / C | — | AT-UTIL-101 |
| FR-UTIL-002 | Meters | The system shall register meters with identifier, utility, unit or common area, multiplier, installation date and status. | PROPMGR | Must / C | — | AT-UTIL-102 |
| FR-UTIL-003 | Meter readings | The system shall record previous reading, current reading, reading date, consumption, reader and evidence photo. | INSPECT | Must / C | BR-UTIL-001 | AT-UTIL-02 |
| FR-UTIL-004 | Reading validation | The system shall reject readings lower than the previous reading except through the correction, replacement or rollover workflow, and flag abnormal consumption. | System | Must / C | BR-UTIL-001 | AT-UTIL-01 |
| FR-UTIL-005 | Meter replacement and correction | The system shall record meter replacement (closing reading of old meter, opening reading of new meter) and reading corrections with approval and history. | PROPMGR | Must / C | BR-UTIL-002 | AT-UTIL-103 |
| FR-UTIL-006 | Configurable rates | The system shall configure rates per utility and property: flat per unit, tiered, fixed monthly, with effective dates and source reference; no tariff is assumed to be legally prescribed. | ACCT | Must / C | BR-UTIL-004 | AT-UTIL-104 |
| FR-UTIL-007 | Meter-based charges | The system shall calculate charges = consumption × rate (or tier sum) with rounding per currency. | System | Must / C | BR-UTIL-003 | AT-UTIL-02 |
| FR-UTIL-008 | Fixed charges | The system shall apply fixed utility charges per unit or agreement. | System | Must / C | — | AT-UTIL-105 |
| FR-UTIL-009 | Shared-cost allocation | The system shall allocate shared costs by unit count, occupancy, floor area, recorded consumption or another documented method, assigning rounding differences by the documented rule. | ACCT | Must / C | BR-UTIL-003 | AT-UTIL-03 |
| FR-UTIL-010 | Utility invoicing | The system shall add utility charges to invoices (or separate utility invoices) without duplicating a meter period. | ACCT | Must / C | BR-BILL-001 | AT-UTIL-106 |
| FR-UTIL-011 | Utility payment tracking | The system shall track utility invoice payments and outstanding utility balances. | ACCT | Must / C | — | AT-UTIL-107 |
| FR-UTIL-012 | Reading import | The system shall import readings from CSV/XLSX (e.g., from a mobile form) with validation. | INSPECT | Should / P | — | AT-UTIL-108 |


## 6.12 Module MNT: Maintenance Management


| Element | Description |
|---|---|
| Module ID and name | MNT — Maintenance Management |
| Business purpose | Manage maintenance requests and work orders from submission to verification, with responsibility, approvals, costs, vendors and preventive schedules linked to properties, units and accounting. |
| Actors and user roles | Tenant or staff (request); PROPMGR (review, approve within limit); MAINT (execute); GM (approve above limit); ACCT (costs) |
| Priority | Should Have |
| Business objectives | BO-10 |
| Preconditions | Issue categories, priorities and contractors configured. |
| Main workflow | (1) Request submitted with category, priority, unit, description and photos. (2) Property Manager reviews and decides responsibility (tenant, landlord, shared, emergency). (3) Approval of estimated cost within limits. (4) Work order assigned to staff or contractor. (5) Work performed; materials and actual cost recorded. (6) Completed; inspection verifies; tenant notified. (7) Costs posted as expense or charged to tenant. |
| Alternative and exception workflows | A1 Emergency maintenance: work may start before approval, approval recorded within 24 h; A2 Tenant-responsibility repair charged to tenant via invoice or deposit deduction; A3 Preventive maintenance generated from schedules; Rejected request with reason; Awaiting parts with expected date |
| Validation rules | Approver within limit and not the requester; Actual cost above estimate by configured % requires re-approval |
| Business rules | BR-MNT-001, BR-MNT-002, BR-SEC-003 |
| Expected results | Every maintenance cost is approved, linked to a property/unit and accounted for. |
| Workflows | WF-11 |
| Database entities | maintenance_requests, work_orders, work_order_materials, contractors, maintenance_schedules, maintenance_expenses |
| API groups | /api/v1/maintenance/requests, /api/v1/maintenance/work-orders, /api/v1/contractors |
| Screens | PG-20, PG-21 |
| Acceptance criteria | Section 26.2.12: AT-MNT-01, AT-MNT-02 |

Statuses: Submitted → Under Review → Approved / Rejected → Assigned → In Progress ↔ Awaiting Parts → Completed → Verified; Cancelled from Submitted, Under Review, Approved or Assigned.

Functional requirements — MNT


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-MNT-001 | Maintenance requests | The system shall record requests with category, priority, property, unit, requesting tenant or staff, description and photos. | PROPMGR | Must / C | — | AT-MNT-101 |
| FR-MNT-002 | Responsibility classification | The system shall classify responsibility as tenant, landlord, shared or emergency, based on agreement terms and reviewer decision. | PROPMGR | Must / C | BR-MNT-002 | AT-MNT-02 |
| FR-MNT-003 | Approval of costs | The system shall require approval of estimated costs within limits and re-approval when actual cost exceeds the estimate by more than the configured percentage (default 10 %). | PROPMGR | Must / C | BR-MNT-001 | AT-MNT-01 |
| FR-MNT-004 | Work orders and assignment | The system shall create work orders assigned to staff or contractors with due dates. | PROPMGR | Must / C | — | AT-MNT-102 |
| FR-MNT-005 | Contractors | The system shall maintain contractors with services, contact and payment details. | PROPMGR | Should / C | — | AT-MNT-103 |
| FR-MNT-006 | Status tracking | The system shall track request and work order status through defined transitions with history. | MAINT | Must / C | — | AT-MNT-104 |
| FR-MNT-007 | Materials and actual costs | The system shall record materials used and actual costs with vendor invoices. | MAINT | Should / C | — | AT-MNT-105 |
| FR-MNT-008 | Completion and verification | The system shall record completion and require verification inspection before closing. | INSPECT | Should / C | — | AT-MNT-106 |
| FR-MNT-009 | Tenant notification | The system shall notify the tenant of status changes and visit schedules. | System | Should / C | — | AT-MNT-107 |
| FR-MNT-010 | Cost linkage | The system shall link costs to property, unit, expense category and accounting entries, or create tenant charges for tenant-responsibility work. | ACCT | Must / C | BR-MNT-002 | AT-MNT-02 |
| FR-MNT-011 | Preventive maintenance | The system shall generate work orders from preventive schedules for properties and equipment. | System | Could / C | — | AT-MNT-108 |
| FR-MNT-012 | Maintenance history | The system shall show maintenance history by property, unit and asset. | All | Should / C | — | AT-MNT-109 |


## 6.13 Module INS: Move-In, Move-Out and Inspection


| Element | Description |
|---|---|
| Module ID and name | INS — Move-In, Move-Out and Inspection |
| Business purpose | Control handover at move-in and move-out with checklists, meter readings, condition records, photographs, key records and acknowledgement, and drive final settlement. |
| Actors and user roles | INSPECT, PROPMGR (inspect); RENTOFF (coordinate); tenant (acknowledge); ACCT (settlement) |
| Priority | Must Have |
| Business objectives | BO-03, BO-05 |
| Preconditions | Agreement Scheduled/Active (move-in) or ending (move-out); checklist templates per unit type. |
| Main workflow | (1) Move-in: confirm agreement and deposit/advance conditions; record opening meter readings, key handover, unit condition, inventory and photographs; tenant acknowledges; unit becomes Occupied. (2) Move-out: schedule inspection; record final readings, condition, damage, key return; calculate final utilities and outstanding rent; propose deposit deductions; generate final settlement; process refund; mark unit available after required checks. |
| Alternative and exception workflows | A1 Joint inspection refused by tenant (recorded, with witness); A2 Move-out before agreement end (early termination, Section 6.14); Unit cannot become Available until move-out checklist, key return and final readings are completed (BR-INS-001) |
| Validation rules | Required checklist items completed; Photos required for damaged items; Final readings ≥ previous readings |
| Business rules | BR-INS-001, BR-INS-002, BR-DEP-003 |
| Expected results | Each handover is documented and the final settlement is traceable to inspection evidence. |
| Workflows | WF-04, WF-15 |
| Database entities | inspections, inspection_items, inspection_photos, unit_inventory_items, key_handover_records, meter_readings |
| API groups | /api/v1/inspections, /api/v1/move-ins, /api/v1/move-outs |
| Screens | PG-22 |
| Acceptance criteria | Section 26.2.13: AT-INS-01, AT-INS-02 |

Functional requirements — INS


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-INS-001 | Move-in checklist | The system shall run a move-in checklist confirming agreement, deposit and advance rent conditions, opening meter readings, keys, unit condition, inventory and photographs. | INSPECT | Must / C | BR-AGR-004 | AT-INS-101 |
| FR-INS-002 | Tenant acknowledgement | The system shall record tenant acknowledgement of move-in and move-out records (signature capture or signed form upload). | INSPECT | Must / C | — | AT-INS-102 |
| FR-INS-003 | Key handover records | The system shall record keys, cards and remotes issued and returned with quantities and dates. | INSPECT | Must / C | — | AT-INS-103 |
| FR-INS-004 | Inspection scheduling | The system shall schedule inspections and notify tenant and inspector. | PROPMGR | Should / C | — | AT-INS-104 |
| FR-INS-005 | Condition and damage recording | The system shall record item condition (good, fair, damaged, missing) with notes and photos, comparing move-out against move-in. | INSPECT | Must / C | BR-INS-002 | AT-INS-105 |
| FR-INS-006 | Final readings and charges | The system shall record final meter readings and calculate final utility charges and prorated rent to the move-out date. | System | Must / C | BR-PRC-002 | AT-INS-02 |
| FR-INS-007 | Final settlement | The system shall generate a final settlement combining outstanding invoices, final charges, deposit balance and approved deductions. | ACCT | Must / C | BR-DEP-003 | AT-INS-02 |
| FR-INS-008 | Unit availability control | The system shall keep the unit unavailable for new tenancies until mandatory move-out steps are completed. | System | Must / C | BR-INS-001 | AT-INS-01 |
| FR-INS-009 | Preserved records | The system shall preserve inspection records and photographs as immutable after completion; corrections are added as notes. | System | Must / C | BR-INS-002 | AT-INS-106 |
| FR-INS-010 | Approval of damage deductions | The system shall require approval of damage deductions and final settlement by limits. | GM | Must / C | BR-SEC-003 | AT-INS-107 |


## 6.14 Module REN: Lease Renewal and Termination


| Element | Description |
|---|---|
| Module ID and name | REN — Lease Renewal and Termination |
| Business purpose | Manage renewals, extensions, amendments, early terminations, natural expiry and cancellations as distinct, approved processes that preserve the original agreement. |
| Actors and user roles | RENTOFF (prepare); PROPMGR, GM (approve); tenant; ACCT (final billing) |
| Priority | Must Have |
| Business objectives | BO-11 |
| Preconditions | Active agreement. |
| Main workflow | (1) System alerts upcoming expiries (e.g., 90, 60, 30 days). (2) Renewal offer prepared with rent adjustment proposal. (3) Renewal approved and new agreement version (or linked renewal agreement) generated and signed. (4) Or: termination notice recorded with dates and fees per contract. (5) Termination approved; final billing, inspection and deposit settlement. (6) Agreement closed. |
| Alternative and exception workflows | A1 Extension of end date without other changes (amendment); A2 Conversion to month-to-month; A3 Tenant moves to another unit (termination + new agreement or amendment of units, with deposit transfer); No automatic termination when reminder dates pass; Legal questions flagged for review (V-01, V-03) |
| Validation rules | Notice date and period per contract terms; New rent within approval limits; Termination date not before last invoiced period without credit handling |
| Business rules | BR-AGR-001, BR-AGR-006, BR-REN-001, BR-REN-002, BR-DEP-004 |
| Expected results | The full contract history remains available; renewals and terminations are approved and documented. |
| Workflows | WF-13, WF-14, WF-20 |
| Database entities | rental_agreements, agreement_versions, agreement_amendments, termination_requests, renewal_offers |
| API groups | /api/v1/agreements/{agreement_id}/renew, /terminate, /extend, /api/v1/renewal-offers |
| Screens | PG-11 |
| Acceptance criteria | Section 26.2.14: AT-REN-01, AT-REN-02, AT-REN-03 |

Definitions.


| Term | Meaning in the system | Record created |
|---|---|---|
| Renewal | New term after the current term ends, possibly with new rent and conditions | Renewal agreement version linked to the original (same agreement family, new term number) |
| Extension | Change of end date only within the same term | Amendment |
| Contract amendment | Change of any term during the agreement | Amendment with new version |
| Early termination | Ending before end date by notice or mutual agreement | Termination request and approval; status Terminated |
| Natural expiry | Reaching end date without renewal; closed after move-out confirmation | Status Expired |
| Cancellation before commencement | Withdrawal before start date | Status Cancelled |

Functional requirements — REN


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-REN-001 | Expiry alerts | The system shall alert configured intervals before expiry and list agreements due for renewal decision. | System | Must / C | — | AT-REN-101 |
| FR-REN-002 | Renewal offers and rent adjustment proposals | The system shall create renewal offers with proposed rent and terms, track tenant response and route for approval. | RENTOFF | Must / C | BR-REN-001 | AT-REN-102 |
| FR-REN-003 | Renewal generation | The system shall generate the renewal as a new linked term with its own schedule and document, keeping the original unchanged. | RENTOFF | Must / C | BR-AGR-001 | AT-REN-01 |
| FR-REN-004 | Extension | The system shall extend end dates through approved amendments. | RENTOFF | Must / C | BR-AGR-001 | AT-REN-103 |
| FR-REN-005 | Notice recording | The system shall record notices (party, date received, intended end date) and calculate notice compliance against contract terms. | RENTOFF | Must / C | BR-REN-002 | AT-REN-104 |
| FR-REN-006 | Early termination | The system shall process early termination requests with fees or penalties per contract (configurable, legal review flagged), approval, final billing and deposit settlement. | PROPMGR | Must / C | BR-REN-002 | AT-REN-02 |
| FR-REN-007 | Termination approval | The system shall require approval for termination and closure. | GM | Must / C | BR-SEC-003 | AT-REN-105 |
| FR-REN-008 | Final billing | The system shall generate final invoices or credit notes for the period up to the end date. | ACCT | Must / C | BR-BILL-002 | AT-REN-02 |
| FR-REN-009 | Agreement closure | The system shall close agreements after final settlement, move-out and deposit settlement are completed. | PROPMGR | Must / C | BR-INS-001 | AT-REN-106 |
| FR-REN-010 | Unit transfer | The system shall support moving a tenant to another unit by amendment or new agreement with deposit transfer. | RENTOFF | Should / C | BR-DEP-004 | AT-REN-107 |
| FR-REN-011 | No automatic termination | The system shall never terminate or expire an agreement automatically solely because a date passed; it flags and requests a decision (hold-over policy D-07). | System | Must / C | BR-AGR-006 | AT-REN-03 |


## 6.15 Module EXP: Property Expenses and Financial Management


| Element | Description |
|---|---|
| Module ID and name | EXP — Property Expenses and Financial Management |
| Business purpose | Record, approve and pay property expenses (operating, repairs, maintenance, management fees, insurance, cleaning, shared areas), manage budgets and provide property-level financial summaries on an accrual basis. |
| Actors and user roles | ACCT (record, pay); PROPMGR (request); GM, OWNER (approve by limit) |
| Priority | Should Have |
| Business objectives | BO-10, BO-14 |
| Preconditions | Expense categories, vendors and budgets configured; accounting periods open. |
| Main workflow | (1) Expense or vendor invoice entered with category, vendor, property/building/unit, period, amount and documents. (2) Approval by limit. (3) Posted to accounting (accrued payable). (4) Payment recorded and posted. (5) Budget vs actual reported by property and category. |
| Alternative and exception workflows | A1 Capital improvement classified for capitalisation (if configured); A2 Shared-area cost allocated across properties or units; Duplicate vendor invoice number: rejected; Over budget: warning or approval escalation (configurable) |
| Validation rules | Amount > 0; vendor invoice number unique per vendor; Period open; Category and property required |
| Business rules | BR-EXP-001, BR-EXP-002, BR-ACC-001 |
| Expected results | Property costs are complete, approved and comparable to budgets and revenue on an accrual basis. |
| Workflows | WF-17 |
| Database entities | expenses, expense_lines, expense_categories, vendors, expense_payments, property_budgets, budget_lines |
| API groups | /api/v1/expenses, /api/v1/expenses/{id}/approve, /pay, /api/v1/budgets |
| Screens | PG-23 |
| Acceptance criteria | Section 26.2.15: AT-EXP-01, AT-EXP-02 |

Property profitability is reported on an accrual basis (Section 20): revenue recognised (rent, services, utilities billed net of credit notes) − operating expenses incurred (including accrued, unpaid) − allocated shared costs; with separate indicators for collected cash, receivables, deposits held (liabilities, not income) and capital expenditure. It is never computed as cash collected minus cash paid.

Functional requirements — EXP


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-EXP-001 | Expense recording | The system shall record expenses and vendor invoices with vendor, invoice number, date, category, company, property, building, unit, accounting period, amounts, tax code and attachments. | ACCT | Must / C | BR-EXP-001 | AT-EXP-01 |
| FR-EXP-002 | Expense categories | The system shall configure categories (operating, repairs, maintenance, management fees, insurance, cleaning, shared-area, other) mapped to accounts, with capital/operating classification. | ACCT | Must / C | — | AT-EXP-101 |
| FR-EXP-003 | Expense approval | The system shall approve expenses by amount limits with separation between requester and approver. | GM | Must / C | BR-SEC-003 | AT-EXP-102 |
| FR-EXP-004 | Expense payment | The system shall record payments to vendors, partial payments and payment references, and post journals. | ACCT | Must / C | BR-ACC-001 | AT-EXP-103 |
| FR-EXP-005 | Vendors | The system shall maintain vendors with contact, tax identifier where applicable and bank details (restricted). | ACCT | Should / C | BR-SEC-004 | AT-EXP-104 |
| FR-EXP-006 | Shared cost allocation | The system shall allocate shared expenses to properties or units by configured methods. | ACCT | Should / C | BR-UTIL-003 | AT-EXP-105 |
| FR-EXP-007 | Budgets | The system shall maintain annual budgets by property and category with monthly phasing. | GM | Should / C | — | AT-EXP-106 |
| FR-EXP-008 | Budget versus actual | The system shall report budget versus actual by property, category and period. | OWNER | Should / C | — | AT-EXP-107 |
| FR-EXP-009 | Capital vs operating | The system shall distinguish capital improvements from operating expenses where configured; capitalisation policy to be confirmed by the accountant. | ACCT | Could / C | BR-EXP-002 | AT-EXP-108 |
| FR-EXP-010 | Property financial summary | The system shall show property-level revenue, expenses, net operating result, receivables and deposits held on an accrual basis. | OWNER | Should / C | BR-RPT-001 | AT-EXP-02 |


## 6.16 Module ACC: Accounting Integration


| Element | Description |
|---|---|
| Module ID and name | ACC — Accounting Integration |
| Business purpose | Record the financial effect of rental transactions in a built-in double-entry ledger (or export to an external accounting system), with balanced journals, controlled reversals, reconciliation and period closing. |
| Actors and user roles | ACCT (configure, post, reconcile, close); GM, OWNER (approve manual journals, close, write-offs); AUDITOR (review) |
| Priority | Must Have |
| Business objectives | BO-14 |
| Preconditions | Chart of accounts and account mapping configured; accounting periods defined. |
| Main workflow | (1) Business events (invoice issue, payment, deposit, credit note, refund, expense, reversal) generate journals automatically in the same transaction. (2) Manual journals entered and approved. (3) Bank transactions imported and reconciled. (4) Trial balance and statements produced. (5) Period closed; later corrections in open periods. |
| Alternative and exception workflows | A1 External accounting system: journals exported (CSV/API) instead of full ledger use (D-10); A2 Bad debt write-off with approval; Posting failure: whole business transaction rolled back; Closed period: posting rejected; adjustments in next open period |
| Validation rules | Each journal balances (Σ debit = Σ credit) per currency; Posting date in an open period; Accounts active and postable |
| Business rules | BR-ACC-001, BR-ACC-002, BR-ACC-003, BR-ACC-004, BR-ACC-005 |
| Expected results | The ledger is complete, balanced and reconciles to subledgers (receivables, deposits, advance rent, cash). |
| Workflows | WF-19 |
| Database entities | chart_of_accounts, account_mappings, accounting_periods, journal_entries, journal_lines, bank_accounts, bank_transactions, bank_reconciliations |
| API groups | /api/v1/accounting/accounts, /journals, /periods, /bank-reconciliations, /reports |
| Screens | PG-24, PG-25 |
| Acceptance criteria | Section 26.2.16: AT-ACC-01, AT-ACC-02, AT-ACC-03 |

Account structure, posting rules and example journal entries for all 13 events are in Section 13. No compliance with a specific accounting standard is claimed; the framework (e.g., CIFRS for SMEs or another) must be confirmed by the company’s accountant (V-06).

Functional requirements — ACC


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-ACC-001 | Chart of accounts | The system shall maintain a chart of accounts (code, names EN/KM, type, parent, postable flag, currency, status) seeded with an illustrative structure to be confirmed by the accountant. | ACCT | Must / C | — | AT-ACC-101 |
| FR-ACC-002 | Automatic journal posting | The system shall post balanced journals for invoice issue, payment, deposit receipt, advance rent, revenue recognition, utility billing, maintenance and other expenses, deposit deduction and refund, credit note, payment reversal and write-off, in the same database transaction as the business event. | System | Must / C | BR-ACC-001 | AT-ACC-01 |
| FR-ACC-003 | Account mapping | The system shall map charge codes, payment methods, deposit types, tax codes and expense categories to accounts, configurable per company and property. | ACCT | Must / C | — | AT-ACC-102 |
| FR-ACC-004 | Balanced journals | The system shall reject any journal whose debits and credits differ, enforced by application validation and a deferred database check. | System | Must / C | BR-ACC-001 | AT-ACC-02 |
| FR-ACC-005 | Immutable posted journals | The system shall not edit or delete posted journals; corrections use reversal and new entries with references. | System | Must / C | BR-ACC-004 | AT-ACC-103 |
| FR-ACC-006 | Manual journals | The system shall allow manual journals with attachments and approval by a user other than the preparer. | ACCT | Must / C | BR-SEC-003 | AT-ACC-02 |
| FR-ACC-007 | Accounts receivable subledger | The system shall reconcile the receivable control account to the sum of outstanding invoices less unapplied credits. | System | Must / C | BR-ACC-003 | AT-ACC-104 |
| FR-ACC-008 | Deposit and advance rent liabilities | The system shall reconcile the deposit and advance rent liability accounts to the deposit and advance subledgers. | System | Must / C | BR-ACC-003 | AT-ACC-03 |
| FR-ACC-009 | Revenue recognition | The system shall recognise rent revenue for the period it covers (accrual basis by default); advance rent is recognised when its period arrives. | System | Must / C | BR-DEP-005 | AT-ACC-105 |
| FR-ACC-010 | Bank accounts and reconciliation | The system shall maintain bank accounts, import bank statements (CSV), match transactions to payments and expenses, and record reconciliations. | ACCT | Should / C | — | AT-ACC-106 |
| FR-ACC-011 | General ledger and trial balance | The system shall produce the general ledger and trial balance for any period. | ACCT | Must / C | — | AT-ACC-03 |
| FR-ACC-012 | Financial statements | The system shall produce profit and loss, balance sheet and cash flow statements from the ledger, labelled with the framework assumptions. | ACCT | Should / C | — | AT-ACC-107 |
| FR-ACC-013 | Accounting period closing | The system shall close periods with checks (unposted documents, reconciliations) and approval; closed periods accept no postings. | ACCT | Must / C | BR-ACC-005 | AT-ACC-108 |
| FR-ACC-014 | Write-off | The system shall write off uncollectible receivables with approval, posting to bad debt expense or allowance per policy. | GM | Should / C | BR-SEC-003 | AT-ACC-109 |
| FR-ACC-015 | External accounting export | The system shall export journals in a configurable CSV format for external accounting systems when the built-in ledger is not used as the book of record. | ACCT | Should / P | — | AT-ACC-110 |


## 6.17 Module RPT: Reports and Analytics


| Element | Description |
|---|---|
| Module ID and name | RPT — Reports and Analytics |
| Business purpose | Provide defined property, tenant, income, deposit, utility, expense and financial reports with filters, formulas, permissions, exports and acceptance criteria. |
| Actors and user roles | OWNER, GM, PROPMGR, ACCT, AUDITOR within permissions |
| Priority | Must Have |
| Business objectives | BO-12, BO-13, BO-14 |
| Preconditions | Report definitions and permissions configured. |
| Main workflow | (1) User selects report and filters. (2) Backend checks permission and scope. (3) Report generated (on screen or background job). (4) Export to PDF, Excel or CSV; export logged. |
| Alternative and exception workflows | A1 Scheduled reports; A2 Saved filters; Large export processed in background with notification |
| Validation rules | Required filters (period, as-at date); Financial columns only with permission |
| Business rules | BR-RPT-001, BR-RPT-002, BR-SEC-001 |
| Expected results | Report totals reconcile with source data and with related reports. |
| Workflows | — |
| Database entities | report_definitions, report_jobs, export_logs |
| API groups | /api/v1/reports/{report_code} |
| Screens | PG-25, PG-26 |
| Acceptance criteria | Section 26.2.17: AT-RPT-01, AT-RPT-02 |

Report catalogue RPT-01 to RPT-48 with purpose, source tables, filters, formulas, grouping, sorting, permissions, exports and acceptance criteria: Section 20.

Functional requirements — RPT


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-RPT-001 | Property reports | The system shall provide property register, unit register, unit availability, occupancy, vacancy, property-level performance, maintenance history and inspection history reports. | PROPMGR | Must / C | — | AT-RPT-101 |
| FR-RPT-002 | Tenant reports | The system shall provide tenant register, current tenants, tenant history, upcoming move-ins and move-outs, expiring agreements and tenant payment history reports. | RENTOFF | Must / C | BR-SEC-004 | AT-RPT-102 |
| FR-RPT-003 | Rental income reports | The system shall provide monthly rental income, rent billed, rent collected, outstanding rent, overdue invoices, income by property, unit and tenant, and rent adjustment history. | ACCT | Must / C | BR-RPT-001 | AT-RPT-103 |
| FR-RPT-004 | Deposit reports | The system shall provide deposits held, received, refunds, deductions and outstanding settlements. | ACCT | Must / C | — | AT-RPT-104 |
| FR-RPT-005 | Utility reports | The system shall provide meter readings, consumption, utility charges, collection status and shared allocation reports. | ACCT | Must / C | — | AT-RPT-105 |
| FR-RPT-006 | Expense reports | The system shall provide operating expenses, maintenance expenses, expenses by property and category, and budget versus actual. | ACCT | Should / C | — | AT-RPT-106 |
| FR-RPT-007 | Financial reports | The system shall provide receivable aging, cash and bank summary, general ledger, trial balance, profit and loss, balance sheet and cash flow statement. | ACCT | Must / C | BR-ACC-003 | AT-RPT-01 |
| FR-RPT-008 | Report definition elements | The system shall implement each report with the purpose, sources, filters, formulas, grouping, sorting, permissions, exports and acceptance criteria defined in Section 20. | System | Must / C | BR-RPT-001 | AT-RPT-01 |
| FR-RPT-009 | Exports | The system shall export to PDF (Khmer-capable), XLSX and CSV (UTF-8 with BOM) where appropriate. | All | Must / C | — | AT-RPT-107 |
| FR-RPT-010 | Export control | The system shall log exports and restrict exports containing sensitive tenant data. | System | Must / C | BR-RPT-002 | AT-RPT-02 |


## 6.18 Module NTF: Notifications and Reminders


| Element | Description |
|---|---|
| Module ID and name | NTF — Notifications and Reminders |
| Business purpose | Send configurable reminders and notifications in-app and by email (and SMS or messaging when integrations are confirmed) in Khmer and English, with delivery tracking. |
| Actors and user roles | System; SYSADMIN, GM (configure rules and templates); recipients |
| Priority | Should Have |
| Business objectives | BO-08 |
| Preconditions | Templates and rules configured; email provider configured for email. |
| Main workflow | (1) Event or schedule triggers rule. (2) Recipients resolved (tenant, staff by role and scope). (3) Message rendered in recipient language. (4) Delivered via enabled channels; status recorded; retries on failure. |
| Alternative and exception workflows | A1 Tenant opt-out of non-essential messages; A2 Digest for managers; Channel not configured: in-app only; Delivery failure: retried with backoff, then marked Failed |
| Validation rules | Recipient has a valid channel address; No sensitive data beyond what the template allows |
| Business rules | BR-SEC-004 |
| Expected results | Reminders are sent on time and delivery is traceable. |
| Workflows | — |
| Database entities | notifications, notification_rules, notification_templates, notification_deliveries |
| API groups | /api/v1/notifications, /api/v1/notification-rules |
| Screens | PG-32 |
| Acceptance criteria | Section 26.2.18: AT-NTF-01, AT-NTF-02 |

Functional requirements — NTF


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-NTF-001 | Rent due and overdue reminders | The system shall send reminders before due date and after due date at configured offsets. | System | Must / C | — | AT-NTF-01 |
| FR-NTF-002 | Agreement expiry and renewal deadlines | The system shall notify staff (and tenants if enabled) of upcoming expiries and renewal deadlines. | System | Must / C | — | AT-NTF-101 |
| FR-NTF-003 | Deposit settlement notices | The system shall notify tenants and staff of settlement statements and refund status. | System | Should / C | — | AT-NTF-102 |
| FR-NTF-004 | Maintenance and inspection updates | The system shall notify of maintenance status changes and inspection appointments. | System | Should / C | — | AT-NTF-103 |
| FR-NTF-005 | Move-in and move-out dates | The system shall remind staff and tenants of move-in and move-out dates. | System | Should / C | — | AT-NTF-104 |
| FR-NTF-006 | Pending approvals | The system shall notify approvers of pending approvals and escalate after a configured delay. | System | Must / C | — | AT-NTF-105 |
| FR-NTF-007 | Unpaid utility bills | The system shall remind tenants of unpaid utility invoices. | System | Should / C | — | AT-NTF-106 |
| FR-NTF-008 | Channels | The system shall support in-app and email notifications; SMS and messaging apps only after integration with a confirmed provider (DP-04). | System | Must / C | — | AT-NTF-107 |
| FR-NTF-009 | Bilingual templates | The system shall maintain templates in Khmer and English with merge fields. | GM | Must / C | — | AT-NTF-01 |
| FR-NTF-010 | Delivery status and retries | The system shall record delivery status per channel (Queued, Sent, Delivered if reported, Failed) with retry count. | System | Must / C | — | AT-NTF-01, AT-NTF-02 |
| FR-NTF-011 | Configurable rules | The system shall allow authorised users to configure rule events, offsets, recipients and channels. | GM | Should / C | — | AT-NTF-108 |


## 6.19 Module DOC: Document Management


| Element | Description |
|---|---|
| Module ID and name | DOC — Document Management |
| Business purpose | Store agreements, identification documents, property documents, invoices, receipts, inspection reports, maintenance records, utility evidence and settlement statements securely with versions, access control and retention. |
| Actors and user roles | All staff within permissions |
| Priority | Must Have |
| Business objectives | BO-13 |
| Preconditions | Document categories and storage configured. |
| Main workflow | (1) Upload or generate document. (2) Validate type and size; scan for malware where supported. (3) Store in private storage with metadata, classification and links. (4) Access via permission checks and signed URLs; downloads logged. |
| Alternative and exception workflows | A1 New version uploaded; A2 Retention job disposes or anonymises documents; Infected or invalid file rejected |
| Validation rules | Allowed types (PDF, JPG, PNG, DOCX, XLSX); Maximum 10 MB per file (configurable) |
| Business rules | BR-DOC-001, BR-DOC-002, BR-AUD-001 |
| Expected results | Documents are available only to authorised users and retained per policy. |
| Workflows | — |
| Database entities | attachments, document_categories, document_versions, document_access_logs |
| API groups | /api/v1/documents, /api/v1/documents/{id}/download |
| Screens | PG-05, PG-09, PG-11 |
| Acceptance criteria | Section 26.2.19: AT-DOC-01, AT-DOC-02 |

Functional requirements — DOC


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-DOC-001 | Document categories | The system shall configure categories (agreements, tenant ID, property ownership/management, invoices, receipts, inspection reports, maintenance records, utility evidence, settlement statements, termination agreements) with classification and retention. | SYSADMIN | Must / C | BR-DOC-001 | AT-DOC-101 |
| FR-DOC-002 | Attachments and metadata | The system shall attach documents to entities with metadata (category, title, dates, uploader, classification). | All | Must / C | — | AT-DOC-102 |
| FR-DOC-003 | Versioning | The system shall keep versions when documents are replaced. | System | Must / C | — | AT-DOC-103 |
| FR-DOC-004 | Access restrictions | The system shall restrict access by category, classification, role and property scope. | System | Must / C | BR-DOC-001 | AT-DOC-01 |
| FR-DOC-005 | Download permissions and signed URLs | The system shall serve downloads only through permission checks and signed URLs expiring within 5 minutes. | System | Must / C | BR-DOC-001 | AT-DOC-104 |
| FR-DOC-006 | Audit history | The system shall log upload, view, download, replacement and deletion of documents, especially sensitive ones. | System | Must / C | BR-AUD-001 | AT-DOC-01 |
| FR-DOC-007 | File validation and scanning | The system shall validate file type by content, limit size and scan uploads for malware where supported. | System | Must / C | BR-DOC-002 | AT-DOC-02 |
| FR-DOC-008 | Retention policies | The system shall apply configurable retention per category with legal hold. | System | Should / C | — | AT-DOC-105 |
| FR-DOC-009 | No public access | The system shall store documents in private storage with no public URLs. | System | Must / C | BR-DOC-002 | AT-DOC-106 |


## 6.20 Module AUD: Audit and Internal Control


| Element | Description |
|---|---|
| Module ID and name | AUD — Audit and Internal Control |
| Business purpose | Maintain a tamper-evident audit trail of critical actions and provide internal control reports. |
| Actors and user roles | System; AUDITOR, OWNER (review) |
| Priority | Must Have |
| Business objectives | BO-15 |
| Preconditions | Audit service active. |
| Main workflow | (1) Each critical action writes an audit record in the same transaction. (2) Audit records chained by hash. (3) Auditors search and export audit trail. (4) Daily integrity verification. |
| Alternative and exception workflows | A1 Control exception report reviewed monthly; Integrity verification failure raises alert to Owner |
| Validation rules | Required fields present; No secrets or passwords in audit data |
| Business rules | BR-AUD-001, BR-AUD-002 |
| Expected results | Every critical action can be traced to a user, time and reason. |
| Workflows | — |
| Database entities | audit_logs |
| API groups | /api/v1/audit-logs |
| Screens | PG-29 |
| Acceptance criteria | Section 26.2.20: AT-AUD-01, AT-AUD-02 |

Functional requirements — AUD


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-AUD-001 | Audited actions | The system shall audit tenant creation and modification, property and unit changes, rental price changes, agreement creation and amendment, invoice generation, payment collection, allocation and reversal, deposit deductions and refunds, utility rate changes, meter reading corrections, maintenance and expense approvals, user permission changes, accounting transactions and sensitive document access. | System | Must / C | BR-AUD-001 | AT-AUD-01 |
| FR-AUD-002 | Audit record content | The system shall record user, timestamp, action, entity type, entity identifier, previous and new values where appropriate, reason and correlation identifier. | System | Must / C | BR-AUD-001 | AT-AUD-01 |
| FR-AUD-003 | Tamper protection | The system shall store audit logs append-only with hash chaining and database privileges preventing update and delete. | System | Must / C | BR-AUD-002 | AT-AUD-02 |
| FR-AUD-004 | No sensitive values | The system shall not log passwords, tokens, secrets or full identification numbers. | System | Must / C | BR-SEC-004 | AT-AUD-101 |
| FR-AUD-005 | Audit search and export | The system shall let auditors search by user, entity, action and period and export results (logged). | AUDITOR | Must / C | — | AT-AUD-102 |
| FR-AUD-006 | Control exceptions report | The system shall report approvals above limits, self-approvals in reduced-SoD mode, reversals, credit notes, write-offs, rent below base price and after-hours financial actions. | OWNER | Should / P | BR-SEC-003 | AT-AUD-103 |


## 6.21 Module AST: Vehicle and Equipment Rental Extension


| Element | Description |
|---|---|
| Module ID and name | AST — Vehicle and Equipment Rental Extension |
| Business purpose | Support asset rentals (vehicles, equipment, machinery) using the common foundation with asset-specific attributes, short durations, condition checks and usage-based charges. |
| Actors and user roles | RENTOFF, PROPMGR (asset manager), INSPECT, CASHIER |
| Priority | Could Have |
| Business objectives | BO-01, BO-03 |
| Preconditions | Asset unit types enabled. |
| Main workflow | (1) Assets registered as rentable units of asset type with identifiers. (2) Booking by date-time with availability check. (3) Check-out inspection (condition, fuel/charge, odometer/hours, photos). (4) Check-in inspection; usage and damage charges calculated. (5) Invoice and deposit settlement. |
| Alternative and exception workflows | A1 Extension of booking; A2 Late return fee; Asset under maintenance not bookable |
| Validation rules | Date-time ranges without overlap; Usage readings non-decreasing |
| Business rules | BR-AGR-002, BR-UTIL-001 |
| Expected results | Asset rentals use the same billing, payment, deposit and accounting controls as property rentals. |
| Workflows | WF-03, WF-04 |
| Database entities | rentable_units (asset types), unit_attribute_values, inspections, usage_readings |
| API groups | /api/v1/units, /api/v1/agreements |
| Screens | PG-06, PG-10 |
| Acceptance criteria | Section 26.2.21: AT-AST-01 |

Enabled per company (D-12). Licensing, insurance and road-use obligations for vehicle rental must be confirmed (V-09).

Functional requirements — AST


| ID | Requirement | Description and Expected Result | Primary Actor | Priority / Src | Business Rules | Acceptance |
|---|---|---|---|---|---|---|
| FR-AST-001 | Asset attributes | The system shall register vehicles and equipment with plate number, VIN or serial number, model, year, capacity and insurance expiry as configurable attributes. | PROPMGR | Could / C | — | AT-AST-101 |
| FR-AST-002 | Date-time bookings | The system shall book assets by date and time with overlap prevention and buffer times between rentals. | RENTOFF | Could / C | BR-AGR-002 | AT-AST-102 |
| FR-AST-003 | Check-out and check-in inspections | The system shall record condition, fuel or charge level, odometer or hour meter and photos at check-out and check-in. | INSPECT | Could / C | BR-INS-002 | AT-AST-01 |
| FR-AST-004 | Usage-based charges | The system shall calculate charges for usage above limits (km or hours) and late return, per agreement terms. | System | Could / C | BR-PRC-002 | AT-AST-01 |
| FR-AST-005 | Insurance and document expiry | The system shall alert before insurance or registration documents expire and block bookings beyond expiry. | System | Could / P | — | AT-AST-103 |


# 7. Non-Functional Requirements

Each requirement has a unique identifier, a description, a measurable target, a verification method, a priority and the assumptions on which the target depends. All targets are proposed and have not been measured.


## 7.1 Performance

All targets are proposed; none has been measured. Workload W1 (test assumption): one company, 5 branches, 50 properties, 5,000 rentable units, 6,000 tenants, 5,500 active agreements; 5 years of history (≈ 400,000 invoices, 1.2 million invoice lines, 350,000 payments, 3 million journal lines, 300,000 meter readings); 50 concurrent staff users at peak; application 2 × (2 vCPU, 4 GB), worker 1 × (2 vCPU, 4 GB), PostgreSQL 4 vCPU / 16 GB SSD; measured server-side at p95 over a 30-minute steady run.


| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-PERF-001 | Common API reads and writes (CRUD, detail pages). | p95 ≤ 400 ms; error rate < 0.5 % | k6 load test | Must | Workload W1 |
| NFR-PERF-002 | Property, unit and tenant search (code, name EN/KM, phone). | p95 ≤ 500 ms for first 25 results | Load test with trigram indexes | Must | Workload W1 |
| NFR-PERF-003 | Unit availability search for a date range. | p95 ≤ 700 ms | Load test | Must | Workload W1 |
| NFR-PERF-004 | Payment recording with allocation, receipt and journal. | p95 ≤ 800 ms | Load test | Must | Workload W1 |
| NFR-PERF-005 | Monthly batch invoice generation (preview and commit). | 5,500 agreements: preview ≤ 2 min, commit ≤ 5 min | Batch benchmark | Must | Workload W1 |
| NFR-PERF-006 | Dashboard loading. | ≤ 3 s for management dashboard with all widgets | Browser timing | Should | Pre-aggregated daily snapshots for historical trends |
| NFR-PERF-007 | Standard reports (one property, one month). | ≤ 10 s on screen; full-year company reports as background jobs ≤ 5 min | Report benchmarks | Should | Workload W1 |
| NFR-PERF-008 | PDF generation of invoice or receipt. | ≤ 2 s per document; batch of 5,500 invoices ≤ 20 min with 2 workers | Benchmark | Should | WeasyPrint |
| NFR-PERF-009 | Concurrent users. | ≥ 50 concurrent staff users within PERF-001 targets; design for 200 | Load test | Must | Workload W1 |


## 7.2 Security

OWASP ASVS 4.x Level 2 is used as reference; no certification is claimed.


| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-SEC-001 | Authentication with Argon2id password hashing, lockout and optional MFA. | No plaintext secrets; lockout after 5 failures | Security tests; code review | Must | — |
| NFR-SEC-002 | Authorisation enforced server-side on every endpoint, including property-level scope and approval limits. | 100 % endpoints covered by automated permission tests | Automated test suite | Must | — |
| NFR-SEC-003 | Encryption in transit: HTTPS only, TLS 1.2+, HSTS, secure cookies. | TLS scan grade A | TLS scanner | Must | — |
| NFR-SEC-004 | Encryption at rest for database, backups and document storage; field-level encryption for identification numbers and bank details. | Values unreadable in dumps | Configuration audit; dump inspection | Must | KMS or secret manager |
| NFR-SEC-005 | Input validation with Pydantic; unknown fields rejected; money as decimal strings. | 0 high findings in DAST | OWASP ZAP; fuzzing | Must | — |
| NFR-SEC-006 | Rate limiting on sign-in, password reset, exports and public endpoints. | Sign-in 10/min per IP; exports 20/hour per user | Automated tests | Must | — |
| NFR-SEC-007 | File upload security: type by content, size limit, malware scan, private storage, signed URLs ≤ 5 minutes. | 0 public objects | Tests; storage audit | Must | — |
| NFR-SEC-008 | Sensitive document protection with access logging. | 100 % sensitive document reads logged | Log inspection | Must | — |
| NFR-SEC-009 | Audit logs append-only and hash-chained. | Daily verification passes; tampering detected in test | Integrity test | Must | — |
| NFR-SEC-010 | Secrets management: secrets in environment/secret manager, rotated; none in repository. | 0 secrets detected by scanning | Secret scanning in CI | Must | — |
| NFR-SEC-011 | Dependency and container vulnerability management. | No known critical vulnerabilities at release | Dependabot, Trivy | Must | — |
| NFR-SEC-012 | Logs exclude passwords, tokens and full identification numbers. | 0 occurrences in log sampling | Automated log scan | Must | — |


## 7.3 Financial Integrity


| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-FIN-001 | Accurate monetary calculations with Decimal and NUMERIC; no floating point for money. | 0 float usages for money (static check); calculation tests pass | Linters; unit tests (Section 21) | Must | — |
| NFR-FIN-002 | Transaction atomicity for multi-record operations (invoice issue, payment, reversal, settlement, posting). | 100 % of injected failures leave no partial records | Fault-injection tests | Must | — |
| NFR-FIN-003 | Duplicate invoice prevention. | 0 duplicate lines under concurrent and repeated billing runs | Concurrency test (TC-BILL-001) | Must | — |
| NFR-FIN-004 | Payment allocation consistency. | Nightly check: Σ allocations = applied amounts; invoice outstanding = total − allocations − credits; 0 differences | Reconciliation job | Must | — |
| NFR-FIN-005 | Deposit reconciliation. | Deposit subledger = liability account, daily | Reconciliation job | Must | — |
| NFR-FIN-006 | Controlled reversals with original records retained. | 0 deletions of financial records | Audit query; DB privileges | Must | — |
| NFR-FIN-007 | Accounting reconciliation: every journal balanced; trial balance totals equal. | 0 unbalanced journals | Database constraint; nightly check | Must | — |
| NFR-FIN-008 | Duplicate payment prevention with idempotency keys. | 0 duplicates in retry tests | TC-PAY-003 | Must | — |


## 7.4 Reliability


| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-REL-001 | Availability during business hours (07:00–21:00 Cambodia time). | ≥ 99.5 % monthly excluding announced maintenance | Uptime monitoring | Must | Single-region hosting |
| NFR-REL-002 | Database backups: continuous WAL archiving plus daily full backup, encrypted, off-site copy. | RPO ≤ 15 minutes | Backup monitoring | Must | — |
| NFR-REL-003 | Recovery procedures documented and tested. | RTO ≤ 4 hours; quarterly restore test with balance verification | Restore drill report | Must | — |
| NFR-REL-004 | Error handling with standard error format and correlation ID; no stack traces to users. | 100 % errors in standard format | API tests | Must | — |
| NFR-REL-005 | Monitoring and alerting (availability, errors, job failures, backup failures, reconciliation differences). | Alert within 5 minutes | Alert drill | Must | — |
| NFR-REL-006 | Idempotent background jobs (billing, notifications, reports) safe to retry after crash. | No duplicated effects in restart tests | Chaos test | Must | — |


## 7.5 Maintainability


| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-MAINT-001 | Modular monolith with enforced module boundaries. | import-linter rules pass | CI | Must | — |
| NFR-MAINT-002 | Automated tests. | Backend line coverage ≥ 80 %; billing, payment, deposit and posting services ≥ 95 % branch coverage | CI coverage report | Must | Coverage complements, not replaces, verified calculation cases |
| NFR-MAINT-003 | OpenAPI documentation generated for all endpoints with schemas and errors. | 100 % endpoints documented | CI check | Must | — |
| NFR-MAINT-004 | Database migrations with Alembic, reviewed and tested. | All schema changes via migrations; upgrade test in CI | CI | Must | — |
| NFR-MAINT-005 | Code quality standards: Ruff, mypy (strict for services), ESLint, Prettier, TypeScript strict. | CI lint and type checks pass | CI | Must | — |
| NFR-MAINT-006 | Structured JSON logging with correlation IDs. | 100 % requests logged with correlation ID | Log review | Must | — |


## 7.6 Usability and Localization


| ID | Description | Measurable Target | Verification | Priority | Assumptions |
|---|---|---|---|---|---|
| NFR-USA-001 | Khmer and English interface and documents. | 100 % UI strings translated; native-speaker review of templates | Translation check; review | Must | Khmer translator available (DP-05) |
| NFR-USA-002 | Responsive interface for desktop and tablet; key field tasks (meter readings, inspections) usable on phones (360 px). | Tasks completed in usability test on phone | Usability test | Must | — |
| NFR-USA-003 | Search and filtering on all registers. | Every register supports text search and ≥ 3 filters | UI review | Must | — |
| NFR-USA-004 | Clear invoice and payment statuses with text labels and colours. | Status labels consistent across screens and documents | UI review | Must | — |
| NFR-USA-005 | Printable documents (A4, and 80 mm receipt option) in Khmer and English with correct Khmer shaping. | Native-speaker visual check passes; text extractable | Visual test | Must | Embedded Khmer Unicode fonts |
| NFR-USA-006 | Accessible forms (labels, keyboard navigation, error messages linked to fields) guided by WCAG 2.1 AA. | No critical axe violations | axe-core in CI | Should | — |
| NFR-USA-007 | USD and KHR formatting and DD/MM/YYYY dates by default. | Formatting tests pass | Unit tests | Must | — |


# 8. Business Rules

Business rules are policy and integrity constraints enforced by the backend independently of the user interface. Each rule states its purpose, implementation implications (database constraint, service logic or both) and acceptance criteria. All rules are proposed by the analysis team from the project brief and require business-owner confirmation; parameters (limits, methods, periods) are configurable. Rules touching lease law, deposits, termination, tax or tariffs are enforced only through configuration whose values must be verified (Section 27.2).


## 8.1 Security and Access


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-SEC-001 | Scoped access | Users access only the companies, branches and properties assigned to them; out-of-scope records are treated as non-existent. | Need-to-know access across properties. | Scope filter in repository layer for every query; user_property_access; tests per endpoint. | Requesting an out-of-scope unit, tenant or invoice returns 404. |
| BR-SEC-002 | Administration separate from finance | Holding administration permissions does not grant financial permissions; financial permissions require Owner or GM approval to take effect, and no user may grant permissions to themselves. | Prevents an administrator from creating payments, reversals or refunds unchecked. | Grant approval workflow; self-grant check; access review. | A self-grant is rejected; a financial grant is Pending until approved. |
| BR-SEC-003 | Approval limits and separation of duties | Rent discounts below base price, rent changes, credit notes, cancellations, payment reversals, refunds, deposit deductions, write-offs, expenses and manual journals require approval by a user other than the requester with a sufficient limit. | Prevents unauthorised rent changes, refunds, reversals and amendments. | approval_requests with rule evaluation; limits per user/role; requester ≠ approver checks in service and database. | A request above the user’s limit is routed to the next approver; self-approval returns 403. |
| BR-SEC-004 | Sensitive data protection | Tenant identification numbers, ID documents, bank details and internal notes are restricted to users with sensitive-data permission; identification numbers are encrypted at rest and masked elsewhere. | Protect tenants and comply with privacy expectations (V-05). | Field-level encryption; masking; access logging; exclusion from exports without permission. | Users without permission never receive the full ID number in any API response or export. |


## 8.2 Properties, Units and Tenants


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-PROP-001 | Unique property and unit codes | Property and unit codes are unique within a company and never reused. | Unambiguous identification. | UNIQUE (company_id, code) constraints. | Creating a duplicate code is rejected. |
| BR-PROP-002 | Controlled unit status | Unit status changes only through allowed transitions, recorded with reason and user; Occupied and Available are derived from agreement and move-in/move-out events. | Reliable availability. | State machine; unit_status_history; event handlers. | An invalid transition returns INVALID_STATE_TRANSITION. |
| BR-PROP-003 | Retirement only without commitments | A unit can be retired only if no active, scheduled or approved agreement exists, with GM approval; history is kept. | Avoid breaking agreements. | Precondition check; approval. | Retiring a unit with a scheduled agreement is rejected. |
| BR-TEN-001 | Unique tenant code and required data | Each tenant has a unique code within the company and the required fields for its type (individual or business). | Identification and contact. | UNIQUE constraint; type-specific validation. | Missing required business registration name for a business tenant is rejected. |
| BR-TEN-002 | Duplicates flagged, not merged | Suspected duplicate tenants are shown for review using configurable rules; records are never merged automatically. | Avoid wrong merges that mix financial histories. | Matching service; confirmation with reason; no merge endpoint in MVP. | Creating a suspected duplicate requires confirmation; no existing record changes. |
| BR-TEN-003 | Tenant deactivation | A tenant with active agreements, open balances or held deposits cannot be deactivated. | Prevent orphaned obligations. | Precondition checks. | Deactivation with an outstanding balance is rejected. |


## 8.3 Agreements, Renewal and Termination


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-AGR-001 | Executed agreements are immutable | Executed agreement versions are never edited; changes to rent, duration, deposit, units or other terms require an approved amendment or renewal creating a new version. | Preserve contract history. | agreement_versions; PATCH rejects contractual fields when status ≥ Approved; trigger on executed versions. | Editing rent on an Active agreement returns READ_ONLY_FIELD. |
| BR-AGR-002 | No overlapping rentals of a unit | A unit cannot be included in two agreements in statuses Pending Approval, Approved, Awaiting Signature, Scheduled or Active for overlapping periods (or date-time ranges for assets), unless the unit type explicitly allows shared occupancy (e.g., dormitory beds counted by capacity). | Prevent double-letting. | Exclusion constraint on agreement_units (unit_id, period) for blocking statuses; capacity check for shared-occupancy types. | An overlapping agreement is rejected even under concurrent submissions. |
| BR-AGR-003 | Agreement parties | Each agreement has exactly one primary tenant and zero or more co-tenants and guarantors; responsibilities are stated in the agreement. | Clear liability and notices. | agreement_tenants with role; CHECK one primary. | An agreement without a primary tenant cannot be submitted. |
| BR-AGR-004 | Activation conditions | An agreement becomes Active only when signed or acknowledged and when required deposit and advance rent have been received, unless waived by an authorised approver. | Protect the business before handover. | Activation job checks conditions; waiver approval. | An unsigned or unpaid agreement remains Scheduled with a blocking reason. |
| BR-AGR-005 | Valid status transitions | Agreement status changes only through defined transitions via action endpoints. | Predictable lifecycle. | Transition table; explicit endpoints; status read-only. | Draft → Active is rejected. |
| BR-AGR-006 | No automatic termination | Agreements are never terminated or expired automatically solely because a reminder or end date passed; staff must confirm renewal, extension, month-to-month conversion or ending. | Avoid unintended loss of tenancy and billing errors. | Flags and alerts; hold-over policy D-07. | After the end date without a decision the agreement stays Active and flagged. |
| BR-REN-001 | Renewal terms approved | Renewal rent and terms require approval within limits and generate a new linked term; the original term remains unchanged. | Controlled rent adjustments. | Renewal offers; approval. | An unapproved renewal cannot be activated. |
| BR-REN-002 | Notice and termination per contract | Notice periods, fees and termination conditions follow the agreement terms (configurable); legal enforceability is flagged for professional review. | Consistent handling without inventing law (V-01). | Notice calculation; fee proposals. | Termination fees are proposed only when defined in the agreement. |


## 8.4 Pricing and Billing


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-PRC-001 | Versioned rental schedules | Rental schedules and charge lines are versioned with effective dates; changes create new versions and never alter earlier versions. | Traceable pricing. | rental_schedule_versions; immutability once used for invoicing. | Invoice lines reference the schedule version used. |
| BR-PRC-002 | Configured proration | Partial periods are prorated by the method configured on the agreement (default: actual days of the calendar month); daily rates use the method consistently for move-in, move-out and changes. | Consistent calculation. | Proration service; method stored per agreement. | Move-in on 11 June with 600 USD monthly rent yields 400.00 USD under the default method. |
| BR-PRC-003 | Due dates at month-end | When the due day does not exist in a month, the due date is the last day of that month; billing periods anchored on day 29–31 follow the same rule. | Deterministic dates. | Date utility tested for all months and leap years. | Due day 31 in April gives 30 April; in February 2028 gives 29 February. |
| BR-PRC-004 | Retroactive changes by adjustment | Retroactive amendments affecting issued periods produce credit notes or additional charges for approval; issued invoices are not changed. | Preserve issued documents. | Retro calculator; adjustment proposals. | A retro increase produces an adjustment line; original invoices unchanged. |
| BR-BILL-001 | No duplicate recurring billing | At most one recurring invoice line exists per agreement, unit, charge code and billing period (and per meter and reading period for utilities), excluding cancelled invoices. | Prevent double billing. | Partial unique index on invoice_lines (agreement_id, unit_id, charge_code_id, period_start) WHERE source = SCHEDULE AND NOT cancelled; idempotent billing runs. | Re-running a billing period creates no new lines. |
| BR-BILL-002 | Issued invoices not rewritten | Issued invoices are never edited; corrections use credit notes, additional invoices or controlled cancellation. | Document integrity and accounting consistency. | No update endpoint for issued invoices; trigger blocks updates of amounts. | An update of an issued invoice amount is rejected. |
| BR-BILL-003 | Controlled cancellation | An issued invoice can be cancelled only if it has no allocations, is in an open accounting period, and the cancellation is approved with reason; a reversing journal is posted. | Avoid hidden write-offs. | Preconditions; approval; reversal posting. | Cancellation of a partly paid invoice is rejected. |
| BR-BILL-004 | Backend calculation and precision | All amounts are calculated in the backend with decimal arithmetic and rounded to the currency minor unit per line; totals are sums of rounded lines. | Accuracy and consistency. | Decimal; NUMERIC; rounding service. | Client-supplied totals are ignored; tests confirm no float usage. |
| BR-BILL-005 | Invoice status derived | Invoice payment status (Issued, Partially Paid, Paid, Credited) is derived from allocations and credit notes; Overdue is derived from due date plus grace. | Consistent statuses. | Recalculated in the same transaction as allocations. | An invoice fully allocated shows Paid immediately. |
| BR-BILL-006 | Document numbering | Agreements, invoices, credit notes, receipts, payments, refunds and journals receive unique numbers from configured sequences at issue; numbers are never reused or edited. | Traceability. | document_sequences with row lock; unique constraints. | Concurrent issues never produce duplicate numbers. |
| BR-BILL-007 | Late fees per agreement | Late fees apply only if the agreement defines a late-fee rule, after due date plus grace, and are proposed for review unless automatic issue is configured; legal limits to be confirmed (V-03). | Fairness and control. | Late-fee rule on agreement; proposal job. | No late fee is created for agreements without a rule. |
| BR-BILL-008 | Verified tax configuration | Taxes are applied only through active tax codes with verification references; no tax rate is hard-coded. | No invented tax rules. | Tax code activation workflow. | Invoices cannot use a draft tax code. |


## 8.5 Payments


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-PAY-001 | Payment completeness | Every completed payment has tenant, date, amount, currency, method, receiving user and, for non-cash methods, a reference. | Traceability and reconciliation. | Validation; required fields per method. | A bank transfer without reference is rejected. |
| BR-PAY-002 | Allocation integrity | Σ allocations of a payment ≤ payment amount (in invoice currency after conversion); Σ allocations to an invoice ≤ invoice total − credit notes; allocation follows the configured order unless manually changed by an authorised user. | Consistent balances. | Row locks on invoices; CHECK constraints; service validation. | Over-allocation is rejected. |
| BR-PAY-003 | Balances from transactions | Invoice outstanding and tenant balances are derived from invoices, allocations, credit notes and tenant credits; stored summary fields are updated in the same transaction and verified nightly. | No drift between summaries and details. | Transactional updates; nightly reconciliation job. | Nightly check reports zero differences. |
| BR-PAY-004 | Unallocated and overpayments as tenant credit | Unallocated amounts and overpayments are tenant credit (a liability), not income, until allocated or refunded. | Correct accounting. | tenant_credits; posting to tenant credit liability. | A 100.00 overpayment increases tenant credit liability by 100.00. |
| BR-PAY-005 | No duplicate payments | Payment creation is idempotent per idempotency key; a repeated bank reference for the same bank account triggers a warning requiring confirmation. | Prevent double recording. | UNIQUE (company_id, idempotency_key); reference check. | A retried request returns the original payment. |
| BR-PAY-006 | Reversal, not deletion | Completed payments and receipts are never deleted; corrections use approved reversals that keep the original and post reversing entries. | Audit trail. | No delete endpoint; reversal records; trigger blocks delete. | A delete attempt is rejected; reversal shows both records. |
| BR-PAY-007 | Currency conversion recorded | Payments in a currency other than the invoice currency store the rate, source and converted amount; conversion and cash rounding differences are recorded. | Reconcilable multi-currency handling. | Rate stored per payment; rounding lines. | A KHR payment shows rate, KHR amount and USD applied. |
| BR-PAY-008 | External payments confirmed | Card and electronic payments are completed only on provider or bank confirmation; pending payments do not reduce balances. | Avoid recording unconfirmed money. | Pending status; confirmation endpoint or reconciliation. | An unconfirmed payment leaves the invoice outstanding. |
| BR-PAY-009 | Cashier session accountability | Cash payments are recorded in an open cashier session; sessions close with counted cash and variance reviewed by a manager. | Cash control. | cashier_sessions; variance review. | A cash payment without an open session is rejected. |


## 8.6 Deposits and Advance Rent


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-DEP-001 | Deposits separate from income | Security deposits are recorded as liabilities per tenant, agreement and currency, never as rental income. | Correct financial statements. | Deposit accounts mapping; deposit_transactions. | Deposit receipt credits the deposit liability account. |
| BR-DEP-002 | Deposit balance from transactions | Deposit balance equals the sum of deposit transactions; it cannot be negative. | Reconcilable balances. | Ledger table; CHECK balance ≥ 0; locks. | A deduction exceeding balance is rejected (excess invoiced separately). |
| BR-DEP-003 | Documented, approved deductions | Every deduction has category, amount, reason and evidence where applicable, and is approved within limits before applying; refunds require approval. | Fair and auditable settlements; legal validation (V-04). | deposit_deductions with approval; evidence links. | Unapproved deductions do not affect the refund amount. |
| BR-DEP-004 | Deposit transfer and carry-over | On renewal or transfer, deposits move by paired transactions with approval; no new receipt is created. | Continuity without double counting. | Transfer transactions linking agreements. | After transfer, old agreement balance 0 and new agreement balance equals the transferred amount. |
| BR-DEP-005 | Advance rent as liability | Advance rent is held as a liability and recognised as revenue only in the periods it covers. | Correct revenue timing. | Advance balance; application to invoices; recognition journals. | Six months paid in advance are recognised one month at a time. |


## 8.7 Utilities, Maintenance and Inspections


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-UTIL-001 | Valid meter readings | A current reading must be ≥ the previous reading and dated after it, unless recorded through an approved correction, meter replacement or rollover workflow. | Correct consumption. | Validation; workflows; history. | A lower reading is rejected. |
| BR-UTIL-002 | Reading corrections preserve history | Corrections create new reading versions with reason and approval; billed corrections generate credit notes or adjustments. | Traceability. | meter_readings versions; adjustment proposal. | Original and corrected readings are both visible. |
| BR-UTIL-003 | Allocation totals and rounding | Shared-cost allocations sum exactly to the pool amount; rounding differences are assigned by the documented rule (default: largest remainder, ties by unit code). | No lost or invented cents. | Allocation algorithm; tests. | Σ allocated = pool amount in all tests. |
| BR-UTIL-004 | Configured, sourced tariffs | Utility rates are configured with source reference and effective dates; no tariff is treated as legally prescribed unless verified (V-07). | No invented tariffs. | utility_rates with source; activation. | Billing uses only active rates for the reading period. |
| BR-MNT-001 | Maintenance cost approval | Estimated maintenance costs require approval within limits before work (except emergencies, approved within 24 hours); actual cost above estimate by the configured percentage requires re-approval. | Cost control. | Approval rules; emergency flag. | Work cannot be marked In Progress without approval unless flagged emergency. |
| BR-MNT-002 | Responsibility determines cost treatment | Landlord-responsibility costs are property expenses; tenant-responsibility costs may be charged to the tenant only per agreement terms with approval. | Correct charging. | Responsibility field; charge proposal. | Tenant charges require approval before invoicing. |
| BR-INS-001 | Move-out before re-letting | A unit cannot become Available for a new tenancy until move-out inspection, key return and final meter readings are completed (or waived with approval). | Accurate settlements and condition. | Checklist completion check on status change and agreement validation. | Status change is rejected while mandatory steps are open. |
| BR-INS-002 | Inspection records preserved | Completed inspection records and photographs are immutable; corrections are added as notes. | Evidence for deductions and disputes. | Lock on completion; storage versioning. | Edits to completed inspections are rejected. |


## 8.8 Accounting and Expenses


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-EXP-001 | Expense approval and uniqueness | Expenses require approval within limits; vendor invoice numbers are unique per vendor. | Prevent duplicate and unauthorised payments. | UNIQUE (vendor_id, vendor_invoice_no); approval. | A duplicate vendor invoice is rejected. |
| BR-EXP-002 | Capital vs operating classification | Expenses are classified as operating or capital per configured policy confirmed by the accountant. | Correct profitability and asset records. | Category attribute; review. | Capital items are excluded from operating expense totals. |
| BR-ACC-001 | Balanced, atomic posting | Every financial business event posts a balanced journal in the same database transaction; if posting fails, the business event is not saved. | Ledger completeness and consistency. | Posting service in transaction; deferred constraint Σ debit = Σ credit per journal. | A posting failure leaves no partial records. |
| BR-ACC-002 | Liability accounts for deposits and advances | Deposit receipts, deductions, transfers and refunds and advance rent post to liability accounts; only applied advance rent and approved deductions applied to charges affect revenue or receivables. | Correct financial position. | Mapping; posting rules (Section 13). | Deposit balances reconcile to the liability account. |
| BR-ACC-003 | Subledger reconciliation | Receivable, tenant credit, deposit and advance rent control accounts reconcile to their subledgers; differences are reported daily. | Detect errors early. | Reconciliation job; RPT checks. | Daily job reports zero differences in tests. |
| BR-ACC-004 | Posted journals immutable | Posted journals are never modified or deleted; corrections use reversal and new entries. | Audit trail. | Triggers; no delete; reversal links. | Update of a posted journal line is rejected. |
| BR-ACC-005 | Closed periods locked | No posting is allowed into closed accounting periods; reopening requires Owner approval and is audited. | Stable reported figures. | Period status check in posting service and trigger. | Posting into a closed period is rejected. |


## 8.9 Documents, Reporting and Audit


| Rule ID | Rule | Statement | Purpose | Implementation Implications | Acceptance Criteria |
|---|---|---|---|---|---|
| BR-DOC-001 | Document access by classification | Documents are accessible according to category, classification, role and property scope; sensitive documents need explicit permission. | Protect tenant data. | Classification; permission checks; signed URLs; logging. | Unauthorised download attempts return 404 and are logged. |
| BR-DOC-002 | Safe file handling | Uploads are validated by type and size, scanned where supported and stored privately and encrypted. | Security. | Validation pipeline; private storage. | Invalid files are rejected; no public URLs exist. |
| BR-RPT-001 | Defined and labelled measures | Reports and dashboards use defined measures and label invoiced income, collected cash, receivables and accounting revenue separately; reports state filters and generation time. | Avoid misinterpretation. | Shared metric definitions; headers. | Each report header shows filters and measure definitions. |
| BR-RPT-002 | Controlled exports | Exports containing tenant personal data require permission and are logged; sensitive fields are excluded unless permitted. | Prevent data leakage. | Export service; logs. | Each export creates a log entry. |
| BR-AUD-001 | Critical actions audited | All critical actions listed in Section 19 are recorded with user, time, action, entity, previous and new values, reason and correlation ID. | Accountability. | Audit service in the same transaction. | Each critical action produces an audit record. |
| BR-AUD-002 | Audit log integrity | Audit logs are append-only and hash-chained; integrity is verified daily. | Tamper evidence. | REVOKE UPDATE/DELETE; hash chain; verification job. | Tampering is detected by the verification job. |


# 9. Rental Workflows

Each workflow lists trigger, actors, preconditions, main steps, alternatives and exceptions, records affected, approvals, financial impact, audit events and completion criteria. Important workflows include a Mermaid diagram. Amounts are illustrative.


## 9.1 Workflow Catalogue


| ID | Workflow | Main actors | Financial impact |
|---|---|---|---|
| WF-01 | Property and unit setup | PROPMGR | None |
| WF-02 | Tenant registration with duplicate check | RENTOFF | None |
| WF-03 | Agreement creation, approval, signing and activation | RENTOFF, PROPMGR, GM | Deposit and advance invoices |
| WF-04 | Move-in | INSPECT, RENTOFF | Opening meter readings |
| WF-05 | Monthly recurring invoice generation | ACCT | Receivables and revenue |
| WF-06 | Payment collection and allocation | CASHIER, ACCT | Cash, receivables, tenant credit |
| WF-07 | Payment reversal | ACCT, GM | Reversal of cash and allocations |
| WF-08 | Overdue follow-up and late fees | System, ACCT | Late-fee invoices (if rule) |
| WF-09 | Meter reading and utility billing | INSPECT, ACCT | Utility receivables and income |
| WF-10 | Shared utility cost allocation | ACCT | Utility charges |
| WF-11 | Maintenance request to verification | Tenant/staff, PROPMGR, MAINT | Expense or tenant charge |
| WF-12 | Agreement amendment (rent or terms change) | RENTOFF, PROPMGR, GM | Future billing; retro adjustments |
| WF-13 | Lease renewal | RENTOFF, PROPMGR | New term schedule |
| WF-14 | Early termination | RENTOFF, PROPMGR, GM | Final billing, fees, credits |
| WF-15 | Move-out inspection and final settlement | INSPECT, PROPMGR, ACCT | Final charges, deposit deductions |
| WF-16 | Deposit refund | ACCT, GM | Deposit liability decrease, cash out |
| WF-17 | Expense approval and payment | ACCT, GM | Expense, payable, cash |
| WF-18 | Daily cash reconciliation | CASHIER, ACCT | Cash variance |
| WF-19 | Accounting period close | ACCT, OWNER | Locks period |
| WF-20 | Tenant transfer to another unit | RENTOFF, PROPMGR | Deposit transfer, new schedule |


## 9.2 Workflow Specifications


### WF-01 Property and unit setup


| Element | Specification |
|---|---|
| Trigger | New property acquired or taken under management |
| Actors | Property Manager; GM (approval of base prices if configured) |
| Preconditions | Branch, property types and unit types configured |
| Main steps | 1. Create property (code, type, address, owner/management entity, manager, floors, documents). 2. Create buildings/floors if needed. 3. Create units with type, attributes, size, base price, default deposit, meters and inventory (or import). 4. Upload photos. 5. Set units Available when ready. |
| Alternatives and exceptions | Bulk import with preview; duplicate code rejected; units without required attributes stay Unavailable |
| Records affected | properties, buildings, rentable_units, unit_attribute_values, utility_meters, unit_inventory_items, attachments, unit_status_history |
| Approvals | Base price approval (optional) |
| Financial impact | None |
| Audit events | property.created, unit.created, unit.status_changed, unit.base_price_changed |
| Completion | Units Available and searchable |


### WF-02 Tenant registration with duplicate check


| Element | Specification |
|---|---|
| Trigger | Prospective tenant applies |
| Actors | Rental Officer; Property Manager (confirm suspected duplicates) |
| Preconditions | Tenant code sequence configured |
| Main steps | 1. Choose individual or business. 2. Enter names (EN/KM), contacts, addresses, representatives. 3. System runs duplicate rules. 4. If matches: review and either open existing record or confirm new record with reason. 5. Upload ID documents (sensitive). 6. Tenant saved as Prospect; becomes Active when an agreement activates. |
| Alternatives and exceptions | Guarantor registered as separate party; flagged tenant warning |
| Records affected | tenants, tenant_contacts, tenant_addresses, tenant_documents, tenant_relationships |
| Approvals | Duplicate confirmation by Property Manager |
| Financial impact | None |
| Audit events | tenant.created, tenant.duplicate_confirmed, tenant.document_uploaded |
| Completion | Tenant record available for agreements |

Figure 1. WF-02 Tenant registration with duplicate check


### WF-03 Agreement creation, approval, signing and activation


| Element | Specification |
|---|---|
| Trigger | Tenant accepts offer for one or more units |
| Actors | Rental Officer; Property Manager/GM (approve by limits); tenant |
| Preconditions | Tenant exists; units available for the period |
| Main steps | 1. Draft agreement: type, parties, units, dates, rent schedule, deposit, advance rent, due day, grace, late-fee rule, utilities, maintenance responsibilities, renewal, escalation, notice. 2. Validate availability and rules. 3. Submit (units Reserved). 4. Approve within limits. 5. Generate document (EN/KM); status Awaiting Signature. 6. Upload signed copy or record acknowledgement. 7. Issue deposit and advance rent invoices. 8. On start date with conditions met: Active (or Scheduled until then). 9. Move-in (WF-04). |
| Alternatives and exceptions | Returned for correction; cancelled before commencement (units released); activation blocked until deposit received or waiver approved |
| Records affected | rental_agreements, agreement_versions, agreement_units, agreement_tenants, rental_schedule_versions, approval_requests, invoices |
| Approvals | Rent below base price beyond limit, deposit waiver, rent-free period, long term |
| Financial impact | Deposit request and advance rent invoices; no rent revenue until periods start |
| Audit events | agreement.created, agreement.submitted, agreement.approved, agreement.signed, agreement.activated |
| Completion | Agreement Active with schedule; units Occupied after move-in |

Figure 2. WF-03 Agreement creation, approval, signing and activation


### WF-04 Move-in


| Element | Specification |
|---|---|
| Trigger | Agreement Active or Scheduled with move-in date |
| Actors | Property Inspector; Rental Officer; tenant |
| Preconditions | Deposit and advance conditions met (or waived) |
| Main steps | 1. Confirm agreement and payments. 2. Record opening meter readings with photos. 3. Record unit condition and inventory with photos. 4. Record key handover. 5. Tenant acknowledges. 6. Unit set Occupied. |
| Alternatives and exceptions | Move-in date differs from start date (billing follows agreement unless amended); missing payment blocks handover |
| Records affected | inspections, inspection_items, inspection_photos, meter_readings, key_handover_records, unit_status_history |
| Approvals | Waiver of payment conditions |
| Financial impact | Opening readings basis for utilities |
| Audit events | movein.completed, unit.status_changed |
| Completion | Inspection completed and locked; unit Occupied |


### WF-05 Monthly recurring invoice generation


| Element | Specification |
|---|---|
| Trigger | Billing calendar (e.g., 25th of month for next month) or manual run |
| Actors | Accountant |
| Preconditions | Open accounting period; schedules approved; utility readings for the period (if combined) |
| Main steps | 1. Select period and scope; create billing run with idempotency key. 2. Preview: proposed invoices, totals, warnings (missing readings, suspended agreements), exclusions (already invoiced). 3. Review and confirm. 4. System creates invoices in one transaction per agreement batch: lines from schedule versions (and utilities), numbering, journal posting. 5. Invoices issued and delivered (print/email). |
| Alternatives and exceptions | Re-run of the same period creates nothing new for already invoiced lines; partial failure rolls back affected batch only and reports |
| Records affected | billing_runs, invoices, invoice_lines, journal_entries, journal_lines, document_sequences |
| Approvals | Optional approval of runs above total threshold |
| Financial impact | Dr Accounts Receivable / Cr Rental income (or advance rent application) |
| Audit events | billing.run_previewed, billing.run_committed, invoice.issued |
| Completion | Each eligible agreement has exactly one invoice set for the period |

Figure 3. WF-05 Monthly recurring invoice generation


### WF-06 Payment collection and allocation


| Element | Specification |
|---|---|
| Trigger | Tenant pays (cash at counter, bank transfer notification, card/e-payment if integrated) |
| Actors | Cashier; Accountant |
| Preconditions | Open cashier session for cash; tenant identified |
| Main steps | 1. Select tenant; outstanding invoices listed oldest first. 2. Enter amount, currency, method, reference. 3. System proposes allocation by configured order. 4. Cashier confirms (adjusts if permitted). 5. Payment, allocations, receipt and journal saved in one transaction with idempotency key. 6. Receipt printed/sent. |
| Alternatives and exceptions | Partial payment; payment exceeding outstanding → tenant credit; unidentified bank transfer recorded as unallocated in suspense pending identification; repeated reference warning |
| Records affected | payments, payment_allocations, receipts, tenant_credits, invoices (status), journal entries, cashier_sessions |
| Approvals | Manual reallocation after receipt (Accountant) |
| Financial impact | Dr Cash/Bank / Cr Accounts Receivable (and Cr Tenant Credit for excess) |
| Audit events | payment.recorded, payment.allocated, receipt.issued |
| Completion | Payment fully allocated or held as credit; receipt issued |

Figure 4. WF-06 Payment collection and allocation


### WF-07 Payment reversal


| Element | Specification |
|---|---|
| Trigger | Bounced transfer, recording error, wrong tenant |
| Actors | Accountant (request); GM/Owner (approve) |
| Preconditions | Completed payment; period open (else reversal dated in open period) |
| Main steps | 1. Request reversal with reason and evidence. 2. Approval within limits. 3. System creates reversal record, removes allocations (invoices reopened), reverses tenant credit, posts reversing journal, marks receipt Reversed (original kept). 4. Correct payment recorded if applicable. |
| Alternatives and exceptions | Allocated amount later used for refund → reversal blocked until resolved |
| Records affected | payment_reversals, payment_allocations (reversal rows), invoices, receipts, journals |
| Approvals | Mandatory, different user |
| Financial impact | Dr Accounts Receivable / Cr Cash/Bank |
| Audit events | payment.reversal_requested, payment.reversed |
| Completion | Balances restored; both records visible |

Figure 5. WF-07 Payment reversal


### WF-08 Overdue follow-up and late fees


| Element | Specification |
|---|---|
| Trigger | Nightly job |
| Actors | System; Accountant; Property Manager |
| Preconditions | Invoices with due dates |
| Main steps | 1. Mark invoices overdue after due date + grace. 2. Send reminders at configured offsets. 3. If agreement has a late-fee rule, propose late-fee invoices. 4. Accountant reviews and issues (or waives with approval). 5. Escalation list for Property Manager. |
| Alternatives and exceptions | Payment plan agreed (recorded note, reminders paused) |
| Records affected | invoices (overdue flag), notifications, invoices (late fee) |
| Approvals | Late-fee waiver within limit |
| Financial impact | Late-fee income when issued (legal limits to verify, V-03) |
| Audit events | invoice.overdue, latefee.proposed, latefee.issued, latefee.waived |
| Completion | Overdue accounts actioned |


### WF-09 Meter reading and utility billing


| Element | Specification |
|---|---|
| Trigger | Monthly reading date |
| Actors | Property Inspector; Accountant |
| Preconditions | Meters registered; previous readings exist; rates active |
| Main steps | 1. Inspector records current readings with photos (or import). 2. Validation: ≥ previous, date order, abnormal consumption flags. 3. Exceptions resolved (re-read, estimate with approval, replacement). 4. Accountant runs utility billing: consumption × rate (tiers) per agreement. 5. Lines added to the monthly invoice or a utility invoice. |
| Alternatives and exceptions | Meter replacement; rollover; estimated reading; correction after billing → credit note/adjustment |
| Records affected | meter_readings, utility_bills, utility_bill_lines, invoice_lines |
| Approvals | Corrections and estimates |
| Financial impact | Dr Accounts Receivable / Cr Utility recovery income (or as configured) |
| Audit events | reading.recorded, reading.corrected, utility.billed |
| Completion | Every billable meter has one billed reading period |

Figure 6. WF-09 Meter reading and utility billing


### WF-10 Shared utility cost allocation


| Element | Specification |
|---|---|
| Trigger | Supplier bill for a shared meter or common service received |
| Actors | Accountant |
| Preconditions | Shared cost pool defined with method (unit count, occupancy, area, consumption, other documented) |
| Main steps | 1. Enter pool amount and period with supplier bill. 2. System determines participating units/agreements for the period (occupancy days if prorated). 3. Calculates shares and assigns rounding differences per rule. 4. Preview; approve. 5. Lines added to invoices; landlord share for vacant units posted as expense. |
| Alternatives and exceptions | Vacant units’ share borne by landlord (default) or redistributed (D-09) |
| Records affected | shared_cost_pools, shared_cost_allocations, invoice_lines, journals |
| Approvals | Allocation approval |
| Financial impact | Tenant charges and landlord expense |
| Audit events | sharedcost.allocated |
| Completion | Σ shares = pool amount |


### WF-11 Maintenance request to verification


| Element | Specification |
|---|---|
| Trigger | Tenant or staff reports an issue; preventive schedule due |
| Actors | Requester; Property Manager; Maintenance Officer or contractor; Inspector; GM |
| Preconditions | Category and priority configured |
| Main steps | 1. Submit request with photos. 2. Review: responsibility, priority, estimate. 3. Approve within limit (escalate if needed). 4. Assign work order. 5. In Progress / Awaiting Parts. 6. Complete with actual cost and materials. 7. Inspect and verify. 8. Post expense or create tenant charge; notify tenant. |
| Alternatives and exceptions | Emergency: start before approval, approval within 24 h; rejection with reason; cost overrun re-approval |
| Records affected | maintenance_requests, work_orders, work_order_materials, maintenance_expenses, expenses, invoices |
| Approvals | Cost approval by limit |
| Financial impact | Dr Maintenance expense / Cr Accounts payable or Cash; or tenant receivable |
| Audit events | maintenance.submitted, maintenance.approved, workorder.completed, workorder.verified |
| Completion | Verified and costs accounted |

Figure 7. WF-11 Maintenance request to verification


### WF-12 Agreement amendment


| Element | Specification |
|---|---|
| Trigger | Rent change, unit change, term change, deposit change |
| Actors | Rental Officer; Property Manager/GM |
| Preconditions | Agreement Active or Scheduled |
| Main steps | 1. Create amendment with changed terms, effective date and reason. 2. System shows impact: future schedule, retro adjustments for issued periods, deposit top-up. 3. Approve. 4. Generate amendment document; sign. 5. New agreement version and schedule version effective from date; adjustments proposed. |
| Alternatives and exceptions | Retroactive amendment; amendment rejected |
| Records affected | agreement_amendments, agreement_versions, rental_schedule_versions, invoices (adjustments), deposit requests |
| Approvals | Mandatory |
| Financial impact | Future invoices; credit notes or additional charges for issued periods |
| Audit events | agreement.amended |
| Completion | New version executed; old version preserved |

Figure 8. WF-12 Agreement amendment


### WF-13 Lease renewal


| Element | Specification |
|---|---|
| Trigger | Expiry alert (e.g., 90 days) |
| Actors | Rental Officer; Property Manager; tenant |
| Preconditions | Active agreement |
| Main steps | 1. Prepare renewal offer with proposed rent and terms. 2. Tenant response recorded. 3. Approval. 4. Generate renewal document; sign. 5. Renewal term created (linked), schedule from new start date; deposit carried over (top-up invoiced if required). |
| Alternatives and exceptions | Tenant declines → move-out planning; extension instead of renewal; month-to-month conversion |
| Records affected | renewal_offers, rental_agreements (new term), agreement_versions, rental_schedule_versions, deposit_transactions |
| Approvals | Renewal terms within limits |
| Financial impact | New schedule; possible deposit top-up |
| Audit events | renewal.offered, renewal.approved, agreement.renewed |
| Completion | Renewal term Scheduled/Active; previous term Renewed |


### WF-14 Early termination


| Element | Specification |
|---|---|
| Trigger | Notice from tenant or landlord, or mutual agreement |
| Actors | Rental Officer; Property Manager; GM |
| Preconditions | Active agreement |
| Main steps | 1. Record notice (party, date, intended end). 2. System checks notice period and contractual fees. 3. Approval of termination and fees/waivers. 4. Schedule move-out (WF-15). 5. Final billing to end date (credit for unused rent per D-08). 6. Settlement and closure. |
| Alternatives and exceptions | Legal dispute → hold and refer (V-01) |
| Records affected | termination_requests, rental_agreements, invoices, credit_notes |
| Approvals | Mandatory |
| Financial impact | Termination fees, credits, final charges |
| Audit events | termination.requested, termination.approved, agreement.terminated |
| Completion | Agreement Terminated and closed after settlement |

Figure 9. WF-14 Early termination


### WF-15 Move-out inspection and final settlement


| Element | Specification |
|---|---|
| Trigger | Agreement ending (expiry, termination) |
| Actors | Inspector; Property Manager; Accountant; GM |
| Preconditions | End date and move-out date set |
| Main steps | 1. Schedule inspection. 2. Record final readings, condition vs move-in, damage with photos, key return. 3. Final utility charges and prorated rent calculated. 4. Deductions proposed (damage, unpaid rent, utilities, cleaning) with evidence. 5. Approval of deductions. 6. Settlement statement generated. 7. Refund (WF-16) or receivable invoice for shortfall. 8. Unit status → Available (or Under Maintenance). |
| Alternatives and exceptions | Tenant absent (witnessed inspection); dispute → Disputed status |
| Records affected | inspections, meter_readings, key_handover_records, invoices, deposit_deductions, settlement statements, unit_status_history |
| Approvals | Deductions and settlement within limits |
| Financial impact | Final charges; deposit applied to receivables |
| Audit events | moveout.inspected, deposit.deduction_approved, settlement.issued |
| Completion | Settlement issued; unit released only after mandatory steps (BR-INS-001) |

Figure 10. WF-15 Move-out inspection and final settlement


### WF-16 Deposit refund


| Element | Specification |
|---|---|
| Trigger | Approved settlement with refund due |
| Actors | Accountant (prepare); GM/Owner (approve); Cashier or Finance (pay) |
| Preconditions | Deductions approved; no pending disputes |
| Main steps | 1. Refund request with amount = balance − approved deductions applied. 2. Approval within limit (≠ requester). 3. Payout by cash or bank transfer with reference. 4. Journal posted; deposit balance zero; deposit closed. |
| Alternatives and exceptions | Partial refund pending dispute; tenant unreachable (refund held, liability remains) |
| Records affected | deposit_refunds, deposit_transactions, journals |
| Approvals | Mandatory |
| Financial impact | Dr Security deposit liability / Cr Cash/Bank |
| Audit events | deposit.refund_requested, deposit.refund_approved, deposit.refunded |
| Completion | Deposit closed with zero balance |


### WF-17 Expense approval and payment


| Element | Specification |
|---|---|
| Trigger | Vendor invoice or expense incurred |
| Actors | Accountant; Property Manager (request); GM/Owner (approve) |
| Preconditions | Category and vendor exist; period open |
| Main steps | 1. Enter expense with property/unit, category, vendor invoice, attachments. 2. Approval by limit. 3. Post Dr Expense / Cr Accounts payable. 4. Pay; post Dr Accounts payable / Cr Cash/Bank. |
| Alternatives and exceptions | Duplicate vendor invoice rejected; capital item classified |
| Records affected | expenses, expense_lines, expense_payments, journals |
| Approvals | By amount |
| Financial impact | Expense and payable; cash on payment |
| Audit events | expense.created, expense.approved, expense.paid |
| Completion | Expense paid and posted |


### WF-18 Daily cash reconciliation


| Element | Specification |
|---|---|
| Trigger | End of cashier shift or day |
| Actors | Cashier; Accountant or Property Manager |
| Preconditions | Open cashier session |
| Main steps | 1. Cashier counts cash by currency. 2. System shows expected cash (opening float + cash receipts − cash refunds − deposits to bank). 3. Variance recorded with reason. 4. Reviewer approves; session closed. 5. Bank deposit recorded. |
| Alternatives and exceptions | Variance above threshold → investigation |
| Records affected | cashier_sessions, cash_counts, bank_transactions |
| Approvals | Reviewer ≠ cashier |
| Financial impact | Cash over/short posting |
| Audit events | cashsession.closed, cashsession.reviewed |
| Completion | Session reconciled |


### WF-19 Accounting period close


| Element | Specification |
|---|---|
| Trigger | Month end |
| Actors | Accountant; Owner |
| Preconditions | Billing done; payments and expenses recorded |
| Main steps | 1. Run checks: unposted documents, subledger reconciliations (AR, deposits, advance rent, tenant credit), bank reconciliation, revenue recognition for advance rent. 2. Resolve differences. 3. Close period (approval). |
| Alternatives and exceptions | Reopening only with Owner approval and audit |
| Records affected | accounting_periods, journals |
| Approvals | Owner or GM |
| Financial impact | Locks period |
| Audit events | period.closed, period.reopened |
| Completion | Period Closed |


### WF-20 Tenant transfer to another unit


| Element | Specification |
|---|---|
| Trigger | Tenant requests move to another unit |
| Actors | Rental Officer; Property Manager |
| Preconditions | Target unit available |
| Main steps | 1. Choose method: amendment replacing unit (same agreement) or termination plus new agreement (D-13). 2. Move-out inspection of old unit; move-in of new unit. 3. Prorated billing for both units by dates. 4. Deposit transferred (difference topped up or refunded with approval). |
| Alternatives and exceptions | Damage in old unit deducted before transfer |
| Records affected | agreements/amendments, inspections, deposit_transactions, invoices |
| Approvals | Amendment or new agreement approval; deposit transfer |
| Financial impact | Proration; deposit transfer |
| Audit events | agreement.unit_transferred, deposit.transferred |
| Completion | Tenant billed for the new unit; old unit released |


# 10. Billing and Payment Logic

This chapter specifies the calculation and control logic behind modules PRC, BILL and PAY. All amounts are illustrative. Calculations use Python Decimal and PostgreSQL NUMERIC; final amounts are rounded half-up to the currency minor unit (USD 0.01, KHR 1) per line unless configured otherwise.


## 10.1 Monetary Concepts


| Concept | Definition | Source | Example (May 2027, one unit, rent 600 USD due 5 May) |
|---|---|---|---|
| Contractual rent | Rent the agreement entitles the landlord to for a period, per the effective schedule version | rental_schedule_versions | 600.00 for May |
| Invoiced rent | Rent on issued invoices for a billing period (after discounts and credit notes when shown “net”) | invoice_lines | 600.00 invoiced on 25 April for May |
| Recognised revenue | Revenue posted to the ledger for the period the rent covers (accrual basis, D-17) | journal_lines on income accounts | 600.00 recognised in May |
| Collected cash | Money received in a period, regardless of which invoice or period it settles | payments | 400.00 received 8 May; 200.00 received 2 June |
| Outstanding receivable | Issued invoice amounts not yet settled by allocations or credit notes, at a date | invoices − allocations − credit notes | 200.00 at 31 May; 0.00 at 2 June |
| Tenant credit | Money received but not yet allocated (advance, overpayment, unidentified) — a liability | tenant_credits | — |
| Deposit held | Security deposit liability balance | deposit_transactions | 1,200.00 (not revenue) |

Reports and dashboards always label which measure they show (BR-RPT-001).


## 10.2 Rental Schedules and Versioning

A rental schedule belongs to an agreement and has versions. Each version contains charge lines: charge code (rent, service, parking, common area, internet, other), unit (or agreement-level), amount or rate, currency, frequency, start and end dates, proration method, tax code, discount or promotion reference. Version 1 is created on approval; each amendment, escalation (if not pre-scheduled), or renewal creates a new version effective from a date. Versions used for invoicing are immutable (BR-PRC-001). Pre-agreed escalations and rent-free periods are dated lines inside a version, so no amendment is needed when they occur.


## 10.3 Billing Periods and Due Dates


| Rule | Default | Alternative (decision) |
|---|---|---|
| Period anchoring (monthly) | Calendar month: first period from start date to month end (prorated), then full calendar months | Anniversary: periods start on the agreement start day each month (D-02) |
| Billing in advance or arrears | Rent and fixed charges in advance; metered utilities in arrears | Configurable per charge code |
| Invoice issue date | Configurable days before period start (default 5 days) | — |
| Due date | Due day of the period’s first month (default 5); if the day does not exist, last day of month (BR-PRC-003) | Due N days after issue |
| Grace period | Default 5 days after due date (per agreement) | — |
| Quarterly / annual | Periods by calendar quarter/year or anniversary; proration of first and last periods by days | — |
| Daily / weekly | Charged per night/day or per 7 days; partial weeks charged as days at daily rate (weekly rate ÷ 7) | Minimum charge configurable |

Month-end anchoring under anniversary billing: an agreement starting on the 31st has periods starting on the last day of shorter months (e.g., 31 Jan, 28/29 Feb, 31 Mar). Leap years: February has 29 days in leap years (2028, 2032); day counts always use the actual calendar; annual proration divides by 366 in periods that include 29 February when the “actual days in year” method is used.


## 10.4 Proration


| Method | Formula for monthly amount M, d days occupied in a month with D days | Notes |
|---|---|---|
| Actual days (default, D-03) | M × d ÷ D | Fair across month lengths |
| 30-day basis | M × min(d, 30) ÷ 30; a full calendar month is always M | Simple; differs in 28/29/31-day months |
| Daily rate fixed in agreement | rate × d | Short-term rentals |
| Annual amount A, actual/actual | A × d ÷ (days in year: 365 or 366) | Annual or quarterly billing |

Days are counted inclusive of the start date and inclusive of the end date (move-out day counts as occupied unless the agreement says otherwise, D-03). Proration applies to move-in, move-out, mid-period changes, rent-free periods (amount zero for those days), and promotions.


## 10.5 Recurring Invoice Generation and Duplicate Prevention

A billing run is created for a period and scope with an idempotency key; re-submitting the same key returns the same run.

Eligible agreements: status Active or Scheduled with periods overlapping the billing period; not suspended; schedule version effective.

For each agreement, unit and charge line: compute the period segment(s) and amounts (proration, escalation, rent-free, discounts).

Duplicate check: a candidate line is skipped if a non-cancelled invoice line already exists for the same agreement, unit, charge code and period start. The database enforces this with a partial unique index (Section 15.5, BR-BILL-001); concurrent runs therefore cannot both insert the line.

Preview shows candidates, totals per property, warnings (missing meter readings, agreements ending, inactive tax codes) and exclusions; nothing is persisted except the run header.

Commit creates invoices per agreement (or per tenant if configured, D-16) in transactions of up to 100 agreements; each transaction assigns numbers, inserts lines, updates balances and posts journals. A failure rolls back that transaction only and is reported; re-running the run creates only missing invoices.

Utilities are added only from validated, unbilled reading periods (BR-UTIL-001, BR-BILL-001).


## 10.6 Payment Allocation

Default order (configurable, D-04): (1) invoices with the oldest due date first; (2) within the same due date, by charge type priority: late fees and penalties → utilities → service and other charges → rent; (3) within an invoice, lines in the same priority. Deposit request invoices are allocated only when explicitly selected (so ordinary payments do not silently become deposits). The cashier may change the proposed allocation if the tenant specifies invoices; accountants may reallocate later (audited).

Rules: Σ allocations ≤ payment amount (in invoice currency after conversion); allocation to an invoice ≤ its outstanding amount; any remainder becomes tenant credit; allocations and invoice statuses update in one transaction with row locks on the invoices (BR-PAY-002).


## 10.7 Partial, Advance, Over- and Unallocated Payments


| Case | Handling | Accounting |
|---|---|---|
| Partial payment | Allocated; invoice Partially Paid | Dr Cash / Cr AR |
| Advance payment for future periods | Held as advance rent (if designated for future rent under the agreement) or tenant credit; applied when invoices are issued | Dr Cash / Cr Advance rent liability (or Tenant credit) |
| Overpayment | Excess as tenant credit; allocated to next invoices or refunded after approval | Dr Cash / Cr Tenant credit |
| Unidentified bank transfer | Recorded to an “unidentified receipts” holding tenant; reassigned when identified | Dr Bank / Cr Unidentified receipts (liability) |


## 10.8 Currency Conversion and Rounding

Invoices have one currency (default USD; KHR allowed per agreement, D-01).

A payment in another currency stores: tendered amount and currency, exchange rate and source, converted amount = round(tendered ÷ rate or × rate, invoice currency minor unit).

The fractional residue below the minor unit is recorded as a conversion rounding difference (posted to an exchange rounding account).

Cash rounding for KHR (e.g., to 100 riel) is applied only for cash tender when configured; the difference is recorded on the receipt.

Receipts show both the tendered and the applied amounts.


## 10.9 Reversals and Refunds

Reversals keep the original payment and receipt, create a reversal record, reverse allocations (invoices reopened) and post a reversing journal dated in an open period (BR-PAY-006). Refunds of tenant credit or overpayments require approval and a payout record; refunds cannot exceed available credit. A payment whose allocations have been followed by a refund of resulting credit cannot be reversed until the refund is reversed or resolved.


## 10.10 Corrections After Issue, Payment or Posting


| Situation | Correction | Effect |
|---|---|---|
| Issued, unpaid, open period, wrong invoice | Controlled cancellation (approval) | Status Cancelled; reversing journal; number kept |
| Issued and partly/fully paid, over-billed | Credit note referencing lines | Outstanding reduced; excess becomes tenant credit |
| Under-billed | Additional invoice or adjustment line in next invoice, referencing the original | New receivable |
| Period closed | Credit note or adjustment dated in the current open period | Prior period unchanged |
| Retroactive rent change | Difference per issued period proposed as credit note or charge (BR-PRC-004) | Issued invoices unchanged |


## 10.11 Late Fees

Late fees apply only if the agreement contains a late-fee rule (fixed amount, percentage of overdue amount, or daily rate with cap), after due date + grace. The nightly job proposes late-fee invoices; issuing automatically is a configuration option (D-06). Waivers require approval within limits. Legal limits on late-payment charges must be verified (V-03).


## 10.12 Worked Examples (manually verified)


| # | Scenario | Inputs | Calculation | Expected result |
|---|---|---|---|---|
| E1 | First-month proration, 30-day month | Rent 600.00 USD; move-in 11 Jun 2027; actual-days method | 600 × 20 ÷ 30 | June rent 400.00 |
| E2 | Proration, 31-day month | Rent 750.00; move-in 17 Jul 2027 | 750 × 15 ÷ 31 = 362.903… | 362.90 |
| E3 | Leap-year February | Rent 580.00; move-in 15 Feb 2028 (29-day month) | 580 × 15 ÷ 29 | 300.00 |
| E4 | Same as E2 with 30-day basis | Rent 750.00; 15 days | 750 × 15 ÷ 30 | 375.00 |
| E5 | Move-out proration | Rent 600.00; move-out 10 Jun 2027 (inclusive) | 600 × 10 ÷ 30 | 200.00 |
| E6 | Mid-month escalation | Rent 1,000.00 to 1,050.00 from 16 Mar 2028 (31 days) | 1,000 × 15 ÷ 31 = 483.870…; 1,050 × 16 ÷ 31 = 541.935… | Lines 483.87 + 541.94 = 1,025.81 |
| E7 | Short-term daily rental | 3 nights at 35.00 | 3 × 35.00 | 105.00 |
| E8 | Annual rent, leap year | Annual 12,000.00; 1 Jan–29 Feb 2028 (60 days); actual/actual | 12,000 × 60 ÷ 366 = 1,967.213… | 1,967.21 |
| E9 | Due day 31 | Due day 31; billing for Apr 2027 and Feb 2028 | Last day of month | 30 Apr 2027; 29 Feb 2028 |
| E10 | Allocation across invoices | INV-A rent 600.00 due 5 May; INV-B utilities 45.50 due 5 May; INV-C rent 600.00 due 5 Jun; payment 900.00 on 10 Jun | Oldest due first; utilities before rent on same date | INV-B 45.50 (paid), INV-A 600.00 (paid), INV-C 254.50 (partially paid, outstanding 345.50) |
| E11 | Overpayment | Outstanding 600.00; payment 700.00 | 700 − 600 | Invoice paid; tenant credit 100.00 |
| E12 | KHR payment for USD invoice | Invoice 600.00 USD; payment 1,230,000 KHR at 4,100 KHR/USD | 1,230,000 ÷ 4,100 | 300.00 USD applied; outstanding 300.00 |
| E13 | KHR conversion with rounding | Payment 1,000,000 KHR at 4,100 | 1,000,000 ÷ 4,100 = 243.902439… | 243.90 USD applied; rounding difference 0.002439 USD recorded |
| E14 | Late fee (illustrative rule 2 % of overdue rent, once) | Rent 600.00 unpaid; due 5 Jun; grace 5 days; run on 11 Jun | 600 × 2 % | Late-fee proposal 12.00 |
| E15 | Credit note after payment | Invoice 600.00 paid; over-billed 50.00 | Credit note 50.00 | Invoice Paid (net 550.00); tenant credit 50.00 |


# 11. Deposit Management

Security deposits and advance rent are liabilities — money held for the tenant — and are kept separate from rental income (BR-DEP-001, BR-DEP-005). Rules for holding, deducting from and refunding deposits, and any interest or time limits, must be verified against current Cambodian law and the agreement (V-04).


## 11.1 Deposit Lifecycle

Figure 11. Deposit Lifecycle


## 11.2 Deposit Transaction Types


| Type | Effect on balance | Typical source | Journal (Section 13) |
|---|---|---|---|
| RECEIPT | + | Payment allocated to deposit request | J3 |
| TOP_UP | + | Increased deposit after rent increase | J3 |
| TRANSFER_IN / TRANSFER_OUT | + / − | Renewal or move to another agreement | Internal reclassification between agreement subledgers (no cash) |
| DEDUCTION_APPLIED | − | Approved deduction applied to an invoice (unpaid rent, utilities) or to damage charges | J9 |
| REFUND | − | Refund paid | J10 |
| FORFEIT | − | Contractually forfeited amount (only if the agreement provides and verified, V-04) | Dr Deposit liability / Cr Other income |
| ADJUSTMENT | ± | Correction with approval | As appropriate |

Balance = Σ transactions per deposit (tenant, agreement, currency); it cannot be negative (BR-DEP-002). The deposit subledger total reconciles to the Security Deposit Liability account daily (BR-ACC-003).


## 11.3 Scenario Handling


| Scenario | Handling | Approvals |
|---|---|---|
| Agreement is renewed | Deposit carried to the renewal term by TRANSFER_OUT/TRANSFER_IN; if the renewal requires a higher deposit, a top-up request is issued; if lower, the excess is refunded or held as tenant credit by approval | Renewal approval; refund approval for excess |
| Tenant moves to another unit | Move-out inspection of the old unit; approved deductions applied; remaining balance transferred to the new agreement; difference topped up or refunded | Deduction and transfer approval |
| Early termination | Final billing to end date; contractual termination fee (if any) invoiced; deposit applied to outstanding amounts and approved damage; refund remainder; whether a deposit may be forfeited for early termination depends on the contract and law (V-04) | Termination, deductions, refund |
| Tenant has unpaid rent | At settlement, approved DEDUCTION_APPLIED against the unpaid invoices (allocation from deposit); never automatic during the tenancy unless the agreement allows and approval is given | Deduction approval |
| Property damage identified | Damage recorded in move-out inspection with photos and cost estimate or invoice; deduction proposed; tenant informed; approved amount applied | Deduction approval (limit) |
| Refund partially approved | Approved deductions applied; undisputed balance refunded; disputed part held in InSettlement/Disputed until resolved | Partial approval |
| Deposit transferred to a new agreement | Paired transfer transactions with references, no new receipt; settlement statement for the old agreement shows the transfer | Transfer approval |
| Deductions exceed deposit | Deposit applied fully; shortfall invoiced to the tenant | Approval |
| Tenant cannot be reached for refund | Refund approved but unpaid; liability remains; reminders; treatment of long-unclaimed funds to verify (V-04) | — |


## 11.4 Settlement Statement

The statement (EN/KM) shows: tenant, agreement, units, move-out date; deposit received and transfers; deductions by category with reasons, evidence references and approval; amounts applied to invoices; refund due or amount owed; payment method and date of refund; signatures or acknowledgement.

Illustrative settlement: deposit held 1,200.00 USD. Approved deductions: unpaid June rent 200.00 (applied to INV-0612), final electricity 36.00 (applied to INV-0630), damaged door 150.00 (charged and applied). Total deductions 386.00. Refund due 1,200.00 − 386.00 = 814.00 USD.


## 11.5 Advance Rent

Advance rent (rent paid for future periods under the agreement, e.g., “first and last month” or six months in advance) is recorded as advance rent liability when received. When the invoice for a covered period is issued, the system applies the advance to that invoice (Dr Advance rent liability / Cr Accounts receivable), so revenue is recognised in that period through the normal invoice entry (Dr AR / Cr Rental income). “Last month’s rent” is held until the final period. Advance amounts are never recognised as revenue in full when received (BR-DEP-005).

Illustrative: tenant pays 3,600.00 USD on 25 Dec 2027 for January–June 2028 at 600.00/month. 25 Dec: liability 3,600.00. Each month: invoice 600.00 issued (revenue 600.00) and 600.00 applied from advance; liability decreases to 3,000.00, 2,400.00 … 0.00 by June.


## 11.6 Controls

Deposits are invoiced as deposit requests and are allocated only by explicit selection (Section 10.6).

Deductions require category, reason, evidence (photos, invoices) and approval within limits; refunds require approval by a different user (BR-DEP-003, BR-SEC-003).

Deposit reports: held, received, refunds, deductions, outstanding settlements (RPT-25 to RPT-29).

Daily reconciliation to the liability account; differences alert the Accountant.


# 12. Utility Billing

Utility rates are business configuration. Where the business re-bills electricity or water from a supplier, any applicable tariff rules or limits on resale prices must be verified with the supplier and authorities (V-07); the system does not assume any tariff is legally prescribed (BR-UTIL-004).


## 12.1 Billing Methods


| Method | Use | Calculation |
|---|---|---|
| Meter-based | Unit has its own meter (electricity, water, gas) | Consumption = (current − previous) × meter multiplier; charge = consumption × rate, or Σ tiers |
| Fixed charge | Internet package, waste collection, building services | Fixed amount per unit or agreement per period, prorated like rent if configured |
| Shared cost | Common meter, building-wide services, shared rooms | Pool amount allocated by a documented method |
| Included in rent | Utilities included in rent | No utility line; consumption may still be recorded for monitoring |


## 12.2 Meter Readings

Each reading stores meter, unit, reading date and time, value, previous reading reference, consumption, reader, evidence photo, source (manual/import), status (Valid, Estimated, Corrected, Replaced) and version. Validation (BR-UTIL-001):

Current ≥ previous, and reading date after previous reading date.

Consumption above a configurable threshold (default 3 × the 6-period average) or zero for an occupied unit is flagged for review.

Meter replacement: record closing reading of the old meter and opening reading of the new meter on the same date; consumption = (old closing − old previous) + (new current − new opening).

Rollover: when a meter passes its maximum (e.g., 99,999 → 00,012), consumption = (max + 1 − previous) + current, recorded through the rollover workflow with approval.

Correction: creates a new version with reason and approval; if already billed, the difference produces a credit note or adjustment line (BR-UTIL-002).

Estimate: when access is impossible, an estimate (average consumption) may be billed with approval and flagged; the next actual reading corrects it.


## 12.3 Rates

Rates have utility, property (or company), method (flat per unit of consumption, tiered blocks, fixed monthly, minimum charge), currency, effective dates, source reference (supplier bill or contract) and status. The rate effective on the reading end date applies; if a rate changes within a reading period, the consumption is split by days (configurable) or the end-date rate is applied (D-09 covers related choices).


## 12.4 Shared-Cost Allocation


| Basis | Share of unit i | Typical use |
|---|---|---|
| Unit count | 1 ÷ number of participating units | Waste collection, security |
| Occupancy | Occupied days of i ÷ Σ occupied days | Shared water for rooms |
| Floor area | Area of i ÷ Σ area | Common-area electricity in offices |
| Recorded consumption | Sub-meter consumption of i ÷ Σ sub-meter consumption | Main meter with sub-meters (difference = common loss) |
| Other documented method | Formula and weights recorded with the pool | Agreed allocation keys |

Vacant units: by default the landlord bears the share of vacant units (posted as property expense); redistribution to occupied units only if the agreements allow (D-09).

Rounding rule (BR-UTIL-003): compute each share to 6 decimals, round down to the minor unit, then distribute the remaining cents one by one to units with the largest fractional remainders (ties broken by unit code). Σ shares always equals the pool amount.


## 12.5 Worked Examples (manually verified; rates illustrative)


| # | Scenario | Inputs | Calculation | Expected |
|---|---|---|---|---|
| U1 | Flat rate electricity | Previous 1,250 kWh; current 1,430 kWh; rate 0.20 USD/kWh | 180 × 0.20 | Consumption 180; charge 36.00 |
| U2 | Tiered water | Consumption 23 m³; tiers 0–10 at 0.30, 11–20 at 0.45, > 20 at 0.60 | 10 × 0.30 + 10 × 0.45 + 3 × 0.60 = 3.00 + 4.50 + 1.80 | 9.30 |
| U3 | Meter replacement | Old meter previous 5,100, closing 5,160; new meter opening 0, current 75 | (5,160 − 5,100) + (75 − 0) | Consumption 135 |
| U4 | Shared by unit count with rounding | Pool 100.00 USD; 3 units A-01, A-02, A-03 | 33.333… each; floor 33.33 × 3 = 99.99; 1 cent to largest remainder, tie → A-01 | A-01 33.34; A-02 33.33; A-03 33.33; total 100.00 |
| U5 | Shared by floor area | Pool 250.00; areas 120, 80, 50 m² (total 250) | 250 × 120/250, × 80/250, × 50/250 | 120.00, 80.00, 50.00 |
| U6 | Shared by occupancy days | Pool 90.00; June; unit X occupied 30 days, unit Y 15 days | 90 × 30/45; 90 × 15/45 | X 60.00; Y 30.00 |
| U7 | Lower reading | Previous 1,250; entered 1,180 | Validation | Rejected: READING_BELOW_PREVIOUS |
| U8 | KHR rate | Consumption 180 kWh; rate 820 KHR/kWh; KHR invoice | 180 × 820 | 147,600 KHR |


## 12.6 Utility Invoicing and Tracking

Utility charges are added to the monthly invoice as separate lines (default) or issued as a separate utility invoice (configurable per property). Each billed reading period is linked to its invoice line so it cannot be billed twice (BR-BILL-001). Utility payments follow the normal allocation rules (utilities have priority over rent within the same due date by default). Reports RPT-30 to RPT-34 show readings, consumption, charges, collection status and shared allocations.


# 13. Accounting Integration

The system includes a double-entry ledger fed automatically by rental transactions. It can be the book of record for SMEs, or journals can be exported to an external accounting system (D-10). No compliance with a particular accounting standard is claimed; the applicable framework (for example the Cambodian standards for SMEs or full standards) and the treatment of revenue, deposits, capital expenditure and bad debts must be confirmed by the company’s accountant (V-06). Tax accounts are used only if tax codes are configured and verified (V-10, V-11).


## 13.1 Illustrative Chart of Accounts


| Code | Account | Type |
|---|---|---|
| 1000 | Cash on hand – USD / KHR (one per currency and cash point) | Asset |
| 1010 | Bank accounts (one per bank account) | Asset |
| 1100 | Accounts receivable – tenants | Asset |
| 1150 | Allowance for doubtful receivables (if used) | Contra-asset |
| 1500 | Property, equipment and improvements (if capitalised) | Asset |
| 2000 | Accounts payable – vendors | Liability |
| 2100 | Security deposits held | Liability |
| 2110 | Advance rent received | Liability |
| 2115 | Rent billed in advance (deferred revenue) | Liability |
| 2120 | Tenant credits (unapplied and overpayments) | Liability |
| 2130 | Unidentified receipts | Liability |
| 2200 | Taxes payable (only if verified tax codes configured) | Liability |
| 4000 | Rental income | Revenue |
| 4100 | Service and common-area charge income | Revenue |
| 4200 | Utility recovery income | Revenue |
| 4300 | Late-fee income | Revenue |
| 4400 | Damage recovery and other tenant charges | Revenue |
| 5000 | Utility costs (landlord-paid supplier bills) | Expense |
| 5100 | Repairs and maintenance expense | Expense |
| 5200 | Operating expenses (cleaning, insurance, management fees, shared areas) | Expense |
| 5300 | Bad debt expense | Expense |
| 5900 | Exchange and rounding differences | Expense/Income |

Account codes, names and structure are illustrative and must be confirmed by the accountant. Each business event maps to accounts through account mappings (charge code, payment method, deposit type, expense category, tax code), configurable per company and optionally per property.


## 13.2 Posting Principles

Every financial event posts a journal in the same database transaction as the event; if posting fails, the event fails (BR-ACC-001).

Each journal balances per currency (Σ debit = Σ credit), enforced by service validation and a deferred constraint trigger.

Journals carry source document type and ID, property, unit and agreement dimensions, posting date and accounting period.

Posted journals are immutable; corrections use reversing journals and new entries (BR-ACC-004).

Closed periods accept no postings; reopening needs Owner approval (BR-ACC-005).

Multi-currency: journals are recorded in transaction currency with the functional-currency equivalent at the stored rate; revaluation of foreign-currency balances, if required, is a period-end procedure to be confirmed (V-06).

Revenue timing (default, D-17): rent invoices issued before their period are credited to Rent billed in advance and released to Rental income on the first day of the period by an automatic journal; invoices issued within the period credit income directly. SMEs may choose “recognise on invoice date” for simplicity.

Deposit request invoices are non-posting requests; the liability is recognised when money is received.


## 13.3 Example Journal Entries

Amounts in USD and illustrative.


| # | Event | Debit | Credit | Amount |
|---|---|---|---|---|
| J1 | Rental invoice issued within the period (rent 600.00, electricity 36.00) | 1100 Accounts receivable 636.00 | 4000 Rental income 600.00; 4200 Utility recovery income 36.00 | 636.00 |
| J1b | Rental invoice issued 25 April for May (rent 600.00) | 1100 Accounts receivable 600.00 | 2115 Rent billed in advance 600.00 | 600.00 |
| J2 | Rent payment received in cash (636.00) | 1000 Cash on hand 636.00 | 1100 Accounts receivable 636.00 | 636.00 |
| J2b | Overpayment by bank (700.00 against 600.00 outstanding) | 1010 Bank 700.00 | 1100 Accounts receivable 600.00; 2120 Tenant credits 100.00 | 700.00 |
| J3 | Security deposit received by bank (1,200.00) | 1010 Bank 1,200.00 | 2100 Security deposits held 1,200.00 | 1,200.00 |
| J4 | Advance rent received for Jan–Jun (3,600.00) | 1010 Bank 3,600.00 | 2110 Advance rent received 3,600.00 | 3,600.00 |
| J5 | Revenue recognition: release of rent billed in advance on 1 May (from J1b) | 2115 Rent billed in advance 600.00 | 4000 Rental income 600.00 | 600.00 |
| J5b | Application of advance rent to January invoice (invoice posted as J1: Dr AR / Cr Rental income 600.00) | 2110 Advance rent received 600.00 | 1100 Accounts receivable 600.00 | 600.00 |
| J6 | Utility billing: supplier bill for building electricity (500.00), then re-billed to tenants (on invoices, J1 pattern) | 5000 Utility costs 500.00 | 2000 Accounts payable 500.00 | 500.00 |
| J7 | Utility payment: tenant pays utility invoice (36.00); landlord pays supplier (500.00) | 1010 Bank 36.00; 2000 Accounts payable 500.00 | 1100 Accounts receivable 36.00; 1010 Bank 500.00 | 36.00 / 500.00 |
| J8 | Maintenance expense (contractor invoice 150.00) | 5100 Repairs and maintenance 150.00 | 2000 Accounts payable 150.00 | 150.00 |
| J9 | Deposit deduction: damage charge invoiced (150.00) and deposit applied to unpaid rent 200.00, electricity 36.00 and damage 150.00 | 1100 Accounts receivable 150.00; then 2100 Security deposits held 386.00 | 4400 Damage recovery 150.00; then 1100 Accounts receivable 386.00 | 150.00 / 386.00 |
| J10 | Deposit refund paid (814.00) | 2100 Security deposits held 814.00 | 1010 Bank 814.00 | 814.00 |
| J11 | Credit note 50.00 on an open invoice (or on a paid invoice) | 4000 Rental income 50.00 | 1100 Accounts receivable 50.00 (open) or 2120 Tenant credits 50.00 (paid) | 50.00 |
| J12 | Payment reversal (bounced transfer 636.00) | 1100 Accounts receivable 636.00 | 1010 Bank 636.00 | 636.00 |
| J13 | Bad debt write-off (200.00, direct method; or against allowance if used) | 5300 Bad debt expense 200.00 (or 1150 Allowance) | 1100 Accounts receivable 200.00 | 200.00 |
| J14 | Refund of tenant credit (100.00) | 2120 Tenant credits 100.00 | 1010 Bank 100.00 | 100.00 |
| J15 | KHR payment conversion rounding (0.002439 USD residue accumulated) | 5900 Exchange and rounding (when ≥ 0.01 accumulated per period) | 1100 Accounts receivable | per period |


## 13.4 Connection Between Rental Records and Accounting


| Subledger | Control account | Reconciliation rule |
|---|---|---|
| Invoices − allocations − credit notes − deposit/advance applications | 1100 Accounts receivable | Equal at any date (BR-ACC-003) |
| Deposit transactions | 2100 Security deposits held | Equal |
| Advance rent balances | 2110 Advance rent received | Equal |
| Future-period invoice amounts not yet released | 2115 Rent billed in advance | Equal |
| Tenant credits | 2120 Tenant credits | Equal |
| Cashier sessions and bank receipts | 1000, 1010 | Cash counts; bank reconciliation |
| Expenses − payments | 2000 Accounts payable | Equal |

A nightly job compares each subledger with its control account and reports differences on the accountant’s dashboard; period close is blocked while differences exist (WF-19).


## 13.5 Bank Reconciliation

Bank statements are imported as CSV (format per bank, DP-03) into bank_transactions. Matching proposes links to payments (amount, date ± 3 days, reference), refunds and vendor payments. Unmatched items are resolved by recording missing transactions (e.g., bank charges) or investigating. A reconciliation record stores statement balance, ledger balance, matched and outstanding items, and the reconciler and reviewer.


## 13.6 Financial Statements and Period Closing

Trial balance, general ledger, profit and loss, balance sheet and cash flow statement (indirect method by default) are produced from posted journals with property and branch dimensions. Period closing (WF-19) checks: no draft documents for the period, advance-rent releases posted, subledger reconciliations zero, bank reconciliations completed; then the period is locked.


## 13.7 External Accounting System Option

When an external system is the book of record (D-10), the same journals are produced in the RMS ledger for control and exported daily or monthly as balanced CSV files (date, account code mapped to the external chart, dimensions, debit, credit, currency, rate, source reference). Export batches are numbered, cannot be exported twice without explicit re-export, and include a control total. API integration with a specific accounting product is a Phase 6 option.


# 14. System Architecture


## 14.1 Approach

Modular monolith (recommended). One FastAPI codebase deployed as an API service and a worker service, one PostgreSQL database, a Next.js frontend and private object storage for files. Modules are Python packages with service interfaces; a module never writes another module’s tables directly. One database keeps financial operations (invoice + journal, payment + allocation + receipt + journal) in single ACID transactions. Separate services would add distributed-transaction problems without benefit at SME scale; Section 14.9 lists conditions for extraction later.


## 14.2 Technology Stack


| Layer | Technology | Responsibility |
|---|---|---|
| Frontend | Next.js (App Router), React, TypeScript, Tailwind CSS, shadcn/ui | Pages, layout, role-based navigation; no business calculation |
| Forms and tables | React Hook Form + Zod; TanStack Table | Input UX and client validation; server-side paginated tables |
| Charts | Recharts | Dashboard and report charts |
| i18n | next-intl (UI); Babel/ICU (backend documents) | English and Khmer |
| Backend | Python 3.12, FastAPI, Pydantic v2 | REST API, validation, authorisation, business services |
| Data access | SQLAlchemy 2.0; Alembic | ORM, migrations |
| Database | PostgreSQL 16 (pgcrypto, btree_gist, pg_trgm, citext) | System of record |
| Background jobs | Procrastinate (PostgreSQL-based queue, enqueued in the same transaction) — recommended; Celery + Redis as alternative at larger scale | Billing runs, PDFs, notifications, reconciliations, imports |
| Scheduler | Procrastinate periodic tasks | Nightly overdue, reminders, advance-rent release, reconciliation, audit verification |
| PDF | WeasyPrint with Jinja2 templates and embedded Khmer fonts (Noto Sans/Serif Khmer) | Invoices, receipts, agreements, statements, reports |
| Spreadsheets | XlsxWriter, openpyxl, csv | Exports and imports |
| Files | S3-compatible object storage (AWS S3 or MinIO), ClamAV scanning | Documents and photos |
| Email / messaging | SMTP or email API provider; SMS/messaging adapters after confirmation (DP-04) | Notifications |
| Observability | Structured JSON logs, OpenTelemetry, Prometheus/Grafana or managed APM, Sentry | Monitoring and alerting |
| Delivery | Git and GitHub, GitHub Actions, Docker, Docker Compose (dev/test and small production), container platform for larger deployments | CI/CD and deployment |


## 14.3 High-Level Architecture

Figure 12. High-Level Architecture


## 14.4 Backend Modules


| Module (package) | Responsibilities | Main tables |
|---|---|---|
| identity | Auth, users, roles, permissions, scopes, approval limits, sessions | users, roles, permissions, user_roles, role_permissions, user_property_access, approval_limits |
| org | Companies, branches, currencies, exchange rates, sequences, tax/fee codes, templates, settings | companies, branches, exchange_rates, document_sequences, tax_codes, document_templates |
| properties | Properties, buildings, units, attributes, status, inventory | properties, buildings, rentable_units, unit_* |
| tenants | Tenants, contacts, relationships, documents, duplicates | tenants, tenant_* |
| agreements | Agreements, versions, parties, units, amendments, renewals, terminations, approvals | rental_agreements, agreement_* |
| pricing | Schedules, versions, charge lines, proration engine | rental_schedules, rental_schedule_versions, schedule_charge_lines |
| billing | Billing runs, invoices, credit notes, late fees | billing_runs, invoices, invoice_lines, credit_notes |
| payments | Payments, allocations, receipts, reversals, refunds, cashier sessions, tenant credits | payments, payment_allocations, receipts, refunds, cashier_sessions, tenant_credits |
| deposits | Deposits, transactions, deductions, refunds, advance rent | security_deposits, deposit_* |
| utilities | Meters, readings, rates, shared costs, utility billing | utility_, meter_readings, shared_cost_ |
| maintenance | Requests, work orders, contractors, schedules | maintenance_requests, work_orders, contractors |
| inspections | Move-in/out, inspections, photos, keys | inspections, inspection_*, key_handover_records |
| expenses | Expenses, vendors, budgets | expenses, vendors, property_budgets |
| accounting | Chart of accounts, mappings, posting service, journals, periods, bank reconciliation, statements | chart_of_accounts, journal_, accounting_periods, bank_ |
| reporting | Report definitions, queries, exports | report_jobs, export_logs |
| notifications | Rules, templates, deliveries | notifications, notification_* |
| documents | Attachments, versions, access logs | attachments, document_* |
| audit | Audit writer, hash chain, queries | audit_logs |

The posting service (accounting) is called synchronously inside the business transaction of billing, payments, deposits, utilities, maintenance and expenses; it is the only component that writes journal tables.


## 14.5 Request Flow

Figure 13. Request Flow


## 14.6 Payment Recording Flow

Figure 14. Payment Recording Flow


## 14.7 Billing Run Flow

Figure 15. Billing Run Flow


## 14.8 Authentication and Authorisation

Login issues a 15-minute access token (JWT with user ID, session ID) and an opaque rotating refresh token stored hashed in user_sessions and sent as HttpOnly, Secure, SameSite=Lax cookie. Every request: token verification → session active check → load permissions and scopes (cached per session, invalidated on change) → endpoint permission check → scope filter in queries → approval-limit and SoD checks in services → record-state checks. Optional TOTP MFA. Password reset via single-use tokens.


## 14.9 When to Extract Services

Consider separate services only for: a public tenant portal with very different load and security exposure (Phase 6, as a separate frontend with a restricted API), high-volume notification sending, or a multi-tenant SaaS offering with tenant isolation requirements. Until then, scale by adding API and worker containers and a read replica for reports.


# 15. Database Design


## 15.1 Design Principles

PostgreSQL 16, normalised to third normal form; reporting through views and materialised views.

Primary keys uuid (gen_random_uuid()); human-readable numbers (agreement, invoice, receipt) in separate unique columns.

Money NUMERIC(18,2); rates, quantities and intermediate values NUMERIC(18,6); meter readings NUMERIC(14,3); never floating point (CN-5). Every amount has a currency (char(3)).

date for business dates (periods, due dates); timestamptz for events (UTC, displayed Asia/Phnom_Penh); date-time ranges (tstzrange) for asset bookings.

Every business table has company_id; property-scoped tables have property_id (directly or via unit) for scope filtering.

Audit fields on mutable tables: created_at, created_by, updated_at, updated_by, row_version (optimistic locking). Append-only tables (journal lines, deposit transactions, audit logs, meter reading versions) have no update fields.

Soft deletion (deleted_at, deleted_by, delete_reason) only for master data never used in transactions (e.g., a tenant created in error); financial and contractual records are never deleted.

Sensitive values (identification numbers, bank accounts) stored encrypted (bytea) with a hash for duplicate detection and a masked display value.


## 15.2 Table Catalogue


| Domain | Table | Purpose |
|---|---|---|
| Organisation and access | companies, branches | Legal entities and operating branches |
|  | users, roles, permissions, user_roles, role_permissions | RBAC |
|  | user_property_access | Scope: user ↔ company/branch/property |
|  | approval_limits | Limits per user or role and action type |
|  | user_sessions | Refresh-token sessions |
|  | audit_logs | Append-only audit trail |
| Configuration | currencies, exchange_rates, document_sequences, tax_codes, fee_codes, charge_codes, document_templates, system_settings | Shared configuration |
| Properties and units | property_types, properties, buildings | Property structure |
|  | unit_types, unit_attribute_definitions, rentable_units, unit_attribute_values | Units with configurable attributes (EAV limited to attribute values; core fields are columns) |
|  | unit_status_history, unit_base_prices, unit_inventory_items | Status and price history; inventory |
| Tenants | tenants, tenant_contacts, tenant_addresses, tenant_documents (via attachments), tenant_relationships, tenant_notes | Tenant master data |
| Agreements | rental_agreements | Agreement header (number, type, status, family for renewals) |
|  | agreement_versions | Executed terms per version (dates, due day, grace, late-fee rule, notice, deposit requirement) |
|  | agreement_units | Units per agreement version with occupancy period |
|  | agreement_tenants | Parties and roles |
|  | agreement_amendments, renewal_offers, termination_requests | Change processes |
| Pricing and billing | rental_schedules, rental_schedule_versions, schedule_charge_lines | Versioned charges |
|  | billing_runs, invoices, invoice_lines, credit_notes, credit_note_lines | Billing documents |
| Payments | payments, payment_allocations, receipts, payment_reversals, tenant_credits, refunds, cashier_sessions, cash_counts | Collections |
| Deposits | security_deposits, deposit_transactions, deposit_deductions, deposit_refunds, advance_rent_balances | Deposit and advance subledgers |
| Utilities | utility_types, utility_meters, meter_readings, utility_rates, utility_rate_tiers, shared_cost_pools, shared_cost_allocations, utility_bills, utility_bill_lines | Utility billing |
| Maintenance and inspections | maintenance_requests, work_orders, work_order_materials, contractors, maintenance_schedules, inspections, inspection_items, inspection_photos, key_handover_records | Operations |
| Expenses and accounting | vendors, expense_categories, expenses, expense_lines, expense_payments, property_budgets, budget_lines, chart_of_accounts, account_mappings, accounting_periods, journal_entries, journal_lines, bank_accounts, bank_transactions, bank_reconciliations | Finance |
| Supporting | attachments, document_versions, document_access_logs, notifications, notification_rules, notification_templates, notification_deliveries, approval_requests, approval_history, import_batches, import_errors, export_logs, report_jobs, idempotency_keys | Platform |

Tables proposed in the brief but merged: property_documents and agreement_documents are represented by attachments (polymorphic link with category); maintenance_expenses are expenses linked to work orders; deposit_refunds keep payout details while the balance effect is a deposit_transactions row.


## 15.3 Data Dictionary (Key Tables)

Common columns (id uuid PK, company_id uuid NOT NULL FK companies, audit fields) are omitted unless relevant.

rentable_units


| Column | Type | Null | Default | Constraint / index | Meaning |
|---|---|---|---|---|---|
| property_id | uuid | No | — | FK properties; INDEX | Property |
| building_id | uuid | Yes | — | FK buildings | Building |
| unit_code | varchar(30) | No | — | UNIQUE (company_id, unit_code) | Code (BR-PROP-001) |
| unit_type_id | uuid | No | — | FK unit_types | Room, apartment, office, shop, warehouse, vehicle, equipment… |
| floor | varchar(10) | Yes | — | — | Floor label |
| size_value, size_unit | numeric(12,2), varchar(10) | Yes | — | CHECK size_value > 0 | Area (m²) or other measure |
| capacity | int | Yes | — | CHECK > 0 | Maximum occupancy / beds (shared-occupancy types) |
| furnishing | varchar(20) | Yes | — | CHECK in list | Unfurnished, semi, fully |
| default_deposit_amount | numeric(18,2) | Yes | — | CHECK ≥ 0 | Default deposit |
| currency | char(3) | No | ‘USD’ | — | Price currency |
| status | varchar(20) | No | ‘UNAVAILABLE’ | CHECK in (AVAILABLE, RESERVED, OCCUPIED, UNDER_MAINTENANCE, UNAVAILABLE, RETIRED) | Current status (BR-PROP-002) |
| deleted_at | timestamptz | Yes | — | — | Soft delete (never used units only) |

rental_agreements / agreement_versions


| Column | Type | Null | Default | Constraint / index | Meaning |
|---|---|---|---|---|---|
| agreement_no | varchar(30) | Yes | — | UNIQUE (company_id, agreement_no) | Assigned at approval |
| agreement_type | varchar(20) | No | — | CHECK in (FIXED_TERM, MONTH_TO_MONTH, SHORT_TERM, COMMERCIAL, ASSET) | Type |
| status | varchar(20) | No | ‘DRAFT’ | CHECK in statuses | Lifecycle (Section 6.6) |
| family_id | uuid | No | id | INDEX | Links renewals (terms) of the same tenancy |
| term_no | int | No | 1 | UNIQUE (family_id, term_no) | Renewal term number |
| current_version_id | uuid | Yes | — | FK agreement_versions | Effective version |
| agreement_versions: version_no | int | No | — | UNIQUE (agreement_id, version_no) | Version |
| start_date, end_date | date | No / Yes | — | CHECK end_date ≥ start_date | Term (end null for month-to-month) |
| due_day, grace_days | smallint | No | 5, 5 | CHECK due_day 1–31; grace ≥ 0 | Billing terms |
| proration_method | varchar(15) | No | ‘ACTUAL_DAYS’ | CHECK | BR-PRC-002 |
| billing_anchor | varchar(15) | No | ‘CALENDAR’ | CHECK (CALENDAR, ANNIVERSARY) | D-02 |
| deposit_required | numeric(18,2) | No | 0 | CHECK ≥ 0 | Deposit requirement |
| late_fee_rule | jsonb | Yes | — | validated schema | Late-fee definition (optional) |
| notice_days | int | Yes | — | CHECK ≥ 0 | Notice period |
| executed_at, executed_document_id | timestamptz, uuid | Yes | — | — | Signed version (immutable after set) |
| version_status | varchar(15) | No | ‘DRAFT’ | CHECK (DRAFT, APPROVED, EXECUTED, SUPERSEDED) | Version state |

invoices / invoice_lines


| Column | Type | Null | Default | Constraint / index | Meaning |
|---|---|---|---|---|---|
| invoice_no | varchar(30) | Yes | — | UNIQUE (company_id, invoice_no) | Assigned at issue |
| tenant_id, agreement_id | uuid | No / Yes | — | FKs; INDEX (tenant_id, status) | Billing party and agreement |
| invoice_type | varchar(20) | No | — | CHECK (RENT, UTILITY, SERVICE, DEPOSIT_REQUEST, ADVANCE_RENT, LATE_FEE, OTHER, MIXED) | Type |
| issue_date, due_date | date | No | — | CHECK due ≥ issue | Dates |
| period_start, period_end | date | Yes | — | — | Billing period |
| currency | char(3) | No | — | — | Currency |
| subtotal, discount_total, tax_total, total | numeric(18,2) | No | 0 | CHECK total = subtotal − discount_total + tax_total | Totals |
| paid_amount, credited_amount | numeric(18,2) | No | 0 | CHECK ≥ 0 | Maintained in transaction (BR-PAY-003) |
| outstanding | numeric(18,2) | No | — | GENERATED (total − paid − credited) STORED; CHECK ≥ 0 | Balance |
| status | varchar(20) | No | ‘DRAFT’ | CHECK | Draft, Issued, Partially Paid, Paid, Cancelled, Credited |
| billing_run_id | uuid | Yes | — | FK | Source run |
| invoice_lines: charge_code_id, unit_id | uuid | No / Yes | — | FKs | Charge and unit |
| schedule_line_id | uuid | Yes | — | FK schedule_charge_lines | Traceability to schedule version |
| meter_reading_id | uuid | Yes | — | UNIQUE when not cancelled | Utility period billed once |
| quantity, unit_price, discount, tax_amount, line_total | numeric | No | — | CHECK line_total = round(quantity × unit_price) − discount + tax_amount | Amounts |
| source | varchar(10) | No | ‘MANUAL’ | CHECK (SCHEDULE, UTILITY, MANUAL, ADJUSTMENT) | Origin |
| is_cancelled | boolean | No | false | — | Set when invoice cancelled (for unique index) |

payments / payment_allocations


| Column | Type | Null | Default | Constraint / index | Meaning |
|---|---|---|---|---|---|
| payment_no | varchar(30) | No | — | UNIQUE (company_id, payment_no) | Payment number |
| tenant_id | uuid | No | — | FK; INDEX | Payer |
| payment_date | date | No | — | — | Date received |
| amount, currency | numeric(18,2), char(3) | No | — | CHECK amount > 0 | Tendered |
| exchange_rate, rate_source | numeric(18,6), varchar(40) | Yes | — | required if currency ≠ invoice currency | Conversion |
| method | varchar(20) | No | — | CHECK | Cash, bank transfer, card, e-payment, other |
| reference | varchar(100) | Yes | — | INDEX (bank_account_id, reference) | Bank or transaction reference |
| status | varchar(15) | No | ‘COMPLETED’ | CHECK (PENDING, COMPLETED, REVERSED) | State |
| cashier_session_id | uuid | Yes | — | required for cash | Session |
| idempotency_key | varchar(100) | No | — | UNIQUE (company_id, idempotency_key) | Duplicate prevention |
| payment_allocations: invoice_id, amount, allocated_at, allocated_by | uuid, numeric(18,2) | No | — | CHECK amount ≠ 0; INDEX (invoice_id) | Allocation (negative rows used for reversals) |

security_deposits / deposit_transactions


| Column | Type | Null | Default | Constraint / index | Meaning |
|---|---|---|---|---|---|
| tenant_id, agreement_id | uuid | No | — | UNIQUE (agreement_id, currency) | One deposit account per agreement and currency |
| required_amount | numeric(18,2) | No | 0 | CHECK ≥ 0 | Requirement |
| balance | numeric(18,2) | No | 0 | CHECK ≥ 0 | Maintained = Σ transactions (BR-DEP-002) |
| status | varchar(15) | No | ‘REQUIRED’ | CHECK | Lifecycle (Section 11.1) |
| deposit_transactions: txn_type, amount, txn_date, source_type, source_id, approval_id | varchar, numeric(18,2), date, varchar, uuid, uuid | No/No/No/No/No/Yes | — | CHECK sign by type | Append-only ledger |

journal_entries / journal_lines


| Column | Type | Null | Default | Constraint / index | Meaning |
|---|---|---|---|---|---|
| journal_no | varchar(30) | No | — | UNIQUE (company_id, journal_no) | Number |
| posting_date | date | No | — | — | Date |
| period_id | uuid | No | — | FK accounting_periods (must be OPEN) | Period |
| source_type, source_id | varchar(30), uuid | No / Yes | — | UNIQUE (source_type, source_id, event) for automatic postings | Origin document; prevents double posting |
| status | varchar(10) | No | ‘POSTED’ | CHECK (POSTED, REVERSED) | State |
| reverses_journal_id | uuid | Yes | — | FK | Reversal link |
| journal_lines: account_id, debit, credit, currency, rate, functional_amount, property_id, unit_id, agreement_id, tenant_id | uuid, numeric | — | — | CHECK (debit = 0 OR credit = 0) AND debit ≥ 0 AND credit ≥ 0 | Lines with dimensions |


## 15.4 Representative DDL

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE rental_agreements (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id         uuid NOT NULL REFERENCES companies(id),
  branch_id          uuid NOT NULL REFERENCES branches(id),
  agreement_no       varchar(30),
  agreement_type     varchar(20) NOT NULL CHECK (agreement_type IN
                     ('FIXED_TERM','MONTH_TO_MONTH','SHORT_TERM','COMMERCIAL','ASSET')),
  status             varchar(20) NOT NULL DEFAULT 'DRAFT' CHECK (status IN
                     ('DRAFT','PENDING_APPROVAL','APPROVED','AWAITING_SIGNATURE','SCHEDULED',
                      'ACTIVE','RENEWED','TERMINATED','EXPIRED','CANCELLED')),
  family_id          uuid NOT NULL,
  term_no            int NOT NULL DEFAULT 1,
  primary_tenant_id  uuid NOT NULL REFERENCES tenants(id),
  currency           char(3) NOT NULL DEFAULT 'USD',
  current_version_id uuid,
  created_at         timestamptz NOT NULL DEFAULT now(),
  created_by         uuid NOT NULL REFERENCES users(id),
  updated_at         timestamptz,
  updated_by         uuid REFERENCES users(id),
  row_version        int NOT NULL DEFAULT 1,
  CONSTRAINT uq_agreement_no UNIQUE (company_id, agreement_no),
  CONSTRAINT uq_family_term UNIQUE (family_id, term_no)
);

CREATE TABLE agreement_versions (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  agreement_id     uuid NOT NULL REFERENCES rental_agreements(id),
  version_no       int NOT NULL,
  start_date       date NOT NULL,
  end_date         date,
  due_day          smallint NOT NULL DEFAULT 5 CHECK (due_day BETWEEN 1 AND 31),
  grace_days       smallint NOT NULL DEFAULT 5 CHECK (grace_days >= 0),
  proration_method varchar(15) NOT NULL DEFAULT 'ACTUAL_DAYS'
                   CHECK (proration_method IN ('ACTUAL_DAYS','DAYS_30','DAILY_RATE')),
  billing_anchor   varchar(15) NOT NULL DEFAULT 'CALENDAR' CHECK (billing_anchor IN ('CALENDAR','ANNIVERSARY')),
  deposit_required numeric(18,2) NOT NULL DEFAULT 0 CHECK (deposit_required >= 0),
  notice_days      int CHECK (notice_days >= 0),
  late_fee_rule    jsonb,
  version_status   varchar(15) NOT NULL DEFAULT 'DRAFT'
                   CHECK (version_status IN ('DRAFT','APPROVED','EXECUTED','SUPERSEDED')),
  effective_from   date NOT NULL,
  executed_at      timestamptz,
  created_at       timestamptz NOT NULL DEFAULT now(),
  created_by       uuid NOT NULL REFERENCES users(id),
  CONSTRAINT uq_agreement_version UNIQUE (agreement_id, version_no),
  CONSTRAINT ck_dates CHECK (end_date IS NULL OR end_date >= start_date)
);

-- Units per agreement with the period during which the unit is let.
CREATE TABLE agreement_units (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  agreement_id     uuid NOT NULL REFERENCES rental_agreements(id),
  unit_id          uuid NOT NULL REFERENCES rentable_units(id),
  occupancy_start  date NOT NULL,
  occupancy_end    date,                       -- NULL = open-ended
  blocking         boolean NOT NULL DEFAULT true, -- false when agreement cancelled/closed
  shared_capacity  boolean NOT NULL DEFAULT false,
  CONSTRAINT ck_occ CHECK (occupancy_end IS NULL OR occupancy_end >= occupancy_start),
  -- BR-AGR-002: no overlapping blocking periods for the same unit (exclusive units)
  CONSTRAINT ex_unit_overlap EXCLUDE USING gist (
      unit_id WITH =,
      daterange(occupancy_start, COALESCE(occupancy_end, 'infinity'::date), '[]') WITH &&)
      WHERE (blocking AND NOT shared_capacity)
);
-- `blocking` is maintained by the agreement service: true for PENDING_APPROVAL..ACTIVE,
-- false for CANCELLED, and occupancy_end is set on termination/expiry.

CREATE TABLE invoices (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id       uuid NOT NULL REFERENCES companies(id),
  property_id      uuid NOT NULL REFERENCES properties(id),
  invoice_no       varchar(30),
  tenant_id        uuid NOT NULL REFERENCES tenants(id),
  agreement_id     uuid REFERENCES rental_agreements(id),
  invoice_type     varchar(20) NOT NULL CHECK (invoice_type IN ('RENT','UTILITY','SERVICE',
                   'DEPOSIT_REQUEST','ADVANCE_RENT','LATE_FEE','OTHER','MIXED')),
  issue_date       date NOT NULL,
  due_date         date NOT NULL,
  period_start     date,
  period_end       date,
  currency         char(3) NOT NULL,
  subtotal         numeric(18,2) NOT NULL DEFAULT 0,
  discount_total   numeric(18,2) NOT NULL DEFAULT 0,
  tax_total        numeric(18,2) NOT NULL DEFAULT 0,
  total            numeric(18,2) NOT NULL DEFAULT 0,
  paid_amount      numeric(18,2) NOT NULL DEFAULT 0 CHECK (paid_amount >= 0),
  credited_amount  numeric(18,2) NOT NULL DEFAULT 0 CHECK (credited_amount >= 0),
  outstanding      numeric(18,2) GENERATED ALWAYS AS (total - paid_amount - credited_amount) STORED,
  status           varchar(20) NOT NULL DEFAULT 'DRAFT' CHECK (status IN
                   ('DRAFT','ISSUED','PARTIALLY_PAID','PAID','CANCELLED','CREDITED')),
  billing_run_id   uuid REFERENCES billing_runs(id),
  cancelled_reason text,
  created_at       timestamptz NOT NULL DEFAULT now(),
  created_by       uuid NOT NULL REFERENCES users(id),
  row_version      int NOT NULL DEFAULT 1,
  CONSTRAINT uq_invoice_no UNIQUE (company_id, invoice_no),
  CONSTRAINT ck_totals CHECK (total = subtotal - discount_total + tax_total),
  CONSTRAINT ck_outstanding CHECK (total - paid_amount - credited_amount >= 0),
  CONSTRAINT ck_due CHECK (due_date >= issue_date)
);
CREATE INDEX ix_invoices_tenant_open ON invoices (tenant_id, due_date)
  WHERE status IN ('ISSUED','PARTIALLY_PAID');

CREATE TABLE invoice_lines (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  invoice_id       uuid NOT NULL REFERENCES invoices(id),
  agreement_id     uuid REFERENCES rental_agreements(id),
  unit_id          uuid REFERENCES rentable_units(id),
  charge_code_id   uuid NOT NULL REFERENCES charge_codes(id),
  schedule_line_id uuid REFERENCES schedule_charge_lines(id),
  meter_reading_id uuid REFERENCES meter_readings(id),
  source           varchar(10) NOT NULL CHECK (source IN ('SCHEDULE','UTILITY','MANUAL','ADJUSTMENT')),
  period_start     date,
  period_end       date,
  description      varchar(300) NOT NULL,
  quantity         numeric(18,6) NOT NULL DEFAULT 1,
  unit_price       numeric(18,6) NOT NULL,
  discount         numeric(18,2) NOT NULL DEFAULT 0,
  tax_code_id      uuid REFERENCES tax_codes(id),
  tax_amount       numeric(18,2) NOT NULL DEFAULT 0,
  line_total       numeric(18,2) NOT NULL,
  is_cancelled     boolean NOT NULL DEFAULT false,
  adjusts_line_id  uuid REFERENCES invoice_lines(id)
);
-- BR-BILL-001: one recurring line per agreement, unit, charge and period
CREATE UNIQUE INDEX uq_recurring_line ON invoice_lines (agreement_id, unit_id, charge_code_id, period_start)
  WHERE source = 'SCHEDULE' AND NOT is_cancelled;
-- Each meter reading billed once
CREATE UNIQUE INDEX uq_utility_reading ON invoice_lines (meter_reading_id)
  WHERE meter_reading_id IS NOT NULL AND NOT is_cancelled;

CREATE TABLE payments (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id         uuid NOT NULL REFERENCES companies(id),
  branch_id          uuid NOT NULL REFERENCES branches(id),
  payment_no         varchar(30) NOT NULL,
  tenant_id          uuid NOT NULL REFERENCES tenants(id),
  payment_date       date NOT NULL,
  amount             numeric(18,2) NOT NULL CHECK (amount > 0),
  currency           char(3) NOT NULL,
  method             varchar(20) NOT NULL CHECK (method IN ('CASH','BANK_TRANSFER','CARD','E_PAYMENT','OTHER')),
  bank_account_id    uuid REFERENCES bank_accounts(id),
  reference          varchar(100),
  status             varchar(15) NOT NULL DEFAULT 'COMPLETED' CHECK (status IN ('PENDING','COMPLETED','REVERSED')),
  cashier_session_id uuid REFERENCES cashier_sessions(id),
  received_by        uuid NOT NULL REFERENCES users(id),
  idempotency_key    varchar(100) NOT NULL,
  created_at         timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_payment_no UNIQUE (company_id, payment_no),
  CONSTRAINT uq_payment_idem UNIQUE (company_id, idempotency_key),
  CONSTRAINT ck_cash_session CHECK (method <> 'CASH' OR cashier_session_id IS NOT NULL),
  CONSTRAINT ck_ref CHECK (method IN ('CASH') OR reference IS NOT NULL)
);

CREATE TABLE payment_allocations (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  payment_id       uuid NOT NULL REFERENCES payments(id),
  invoice_id       uuid NOT NULL REFERENCES invoices(id),
  amount           numeric(18,2) NOT NULL CHECK (amount <> 0),   -- negative rows reverse earlier allocations
  amount_in_payment_currency numeric(18,2) NOT NULL,
  reverses_allocation_id uuid REFERENCES payment_allocations(id),
  allocated_at     timestamptz NOT NULL DEFAULT now(),
  allocated_by     uuid NOT NULL REFERENCES users(id)
);
CREATE INDEX ix_alloc_invoice ON payment_allocations (invoice_id);
CREATE INDEX ix_alloc_payment ON payment_allocations (payment_id);

CREATE TABLE security_deposits (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id       uuid NOT NULL REFERENCES companies(id),
  tenant_id        uuid NOT NULL REFERENCES tenants(id),
  agreement_id     uuid NOT NULL REFERENCES rental_agreements(id),
  currency         char(3) NOT NULL,
  required_amount  numeric(18,2) NOT NULL DEFAULT 0 CHECK (required_amount >= 0),
  balance          numeric(18,2) NOT NULL DEFAULT 0 CHECK (balance >= 0),
  status           varchar(15) NOT NULL DEFAULT 'REQUIRED' CHECK (status IN
                   ('REQUIRED','PARTIALLY_HELD','HELD','WAIVED','IN_SETTLEMENT','DISPUTED','TRANSFERRED','CLOSED')),
  row_version      int NOT NULL DEFAULT 1,
  CONSTRAINT uq_deposit UNIQUE (agreement_id, currency)
);

CREATE TABLE deposit_transactions (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  deposit_id       uuid NOT NULL REFERENCES security_deposits(id),
  txn_type         varchar(20) NOT NULL CHECK (txn_type IN ('RECEIPT','TOP_UP','TRANSFER_IN','TRANSFER_OUT',
                   'DEDUCTION_APPLIED','REFUND','FORFEIT','ADJUSTMENT')),
  amount           numeric(18,2) NOT NULL,     -- signed
  txn_date         date NOT NULL,
  source_type      varchar(30) NOT NULL,
  source_id        uuid NOT NULL,
  approval_id      uuid REFERENCES approval_requests(id),
  journal_id       uuid REFERENCES journal_entries(id),
  created_at       timestamptz NOT NULL DEFAULT now(),
  created_by       uuid NOT NULL REFERENCES users(id),
  CONSTRAINT ck_sign CHECK (
    (txn_type IN ('RECEIPT','TOP_UP','TRANSFER_IN') AND amount > 0) OR
    (txn_type IN ('TRANSFER_OUT','DEDUCTION_APPLIED','REFUND','FORFEIT') AND amount < 0) OR
    (txn_type = 'ADJUSTMENT' AND amount <> 0)),
  CONSTRAINT ck_approval CHECK (txn_type NOT IN ('DEDUCTION_APPLIED','REFUND','FORFEIT','ADJUSTMENT')
                                OR approval_id IS NOT NULL)
);
REVOKE UPDATE, DELETE ON deposit_transactions FROM rms_app;

CREATE TABLE journal_entries (
  id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  company_id          uuid NOT NULL REFERENCES companies(id),
  journal_no          varchar(30) NOT NULL,
  posting_date        date NOT NULL,
  period_id           uuid NOT NULL REFERENCES accounting_periods(id),
  source_type         varchar(30) NOT NULL,
  source_id           uuid,
  source_event        varchar(30) NOT NULL,      -- e.g. ISSUE, PAYMENT, REVERSAL
  description         varchar(300) NOT NULL,
  status              varchar(10) NOT NULL DEFAULT 'POSTED' CHECK (status IN ('POSTED','REVERSED')),
  reverses_journal_id uuid REFERENCES journal_entries(id),
  created_at          timestamptz NOT NULL DEFAULT now(),
  created_by          uuid NOT NULL REFERENCES users(id),
  CONSTRAINT uq_journal_no UNIQUE (company_id, journal_no),
  CONSTRAINT uq_auto_posting UNIQUE (source_type, source_id, source_event)
);

CREATE TABLE journal_lines (
  id                 uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  journal_id         uuid NOT NULL REFERENCES journal_entries(id),
  account_id         uuid NOT NULL REFERENCES chart_of_accounts(id),
  debit              numeric(18,2) NOT NULL DEFAULT 0 CHECK (debit >= 0),
  credit             numeric(18,2) NOT NULL DEFAULT 0 CHECK (credit >= 0),
  currency           char(3) NOT NULL,
  exchange_rate      numeric(18,6) NOT NULL DEFAULT 1,
  functional_debit   numeric(18,2) NOT NULL DEFAULT 0,
  functional_credit  numeric(18,2) NOT NULL DEFAULT 0,
  property_id        uuid REFERENCES properties(id),
  unit_id            uuid REFERENCES rentable_units(id),
  agreement_id       uuid REFERENCES rental_agreements(id),
  tenant_id          uuid REFERENCES tenants(id),
  CONSTRAINT ck_one_side CHECK ((debit = 0) <> (credit = 0))
);
CREATE INDEX ix_jl_account ON journal_lines (account_id);

-- Balanced journal check at commit (BR-ACC-001)
CREATE FUNCTION trg_journal_balanced() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d numeric; c numeric;
BEGIN
  SELECT COALESCE(SUM(functional_debit),0), COALESCE(SUM(functional_credit),0) INTO d, c
    FROM journal_lines WHERE journal_id = NEW.journal_id;
  IF d <> c THEN
    RAISE EXCEPTION 'UNBALANCED_JOURNAL % (debit %, credit %)', NEW.journal_id, d, c;
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER journal_balanced AFTER INSERT ON journal_lines
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION trg_journal_balanced();
REVOKE UPDATE, DELETE ON journal_entries, journal_lines FROM rms_app;
-- status change to REVERSED is performed through a SECURITY DEFINER function that only updates that column.

The DDL is representative; referenced tables (companies, tenants, rentable_units, charge_codes, approval_requests, accounting_periods and others) follow the same conventions. Trigger and function details will be finalised during design.


## 15.5 Design Topics


| # | Topic | Design |
|---|---|---|
| 1 | Multi-property and multi-branch | company_id on all business tables; branch_id on properties and transactions; user_property_access for scope; queries filtered in the repository layer; optional row-level security when multiple companies share a database |
| 2 | Multi-tenant agreements | agreement_tenants (agreement, tenant, role PRIMARY/CO_TENANT/GUARANTOR/AUTHORISED_CONTACT); exactly one PRIMARY (partial unique index) |
| 3 | Multiple units per agreement | agreement_units with per-unit occupancy period; schedule charge lines per unit; exclusion constraint prevents overlaps |
| 4 | Contract versioning | agreement_versions (immutable once EXECUTED), agreement_amendments, renewal terms linked by family_id/term_no |
| 5 | Recurring invoice generation | Versioned schedules; billing runs with idempotency; partial unique index on invoice lines |
| 6 | Payment allocation | payment_allocations many-to-many with signed rows; invoice paid_amount updated in same transaction; CHECK outstanding ≥ 0 |
| 7 | Deposit balance reconciliation | Append-only deposit_transactions; security_deposits.balance maintained transactionally; nightly check vs Σ transactions and vs ledger account 2100 |
| 8 | Meter-reading history | meter_readings with version and status; corrections as new versions; billed reading linked to one invoice line |
| 9 | Financial precision | NUMERIC types; Decimal; rounding service; tests on boundary values |
| 10 | Audit history | audit_logs (append-only, hash chain); status history tables; versions for contracts, schedules, rates |
| 11 | Soft deletion | Only for unused master data; financial and contract records never deleted; deleted_at filters in default queries |
| 12 | Referential integrity | Foreign keys on all relations; ON DELETE RESTRICT default; no cascades for financial data |
| 13 | Indexing | See Section 15.6 |
| 14 | Concurrency | Optimistic locking (row_version) for edits; SELECT … FOR UPDATE on invoices, deposits, sequences and cashier sessions during financial commands, always locked in ascending ID order to avoid deadlocks; exclusion constraints for overlaps |
| 15 | Duplicate-request prevention | Idempotency-Key stored in idempotency_keys (key, request hash, response, status, expiry) and unique keys on payments and billing runs; unique automatic-posting key on journals |
| 16 | Data retention | Retention per category (documents, tenant personal data after relationship ends, financial records) configured after legal confirmation (V-05, D-20); anonymisation keeps financial records |
| 17 | Transactional consistency | One command = one transaction including journal posting and audit; background jobs enqueued in the same transaction (Procrastinate); idempotent job handlers |


## 15.6 Indexes


| Table | Index | Purpose |
|---|---|---|
| tenants | GIN trigram on names EN/KM; (company_id, phone_hash); (company_id, id_number_hash) | Search and duplicate detection |
| rentable_units | (property_id, status); (unit_type_id) | Availability |
| agreement_units | GiST exclusion (unit_id, daterange) | Overlap prevention and availability queries |
| invoices | (tenant_id, due_date) WHERE open; (company_id, issue_date); (agreement_id, period_start) | Allocation, aging, billing |
| invoice_lines | Partial unique (agreement_id, unit_id, charge_code_id, period_start) | Duplicate prevention |
| payments | (tenant_id, payment_date); (bank_account_id, reference) | History; duplicate reference warning |
| deposit_transactions | (deposit_id, txn_date) | Balance history |
| meter_readings | (meter_id, reading_date DESC) | Previous reading lookup |
| journal_lines | (account_id), (property_id), (journal_id) | Ledger and reports |
| audit_logs | (entity_type, entity_id, occurred_at) | Audit queries |


## 15.7 Preventing Duplicate Invoices and Inconsistent Balances

Duplicate invoices: partial unique indexes on recurring and utility lines; billing runs idempotent; commit in transactions per batch; re-runs skip existing lines; manual invoices for recurring charge codes warn if a schedule line exists for the period.

Duplicate payments: idempotency keys (unique); repeated bank reference warning; receipts numbered at commit only.

Balances: invoice paid/credited amounts updated only by the allocation and credit-note services in the same transaction with row locks; generated outstanding column with CHECK ≥ 0; deposit balance CHECK ≥ 0 with transactional updates; journals posted in the same transaction with balanced-journal constraint; nightly reconciliation of subledgers to ledger control accounts and of stored balances to transaction sums (NFR-FIN-004, NFR-FIN-005).


# 16. ER Diagram

The data model is shown in eight diagrams for readability; key attributes only. Table details are in Section 15.


## 16.1 Organisation, Access and Properties

Figure 16. Organisation, Access and Properties


## 16.2 Tenants and Agreement Parties

Figure 17. Tenants and Agreement Parties


## 16.3 Agreements, Versions and Units

Figure 18. Agreements, Versions and Units


## 16.4 Pricing, Billing and Credit Notes

Figure 19. Pricing, Billing and Credit Notes


## 16.5 Payments, Receipts and Tenant Credit

Figure 20. Payments, Receipts and Tenant Credit


## 16.6 Deposits and Advance Rent

Figure 21. Deposits and Advance Rent


## 16.7 Utilities, Maintenance and Inspections

Figure 22. Utilities, Maintenance and Inspections


## 16.8 Accounting and Expenses

Figure 23. Accounting and Expenses


# 17. API Specification

All endpoints are proposed; the FastAPI-generated OpenAPI document becomes the contract after review.


## 17.1 Conventions


| Topic | Specification |
|---|---|
| Base URL and versioning | /api/v1; additive changes within v1; breaking changes in /api/v2 with a deprecation period of at least 6 months |
| Authentication | Bearer access token; refresh token in HttpOnly cookie; CSRF header for cookie-based calls |
| Authorisation | Permission per endpoint; company/branch/property scope; approval limits; record state; out-of-scope IDs return 404 |
| CRUD vs business actions | Master data uses CRUD (GET, POST, PATCH, soft DELETE where allowed). Financial and contractual state changes use action endpoints (POST …/issue, /approve, /reverse, /renew, /terminate, /refund); status and amount fields are read-only in PATCH (422 READ_ONLY_FIELD) |
| Idempotency | Idempotency-Key header required for: create payment, allocate, reverse, refund, billing run create/commit, invoice issue, credit note, deposit deduction apply, deposit refund, agreement activate/renew/terminate, journal post, imports commit. Same key and body → stored response; same key, different body → 409 IDEMPOTENCY_KEY_REUSED; in progress → 409 REQUEST_IN_PROGRESS. Keys kept 7 days |
| Concurrency | If-Match: <row_version> on PATCH; stale → 409 VERSION_CONFLICT |
| Pagination | Cursor (limit ≤ 200, cursor); response { "items": [...], "next_cursor": "…", "total": n (optional) } |
| Sorting and filtering | sort=-due_date,invoice_no; filters as query parameters (property_id, status, date_from, date_to, q); whitelisted fields only |
| Money and dates | Decimal strings with currency; ISO dates (YYYY-MM-DD) and UTC timestamps |
| Errors | {"error": {"code", "message", "details": [{"field", "code", "message"}], "correlation_id"}} with HTTP 400, 401, 403, 404, 409, 422, 429, 500 |
| Validation | 422 with field errors; messages in user language (EN/KM) |
| Rate limiting | Per user and IP; 429 with Retry-After |
| OpenAPI | /api/v1/openapi.json; Swagger UI in non-production or authenticated |
| Audit | All commands and sensitive reads audited with correlation ID |

Common error codes: UNIT_NOT_AVAILABLE, INVALID_STATE_TRANSITION, READ_ONLY_FIELD, APPROVAL_REQUIRED, LIMIT_EXCEEDED, SOD_VIOLATION, ALREADY_INVOICED, INVOICE_HAS_PAYMENTS, PERIOD_CLOSED, OVER_ALLOCATION, INSUFFICIENT_CREDIT, PENDING_DEDUCTIONS, READING_BELOW_PREVIOUS, RATE_NOT_ACTIVE, ACCOUNT_MAPPING_MISSING, UNBALANCED_JOURNAL, DUPLICATE_VENDOR_INVOICE, MOVE_OUT_INCOMPLETE, VERIFICATION_REQUIRED, IDEMPOTENCY_KEY_REUSED, REQUEST_IN_PROGRESS, VERSION_CONFLICT.


## 17.2 Endpoint Catalogue


| Method | URL | Purpose | Request | Response | Permission | Validation | Errors | Idempotency |
|---|---|---|---|---|---|---|---|---|
| POST | /api/v1/auth/login | Sign in | username/email, password, (otp) | access token, user, permissions, scopes | Public | Lockout, rate limit | 401, 429 | — |
| POST | /api/v1/auth/refresh | Refresh token | cookie | access token | Session | Rotation, reuse detection | 401 | — |
| POST | /api/v1/auth/logout | Sign out | — | 204 | Authenticated | — | 401 | — |
| POST | /api/v1/auth/password-reset | Request reset | email | 202 | Public | Rate limit | 429 | — |
| GET/POST/PATCH | /api/v1/companies, /api/v1/branches | Organisation CRUD | profile fields | entity | org.manage | Unique codes | 409, 422 | — |
| GET/POST/PATCH | /api/v1/properties | Property CRUD | code, names, type, address, manager | property | property.manage (scope) | Unique code | 409, 422 | — |
| GET | /api/v1/units?property_id&status&available_from&available_to | Search units / availability | filters | page of units with availability | unit.view | Date range | 422 | — |
| POST/PATCH | /api/v1/units | Unit CRUD | code, type, attributes, size, base price, deposit | unit | unit.manage | Required attributes per type | 409, 422 | — |
| POST | /api/v1/units/{unit_id}/status | Change unit status | to_status, reason | unit, history row | unit.status | Allowed transition; move-out complete | 409 | — |
| GET/POST/PATCH | /api/v1/tenants | Tenant CRUD | type, names, contacts, ID (encrypted) | tenant (+ duplicate candidates on create) | tenant.manage | Required fields; duplicate rules | 409 POSSIBLE_DUPLICATE (with confirm flag), 422 | — |
| GET/POST | /api/v1/agreements | List / create draft | type, parties, units, dates, terms, schedule lines | agreement (Draft) | agreement.prepare | Availability; type fields | 409 UNIT_NOT_AVAILABLE, 422 | — |
| POST | /api/v1/agreements/{agreement_id}/submit | Submit for approval | comment | agreement (Pending Approval) | agreement.prepare | Availability recheck | 409 | — |
| POST | /api/v1/agreements/{agreement_id}/approve | Approve or return | decision, comment | agreement, approval | agreement.approve | Limits; SoD | 403 LIMIT_EXCEEDED, SOD_VIOLATION | Required |
| POST | /api/v1/agreements/{agreement_id}/sign | Record signature | signed document, signatories, date | agreement (Scheduled/Active) | agreement.prepare | File valid | 422 | Required |
| POST | /api/v1/agreements/{agreement_id}/activate | Activate (manual trigger) | — | agreement (Active), schedule | agreement.activate | Start date, signature, deposit/advance or waiver | 409 | Required |
| POST | /api/v1/agreements/{agreement_id}/amend | Create amendment | changes, effective_from, reason | amendment (Pending), impact preview | agreement.prepare | Effective date; limits | 409, 422 | Required |
| POST | /api/v1/agreements/{agreement_id}/renew | Create renewal term | new dates, rent, terms | renewal (Pending) | agreement.prepare | Active agreement | 409 | Required |
| POST | /api/v1/agreements/{agreement_id}/terminate | Request termination | notice date, end date, reason, fees | termination request, impact | agreement.terminate (approval) | Notice rules; state | 409 | Required |
| POST | /api/v1/agreements/{agreement_id}/cancel | Cancel before commencement | reason | agreement (Cancelled) | agreement.approve | Not started | 409 | Required |
| GET | /api/v1/rental-schedules/{schedule_id}/versions | Schedule versions and next 12 periods preview | — | versions, preview | agreement.view | — | 404 | — |
| POST | /api/v1/billing-runs | Create billing run (preview) | period, scope | run (Previewing) → preview results | billing.run | Open period | 409 PERIOD_CLOSED | Required |
| POST | /api/v1/billing-runs/{run_id}/commit | Commit invoices | — | 202 job; run summary later | billing.run | Preview current | 409 | Required |
| GET | /api/v1/invoices | Invoice register | tenant, property, status, overdue, period | page | invoice.view | Scope | — | — |
| POST | /api/v1/invoices | Manual invoice (Draft) | tenant, agreement, lines | invoice | invoice.create | Charge codes; tax codes active | 422 | — |
| POST | /api/v1/invoices/{invoice_id}/issue | Issue invoice | — | invoice (Issued, numbered, posted) | invoice.issue | Open period; mapping | 409, 422 | Required |
| POST | /api/v1/invoices/{invoice_id}/cancel | Controlled cancellation | reason | invoice (Cancelled), reversing journal | invoice.cancel (approval) | No allocations; open period | 409 INVOICE_HAS_PAYMENTS | Required |
| POST | /api/v1/credit-notes | Credit note | invoice, lines, reason | credit note (approval if above limit) | invoice.credit | ≤ invoice net | 403, 422 | Required |
| GET | /api/v1/invoices/{invoice_id}/pdf | Invoice PDF | language | file (signed URL) | invoice.view | — | 404 | — |
| POST | /api/v1/payments | Record payment | tenant, date, amount, currency, method, reference, allocations (optional) | payment, allocations, receipt, credit | payment.record | Session for cash; rate; references | 409, 422 | Required |
| POST | /api/v1/payments/{payment_id}/allocate | Allocate unallocated amount / reallocate | allocations [{invoice_id, amount}] | allocations, invoice statuses | payment.allocate | Σ ≤ available; ≤ outstanding | 422 OVER_ALLOCATION | Required |
| POST | /api/v1/payments/{payment_id}/reverse | Request/execute reversal | reason, evidence | reversal (Pending approval or Done) | payment.reverse (approval) | Not already reversed; dependent refunds | 409 | Required |
| GET | /api/v1/receipts/{receipt_id}/pdf | Receipt PDF | language, format (A4/80mm) | file | payment.view | — | 404 | — |
| POST | /api/v1/refunds | Refund tenant credit | tenant, amount, method, reason | refund (Pending approval) | refund.request | ≤ available credit | 422 INSUFFICIENT_CREDIT | Required |
| POST | /api/v1/refunds/{refund_id}/approve | Approve refund | decision | refund | refund.approve | Limit; SoD | 403 | Required |
| POST | /api/v1/cashier-sessions, /{id}/close | Open/close cashier session | float / counted cash | session with variance | cash.session | One open per cashier | 409 | Required |
| GET | /api/v1/deposits | Deposit list and balances | tenant, agreement, status | page | deposit.view | Scope | — | — |
| POST | /api/v1/deposits/{deposit_id}/deductions | Propose deduction | category, amount, reason, evidence, invoice link | deduction (Pending) | deposit.deduct.propose | ≤ balance (excess → invoice) | 422 | Required |
| POST | /api/v1/deposits/{deposit_id}/deductions/{id}/approve | Approve (full/partial) | approved_amount, comment | deduction | deposit.deduct.approve | Limit; SoD | 403 | Required |
| POST | /api/v1/deposits/{deposit_id}/settlement | Generate settlement | — | statement | deposit.settle | No pending deductions | 409 PENDING_DEDUCTIONS | Required |
| POST | /api/v1/deposits/{deposit_id}/refund | Refund deposit | amount, method, reference | refund (Pending/Paid) | deposit.refund (approval) | = balance − applied | 403, 409 | Required |
| POST | /api/v1/deposits/{deposit_id}/transfer | Transfer to agreement | target agreement, amount | paired transactions | deposit.transfer | Same tenant (or approval) | 409 | Required |
| GET/POST | /api/v1/utilities/meters, /api/v1/utility-rates | Meters and rates | meter / rate fields | entity | utility.manage | Rate dates; source | 422 | — |
| POST | /api/v1/meter-readings | Record reading(s) | meter, date, value, photo | reading (Valid/Flagged) | reading.record | ≥ previous; date order | 422 READING_BELOW_PREVIOUS | Required (batch) |
| POST | /api/v1/meter-readings/{id}/correct | Correction / replacement | new value, reason, type | reading version | reading.correct (approval) | Workflow | 409 | Required |
| POST | /api/v1/utilities/billing | Utility billing run | period, property | utility lines preview/commit | utility.bill | Active rates; unbilled | 409 RATE_NOT_ACTIVE | Required |
| POST | /api/v1/shared-costs/{pool_id}/allocate | Allocate shared cost | method, period | allocation lines | utility.bill | Σ = pool | 422 | Required |
| GET/POST | /api/v1/maintenance/requests | Requests | unit, category, priority, photos | request | maintenance.request | — | 422 | — |
| POST | /api/v1/maintenance/requests/{id}/approve | Approve estimate | amount, responsibility | request | maintenance.approve | Limit | 403 | Required |
| PATCH | /api/v1/maintenance/work-orders/{id} | Update status/costs | status, actual cost, materials | work order | workorder.update (assigned) | Transitions | 409 | — |
| POST | /api/v1/inspections | Create inspection (move-in/out/routine) | unit, agreement, type, items | inspection | inspection.manage | Checklist template | 422 | — |
| POST | /api/v1/inspections/{id}/complete | Complete and lock | acknowledgement | inspection (locked) | inspection.manage | Mandatory items | 422 | Required |
| GET/POST | /api/v1/expenses | Expenses | vendor, invoice no, category, property, lines | expense | expense.manage | Unique vendor invoice | 409 | — |
| POST | /api/v1/expenses/{id}/approve, /pay | Approve / pay | decision / payment | expense | expense.approve / expense.pay | Limit; SoD | 403 | Required |
| GET | /api/v1/accounting/accounts | Chart of accounts | — | accounts | accounting.view | — | — | — |
| POST | /api/v1/accounting/journals | Manual journal (Draft) | date, lines | journal | journal.prepare | Balanced; open period | 422 UNBALANCED_JOURNAL | — |
| POST | /api/v1/accounting/journals/{id}/post | Approve and post | — | journal (Posted) | journal.post (≠ preparer) | Balanced; period open | 403, 409 | Required |
| POST | /api/v1/accounting/journals/{id}/reverse | Reverse posted journal | date, reason | reversing journal | journal.post | Open period | 409 | Required |
| POST | /api/v1/accounting/periods/{id}/close | Close period | — | period (Closed) | period.close | Checks pass | 409 | Required |
| POST | /api/v1/accounting/bank-statements | Import statement | file | transactions, match proposals | bank.reconcile | Format | 422 | Required |
| GET | /api/v1/reports/{report_code} | Run report | filters, format | data or file / job | report.{code} | Required filters | 403, 422 | — |
| GET | /api/v1/notifications | Own notifications | unread | page | Authenticated | — | — | — |
| GET | /api/v1/audit-logs | Audit search | entity, user, action, dates | page | audit.view | Date range ≤ 12 months | 403 | — |


## 17.3 Representative Schemas

Record payment

POST /api/v1/payments
Idempotency-Key: 6d1f3c62-1b7e-4a7e-9a55-2f1c0e9b7a10

{"tenant_id": "…", "payment_date": "2027-06-10", "amount": "900.00", "currency": "USD",
 "method": "BANK_TRANSFER", "bank_account_id": "…", "reference": "ABA-0610-778812",
 "allocations": null}

{"id": "…", "payment_no": "PAY-PP1-2027-00841", "status": "COMPLETED", "amount": "900.00", "currency": "USD",
 "allocations": [
   {"invoice_no": "INV-PP1-2027-00512", "amount": "45.50", "invoice_status": "PAID"},
   {"invoice_no": "INV-PP1-2027-00511", "amount": "600.00", "invoice_status": "PAID"},
   {"invoice_no": "INV-PP1-2027-00633", "amount": "254.50", "invoice_status": "PARTIALLY_PAID", "outstanding": "345.50"}],
 "unallocated": "0.00", "receipt": {"receipt_no": "RC-PP1-2027-00841", "pdf_url": "…"},
 "journal_no": "JE-2027-06-01822"}

Over-allocation error

{"error": {"code": "OVER_ALLOCATION", "message": "Allocation to INV-PP1-2027-00633 (400.00) exceeds its outstanding amount (345.50).",
 "details": [{"field": "allocations[0].amount", "code": "EXCEEDS_OUTSTANDING"}], "correlation_id": "…"}}

Billing run preview (excerpt)

{"run_id": "…", "period": "2027-07", "status": "PREVIEWED", "agreements": 412, "invoices_proposed": 405,
 "total": {"USD": "248,310.00", "KHR": "18,450,000"},
 "excluded": [{"agreement_no": "AG-0101", "reason": "ALREADY_INVOICED"},
              {"agreement_no": "AG-0388", "reason": "MISSING_METER_READING", "meter": "E-A-305"}],
 "warnings": [{"agreement_no": "AG-0412", "code": "AGREEMENT_ENDS_IN_PERIOD"}]}

Terminate agreement (request)

POST /api/v1/agreements/0193…/terminate
Idempotency-Key: 9b2e…

{"initiated_by": "TENANT", "notice_received_on": "2027-05-20", "requested_end_date": "2027-06-15",
 "reason": "Relocation", "termination_fee": {"apply": true, "basis": "CONTRACT_CLAUSE_12"}}

{"termination_request_id": "…", "status": "PENDING_APPROVAL", "notice_compliant": false, "notice_days_required": 30,
 "impact": {"final_rent_to": "2027-06-15", "proposed_credit_note": "300.00", "proposed_termination_fee": "600.00",
            "deposit_held": "1200.00"}, "legal_review_flag": true}


# 18. Frontend Architecture


## 18.1 Project Structure

src/
  app/
    (auth)/
      login/                      PG-01
      forgot-password/            PG-02
      reset-password/[token]/
    (dashboard)/
      layout.tsx                  sidebar, top bar, language, property switcher
      dashboard/                  PG-03
      properties/                 PG-04, [propertyId]/ PG-05
      units/                      PG-06, [unitId]/ PG-07
      tenants/                    PG-08, [tenantId]/ PG-09
      agreements/                 new/ PG-10, [agreementId]/ PG-11
      invoices/                   PG-12, [invoiceId]/ PG-13, billing-runs/ PG-14
      payments/                   new/ PG-15, receipts/[receiptId]/print PG-16, cash-sessions/ PG-31
      deposits/                   PG-17
      utilities/                  readings/ PG-18, billing/ PG-19
      maintenance/                PG-20, work-orders/[id]/ PG-21
      inspections/                [inspectionId]/ PG-22
      expenses/                   PG-23
      accounting/                 PG-24 (journals, accounts, periods, bank reconciliation)
      reports/                    PG-26, financial/ PG-25
      approvals/                  PG-30
      notifications/              PG-32
      settings/                   PG-28, users/ PG-27, audit/ PG-29
  components/
    layout/  navigation/  data-table/  forms/  dialogs/  charts/  document-viewer/
    status-badge/  money/  date/  file-upload/  approval-panel/  empty-state/
  features/
    properties/  units/  tenants/  agreements/  billing/  payments/  deposits/
    utilities/  maintenance/  inspections/  expenses/  accounting/  reports/  settings/
      (each: api.ts (typed hooks), schemas.ts (Zod), components/, columns.tsx)
  lib/
    api/          fetch client, error mapping, idempotency keys, generated OpenAPI types
    auth/         session handling, permission helpers (UI only)
    validation/   shared Zod schemas (money as string, dates)
    utils/        formatting (USD/KHR, dates DD/MM/YYYY, Khmer digits optional)
    i18n/         en.json, km.json
  types/


## 18.2 Page Catalogue


| ID | Page | Purpose | Key components and actions | Main APIs | Permission |
|---|---|---|---|---|---|
| PG-01 | Login | Sign in | Form, MFA step, language switch | /auth/login | Public |
| PG-02 | Forgot password | Request reset | Email form, neutral confirmation | /auth/password-reset | Public |
| PG-03 | Dashboard | Role-specific overview | KPI cards with definition tooltips, charts (Recharts), task lists, filters (property, period) | /dashboards/{type} | By role |
| PG-04 | Property list | Find and manage properties | Data table, filters (type, branch, status), create | /properties | property.view |
| PG-05 | Property detail | Property overview | Tabs: overview, units, occupancy, documents, expenses, performance | /properties/{id} | property.view |
| PG-06 | Unit list | Units and availability | Table, availability date-range search, status badges, bulk import | /units | unit.view |
| PG-07 | Unit detail | Unit record | Attributes by type, status history, price history, meters, inventory, photos, agreements, inspections, maintenance | /units/{id} | unit.view |
| PG-08 | Tenant register | Find tenants | Table (code, names EN/KM, phone, status, balance), filters, create with duplicate dialog | /tenants | tenant.view |
| PG-09 | Tenant profile | Tenant 360° view | Tabs: details, contacts, relationships, documents (restricted), agreements, invoices, payments, deposits, notes, complaints | /tenants/{id} | tenant.view (+ sensitive) |
| PG-10 | Agreement creation | Multi-step wizard | Type → parties → units (availability check) → dates and terms → charges and schedule preview → deposit/advance → documents → review and submit | /agreements | agreement.prepare |
| PG-11 | Agreement detail | Manage agreement | Status stepper, versions timeline, schedule, invoices, deposit, amendments, renewal, termination, approval panel, documents | /agreements/{id} and actions | agreement.view |
| PG-12 | Invoice register | Track invoices | Table (number, tenant, unit, period, due, total, outstanding, status), overdue filter, bulk print/email | /invoices | invoice.view |
| PG-13 | Invoice detail | Invoice and history | Lines, allocations, credit notes, PDF preview, issue/cancel/credit actions | /invoices/{id} | invoice.view |
| PG-14 | Batch invoice generation | Monthly billing | Period and scope form, preview table with warnings and exclusions, commit, progress | /billing-runs | billing.run |
| PG-15 | Payment collection | Record payment | Tenant search, outstanding list, amount/currency/method, allocation editor, rate display, receipt preview | /payments | payment.record |
| PG-16 | Receipt printing | Print receipt | A4 or 80 mm layout, language selector, copy watermark on reprint | /receipts/{id}/pdf | payment.view |
| PG-17 | Deposit management | Deposits and settlements | Balances, transactions, deductions with evidence, approvals, settlement statement, refund, transfer | /deposits | deposit.view |
| PG-18 | Meter readings | Capture readings | Mobile-friendly list per property, previous reading, photo capture, validation flags, import | /meter-readings | reading.record |
| PG-19 | Utility billing | Rates and billing | Rates, shared pools and allocation preview, billing run | /utilities | utility.bill |
| PG-20 | Maintenance requests | Requests queue | Kanban/table by status, create with photos, approve, assign | /maintenance/requests | maintenance.view |
| PG-21 | Work order | Execute work | Details, status updates, materials, costs, photos, verification | /maintenance/work-orders | workorder.update |
| PG-22 | Inspection checklist | Move-in/out and routine inspections | Checklist by room/item, condition, photos, readings, keys, acknowledgement, comparison with move-in | /inspections | inspection.manage |
| PG-23 | Expense approvals | Expenses | Entry form, attachments, approval queue, payments, budget indicator | /expenses | expense.view |
| PG-24 | Accounting | Ledger management | Chart of accounts, journals (manual entry and approval), periods, bank reconciliation | /accounting | accounting.view |
| PG-25 | Financial reports | Statements | Aging, trial balance, P&L, balance sheet, cash flow, GL with drill-down | /reports | report.financial |
| PG-26 | Reports catalogue | All reports | Categories, parameters, results, export | /reports | report.* |
| PG-27 | User management | Accounts and roles | Users, roles, property access, approval limits, pending grants, sessions | /users, /roles | user.manage |
| PG-28 | System settings | Configuration | Company, branches, currencies and rates, numbering, tax/fee codes, templates, rental defaults | /settings | settings.manage |
| PG-29 | Audit log | Audit search | Filters, results, before/after diff, integrity status | /audit-logs | audit.view |
| PG-30 | Approvals inbox | Pending approvals | Requests by type with context and decision panel | /approvals | approval.* |
| PG-31 | Cash reconciliation | Cashier sessions | Open/close session, cash count by currency, variance, review | /cashier-sessions | cash.session |
| PG-32 | Notifications | Notification centre and rules | List, read status; rules and templates (admin) | /notifications | Authenticated |


## 18.3 Navigation

Sidebar groups: Dashboard; Properties (Properties, Units); Tenants; Agreements; Billing (Invoices, Billing runs, Credit notes); Payments (Collect payment, Receipts, Cash sessions); Deposits; Utilities (Readings, Billing); Maintenance; Inspections; Expenses; Accounting; Reports; Approvals; Settings (Users, Configuration, Audit). Items are shown according to the permissions returned by /api/v1/auth/me; hiding is for convenience only, the backend enforces access.


## 18.4 Common Patterns


| Topic | Approach |
|---|---|
| Components | shadcn/ui primitives wrapped as app components: DataTable (TanStack Table with server pagination, sorting, column visibility, saved filters), FormField wrappers (labels, help, error), MoneyInput (decimal string, currency), DateInput (DD/MM/YYYY), StatusBadge (text + colour), ApprovalPanel, DocumentViewer (PDF/image), FileUpload (type/size check before upload), ConfirmDialog for actions |
| API integration | Typed client generated from OpenAPI (openapi-typescript); TanStack Query for fetching and caching (server state); mutations generate an idempotency key per user action and reuse it on retry |
| Authentication | Access token in memory, refresh via HttpOnly cookie; middleware redirects unauthenticated users; server components fetch with the user’s token |
| Data fetching | Server components for initial page data; client components with TanStack Query for interactive tables; invalidate queries after mutations |
| Form validation | React Hook Form + Zod for immediate feedback; server 422 errors mapped back to fields; money never calculated client-side for submission (previews call the API) |
| Loading states | Skeletons for tables and cards; disabled buttons with spinner during mutations to avoid double submission |
| Empty states | Explanation and primary next action (e.g., “No units yet — add a unit”) |
| Error handling | Standard error banner with message and correlation ID; specific handling for 409 (refresh and retry) and 403; offline/timeout retry for GET only |
| Success | Toast with document number and link |
| Responsive design | Desktop-first for back office; tablet and phone layouts for readings, inspections, maintenance and approvals (single-column, large touch targets, camera capture) |
| Localization | next-intl with en/km message files; Khmer font (Noto Sans Khmer / Kantumruy Pro); number and currency formatting by locale |
| Accessibility | Labels on all inputs, keyboard navigation, focus management in dialogs, colour plus text for status |
| Printing | PDFs generated by the backend for official documents; browser print only for previews |


# 19. Security and Audit


## 19.1 Security Controls


| Area | Control | References |
|---|---|---|
| Authentication | Argon2id passwords; lockout; optional TOTP MFA (recommended mandatory for OWNER, GM, ACCT, SYSADMIN); single-use reset links; session timeouts | FR-AUTH-001 to FR-AUTH-011; NFR-SEC-001 |
| Password reset | 30-minute single-use token; neutral response; sessions revoked after reset | FR-AUTH-003 |
| Activation and deactivation | Invitation links; immediate session revocation on deactivation | FR-AUTH-004 |
| Role and permission management | Catalogue-based roles; custom roles; no self-grant; financial grants approved | FR-AUTH-005, FR-AUTH-008; BR-SEC-002 |
| Property-level access | user_property_access scope enforced in queries | FR-AUTH-006; BR-SEC-001 |
| Approval limits | Per user/role and action; routing to next approver; SoD | FR-AUTH-007; BR-SEC-003 |
| Session management | 15-minute access tokens; rotating refresh tokens with reuse detection; idle 30 min, absolute 12 h | FR-AUTH-009 |
| Transport and storage | HTTPS/TLS 1.2+; encrypted database volumes, backups and object storage; field-level encryption for ID numbers and bank details | NFR-SEC-003, NFR-SEC-004 |
| Input and API protection | Pydantic validation; ORM parameterisation; CSP and output escaping; CSRF tokens; rate limits | NFR-SEC-005, NFR-SEC-006 |
| Files | Type by content, size limits, malware scan, private storage, signed URLs | NFR-SEC-007; BR-DOC-002 |
| Secrets | Environment/secret manager; rotation; secret scanning | NFR-SEC-010 |
| Monitoring | Alerts for repeated 403/404 enumeration, bulk exports, after-hours reversals/refunds, integrity failures | NFR-REL-005 |


## 19.2 Sensitive Data


| Class | Examples | Access |
|---|---|---|
| Restricted | Tenant identification numbers and ID copies, bank account details (tenants, vendors), internal flags/blacklist notes | Sensitive-data permission; encrypted; masked; every read logged |
| Confidential | Tenant contacts, addresses, payment history, agreements, deposit settlements, complaints | Staff in property scope with module permission |
| Internal | Units, prices, occupancy, maintenance | Staff in scope |
| Public (optional future listings) | Available unit descriptions and photos | Only if a listing feature is added |

Data-protection obligations (consent, retention, disclosure) must be confirmed (V-05). Non-production environments use masked data.


## 19.3 Audit Trail

Audited actions: tenant creation and modification; property and unit changes; rental price changes (base prices, schedules, discounts); agreement creation, approval, signing, amendment, renewal, termination, cancellation; invoice generation, issue, cancellation and credit notes; payment collection, allocation, reallocation and reversal; refunds; deposit receipts, deductions, transfers and refunds; utility rate changes; meter reading corrections, replacements and estimates; maintenance and expense approvals; user, role, scope and approval-limit changes; accounting journals, period close and reopen; exports; sensitive document access; configuration changes.

Record fields: user (and acting-as, if delegated), timestamp (UTC), action, entity type, entity identifier, previous and new values (sensitive fields masked), reason (mandatory for financial corrections and approvals), approval reference, IP address, user agent, correlation/transaction identifier, previous hash and row hash.

Protection: append-only table with UPDATE/DELETE revoked from the application role; monthly partitions; SHA-256 hash chain verified daily (BR-AUD-002); audit exports logged; retention per D-20. Passwords, tokens, secrets and full identification numbers are never logged (FR-AUD-004).


## 19.4 Internal Control Scenarios


| Scenario | Prevention | Detection |
|---|---|---|
| Rent reduced for a friend | Amendment approval; discount limits | RPT-24 rent adjustment history; RPT-48 control exceptions |
| Cash payment not recorded | Receipt required for every cash payment; tenant notifications of payments; cashier sessions | Tenant disputes; reconciliation variances; aging review |
| Payment recorded then reversed to pocket cash | Reversal approval by another user; original kept | Reversal report; after-hours alerts |
| Deposit refunded to wrong party | Refund approval; payout reference; refund to tenant on record | Deposit refund report RPT-27 |
| Fictitious maintenance expense | Approval limits; vendor invoice uniqueness; verification inspection | Expense by vendor report; RPT-48 |
| Meter readings manipulated | Photo evidence; corrections approved and versioned | Abnormal consumption flags; RPT-30 |
| Invoice deleted to hide income | No deletion; controlled cancellation with approval | Sequence gap report; cancellations in RPT-48 |
| Administrator grants self finance rights | Self-grant blocked; Owner approval | Access review |


# 20. Reporting Requirements


## 20.1 Dashboard Metric Definitions


| Metric | Calculation | Source |
|---|---|---|
| Total properties | Count of properties with status Active in scope | properties |
| Total rentable units | Count of units not Retired | rentable_units |
| Occupied units (as at date) | Units with an Active agreement covering the date and move-in completed | agreement_units, inspections |
| Vacant units | Rentable units − occupied − under maintenance − unavailable − reserved | rentable_units |
| Units under maintenance | Units with status Under Maintenance | rentable_units |
| Occupancy rate | Occupied ÷ (rentable units − unavailable − retired) × 100; area-weighted variant for commercial | as above |
| Monthly rental revenue (invoiced) | Σ rent lines of issued invoices with period in the month, net of credit notes for those lines | invoice_lines, credit_note_lines |
| Rent collected | Σ allocations to rent lines of payments dated in the month (cash basis) | payment_allocations |
| Outstanding rent | Σ outstanding of rent portions of issued invoices at date | invoices |
| Overdue invoices | Count and amount of invoices with outstanding > 0 and today > due date + grace | invoices |
| Security deposits held | Σ deposit balances | security_deposits (= account 2100) |
| Upcoming lease expirations | Active agreements with end date within N days (default 60) | agreement_versions |
| Lease renewals due | Expirations without renewal decision | renewal_offers |
| Maintenance requests | Open requests by status/priority | maintenance_requests |
| Maintenance expenses | Σ expenses linked to work orders in period (accrual) | expenses |
| Operating expenses | Σ operating expenses incurred in period | expenses / journal_lines |
| Property-level revenue | Σ recognised revenue by property (rent, service, utility recovery, fees) | journal_lines (revenue accounts) |
| Property profitability indicator | Recognised revenue − operating expenses incurred (accrual), with collection rate (collected ÷ invoiced) and receivables shown alongside; deposits excluded | journal_lines, invoices |
| Payments received today | Σ completed payments dated today by method and currency (cashier scope) | payments |
| Unallocated payments | Σ tenant credits and unidentified receipts | tenant_credits |
| Refund requests | Pending refund requests count and amount | refunds |
| Cash reconciliation status | Open and closed sessions with variances | cashier_sessions |

Accounting revenue in dashboards uses posted journals; invoiced and collected figures use billing and payment tables; the labels state which (BR-RPT-001).


## 20.2 Report Catalogue — Purpose, Sources, Filters and Permissions


| ID | Report | Purpose | Source tables | Filters | Permissions |
|---|---|---|---|---|---|
| RPT-01 | Property register | List properties and key data | properties, branches | Branch, type, status | property.view |
| RPT-02 | Unit register | List units with attributes and prices | rentable_units, unit_attribute_values | Property, type, status | unit.view |
| RPT-03 | Unit availability | Units available for a date range | rentable_units, agreement_units | Date range, property, type, size, price | unit.view |
| RPT-04 | Occupancy report | Occupancy by property and type | agreement_units, rentable_units | As-at date or month, property | report.property |
| RPT-05 | Vacancy report | Vacant units and vacancy duration | rentable_units, unit_status_history | As-at date, property | report.property |
| RPT-06 | Property-level performance | Revenue, expenses, net result, collection, receivables, deposits by property | journal_lines, invoices, payments, security_deposits | Period, property | report.financial |
| RPT-07 | Maintenance history | Requests and costs | maintenance_requests, work_orders, expenses | Period, property, unit, category | maintenance.view |
| RPT-08 | Inspection history | Inspections and findings | inspections, inspection_items | Period, unit, type | inspection.view |
| RPT-09 | Tenant register | Tenant list | tenants, tenant_contacts | Status, type, property | tenant.view (no ID without permission) |
| RPT-10 | Current tenants | Tenants with active agreements by unit | agreement_tenants, rental_agreements | Property, as-at date | tenant.view |
| RPT-11 | Tenant history | Agreements, units and dates per tenant | rental_agreements, agreement_units | Tenant | tenant.view |
| RPT-12 | Upcoming move-ins | Scheduled move-ins | rental_agreements, inspections | Date range, property | agreement.view |
| RPT-13 | Upcoming move-outs | Ending agreements and notices | agreement_versions, termination_requests | Date range | agreement.view |
| RPT-14 | Expiring agreements | Agreements ending soon and renewal status | agreement_versions, renewal_offers | Days ahead, property | agreement.view |
| RPT-15 | Tenant payment history | Invoices, payments, balances per tenant | invoices, payments, allocations | Tenant, period | payment.view |
| RPT-16 | Monthly rental income | Recognised rental income by month | journal_lines | Year, property | report.financial |
| RPT-17 | Rent billed | Invoiced rent by period | invoice_lines, credit_note_lines | Period, property | report.income |
| RPT-18 | Rent collected | Cash collected against rent | payment_allocations, invoice_lines | Period, property, method | report.income |
| RPT-19 | Outstanding rent | Unpaid rent at date | invoices | As-at date, property, tenant | report.income |
| RPT-20 | Overdue invoices | Overdue invoices with days overdue | invoices | As-at date, days bucket | report.income |
| RPT-21 | Rental income by property | Billed and recognised by property | invoice_lines, journal_lines | Period | report.income |
| RPT-22 | Rental income by unit | Billed and recognised by unit | invoice_lines, journal_lines | Period, property | report.income |
| RPT-23 | Rental income by tenant | Billed, collected, outstanding by tenant | invoices, allocations | Period | report.income |
| RPT-24 | Rent adjustment history | Schedule changes, escalations, discounts, amendments with approvers | rental_schedule_versions, agreement_amendments, approval_history | Period, property | report.income |
| RPT-25 | Deposits held | Balances at date | security_deposits, deposit_transactions | As-at date, property, currency | deposit.view |
| RPT-26 | Deposits received | Receipts in period | deposit_transactions | Period | deposit.view |
| RPT-27 | Deposit refunds | Refunds paid and pending | deposit_refunds, deposit_transactions | Period, status | deposit.view |
| RPT-28 | Deposit deductions | Deductions by category with approvals | deposit_deductions | Period, category | deposit.view |
| RPT-29 | Outstanding deposit settlements | Ended agreements with unsettled deposits | security_deposits, rental_agreements | Days since end | deposit.view |
| RPT-30 | Meter readings | Readings, consumption, flags, corrections | meter_readings | Period, property, utility | utility.view |
| RPT-31 | Utility consumption | Consumption by unit and utility | meter_readings | Period, property | utility.view |
| RPT-32 | Utility charges | Charges billed by utility | invoice_lines (utility) | Period | utility.view |
| RPT-33 | Utility collection status | Billed, collected, outstanding utilities | invoice_lines, allocations | Period | utility.view |
| RPT-34 | Shared utility allocation | Pools, methods, shares, rounding | shared_cost_pools, shared_cost_allocations | Period, pool | utility.view |
| RPT-35 | Operating expenses | Expenses incurred | expenses, expense_lines | Period, property | expense.view |
| RPT-36 | Maintenance expenses | Maintenance costs | expenses (work orders) | Period, property, contractor | expense.view |
| RPT-37 | Expenses by property | Totals by property | expenses | Period | expense.view |
| RPT-38 | Expenses by category | Totals by category | expenses | Period | expense.view |
| RPT-39 | Budget versus actual | Budget vs incurred by property and category | budget_lines, expenses | Year, property | report.financial |
| RPT-40 | Accounts receivable aging | Outstanding by age bucket | invoices | As-at date; buckets 0–30, 31–60, 61–90, > 90 days past due | report.financial |
| RPT-41 | Cash and bank summary | Opening, receipts, payments, closing by cash/bank account | journal_lines (cash/bank accounts) | Period, account | report.financial |
| RPT-42 | General ledger | Account transactions | journal_entries, journal_lines | Period, account, property | report.financial |
| RPT-43 | Trial balance | Balances by account | journal_lines | As-at date | report.financial |
| RPT-44 | Profit and loss | Revenue and expenses | journal_lines | Period, property, branch | report.financial |
| RPT-45 | Balance sheet | Assets, liabilities, equity | journal_lines | As-at date | report.financial |
| RPT-46 | Cash flow statement | Cash movements (indirect method) | journal_lines | Period | report.financial |
| RPT-47 | Daily collection reconciliation | Collections by cashier, method and currency vs counted cash and bank | payments, cashier_sessions | Date, branch | cash.view |
| RPT-48 | Control exceptions | Approvals above limits, self-approvals (reduced SoD), reversals, cancellations, credit notes, write-offs, rent below base price, sequence gaps | approval_history, audit_logs, invoices, payments | Period | OWNER, AUDITOR |


## 20.3 Report Catalogue — Formulas, Grouping, Sorting, Exports and Acceptance Criteria


| ID | Calculation formula | Grouping / sorting | Exports | Acceptance criteria |
|---|---|---|---|---|
| RPT-01 | Count of units per property | Branch; code | PDF, XLSX, CSV | Count equals property list in scope |
| RPT-02 | — | Property; unit code | PDF, XLSX, CSV | All non-retired units listed |
| RPT-03 | Unit available if no blocking agreement_units overlap and status not Under Maintenance/Unavailable/Retired | Property; type | PDF, XLSX | No unit listed that has an overlapping blocking agreement |
| RPT-04 | Occupancy % = occupied ÷ available-for-rent units × 100 | Property, type; occupancy desc | PDF, XLSX | Totals equal dashboard occupancy for same filters |
| RPT-05 | Vacancy days = as-at date − last move-out date | Property; vacancy days desc | PDF, XLSX | Vacant + occupied + other statuses = total units |
| RPT-06 | Revenue (recognised) − operating expenses (incurred); collection rate = collected ÷ invoiced; receivables; deposits held shown separately | Property | PDF, XLSX | Revenue ties to P&L by property; deposits not included in revenue |
| RPT-07 | Σ actual costs | Property, unit; date | PDF, XLSX, CSV | Costs tie to maintenance expense accounts |
| RPT-08 | — | Unit; date | PDF | Each completed inspection listed with findings |
| RPT-09 | — | Name | XLSX, CSV | Sensitive columns absent without permission |
| RPT-10 | — | Property, unit | PDF, XLSX | One row per active tenant-unit |
| RPT-11 | — | Tenant; start date | PDF | Complete agreement history |
| RPT-12 | — | Date | PDF, XLSX | Lists all Scheduled agreements in range |
| RPT-13 | — | Date | PDF, XLSX | Includes notices and natural expiries |
| RPT-14 | Days to expiry | Days asc | PDF, XLSX | Matches dashboard count |
| RPT-15 | Running balance = Σ invoices − Σ allocations − Σ credits | Date | PDF, XLSX | Closing balance equals tenant balance |
| RPT-16 | Σ credits to rental income accounts by month | Month | PDF, XLSX | Ties to P&L rental income |
| RPT-17 | Σ rent lines − rent credit note lines | Period, property | PDF, XLSX, CSV | Ties to dashboard monthly rental revenue (invoiced) |
| RPT-18 | Σ allocations to rent lines dated in period | Period, method | PDF, XLSX | Ties to cash received allocated to rent |
| RPT-19 | Σ outstanding of rent lines | Property, tenant | PDF, XLSX | Ties to aging (rent portion) |
| RPT-20 | Days overdue = as-at − due date | Days desc | PDF, XLSX, CSV | Only invoices with outstanding > 0 past due + grace |
| RPT-21 | Billed and recognised totals | Property | PDF, XLSX | Totals equal RPT-17 / RPT-16 |
| RPT-22 | Same by unit | Property, unit | XLSX, CSV | Σ units = property totals |
| RPT-23 | Billed, collected, outstanding | Tenant | XLSX, CSV | Outstanding equals tenant balances |
| RPT-24 | Old and new rent, % change | Date | PDF, XLSX | Every schedule change appears with approver |
| RPT-25 | Σ deposit balances | Property, tenant, currency | PDF, XLSX | Equals account 2100 balance (BR-ACC-003) |
| RPT-26 | Σ RECEIPT and TOP_UP | Date | XLSX | Ties to deposit receipt journals |
| RPT-27 | Σ REFUND | Date | PDF, XLSX | Each refund has approval and payout reference |
| RPT-28 | Σ DEDUCTION_APPLIED by category | Category | PDF, XLSX | Each deduction has approval and evidence |
| RPT-29 | Days since agreement end | Days desc | PDF, XLSX | All ended agreements with balance > 0 listed |
| RPT-30 | Consumption = current − previous (× multiplier) | Meter, date | XLSX, CSV | Corrections shown with originals |
| RPT-31 | Σ consumption | Unit, utility | PDF, XLSX | Ties to RPT-30 |
| RPT-32 | Σ utility lines | Utility, property | PDF, XLSX | Ties to utility recovery income |
| RPT-33 | Billed − allocated | Property | PDF, XLSX | Outstanding equals utility portion of aging |
| RPT-34 | Shares per basis; Σ shares = pool | Pool | PDF, XLSX | Σ shares equals pool amount exactly |
| RPT-35 | Σ operating expense lines | Property, category | PDF, XLSX, CSV | Ties to P&L operating expenses |
| RPT-36 | Σ maintenance expenses | Property, contractor | PDF, XLSX | Ties to account 5100 |
| RPT-37 | Σ expenses | Property | PDF, XLSX | Σ properties = company total |
| RPT-38 | Σ expenses | Category | PDF, XLSX | Ties to RPT-35 |
| RPT-39 | Variance = actual − budget; % | Property, category | PDF, XLSX | Actual ties to RPT-37 |
| RPT-40 | Bucket by days past due of each invoice’s outstanding | Tenant; bucket | PDF, XLSX, CSV | Total equals account 1100 balance (less tenant credits presented separately) |
| RPT-41 | Opening + debits − credits = closing | Account | PDF, XLSX | Closing equals GL balance |
| RPT-42 | Running balance per account | Account, date | XLSX, CSV | Ties to trial balance |
| RPT-43 | Σ debits − Σ credits per account | Account code | PDF, XLSX | Σ debits = Σ credits |
| RPT-44 | Revenue − expenses | Account type, property | PDF, XLSX | Net result equals change in retained earnings |
| RPT-45 | Assets = liabilities + equity | Account type | PDF, XLSX | Balances; deposits shown as liabilities |
| RPT-46 | Net result ± non-cash items ± working capital changes | Section | PDF, XLSX | Net change equals change in cash and bank |
| RPT-47 | Expected cash = float + cash receipts − cash refunds − bank deposits; variance = counted − expected | Cashier, currency | PDF, XLSX | Each session reviewed; variances listed |
| RPT-48 | Counts and lists per control type | Control type | PDF, XLSX | Every reversal, cancellation, credit note and write-off in period appears |


## 20.4 Output Requirements

Every report shows company, report ID and name, filters, period or as-at date, currency (and conversion rate when converted), generated by and at; financial reports show the accounting framework note and period status (open or closed). PDFs embed Khmer fonts; XLSX uses numeric cells with currency formats; CSV uses UTF-8 with BOM. Large reports run as background jobs. Exports are logged (BR-RPT-002).


# 21. Testing Strategy

No test has been executed; all statuses are “Not run”. Financial correctness is demonstrated by manually verified expected values (Sections 10.12 and 12.5 and below), reconciliation checks and user acceptance testing — not by code coverage alone.


## 21.1 Test Levels


| Level | Scope | Tools (recommended) | Exit criteria |
|---|---|---|---|
| Unit | Proration, due dates, allocation, rounding, currency conversion, tier and shared allocation, state machines, permission helpers | pytest, hypothesis; Vitest for frontend utilities | All pass; financial services ≥ 95 % branch coverage |
| Integration | Services with real PostgreSQL: transactions, locks, triggers, posting | pytest, testcontainers | All pass, including rollback tests |
| API | Endpoints: schemas, permissions, scopes, idempotency, errors | pytest + httpx; Schemathesis against OpenAPI | 100 % endpoints in permission matrix |
| Database | Constraints, exclusion constraints, partial unique indexes, journal balance trigger, migrations up/down | SQL test fixtures, Alembic | All constraints verified |
| Frontend | Components, forms, validation mapping, i18n | Vitest, Testing Library | Critical components covered |
| End-to-end | Agreement → billing → payment → receipt → move-out → refund | Playwright (desktop and mobile viewports) | Critical journeys pass |
| Security | SAST, dependency scanning, DAST, authorisation tests, penetration test before go-live | Semgrep, Bandit, Trivy, OWASP ZAP | No open critical/high findings |
| Performance | Workload W1 | k6 | NFR-PERF targets met |
| User acceptance | Business scenarios with owner, accountant, property manager, cashier; parallel run of one billing cycle against current process | Staging with masked data | Signed acceptance |


## 21.2 Test Data

Synthetic company “Demo Rentals Co., Ltd.” with 3 properties (apartment building, office building, room dormitory), 60 units, 45 tenants (individual and business), agreements covering all types, months with 28, 29, 30 and 31 days (2027–2028), USD and KHR (illustrative rate 4,100 KHR/USD), illustrative utility rates. Expected results are calculated manually and reviewed by the accountant before automation.


## 21.3 Test Cases


| Test ID | Objective | Preconditions | Test data | Steps | Expected result (manually verified) | Requirements covered |
|---|---|---|---|---|---|---|
| TC-BILL-001 | Duplicate recurring invoices | Agreement AG-0101 active; rent 600.00; July 2027 already invoiced | Billing run for July 2027 executed twice, and two concurrent runs | 1. Run July billing again. 2. Start two runs in parallel | No new invoice for AG-0101; preview shows ALREADY_INVOICED; concurrent runs produce exactly one line per agreement/unit/charge/period (unique index) | FR-BILL-001, FR-BILL-002, FR-BILL-003 |
| TC-AGR-001 | Overlapping rental agreements | Unit A-101 active until 31 Dec 2027 | New agreement for A-101 from 1 Dec 2027; two simultaneous submissions for A-102 overlapping | 1. Submit first. 2. Submit concurrent pair | First rejected UNIT_NOT_AVAILABLE; of the concurrent pair exactly one succeeds (exclusion constraint) | FR-PROP-006, FR-AGR-005 |
| TC-AGR-002 | Invalid agreement status changes | Agreement in Draft; another Terminated | Calls to /activate (Draft) and /renew (Terminated); PATCH status | 1. Call endpoints | 409 INVALID_STATE_TRANSITION; PATCH status → 422 READ_ONLY_FIELD | FR-AGR-010 |
| TC-BILL-002 | Rent proration correctness | Actual-days method | E1: 600.00, move-in 11 Jun 2027; E2: 750.00, move-in 17 Jul 2027; E4 same with 30-day basis; E5 move-out 10 Jun | 1. Generate first/last invoices | 400.00; 362.90; 375.00; 200.00 | FR-PRC-006, FR-INS-006 |
| TC-BILL-003 | Month-end billing | Due day 31; anniversary agreement starting 31 Jan 2028 | Billing Feb–May 2028 | 1. Generate invoices | Due dates 29 Feb, 31 Mar, 30 Apr, 31 May 2028; anniversary periods start 31 Jan, 29 Feb, 31 Mar, 30 Apr | FR-PRC-008 |
| TC-BILL-004 | Leap-year dates | Leap year 2028 | E3: rent 580.00, move-in 15 Feb 2028; E8: annual 12,000.00, 1 Jan–29 Feb 2028 actual/actual | 1. Generate invoices | 300.00; 1,967.21 | FR-PRC-006 |
| TC-PAY-001 | Partial payments | INV-1 600.00 outstanding | Payment 250.00 | 1. Record payment | INV-1 Partially Paid, outstanding 350.00; receipt 250.00; journal Dr Bank 250 / Cr AR 250 | FR-PAY-003, FR-PAY-009, FR-PAY-015 |
| TC-PAY-002 | Payment allocated to multiple invoices | E10 data | Payment 900.00 on 10 Jun | 1. Record with default allocation | INV-B 45.50 paid; INV-A 600.00 paid; INV-C 254.50, outstanding 345.50 | FR-PAY-004, FR-PAY-005 |
| TC-PAY-003 | Duplicate payment submission | — | Same request with key K1 sent 3 times (sequential and concurrent) | 1. Send requests | One payment, one receipt; repeated calls return the same payment; concurrent duplicate returns REQUEST_IN_PROGRESS or the stored result | FR-PAY-008 |
| TC-PAY-004 | Payment reversal | Payment 900.00 allocated as TC-PAY-002 | Reversal reason “bounced”; approver GM | 1. Accountant requests. 2. Same accountant tries to approve. 3. GM approves | Step 2 403 SOD_VIOLATION; after approval: payment Reversed (original kept), INV-A/B/C outstanding restored to 600.00/45.50/600.00, reversing journal Dr AR 900 / Cr Bank 900 | FR-PAY-010, FR-PAY-011 |
| TC-DEP-001 | Deposit deductions | Deposit held 1,200.00 | Proposed: unpaid rent 200.00, electricity 36.00, damage 150.00, cleaning 80.00 (rejected) | 1. Propose. 2. GM approves first three, rejects cleaning | Approved deductions 386.00; deposit balance after application 814.00; journal Dr 2100 386 / Cr AR 386 | FR-DEP-004, FR-DEP-005, FR-DEP-006 |
| TC-DEP-002 | Deposit refunds | Settlement from TC-DEP-001 | Refund 814.00 by bank | 1. Request refund above Property Manager limit (500). 2. GM approves. 3. Record payout | Routed to GM; refund recorded; balance 0.00; deposit Closed; Dr 2100 814 / Cr Bank 814 | FR-DEP-005, FR-DEP-007 |
| TC-UTIL-001 | Incorrect meter readings | Previous 1,250 kWh | Current 1,180; then replacement: old closing 5,160 (previous 5,100), new 0→75 | 1. Enter lower reading. 2. Run replacement workflow | Step 1 rejected READING_BELOW_PREVIOUS; step 2 consumption 135 after approval | FR-UTIL-004, FR-UTIL-005 |
| TC-UTIL-002 | Shared utility allocation | Pool 100.00; 3 units by unit count; pool 250.00 by area 120/80/50 | — | 1. Allocate | 33.34/33.33/33.33 (Σ 100.00); 120.00/80.00/50.00 | FR-UTIL-009 |
| TC-AGR-003 | Contract renewal | AG-0101 term 1 to 31 Dec 2027 at 600.00; deposit 1,200.00 | Renewal at 630.00 from 1 Jan 2028; deposit top-up to 1,260.00 | 1. Create and approve renewal | Term 2 created; term 1 unchanged; deposit transferred 1,200.00 and top-up invoice 60.00; Jan 2028 rent 630.00 | FR-REN-002, FR-REN-003, FR-DEP-008 |
| TC-AGR-004 | Early termination | Rent 600.00 invoiced to 30 Jun 2027; contract fee one month | End date 15 Jun 2027 | 1. Request termination. 2. Approve | Credit proposal 300.00 (if D-08 allows), termination fee 600.00 proposed; agreement Terminated only after settlement | FR-REN-006, FR-REN-007, FR-REN-008 |
| TC-SEC-001 | Unauthorised rent changes | Rental Officer and Property Manager (discount limit 5 %) | PATCH rent on Active agreement; amendment with 10 % reduction | 1. PATCH. 2. Amendment approved by Property Manager | 1: 422 READ_ONLY_FIELD; 2: routed to GM (LIMIT_EXCEEDED); audit entries recorded | FR-AGR-012, FR-AUTH-007, FR-AUD-001 |
| TC-SEC-002 | Unauthorised property access | Property Manager scoped to P1 | Unit, tenant and invoice IDs from P2 | 1. GET each. 2. Report export | 404 for each; report contains only P1 | FR-AUTH-006, FR-AUTH-012 |
| TC-MNT-001 | Maintenance approval | Property Manager limit 300 | Work order estimate 450; actual 520 (> 10 % over) | 1. Manager approves. 2. GM approves. 3. Complete with 520 | Escalated to GM; after completion re-approval required for overrun | FR-MNT-003 |
| TC-ACC-001 | Accounting posting failure | Missing account mapping for payment method E_PAYMENT | Payment 100.00 by E_PAYMENT | 1. Record payment | 422 ACCOUNT_MAPPING_MISSING; no payment, allocation, receipt number or journal persisted | FR-ACC-002, FR-PAY-015 |
| TC-DB-001 | Database rollback | Fault injection after allocation insert, before journal insert | Payment 600.00 | 1. Record payment with fault | Entire transaction rolled back; invoice outstanding unchanged; idempotency key not marked completed; retry succeeds once | FR-PAY-015, FR-BILL-015 |
| TC-BILL-005 | Incorrect currency rounding | Rate 4,100 KHR/USD | E12: 1,230,000 KHR; E13: 1,000,000 KHR; utility 180 kWh × 820 KHR | 1. Record payments. 2. Bill utility in KHR | 300.00 USD; 243.90 USD with 0.002439 recorded as rounding; 147,600 KHR (no decimals) | FR-PAY-013, FR-ORG-003 |
| TC-BILL-006 | Credit note after payment | Invoice 600.00 paid | Credit note 50.00 | 1. Try PATCH invoice. 2. Issue credit note | 1 rejected; 2: tenant credit 50.00; Dr Rental income 50 / Cr Tenant credits 50 | FR-BILL-009 |
| TC-BILL-007 | Batch preview creates nothing | 400 eligible agreements | Preview then cancel | 1. Preview. 2. Close | No invoices, no numbers consumed | FR-BILL-002 |
| TC-BILL-008 | Late fee proposal | Illustrative rule 2 % once; grace 5 days | E14 | 1. Nightly job 11 Jun | Late-fee proposal 12.00; none for agreements without rule | FR-BILL-011 |
| TC-BILL-009 | Escalation mid-month | E6 | Rent 1,000.00 → 1,050.00 from 16 Mar 2028 | 1. Generate March invoice | Lines 483.87 and 541.94; total 1,025.81 | FR-PRC-004, FR-PRC-006 |
| TC-PAY-005 | Overpayment and refund of credit | Outstanding 600.00 | Payment 700.00; refund of 100.00 | 1. Record. 2. Refund request approved | Invoice Paid; credit 100.00; after refund credit 0.00; journals J2b and J14 | FR-PAY-007, FR-PAY-012 |
| TC-DEP-003 | Deposit transfer to new unit | Deposit 1,200.00 on AG-0200; tenant moves to unit with deposit 1,500.00 | Transfer and top-up | 1. Approve transfer | AG-0200 balance 0.00; new agreement 1,200.00 + top-up request 300.00; no new receipt for 1,200.00 | FR-DEP-008, FR-REN-010 |
| TC-ACC-002 | Advance rent recognition | Advance 3,600.00 received 25 Dec 2027 for Jan–Jun 2028 | Monthly invoices 600.00 | 1. Run billing Jan–Mar | Liability 3,600 → 3,000 → 2,400 → 1,800; revenue 600.00 per month; no revenue in Dec 2027 | FR-DEP-009, FR-ACC-009 |
| TC-ACC-003 | Balanced journals and reconciliation | Manual journal debit 100.00 credit 90.00 | — | 1. Post. 2. Run nightly reconciliation after a test batch | 1: UNBALANCED_JOURNAL; 2: AR, deposits and tenant credit subledgers equal control accounts | FR-ACC-004, FR-ACC-007, FR-ACC-008 |
| TC-INS-001 | Unit not available until move-out complete | Move-out with keys not returned | — | 1. Set unit Available. 2. Create new agreement for the unit from next day | Both rejected MOVE_OUT_INCOMPLETE | FR-INS-008, FR-PROP-005 |
| TC-SEC-003 | Audit immutability | Audit entries exist | UPDATE/DELETE as application role; tamper as superuser in test | 1. Execute. 2. Run verification | Statements denied; tampering detected | FR-AUD-003 |
| TC-SEC-004 | Sensitive data protection | Cashier without sensitive permission | Tenant with ID number | 1. GET tenant. 2. Export tenant register | ID number and document absent; export without sensitive columns; reads by authorised user logged | FR-TEN-005, FR-RPT-010 |
| TC-ACC-004 | Closed period protection | May 2027 closed | Invoice dated 20 May; credit note for May invoice | 1. Issue invoice dated in May. 2. Issue credit note | 1: PERIOD_CLOSED; 2: dated in current open period, May unchanged | FR-ACC-013 |


## 21.4 Financial Coverage Check


| Area | Test cases | Acceptance tests |
|---|---|---|
| Recurring billing and duplicates | TC-BILL-001, TC-BILL-007 | AT-BILL-01, AT-BILL-02 |
| Proration, dates, leap years, escalation | TC-BILL-002, TC-BILL-003, TC-BILL-004, TC-BILL-009 | AT-PRC-01, AT-PRC-02 |
| Corrections and late fees | TC-BILL-006, TC-BILL-008 | AT-BILL-03, AT-BILL-04, AT-PRC-03 |
| Payments, allocation, duplicates, reversals, credit | TC-PAY-001 to TC-PAY-005, TC-BILL-005 | AT-PAY-01 to AT-PAY-04 |
| Deposits and advance rent | TC-DEP-001 to TC-DEP-003, TC-ACC-002 | AT-DEP-01 to AT-DEP-03 |
| Utilities | TC-UTIL-001, TC-UTIL-002, TC-BILL-005 | AT-UTIL-01 to AT-UTIL-03 |
| Accounting integrity | TC-ACC-001 to TC-ACC-004, TC-DB-001 | AT-ACC-01 to AT-ACC-03 |
| Access control and audit | TC-SEC-001 to TC-SEC-004 | AT-AUTH-01 to AT-AUTH-03, AT-AUD-01, AT-AUD-02 |


# 22. Deployment and Operations


## 22.1 Environments


| Environment | Purpose | Data | Deployment |
|---|---|---|---|
| Local development | Developer work | Synthetic seed data | Docker Compose |
| CI | Automated tests on every pull request | Fixtures | GitHub Actions with service containers |
| Staging / UAT | User acceptance, migration rehearsal, parallel billing run | Masked copy or synthetic | Same images as production |
| Production | Live operations | Real | Tagged releases with approval |


## 22.2 Docker Compose Services (small production or staging)


| Service | Image / role | Notes |
|---|---|---|
| web | Next.js (standalone output) | Behind reverse proxy |
| api | FastAPI (Uvicorn/Gunicorn workers) | Horizontal scaling possible |
| worker | Same backend image running Procrastinate worker and scheduler | One scheduler leader (lock) |
| db | PostgreSQL 16 (or managed database service recommended) | Encrypted volume; WAL archiving |
| storage | MinIO (or managed S3) | Private buckets; versioning |
| clamav | Malware scanning | Optional but recommended |
| proxy | Caddy or Nginx | TLS certificates, HTTP security headers, rate limits |
| backup | pgBackRest / WAL-G sidecar or managed backups | Off-site copy |

Larger deployments move the same containers to a managed container platform with a managed PostgreSQL service and object storage. Hosting location and data residency are decisions (D-18, V-05).


## 22.3 CI/CD Pipeline

Pull request: lint (Ruff, ESLint), type check (mypy, tsc), unit and integration tests, API tests, migration upgrade test, SAST, dependency scan, build images.

Merge to main: build and push versioned images; deploy to staging automatically; run E2E and smoke tests.

Release: tag; change log; manual approval; database backup; run Alembic migrations; deploy; smoke test; monitor.

Rollback: redeploy previous images; database rollback only via tested down-migrations or restore (financial data migrations are forward-only with reconciliation).


## 22.4 Configuration and Secrets

Twelve-factor configuration through environment variables; secrets (database credentials, JWT signing keys, encryption keys, email API keys) in a secret manager or encrypted environment files with restricted access; key rotation procedure for JWT and field-encryption keys (envelope encryption allows key rotation without re-encrypting all data at once).


## 22.5 Backups and Recovery


| Item | Policy |
|---|---|
| Database | Continuous WAL archiving + daily full backup; retention 35 daily, 12 monthly, 7 yearly (subject to D-20); encrypted; off-site copy |
| Object storage | Versioning; replication or daily sync to second location; deletion protection 30 days |
| Targets | RPO ≤ 15 minutes; RTO ≤ 4 hours (NFR-REL-002, NFR-REL-003) |
| Restore testing | Quarterly restore to an isolated environment; verify trial balance, AR and deposit reconciliations and audit hash chain |
| Responsibilities | SYSADMIN executes backups and restores; ACCT verifies financial balances after restore; OWNER approves return to service |


## 22.6 Monitoring and Logging

Structured JSON logs (request ID, user ID, company, endpoint, duration, status) without sensitive data; metrics (latency, error rate, job queue depth, job failures, database connections, disk); alerts for downtime, error spikes, failed backups, failed billing runs, reconciliation differences, audit integrity failures; error tracking with Sentry; log retention 90 days online.


## 22.7 Operational Procedures


| Procedure | Frequency | Owner |
|---|---|---|
| Review nightly reconciliation report (AR, deposits, tenant credit, advance rent) | Daily | Accountant |
| Cashier session review | Daily | Property Manager / Accountant |
| Monthly billing run (preview, review, commit) | Monthly | Accountant |
| Exchange rate update | Daily or per policy (D-01) | Accountant |
| Period close | Monthly | Accountant, Owner |
| Access review | Quarterly | Owner |
| Restore test | Quarterly | System Administrator |
| Dependency updates and security patches | Monthly (critical: within 7 days) | Development team |
| Holiday and template review; legal rule review | Annually or on change | GM with advisers |


## 22.8 Data Migration

Migrate properties, units, tenants, active agreements (as executed version 1 with signed documents), current schedules, open invoices (as opening receivable balances per invoice), tenant credits, deposits held (as opening deposit transactions) and meter last readings. Opening journal entries equal migrated subledger balances. Migration is rehearsed in staging, reconciled to the current records, and signed off by the Accountant and Owner before go-live.


# 23. Implementation Roadmap

Durations are indicative for a team of 2 backend developers, 2 frontend developers, 1 QA engineer, a part-time business analyst/accountant and a part-time DevOps engineer; they are not commitments.


| Phase | Name | Indicative duration | In MVP |
|---|---|---|---|
| 1 | Foundation | 6–8 weeks | Yes |
| 2 | Units and Rental Agreements | 6–8 weeks | Yes |
| 3 | Billing and Payments | 8–10 weeks | Yes |
| 4 | Utilities and Maintenance | 6–8 weeks | Partly (meter and fixed utilities, move-out settlement) |
| 5 | Reports and Accounting | 6–8 weeks | Partly (posting, AR aging, deposit and income reports) |
| 6 | Advanced Features | 8–12 weeks | No |


## 23.1 Phase 1 — Foundation


| Element | Content |
|---|---|
| Objectives | Secure base, configuration and tenant master data |
| Scope | Project setup (repositories, CI/CD, Docker Compose, environments); authentication; roles, permissions, property scope, approval limits; companies, branches, currencies, exchange rates, numbering, templates; properties (basic); tenant registration with duplicate detection; documents (basic); audit logging |
| Dependencies | D-01, D-11, D-18 decided; Khmer translator (DP-05) |
| Deliverables | Modules AUTH, ORG, TEN, DOC (basic), AUD; staging environment |
| Acceptance criteria | AC-01, AC-02, AC-15 |
| Risks | RK-09 (sensitive data), RK-12 (migration quality) |
| Testing | Permission matrix tests; TC-SEC-002, TC-SEC-003, TC-SEC-004 |


## 23.2 Phase 2 — Units and Rental Agreements


| Element | Content |
|---|---|
| Objectives | Reliable availability and controlled agreements |
| Scope | Units with configurable types and attributes; status and availability; agreements (all property types), approvals, documents (EN/KM), signing, activation, amendments; move-in inspection |
| Dependencies | Agreement templates reviewed by legal adviser (A-07, V-01, V-08); D-02, D-05 |
| Deliverables | Modules PROP, AGR (create/approve/activate/amend), INS (move-in) |
| Acceptance criteria | AC-03, AC-04 |
| Risks | RK-02 (double letting), RK-06 (unauthorised changes) |
| Testing | TC-AGR-001, TC-AGR-002, TC-SEC-001 |


## 23.3 Phase 3 — Billing and Payments


| Element | Content |
|---|---|
| Objectives | Accurate billing and controlled collections |
| Scope | Versioned schedules, proration, escalation; batch invoicing with preview; manual invoices, credit notes, cancellation; payments, allocation, receipts, reversals, refunds, tenant credit; cashier sessions; deposits and advance rent; overdue tracking; journal posting for these events (built-in ledger core) |
| Dependencies | D-03, D-04, D-06, D-10, D-16, D-17; chart of accounts confirmed by accountant (V-06); tax codes verified if applicable (V-10, V-11) |
| Deliverables | Modules PRC, BILL, PAY, DEP; ACC posting core |
| Acceptance criteria | AC-05 to AC-11 |
| Risks | RK-01 (duplicate invoices), RK-03 (calculation errors), RK-04 (duplicate payments), RK-05 (deposits mixed with income) |
| Testing | TC-BILL-, TC-PAY-, TC-DEP-*, TC-ACC-001, TC-ACC-002, TC-DB-001; parallel billing run against current process |


## 23.4 Phase 4 — Utilities and Maintenance


| Element | Content |
|---|---|
| Objectives | Utility billing and property operations |
| Scope | Meters, readings (mobile), rates, meter-based and fixed billing, shared-cost allocation; maintenance requests and work orders; inspections; move-out and final settlement; renewal and termination workflows |
| Dependencies | Utility rates and sources confirmed (V-07); D-08, D-09 |
| Deliverables | Modules UTIL, MNT, INS (move-out), REN |
| Acceptance criteria | AC-12, AC-13, AC-14 |
| Risks | RK-07 (reading errors), RK-08 (deduction disputes) |
| Testing | TC-UTIL-*, TC-MNT-001, TC-AGR-003, TC-AGR-004, TC-INS-001 |


## 23.5 Phase 5 — Reports and Accounting


| Element | Content |
|---|---|
| Objectives | Management information and complete accounting |
| Scope | Occupancy, income, outstanding, deposit, utility and expense reports; dashboards; expenses, vendors, budgets; full ledger reports (GL, TB, P&L, balance sheet, cash flow); bank reconciliation; period close; external accounting export |
| Dependencies | Accounting framework confirmed (V-06); D-10 |
| Deliverables | Modules RPT, DSH, EXP, ACC (complete) |
| Acceptance criteria | AC-16 to AC-18 |
| Risks | RK-10 (misinterpreted measures), RK-11 (reconciliation gaps) |
| Testing | TC-ACC-003, TC-ACC-004; report acceptance criteria (Section 20.3) |


## 23.6 Phase 6 — Advanced Features


| Element | Content |
|---|---|
| Objectives | Self-service and automation |
| Scope | Email/SMS/messaging notifications (after provider confirmation); tenant self-service portal (invoices, payments, requests); online payments (provider integration); advanced analytics; vehicle and equipment rental (AST); owner statements (D-15) |
| Dependencies | Payment provider and messaging contracts (DP-02, DP-04); D-12, D-15 |
| Deliverables | NTF channels, tenant portal, payment integration, AST |
| Acceptance criteria | Feature-specific criteria agreed per item; AC-19, AC-20 |
| Risks | RK-13 (integration failures), RK-09 (exposure of portal) |
| Testing | Integration tests with provider sandboxes; security test of portal |


## 23.7 Recommended MVP

Included: Phases 1–3 completely, plus from Phase 4: meter-based and fixed utility charges, move-out inspection and deposit settlement, renewal and termination; plus from Phase 5: AR aging, rent billed/collected/outstanding, deposits held, occupancy and daily collection reports, journal posting with trial balance; in-app notifications for due/overdue invoices and expiries.

Deferred: shared-cost allocation (unless required by a dormitory or office operator at go-live), full maintenance work-order management (simple requests only), budgets, bank statement reconciliation, P&L/balance sheet/cash flow statements (use external accountant or export), email/SMS, tenant portal, online payments, asset rentals, advanced analytics.

Go-live gate: agreement templates and legal items reviewed; chart of accounts confirmed; migration reconciled; one parallel billing and collection cycle reconciled; security test findings resolved; restore drill passed; owner sign-off.


# 24. Risk Register


| Risk ID | Description | Probability | Impact | Mitigation | Owner |
|---|---|---|---|---|---|
| RK-01 | Duplicate or missing recurring invoices | Medium | High | Unique indexes, idempotent billing runs, preview, monthly completeness report (agreements without invoice) | Accountant |
| RK-02 | Unit let twice for overlapping periods | Low | High | Exclusion constraint; availability check at submit and approval | Property Manager |
| RK-03 | Incorrect proration, escalation or rounding | Medium | High | Configured methods; verified test cases (Sections 10.12, 21.3); parallel run | Accountant |
| RK-04 | Duplicate payments from retries or double entry | Medium | Medium | Idempotency keys; reference warnings; reconciliation | Accountant |
| RK-05 | Deposits or advance rent reported as income | Medium | High | Liability posting rules; reconciliation to 2100/2110; reports labelled | Accountant |
| RK-06 | Unauthorised rent changes, refunds or reversals | Medium | High | Amendment and approval workflows; limits; SoD; audit; control exceptions report | Owner |
| RK-07 | Incorrect or manipulated meter readings | Medium | Medium | Photo evidence; validation; abnormal consumption flags; corrections approved | Property Manager |
| RK-08 | Deposit deduction disputes and legal challenges | Medium | Medium | Inspection evidence; approval; settlement statements; legal review of policies (V-04) | GM |
| RK-09 | Exposure of tenant personal data | Medium | High | Encryption; restricted fields; access logs; export controls; security testing | System Administrator |
| RK-10 | Management misreads invoiced vs collected vs accounting revenue | Medium | Medium | Defined measures; labels and tooltips; training | GM |
| RK-11 | Subledgers out of balance with ledger | Low | High | Same-transaction posting; nightly reconciliation; close blocked on differences | Accountant |
| RK-12 | Poor quality of migrated data (agreements, balances, deposits) | High | High | Import validation; rehearsals; reconciliation sign-off | Business Analyst, Accountant |
| RK-13 | External integrations (email, SMS, payment, bank files) unavailable or changed | Medium | Medium | Adapters; in-app fallback; manual recording; monitoring | System Administrator |
| RK-14 | Unverified legal or tax rules configured (late fees, taxes, deposit forfeiture) | Medium | High | Verification references required; legal review (Section 27.2); no defaults | Owner |
| RK-15 | Scope creep from supporting all rental types at once | High | Medium | Common foundation; MVP focus; asset rentals in Phase 6 | Project manager |
| RK-16 | Low user adoption (staff continue spreadsheets) | Medium | Medium | Bilingual UI; training; mobile-friendly field tasks; parallel run with clear cut-over | GM |


# 25. Requirements Traceability Matrix

The matrix connects business objectives, requirements, business rules, use cases, database entities, API endpoints, UI screens, test cases and acceptance criteria. Section 25.1 traces each module to its design artefacts; Section 25.2 traces every functional requirement. Every critical financial requirement (modules PRC, BILL, PAY, DEP, UTIL, ACC) is covered by at least one test case (TC) or acceptance test (AT); Section 21.4 lists the financial coverage check. Non-functional requirements are traced to verification methods in Section 7 and Appendix B. All test statuses are “Not run”.


## 25.1 Module-Level Traceability


| Module | Business Objectives | Workflows | Database Tables | API Endpoints | Pages | Acceptance Tests |
|---|---|---|---|---|---|---|
| AUTH | BO-15 | — | users, roles, permissions, user_roles, role_permissions, user_property_access, approval_limits, user_sessions, audit_logs | /api/v1/auth, /api/v1/users, /api/v1/roles | PG-01, PG-02, PG-27 | AT-AUTH-01 to AT-AUTH-03 |
| ORG | BO-15 | — | companies, branches, currencies, exchange_rates, document_sequences, tax_codes, fee_codes, document_templates, system_settings | /api/v1/companies, /api/v1/branches, /api/v1/exchange-rates, /api/v1/settings | PG-28 | AT-ORG-01 to AT-ORG-02 |
| DSH | BO-12, BO-14 | — | (read) rentable_units, rental_agreements, invoices, payments, security_deposits, maintenance_requests, journal_lines | /api/v1/dashboards/{type} | PG-03 | AT-DSH-01 to AT-DSH-02 |
| PROP | BO-01, BO-12 | WF-01 | properties, property_types, buildings, rentable_units, unit_types, unit_attribute_definitions, unit_attribute_values, unit_status_history, unit_inventory_items, attachments | /api/v1/properties, /api/v1/units | PG-04, PG-05, PG-06, PG-07 | AT-PROP-01 to AT-PROP-03 |
| TEN | BO-02 | WF-02 | tenants, tenant_contacts, tenant_addresses, tenant_documents, tenant_relationships, tenant_notes | /api/v1/tenants | PG-08, PG-09 | AT-TEN-01 to AT-TEN-02 |
| AGR | BO-03, BO-11 | WF-03, WF-12, WF-13, WF-14 | rental_agreements, agreement_versions, agreement_units, agreement_tenants, agreement_amendments, agreement_documents, approval_requests | /api/v1/agreements, /api/v1/agreements/{agreement_id}/submit, /approve, /activate, /amend, /renew, /terminate, /cancel | PG-10, PG-11 | AT-AGR-01 to AT-AGR-04 |
| PRC | BO-04 | WF-05, WF-12 | rental_schedules, rental_schedule_versions, schedule_charge_lines, charge_codes | /api/v1/rental-schedules, /api/v1/agreements/{agreement_id}/schedule | PG-11 | AT-PRC-01 to AT-PRC-03 |
| BILL | BO-06, BO-08 | WF-05, WF-08 | invoices, invoice_lines, credit_notes, credit_note_lines, billing_runs, document_sequences | /api/v1/invoices, /api/v1/billing-runs, /api/v1/invoices/{invoice_id}/issue, /cancel, /api/v1/credit-notes | PG-12, PG-13, PG-14 | AT-BILL-01 to AT-BILL-04 |
| PAY | BO-07, BO-08 | WF-06, WF-07, WF-18 | payments, payment_allocations, receipts, cashier_sessions, refunds, tenant_credits | /api/v1/payments, /api/v1/payments/{payment_id}/allocate, /api/v1/payments/{payment_id}/reverse, /api/v1/refunds, /api/v1/cashier-sessions | PG-15, PG-16, PG-31 | AT-PAY-01 to AT-PAY-04 |
| DEP | BO-05 | WF-15, WF-16, WF-20 | security_deposits, deposit_transactions, deposit_deductions, deposit_refunds, advance_rent_balances | /api/v1/deposits, /api/v1/deposits/{deposit_id}/deductions, /settlement, /refund, /transfer | PG-17 | AT-DEP-01 to AT-DEP-03 |
| UTIL | BO-09 | WF-09, WF-10 | utility_types, utility_meters, meter_readings, utility_rates, utility_rate_tiers, shared_cost_pools, shared_cost_allocations, utility_bills, utility_bill_lines | /api/v1/utilities, /api/v1/meter-readings, /api/v1/utility-rates, /api/v1/shared-costs | PG-18, PG-19 | AT-UTIL-01 to AT-UTIL-03 |
| MNT | BO-10 | WF-11 | maintenance_requests, work_orders, work_order_materials, contractors, maintenance_schedules, maintenance_expenses | /api/v1/maintenance/requests, /api/v1/maintenance/work-orders, /api/v1/contractors | PG-20, PG-21 | AT-MNT-01 to AT-MNT-02 |
| INS | BO-03, BO-05 | WF-04, WF-15 | inspections, inspection_items, inspection_photos, unit_inventory_items, key_handover_records, meter_readings | /api/v1/inspections, /api/v1/move-ins, /api/v1/move-outs | PG-22 | AT-INS-01 to AT-INS-02 |
| REN | BO-11 | WF-13, WF-14, WF-20 | rental_agreements, agreement_versions, agreement_amendments, termination_requests, renewal_offers | /api/v1/agreements/{agreement_id}/renew, /terminate, /extend, /api/v1/renewal-offers | PG-11 | AT-REN-01 to AT-REN-03 |
| EXP | BO-10, BO-14 | WF-17 | expenses, expense_lines, expense_categories, vendors, expense_payments, property_budgets, budget_lines | /api/v1/expenses, /api/v1/expenses/{id}/approve, /pay, /api/v1/budgets | PG-23 | AT-EXP-01 to AT-EXP-02 |
| ACC | BO-14 | WF-19 | chart_of_accounts, account_mappings, accounting_periods, journal_entries, journal_lines, bank_accounts, bank_transactions, bank_reconciliations | /api/v1/accounting/accounts, /journals, /periods, /bank-reconciliations, /reports | PG-24, PG-25 | AT-ACC-01 to AT-ACC-03 |
| RPT | BO-12, BO-13, BO-14 | — | report_definitions, report_jobs, export_logs | /api/v1/reports/{report_code} | PG-25, PG-26 | AT-RPT-01 to AT-RPT-02 |
| NTF | BO-08 | — | notifications, notification_rules, notification_templates, notification_deliveries | /api/v1/notifications, /api/v1/notification-rules | PG-32 | AT-NTF-01 to AT-NTF-02 |
| DOC | BO-13 | — | attachments, document_categories, document_versions, document_access_logs | /api/v1/documents, /api/v1/documents/{id}/download | PG-05, PG-09, PG-11 | AT-DOC-01 to AT-DOC-02 |
| AUD | BO-15 | — | audit_logs | /api/v1/audit-logs | PG-29 | AT-AUD-01 to AT-AUD-02 |
| AST | BO-01, BO-03 | WF-03, WF-04 | rentable_units (asset types), unit_attribute_values, inspections, usage_readings | /api/v1/units, /api/v1/agreements | PG-06, PG-10 | AT-AST-01 to AT-AST-01 |


## 25.2 Requirement-Level Traceability


| Req. ID | Description | Business Objective | Business Rules | Workflow | Page | Acceptance Test | Test Case | Priority |
|---|---|---|---|---|---|---|---|---|
| FR-AUTH-001 | Sign in and sign out | BO-15 | BR-SEC-001 | — | PG-01, PG-02, PG-27 | AT-AUTH-101 | — | Must |
| FR-AUTH-002 | Password storage and policy | BO-15 | — | — | PG-01, PG-02, PG-27 | AT-AUTH-102 | — | Must |
| FR-AUTH-003 | Password reset | BO-15 | — | — | PG-01, PG-02, PG-27 | AT-AUTH-103 | — | Must |
| FR-AUTH-004 | User activation and deactivation | BO-15 | BR-AUD-001 | — | PG-01, PG-02, PG-27 | AT-AUTH-104 | — | Must |
| FR-AUTH-005 | Roles and permissions | BO-15 | BR-SEC-002 | — | PG-01, PG-02, PG-27 | AT-AUTH-105 | — | Must |
| FR-AUTH-006 | Company, branch and property scope | BO-15 | BR-SEC-001 | — | PG-01, PG-02, PG-27 | AT-AUTH-01 | TC-SEC-002 | Must |
| FR-AUTH-007 | Approval limits | BO-15 | BR-SEC-003 | — | PG-01, PG-02, PG-27 | AT-AUTH-03 | TC-SEC-001 | Must |
| FR-AUTH-008 | Separation of administration and finance | BO-15 | BR-SEC-002 | — | PG-01, PG-02, PG-27 | AT-AUTH-02 | — | Must |
| FR-AUTH-009 | Session management | BO-15 | — | — | PG-01, PG-02, PG-27 | AT-AUTH-106 | — | Must |
| FR-AUTH-010 | Failed sign-in protection | BO-15 | — | — | PG-01, PG-02, PG-27 | AT-AUTH-107 | — | Must |
| FR-AUTH-011 | Optional multi-factor authentication | BO-15 | — | — | PG-01, PG-02, PG-27 | AT-AUTH-108 | — | Should |
| FR-AUTH-012 | Server-side authorisation | BO-15 | BR-SEC-001 | — | PG-01, PG-02, PG-27 | AT-AUTH-01 | TC-SEC-002 | Must |
| FR-AUTH-013 | Access review | BO-15 | BR-SEC-002 | — | PG-01, PG-02, PG-27 | AT-AUTH-109 | — | Should |
| FR-ORG-001 | Company profile | BO-15 | — | — | PG-28 | AT-ORG-101 | — | Must |
| FR-ORG-002 | Branch management | BO-15 | — | — | PG-28 | AT-ORG-102 | — | Must |
| FR-ORG-003 | Currencies | BO-15 | BR-PAY-007 | — | PG-28 | AT-ORG-103 | TC-BILL-005 | Must |
| FR-ORG-004 | Exchange rates | BO-15 | BR-PAY-007 | — | PG-28 | AT-ORG-01 | — | Must |
| FR-ORG-005 | Document numbering | BO-15 | BR-BILL-006 | — | PG-28 | AT-ORG-104 | — | Must |
| FR-ORG-006 | Tax and fee codes | BO-15 | BR-BILL-008 | — | PG-28 | AT-ORG-02 | — | Must |
| FR-ORG-007 | Cambodian address structure | BO-15 | — | — | PG-28 | AT-ORG-105 | — | Must |
| FR-ORG-008 | Localisation settings | BO-15 | — | — | PG-28 | AT-ORG-106 | — | Must |
| FR-ORG-009 | Document templates | BO-15 | — | — | PG-28 | AT-ORG-107 | — | Must |
| FR-ORG-010 | Rental term defaults | BO-15 | BR-PRC-002 | — | PG-28 | AT-ORG-108 | — | Must |
| FR-DSH-001 | Management dashboard | BO-12, BO-14 | BR-RPT-001 | — | PG-03 | AT-DSH-01 | — | Should |
| FR-DSH-002 | Property Manager dashboard | BO-12, BO-14 | BR-SEC-001 | — | PG-03 | AT-DSH-101 | — | Should |
| FR-DSH-003 | Cashier dashboard | BO-12, BO-14 | — | — | PG-03 | AT-DSH-102 | — | Should |
| FR-DSH-004 | Defined metric sources | BO-12, BO-14 | BR-RPT-001 | — | PG-03 | AT-DSH-01 | — | Must |
| FR-DSH-005 | Distinguish income measures | BO-12, BO-14 | BR-RPT-001 | — | PG-03 | AT-DSH-02 | — | Must |
| FR-DSH-006 | Drill-down | BO-12, BO-14 | — | — | PG-03 | AT-DSH-103 | — | Should |
| FR-PROP-001 | Property register | BO-01, BO-12 | BR-PROP-001 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-101 | — | Must |
| FR-PROP-002 | Buildings and floors | BO-01, BO-12 | — | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-102 | — | Should |
| FR-PROP-003 | Unit register | BO-01, BO-12 | BR-PROP-001 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-103 | — | Must |
| FR-PROP-004 | Configurable unit types and attributes | BO-01, BO-12 | — | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-104 | — | Must |
| FR-PROP-005 | Unit status control | BO-01, BO-12 | BR-PROP-002 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-02 | TC-INS-001 | Must |
| FR-PROP-006 | No overlapping occupancy | BO-01, BO-12 | BR-AGR-002 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-01 | TC-AGR-001 | Must |
| FR-PROP-007 | Availability search | BO-01, BO-12 | BR-AGR-002 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-105 | — | Must |
| FR-PROP-008 | Unit inventory | BO-01, BO-12 | — | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-106 | — | Should |
| FR-PROP-009 | Photographs and documents | BO-01, BO-12 | BR-DOC-001 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-107 | — | Should |
| FR-PROP-010 | Base price history | BO-01, BO-12 | BR-PRC-001 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-03 | — | Must |
| FR-PROP-011 | Inspection and maintenance history | BO-01, BO-12 | — | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-108 | — | Should |
| FR-PROP-012 | Unit retirement | BO-01, BO-12 | BR-PROP-003 | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-109 | — | Should |
| FR-PROP-013 | Unit import | BO-01, BO-12 | — | WF-01 | PG-04, PG-05, PG-06, PG-07 | AT-PROP-110 | — | Should |
| FR-TEN-001 | Individual tenant registration | BO-02 | BR-TEN-001 | WF-02 | PG-08, PG-09 | AT-TEN-101 | — | Must |
| FR-TEN-002 | Business tenant registration | BO-02 | BR-TEN-001 | WF-02 | PG-08, PG-09 | AT-TEN-102 | — | Must |
| FR-TEN-003 | Tenant code generation | BO-02 | BR-TEN-001 | WF-02 | PG-08, PG-09 | AT-TEN-103 | — | Must |
| FR-TEN-004 | Contacts and addresses | BO-02 | — | WF-02 | PG-08, PG-09 | AT-TEN-104 | — | Must |
| FR-TEN-005 | Identification information | BO-02 | BR-SEC-004 | WF-02 | PG-08, PG-09 | AT-TEN-02 | TC-SEC-004 | Must |
| FR-TEN-006 | Emergency contacts and representatives | BO-02 | — | WF-02 | PG-08, PG-09 | AT-TEN-105 | — | Should |
| FR-TEN-007 | Co-tenants, guarantors and relationships | BO-02 | BR-AGR-003 | WF-02 | PG-08, PG-09 | AT-TEN-106 | — | Must |
| FR-TEN-008 | Duplicate detection | BO-02 | BR-TEN-002 | WF-02 | PG-08, PG-09 | AT-TEN-01 | — | Must |
| FR-TEN-009 | Tenant status | BO-02 | — | WF-02 | PG-08, PG-09 | AT-TEN-107 | — | Must |
| FR-TEN-010 | Rental, payment and deposit history | BO-02 | — | WF-02 | PG-08, PG-09 | AT-TEN-108 | — | Must |
| FR-TEN-011 | Tenant documents | BO-02 | BR-DOC-001 | WF-02 | PG-08, PG-09 | AT-TEN-109 | — | Must |
| FR-TEN-012 | Internal notes and complaints | BO-02 | BR-SEC-004 | WF-02 | PG-08, PG-09 | AT-TEN-110 | — | Should |
| FR-TEN-013 | Multiple units per tenant | BO-02 | — | WF-02 | PG-08, PG-09 | AT-TEN-111 | — | Must |
| FR-AGR-001 | Draft agreement | BO-03, BO-11 | BR-AGR-001 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-101 | — | Must |
| FR-AGR-002 | Agreement numbering | BO-03, BO-11 | BR-BILL-006 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-102 | — | Must |
| FR-AGR-003 | Multiple units and tenants | BO-03, BO-11 | BR-AGR-003 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-04 | — | Must |
| FR-AGR-004 | Commercial terms | BO-03, BO-11 | BR-PRC-002 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-103 | — | Must |
| FR-AGR-005 | Availability validation | BO-03, BO-11 | BR-AGR-002 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-104 | TC-AGR-001 | Must |
| FR-AGR-006 | Approval workflow | BO-03, BO-11 | BR-SEC-003 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-105 | — | Must |
| FR-AGR-007 | Agreement document generation | BO-03, BO-11 | — | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-106 | — | Must |
| FR-AGR-008 | Signing and acknowledgement | BO-03, BO-11 | — | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-107 | — | Must |
| FR-AGR-009 | Activation | BO-03, BO-11 | BR-AGR-004 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-03 | — | Must |
| FR-AGR-010 | Status control | BO-03, BO-11 | BR-AGR-005 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-02 | TC-AGR-002 | Must |
| FR-AGR-011 | Executed versions preserved | BO-03, BO-11 | BR-AGR-001 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-01 | — | Must |
| FR-AGR-012 | Amendment workflow | BO-03, BO-11 | BR-AGR-001, BR-PRC-001 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-01 | TC-SEC-001 | Must |
| FR-AGR-013 | Cancellation before commencement | BO-03, BO-11 | BR-DEP-004 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-108 | — | Must |
| FR-AGR-014 | Contract history | BO-03, BO-11 | — | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-109 | — | Must |
| FR-AGR-015 | End-of-term handling | BO-03, BO-11 | BR-AGR-006 | WF-03, WF-12, WF-13, WF-14 | PG-10, PG-11 | AT-AGR-110 | — | Must |
| FR-PRC-001 | Billing frequencies | BO-04 | — | WF-05, WF-12 | PG-11 | AT-PRC-101 | — | Must |
| FR-PRC-002 | Fixed rent | BO-04 | — | WF-05, WF-12 | PG-11 | AT-PRC-102 | — | Must |
| FR-PRC-003 | Variable rent | BO-04 | BR-SEC-003 | WF-05, WF-12 | PG-11 | AT-PRC-103 | — | Could |
| FR-PRC-004 | Rent increases and escalation | BO-04 | BR-PRC-001 | WF-05, WF-12 | PG-11 | AT-PRC-01 | TC-BILL-009 | Must |
| FR-PRC-005 | Promotions, discounts and rent-free periods | BO-04 | BR-SEC-003 | WF-05, WF-12 | PG-11 | AT-PRC-104 | — | Must |
| FR-PRC-006 | Proration | BO-04 | BR-PRC-002 | WF-05, WF-12 | PG-11 | AT-PRC-105 | TC-BILL-002, TC-BILL-004, TC-BILL-009 | Must |
| FR-PRC-007 | Additional recurring charges | BO-04 | — | WF-05, WF-12 | PG-11 | AT-PRC-106 | — | Must |
| FR-PRC-008 | Due dates and month-end | BO-04 | BR-PRC-003 | WF-05, WF-12 | PG-11 | AT-PRC-02 | TC-BILL-003 | Must |
| FR-PRC-009 | Versioned schedules | BO-04 | BR-PRC-001 | WF-05, WF-12 | PG-11 | AT-PRC-107 | — | Must |
| FR-PRC-010 | No silent rewriting of issued invoices | BO-04 | BR-BILL-002 | WF-05, WF-12 | PG-11 | AT-PRC-03 | — | Must |
| FR-PRC-011 | Retroactive adjustments | BO-04 | BR-PRC-004 | WF-05, WF-12 | PG-11 | AT-PRC-03 | — | Must |
| FR-PRC-012 | Schedule preview | BO-04 | — | WF-05, WF-12 | PG-11 | AT-PRC-108 | — | Should |
| FR-BILL-001 | Recurring invoice generation | BO-06, BO-08 | BR-BILL-001 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-01 | TC-BILL-001 | Must |
| FR-BILL-002 | Batch preview and validation | BO-06, BO-08 | BR-BILL-001 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-02 | TC-BILL-001, TC-BILL-007 | Must |
| FR-BILL-003 | Duplicate prevention | BO-06, BO-08 | BR-BILL-001 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-01 | TC-BILL-001 | Must |
| FR-BILL-004 | Manual invoices | BO-06, BO-08 | BR-BILL-004 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-101 | — | Must |
| FR-BILL-005 | Invoice types | BO-06, BO-08 | — | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-102 | — | Must |
| FR-BILL-006 | Invoice content | BO-06, BO-08 | BR-BILL-008 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-103 | — | Must |
| FR-BILL-007 | Invoice numbering on issue | BO-06, BO-08 | BR-BILL-006 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-104 | — | Must |
| FR-BILL-008 | Backend calculation | BO-06, BO-08 | BR-BILL-004 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-105 | — | Must |
| FR-BILL-009 | Credit notes | BO-06, BO-08 | BR-BILL-002, BR-SEC-003 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-03 | TC-BILL-006 | Must |
| FR-BILL-010 | Controlled cancellation | BO-06, BO-08 | BR-BILL-003 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-04 | — | Must |
| FR-BILL-011 | Overdue status and late fees | BO-06, BO-08 | BR-BILL-007 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-106 | TC-BILL-008 | Must |
| FR-BILL-012 | Invoice printing | BO-06, BO-08 | — | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-107 | — | Must |
| FR-BILL-013 | Invoice history | BO-06, BO-08 | BR-AUD-001 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-108 | — | Must |
| FR-BILL-014 | Outstanding balance tracking | BO-06, BO-08 | BR-PAY-003 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-109 | — | Must |
| FR-BILL-015 | Accounting posting on issue | BO-06, BO-08 | BR-ACC-001 | WF-05, WF-08 | PG-12, PG-13, PG-14 | AT-BILL-110 | TC-DB-001 | Must |
| FR-PAY-001 | Record payment | BO-07, BO-08 | BR-PAY-001 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-101 | — | Must |
| FR-PAY-002 | Payment methods | BO-07, BO-08 | BR-PAY-008 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-102 | — | Must |
| FR-PAY-003 | Partial and full payment | BO-07, BO-08 | BR-PAY-003 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-01 | TC-PAY-001 | Must |
| FR-PAY-004 | Payment allocation | BO-07, BO-08 | BR-PAY-002 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-02 | TC-PAY-002 | Must |
| FR-PAY-005 | Configurable allocation order | BO-07, BO-08 | BR-PAY-002 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-02 | TC-PAY-002 | Must |
| FR-PAY-006 | Advance and unallocated payments | BO-07, BO-08 | BR-PAY-004 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-103 | — | Must |
| FR-PAY-007 | Overpayment handling | BO-07, BO-08 | BR-PAY-004 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-104 | TC-PAY-005 | Must |
| FR-PAY-008 | Duplicate submission prevention | BO-07, BO-08 | BR-PAY-005 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-03 | TC-PAY-003 | Must |
| FR-PAY-009 | Receipts | BO-07, BO-08 | BR-BILL-006 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-01 | TC-PAY-001 | Must |
| FR-PAY-010 | Payment reversal | BO-07, BO-08 | BR-PAY-006, BR-SEC-003 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-04 | TC-PAY-004 | Must |
| FR-PAY-011 | No deletion of finalized payments | BO-07, BO-08 | BR-PAY-006 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-04 | TC-PAY-004 | Must |
| FR-PAY-012 | Refund request | BO-07, BO-08 | BR-SEC-003 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-105 | TC-PAY-005 | Must |
| FR-PAY-013 | Currency handling | BO-07, BO-08 | BR-PAY-007 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-106 | TC-BILL-005 | Must |
| FR-PAY-014 | Cashier sessions and daily reconciliation | BO-07, BO-08 | BR-PAY-009 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-107 | — | Must |
| FR-PAY-015 | Payment posting | BO-07, BO-08 | BR-ACC-001 | WF-06, WF-07, WF-18 | PG-15, PG-16, PG-31 | AT-PAY-04 | TC-PAY-001, TC-ACC-001, TC-DB-001 | Must |
| FR-DEP-001 | Deposit requirement | BO-05 | BR-DEP-001 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-101 | — | Must |
| FR-DEP-002 | Deposit receipt | BO-05 | BR-DEP-001, BR-ACC-002 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-01 | — | Must |
| FR-DEP-003 | Deposit balance | BO-05 | BR-DEP-002 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-01 | — | Must |
| FR-DEP-004 | Deduction proposals | BO-05 | BR-DEP-003 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-02 | TC-DEP-001 | Must |
| FR-DEP-005 | Deduction and refund approval | BO-05 | BR-DEP-003, BR-SEC-003 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-02, AT-DEP-03 | TC-DEP-001, TC-DEP-002 | Must |
| FR-DEP-006 | Settlement statement | BO-05 | — | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-03 | TC-DEP-001 | Must |
| FR-DEP-007 | Refund processing | BO-05 | BR-ACC-002 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-102 | TC-DEP-002 | Must |
| FR-DEP-008 | Renewal and transfer | BO-05 | BR-DEP-004 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-103 | TC-AGR-003, TC-DEP-003 | Must |
| FR-DEP-009 | Advance rent | BO-05 | BR-DEP-005 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-104 | TC-ACC-002 | Must |
| FR-DEP-010 | Deposit history and reconciliation | BO-05 | BR-ACC-003 | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-105 | — | Must |
| FR-DEP-011 | Excess deductions | BO-05 | — | WF-15, WF-16, WF-20 | PG-17 | AT-DEP-106 | — | Should |
| FR-UTIL-001 | Utility types | BO-09 | — | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-101 | — | Must |
| FR-UTIL-002 | Meters | BO-09 | — | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-102 | — | Must |
| FR-UTIL-003 | Meter readings | BO-09 | BR-UTIL-001 | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-02 | — | Must |
| FR-UTIL-004 | Reading validation | BO-09 | BR-UTIL-001 | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-01 | TC-UTIL-001 | Must |
| FR-UTIL-005 | Meter replacement and correction | BO-09 | BR-UTIL-002 | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-103 | TC-UTIL-001 | Must |
| FR-UTIL-006 | Configurable rates | BO-09 | BR-UTIL-004 | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-104 | — | Must |
| FR-UTIL-007 | Meter-based charges | BO-09 | BR-UTIL-003 | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-02 | — | Must |
| FR-UTIL-008 | Fixed charges | BO-09 | — | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-105 | — | Must |
| FR-UTIL-009 | Shared-cost allocation | BO-09 | BR-UTIL-003 | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-03 | TC-UTIL-002 | Must |
| FR-UTIL-010 | Utility invoicing | BO-09 | BR-BILL-001 | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-106 | — | Must |
| FR-UTIL-011 | Utility payment tracking | BO-09 | — | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-107 | — | Must |
| FR-UTIL-012 | Reading import | BO-09 | — | WF-09, WF-10 | PG-18, PG-19 | AT-UTIL-108 | — | Should |
| FR-MNT-001 | Maintenance requests | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-101 | — | Must |
| FR-MNT-002 | Responsibility classification | BO-10 | BR-MNT-002 | WF-11 | PG-20, PG-21 | AT-MNT-02 | — | Must |
| FR-MNT-003 | Approval of costs | BO-10 | BR-MNT-001 | WF-11 | PG-20, PG-21 | AT-MNT-01 | TC-MNT-001 | Must |
| FR-MNT-004 | Work orders and assignment | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-102 | — | Must |
| FR-MNT-005 | Contractors | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-103 | — | Should |
| FR-MNT-006 | Status tracking | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-104 | — | Must |
| FR-MNT-007 | Materials and actual costs | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-105 | — | Should |
| FR-MNT-008 | Completion and verification | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-106 | — | Should |
| FR-MNT-009 | Tenant notification | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-107 | — | Should |
| FR-MNT-010 | Cost linkage | BO-10 | BR-MNT-002 | WF-11 | PG-20, PG-21 | AT-MNT-02 | — | Must |
| FR-MNT-011 | Preventive maintenance | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-108 | — | Could |
| FR-MNT-012 | Maintenance history | BO-10 | — | WF-11 | PG-20, PG-21 | AT-MNT-109 | — | Should |
| FR-INS-001 | Move-in checklist | BO-03, BO-05 | BR-AGR-004 | WF-04, WF-15 | PG-22 | AT-INS-101 | — | Must |
| FR-INS-002 | Tenant acknowledgement | BO-03, BO-05 | — | WF-04, WF-15 | PG-22 | AT-INS-102 | — | Must |
| FR-INS-003 | Key handover records | BO-03, BO-05 | — | WF-04, WF-15 | PG-22 | AT-INS-103 | — | Must |
| FR-INS-004 | Inspection scheduling | BO-03, BO-05 | — | WF-04, WF-15 | PG-22 | AT-INS-104 | — | Should |
| FR-INS-005 | Condition and damage recording | BO-03, BO-05 | BR-INS-002 | WF-04, WF-15 | PG-22 | AT-INS-105 | — | Must |
| FR-INS-006 | Final readings and charges | BO-03, BO-05 | BR-PRC-002 | WF-04, WF-15 | PG-22 | AT-INS-02 | TC-BILL-002 | Must |
| FR-INS-007 | Final settlement | BO-03, BO-05 | BR-DEP-003 | WF-04, WF-15 | PG-22 | AT-INS-02 | — | Must |
| FR-INS-008 | Unit availability control | BO-03, BO-05 | BR-INS-001 | WF-04, WF-15 | PG-22 | AT-INS-01 | TC-INS-001 | Must |
| FR-INS-009 | Preserved records | BO-03, BO-05 | BR-INS-002 | WF-04, WF-15 | PG-22 | AT-INS-106 | — | Must |
| FR-INS-010 | Approval of damage deductions | BO-03, BO-05 | BR-SEC-003 | WF-04, WF-15 | PG-22 | AT-INS-107 | — | Must |
| FR-REN-001 | Expiry alerts | BO-11 | — | WF-13, WF-14, WF-20 | PG-11 | AT-REN-101 | — | Must |
| FR-REN-002 | Renewal offers and rent adjustment proposals | BO-11 | BR-REN-001 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-102 | TC-AGR-003 | Must |
| FR-REN-003 | Renewal generation | BO-11 | BR-AGR-001 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-01 | TC-AGR-003 | Must |
| FR-REN-004 | Extension | BO-11 | BR-AGR-001 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-103 | — | Must |
| FR-REN-005 | Notice recording | BO-11 | BR-REN-002 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-104 | — | Must |
| FR-REN-006 | Early termination | BO-11 | BR-REN-002 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-02 | TC-AGR-004 | Must |
| FR-REN-007 | Termination approval | BO-11 | BR-SEC-003 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-105 | TC-AGR-004 | Must |
| FR-REN-008 | Final billing | BO-11 | BR-BILL-002 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-02 | TC-AGR-004 | Must |
| FR-REN-009 | Agreement closure | BO-11 | BR-INS-001 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-106 | — | Must |
| FR-REN-010 | Unit transfer | BO-11 | BR-DEP-004 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-107 | TC-DEP-003 | Should |
| FR-REN-011 | No automatic termination | BO-11 | BR-AGR-006 | WF-13, WF-14, WF-20 | PG-11 | AT-REN-03 | — | Must |
| FR-EXP-001 | Expense recording | BO-10, BO-14 | BR-EXP-001 | WF-17 | PG-23 | AT-EXP-01 | — | Must |
| FR-EXP-002 | Expense categories | BO-10, BO-14 | — | WF-17 | PG-23 | AT-EXP-101 | — | Must |
| FR-EXP-003 | Expense approval | BO-10, BO-14 | BR-SEC-003 | WF-17 | PG-23 | AT-EXP-102 | — | Must |
| FR-EXP-004 | Expense payment | BO-10, BO-14 | BR-ACC-001 | WF-17 | PG-23 | AT-EXP-103 | — | Must |
| FR-EXP-005 | Vendors | BO-10, BO-14 | BR-SEC-004 | WF-17 | PG-23 | AT-EXP-104 | — | Should |
| FR-EXP-006 | Shared cost allocation | BO-10, BO-14 | BR-UTIL-003 | WF-17 | PG-23 | AT-EXP-105 | — | Should |
| FR-EXP-007 | Budgets | BO-10, BO-14 | — | WF-17 | PG-23 | AT-EXP-106 | — | Should |
| FR-EXP-008 | Budget versus actual | BO-10, BO-14 | — | WF-17 | PG-23 | AT-EXP-107 | — | Should |
| FR-EXP-009 | Capital vs operating | BO-10, BO-14 | BR-EXP-002 | WF-17 | PG-23 | AT-EXP-108 | — | Could |
| FR-EXP-010 | Property financial summary | BO-10, BO-14 | BR-RPT-001 | WF-17 | PG-23 | AT-EXP-02 | — | Should |
| FR-ACC-001 | Chart of accounts | BO-14 | — | WF-19 | PG-24, PG-25 | AT-ACC-101 | — | Must |
| FR-ACC-002 | Automatic journal posting | BO-14 | BR-ACC-001 | WF-19 | PG-24, PG-25 | AT-ACC-01 | TC-ACC-001 | Must |
| FR-ACC-003 | Account mapping | BO-14 | — | WF-19 | PG-24, PG-25 | AT-ACC-102 | — | Must |
| FR-ACC-004 | Balanced journals | BO-14 | BR-ACC-001 | WF-19 | PG-24, PG-25 | AT-ACC-02 | TC-ACC-003 | Must |
| FR-ACC-005 | Immutable posted journals | BO-14 | BR-ACC-004 | WF-19 | PG-24, PG-25 | AT-ACC-103 | — | Must |
| FR-ACC-006 | Manual journals | BO-14 | BR-SEC-003 | WF-19 | PG-24, PG-25 | AT-ACC-02 | — | Must |
| FR-ACC-007 | Accounts receivable subledger | BO-14 | BR-ACC-003 | WF-19 | PG-24, PG-25 | AT-ACC-104 | TC-ACC-003 | Must |
| FR-ACC-008 | Deposit and advance rent liabilities | BO-14 | BR-ACC-003 | WF-19 | PG-24, PG-25 | AT-ACC-03 | TC-ACC-003 | Must |
| FR-ACC-009 | Revenue recognition | BO-14 | BR-DEP-005 | WF-19 | PG-24, PG-25 | AT-ACC-105 | TC-ACC-002 | Must |
| FR-ACC-010 | Bank accounts and reconciliation | BO-14 | — | WF-19 | PG-24, PG-25 | AT-ACC-106 | — | Should |
| FR-ACC-011 | General ledger and trial balance | BO-14 | — | WF-19 | PG-24, PG-25 | AT-ACC-03 | — | Must |
| FR-ACC-012 | Financial statements | BO-14 | — | WF-19 | PG-24, PG-25 | AT-ACC-107 | — | Should |
| FR-ACC-013 | Accounting period closing | BO-14 | BR-ACC-005 | WF-19 | PG-24, PG-25 | AT-ACC-108 | TC-ACC-004 | Must |
| FR-ACC-014 | Write-off | BO-14 | BR-SEC-003 | WF-19 | PG-24, PG-25 | AT-ACC-109 | — | Should |
| FR-ACC-015 | External accounting export | BO-14 | — | WF-19 | PG-24, PG-25 | AT-ACC-110 | — | Should |
| FR-RPT-001 | Property reports | BO-12, BO-13, BO-14 | — | — | PG-25, PG-26 | AT-RPT-101 | — | Must |
| FR-RPT-002 | Tenant reports | BO-12, BO-13, BO-14 | BR-SEC-004 | — | PG-25, PG-26 | AT-RPT-102 | — | Must |
| FR-RPT-003 | Rental income reports | BO-12, BO-13, BO-14 | BR-RPT-001 | — | PG-25, PG-26 | AT-RPT-103 | — | Must |
| FR-RPT-004 | Deposit reports | BO-12, BO-13, BO-14 | — | — | PG-25, PG-26 | AT-RPT-104 | — | Must |
| FR-RPT-005 | Utility reports | BO-12, BO-13, BO-14 | — | — | PG-25, PG-26 | AT-RPT-105 | — | Must |
| FR-RPT-006 | Expense reports | BO-12, BO-13, BO-14 | — | — | PG-25, PG-26 | AT-RPT-106 | — | Should |
| FR-RPT-007 | Financial reports | BO-12, BO-13, BO-14 | BR-ACC-003 | — | PG-25, PG-26 | AT-RPT-01 | — | Must |
| FR-RPT-008 | Report definition elements | BO-12, BO-13, BO-14 | BR-RPT-001 | — | PG-25, PG-26 | AT-RPT-01 | — | Must |
| FR-RPT-009 | Exports | BO-12, BO-13, BO-14 | — | — | PG-25, PG-26 | AT-RPT-107 | — | Must |
| FR-RPT-010 | Export control | BO-12, BO-13, BO-14 | BR-RPT-002 | — | PG-25, PG-26 | AT-RPT-02 | TC-SEC-004 | Must |
| FR-NTF-001 | Rent due and overdue reminders | BO-08 | — | — | PG-32 | AT-NTF-01 | — | Must |
| FR-NTF-002 | Agreement expiry and renewal deadlines | BO-08 | — | — | PG-32 | AT-NTF-101 | — | Must |
| FR-NTF-003 | Deposit settlement notices | BO-08 | — | — | PG-32 | AT-NTF-102 | — | Should |
| FR-NTF-004 | Maintenance and inspection updates | BO-08 | — | — | PG-32 | AT-NTF-103 | — | Should |
| FR-NTF-005 | Move-in and move-out dates | BO-08 | — | — | PG-32 | AT-NTF-104 | — | Should |
| FR-NTF-006 | Pending approvals | BO-08 | — | — | PG-32 | AT-NTF-105 | — | Must |
| FR-NTF-007 | Unpaid utility bills | BO-08 | — | — | PG-32 | AT-NTF-106 | — | Should |
| FR-NTF-008 | Channels | BO-08 | — | — | PG-32 | AT-NTF-107 | — | Must |
| FR-NTF-009 | Bilingual templates | BO-08 | — | — | PG-32 | AT-NTF-01 | — | Must |
| FR-NTF-010 | Delivery status and retries | BO-08 | — | — | PG-32 | AT-NTF-01, AT-NTF-02 | — | Must |
| FR-NTF-011 | Configurable rules | BO-08 | — | — | PG-32 | AT-NTF-108 | — | Should |
| FR-DOC-001 | Document categories | BO-13 | BR-DOC-001 | — | PG-05, PG-09, PG-11 | AT-DOC-101 | — | Must |
| FR-DOC-002 | Attachments and metadata | BO-13 | — | — | PG-05, PG-09, PG-11 | AT-DOC-102 | — | Must |
| FR-DOC-003 | Versioning | BO-13 | — | — | PG-05, PG-09, PG-11 | AT-DOC-103 | — | Must |
| FR-DOC-004 | Access restrictions | BO-13 | BR-DOC-001 | — | PG-05, PG-09, PG-11 | AT-DOC-01 | — | Must |
| FR-DOC-005 | Download permissions and signed URLs | BO-13 | BR-DOC-001 | — | PG-05, PG-09, PG-11 | AT-DOC-104 | — | Must |
| FR-DOC-006 | Audit history | BO-13 | BR-AUD-001 | — | PG-05, PG-09, PG-11 | AT-DOC-01 | — | Must |
| FR-DOC-007 | File validation and scanning | BO-13 | BR-DOC-002 | — | PG-05, PG-09, PG-11 | AT-DOC-02 | — | Must |
| FR-DOC-008 | Retention policies | BO-13 | — | — | PG-05, PG-09, PG-11 | AT-DOC-105 | — | Should |
| FR-DOC-009 | No public access | BO-13 | BR-DOC-002 | — | PG-05, PG-09, PG-11 | AT-DOC-106 | — | Must |
| FR-AUD-001 | Audited actions | BO-15 | BR-AUD-001 | — | PG-29 | AT-AUD-01 | TC-SEC-001 | Must |
| FR-AUD-002 | Audit record content | BO-15 | BR-AUD-001 | — | PG-29 | AT-AUD-01 | — | Must |
| FR-AUD-003 | Tamper protection | BO-15 | BR-AUD-002 | — | PG-29 | AT-AUD-02 | TC-SEC-003 | Must |
| FR-AUD-004 | No sensitive values | BO-15 | BR-SEC-004 | — | PG-29 | AT-AUD-101 | — | Must |
| FR-AUD-005 | Audit search and export | BO-15 | — | — | PG-29 | AT-AUD-102 | — | Must |
| FR-AUD-006 | Control exceptions report | BO-15 | BR-SEC-003 | — | PG-29 | AT-AUD-103 | — | Should |
| FR-AST-001 | Asset attributes | BO-01, BO-03 | — | WF-03, WF-04 | PG-06, PG-10 | AT-AST-101 | — | Could |
| FR-AST-002 | Date-time bookings | BO-01, BO-03 | BR-AGR-002 | WF-03, WF-04 | PG-06, PG-10 | AT-AST-102 | — | Could |
| FR-AST-003 | Check-out and check-in inspections | BO-01, BO-03 | BR-INS-002 | WF-03, WF-04 | PG-06, PG-10 | AT-AST-01 | — | Could |
| FR-AST-004 | Usage-based charges | BO-01, BO-03 | BR-PRC-002 | WF-03, WF-04 | PG-06, PG-10 | AT-AST-01 | — | Could |
| FR-AST-005 | Insurance and document expiry | BO-01, BO-03 | — | WF-03, WF-04 | PG-06, PG-10 | AT-AST-103 | — | Could |


# 26. Acceptance Criteria


## 26.1 Overall Acceptance Criteria


| ID | Criterion | Measurable condition | Verification |
|---|---|---|---|
| AC-01 | Users act only within assigned scope and permissions | 0 out-of-scope records returned in the permission test suite | TC-SEC-002; AT-AUTH-01 |
| AC-02 | Financial permissions are separated from administration | Self-grants rejected; financial grants pending until approval | AT-AUTH-02 |
| AC-03 | No unit is let twice for overlapping periods | 0 overlaps under concurrent submissions | TC-AGR-001; AT-PROP-01 |
| AC-04 | Active agreements change only by approved amendment or renewal | Direct edits rejected; history shows all versions | TC-SEC-001; AT-AGR-01; AT-REN-01 |
| AC-05 | Recurring invoices are never duplicated | 0 duplicate lines after repeated and concurrent runs | TC-BILL-001; AT-BILL-01 |
| AC-06 | Rent calculations match verified examples | All examples E1–E15 reproduce exactly | TC-BILL-002 to TC-BILL-005, TC-BILL-009 |
| AC-07 | Payments are recorded once and fully explained | Each payment = Σ allocations + tenant credit; idempotent retries | TC-PAY-001 to TC-PAY-003, TC-PAY-005 |
| AC-08 | Finalised payments and receipts are never deleted; reversals keep originals | Delete attempts rejected; reversal records present | TC-PAY-004; AT-PAY-04 |
| AC-09 | Issued invoices are corrected only by credit notes, additional invoices or controlled cancellation | No update path exists; tests pass | TC-BILL-006; AT-BILL-03, AT-BILL-04 |
| AC-10 | Deposits and advance rent are liabilities, not income | Deposit receipt and advance postings credit liability accounts; reconciliation passes | TC-DEP-001, TC-ACC-002; AT-DEP-01 |
| AC-11 | Deposit deductions and refunds are documented and approved | 100 % of deductions and refunds have reason, evidence (where applicable) and approval by another user | TC-DEP-001, TC-DEP-002; AT-DEP-02, AT-DEP-03 |
| AC-12 | Utility charges are reproducible from readings and rates | Recalculation equals billed amounts; lower readings rejected | TC-UTIL-001; AT-UTIL-01, AT-UTIL-02 |
| AC-13 | Shared costs allocate exactly | Σ shares = pool amount in all tests | TC-UTIL-002; AT-UTIL-03 |
| AC-14 | Units are not re-let before move-out checks are complete | Status change and new agreements blocked | TC-INS-001; AT-INS-01 |
| AC-15 | Critical actions are audited and audit logs are tamper-evident | Every listed action produces an entry; tampering detected | TC-SEC-003; AT-AUD-01, AT-AUD-02 |
| AC-16 | Every posted journal balances and posting failures leave no partial data | 0 unbalanced journals; rollback tests pass | TC-ACC-001, TC-ACC-003, TC-DB-001 |
| AC-17 | Subledgers reconcile to the ledger | AR, deposits, advance rent and tenant credit differences = 0 | TC-ACC-003; AT-ACC-03 |
| AC-18 | Reports reconcile with each other and with the ledger | Report acceptance criteria in Section 20.3 pass | Report test suite |
| AC-19 | Khmer and English documents render correctly | Native-speaker review of invoice, receipt, agreement and settlement samples passes | NFR-USA-005 review |
| AC-20 | Performance targets met for Workload W1 | NFR-PERF targets achieved | Load test report |


## 26.2 Module Acceptance Criteria

Given-When-Then criteria per module. They are specifications for future tests; none has been executed. Amounts, rates and tariffs are illustrative.


### 26.2.1 Authentication, Users and Access Control (AUTH)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-AUTH-01 | Property scope | a Property Manager assigned to property P1 only | the manager requests a unit of property P2 by ID | the API returns 404 and the attempt is logged | FR-AUTH-006, FR-AUTH-012 |
| AT-AUTH-02 | Financial permission needs approval | an administrator grants the Cashier role to a user | the grant is saved | the grant is Pending until approved by the Owner or GM; the user cannot record payments meanwhile | FR-AUTH-008 |
| AT-AUTH-03 | Approval limit routing | a Property Manager with a refund limit of 500 USD | a deposit refund of 800 USD is approved by the manager | the request moves to the next approver (GM) and is not yet approved | FR-AUTH-007 |


### 26.2.2 Company, Branch and System Configuration (ORG)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-ORG-01 | Rate stored on transaction | an exchange rate of 4,100 KHR per USD effective today | a KHR payment is recorded and the rate is later changed | the payment still shows rate 4,100 | FR-ORG-004 |
| AT-ORG-02 | Tax code without verification | a draft tax code without verification reference | a user activates it | activation is rejected with VERIFICATION_REQUIRED | FR-ORG-006 |


### 26.2.3 Dashboards (DSH)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-DSH-01 | Dashboard equals report | May 2027 issued rent invoices total 42,500.00 USD for property P1 | the management dashboard is filtered to P1 and May | monthly rental revenue shows 42,500.00 and equals RPT-17 | FR-DSH-001, FR-DSH-004 |
| AT-DSH-02 | Collected vs invoiced | a payment of 1,000.00 in May for an April invoice | May metrics are shown | rent collected includes 1,000.00 and May invoiced income does not | FR-DSH-005 |


### 26.2.4 Property and Rentable Unit Management (PROP)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-PROP-01 | Overlap prevented | unit A-101 in an Active agreement until 31 Dec 2027 | a new agreement for A-101 starting 1 Dec 2027 is submitted | submission is rejected with UNIT_NOT_AVAILABLE listing the conflicting agreement | FR-PROP-006 |
| AT-PROP-02 | Invalid status transition | unit A-102 Occupied | a user sets it to Available without completing move-out | the change is rejected with MOVE_OUT_INCOMPLETE | FR-PROP-005 |
| AT-PROP-03 | Base price change | an active agreement at 600 USD for unit A-103 | the base price is changed to 650 USD | the agreement and its future invoices remain 600 USD | FR-PROP-010 |


### 26.2.5 Tenant and Customer Management (TEN)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-TEN-01 | Duplicate warning without merge | tenant T-00045 with phone 012 345 678 | a new tenant with the same phone is registered | a duplicate warning shows T-00045; the record is created only after confirmation with reason; T-00045 is unchanged | FR-TEN-008 |
| AT-TEN-02 | ID number protected | a Cashier without sensitive-data permission | the cashier opens a tenant profile | identification number and document copy are not returned by the API | FR-TEN-005 |


### 26.2.6 Rental Agreement Management (AGR)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-AGR-01 | Active agreement immutable | an Active agreement at 600 USD | a user edits the rent field via PATCH | the request is rejected with READ_ONLY_FIELD; an amendment is required | FR-AGR-011, FR-AGR-012 |
| AT-AGR-02 | Invalid status change | an agreement in Draft | a user calls /activate | the request is rejected with INVALID_STATE_TRANSITION | FR-AGR-010 |
| AT-AGR-03 | Activation needs deposit | a Scheduled agreement requiring a 1,200 USD deposit with 0 received | the start date arrives | the agreement remains Scheduled with ACTIVATION_BLOCKED_DEPOSIT and the Property Manager is notified | FR-AGR-009 |
| AT-AGR-04 | Multi-unit agreement | a commercial lease for shops S-01 and S-02 at 900 and 1,100 USD | the first invoice is generated | the invoice has one rent line per unit totalling 2,000.00 USD | FR-AGR-003 |


### 26.2.7 Rental Pricing and Recurring Charges (PRC)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-PRC-01 | Escalation on date | rent 1,000 USD with 5 % increase from 1 Jan 2028 | the January 2028 invoice is generated | the rent line is 1,050.00 USD from schedule line “escalation 2028” | FR-PRC-004 |
| AT-PRC-02 | Month-end due day | due day 31 | the February 2028 invoice is generated | the due date is 29 Feb 2028 | FR-PRC-008 |
| AT-PRC-03 | Retroactive increase | June and July invoices issued at 1,000 USD; amendment to 1,100 USD effective 1 June approved on 5 Aug | August billing runs | June and July invoices are unchanged; an adjustment line of 200.00 USD (2 × 100) referencing both periods is proposed | FR-PRC-010, FR-PRC-011 |


### 26.2.8 Invoicing and Billing (BILL)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-BILL-01 | No duplicate recurring invoice | the May 2027 billing run already issued invoice INV-2027-00412 for agreement AG-0101 | the May billing run is executed again | no new invoice is created for AG-0101 and the preview lists it as ALREADY_INVOICED | FR-BILL-001, FR-BILL-003 |
| AT-BILL-02 | Preview creates nothing | a billing preview for June | the user closes the preview without confirming | no invoices or numbers are created | FR-BILL-002 |
| AT-BILL-03 | Correction after payment | a paid invoice over-billed by 50.00 USD | the accountant attempts to edit the invoice | editing is rejected; a credit note of 50.00 is created, creating tenant credit of 50.00 | FR-BILL-009 |
| AT-BILL-04 | Cancellation blocked when paid | an issued invoice with a 100.00 allocation | cancellation is requested | the request is rejected with INVOICE_HAS_PAYMENTS | FR-BILL-010 |


### 26.2.9 Payment Collection and Receipts (PAY)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-PAY-01 | Partial payment | invoice INV-1 of 600.00 USD outstanding | a payment of 250.00 is recorded | INV-1 is Partially Paid with outstanding 350.00 and receipt issued for 250.00 | FR-PAY-003, FR-PAY-009 |
| AT-PAY-02 | Payment across invoices | INV-1 outstanding 350.00 (due 5 May) and INV-2 600.00 (due 5 June) | a payment of 700.00 is recorded with default allocation | INV-1 is fully paid (350.00) and 350.00 is allocated to INV-2, outstanding 250.00 | FR-PAY-004, FR-PAY-005 |
| AT-PAY-03 | Duplicate submission | a payment request with idempotency key K1 succeeded | the same request with K1 is resent after a timeout | the original payment and receipt are returned and no second payment exists | FR-PAY-008 |
| AT-PAY-04 | Reversal keeps original | a completed payment of 700.00 allocated to INV-1 and INV-2 | an approved reversal is executed | the payment shows Reversed with reversal record; INV-1 and INV-2 outstanding restored; reversing journal posted | FR-PAY-010, FR-PAY-011, FR-PAY-015 |


### 26.2.10 Security Deposit and Advance Rent (DEP)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-DEP-01 | Deposit not income | a deposit request of 1,200 USD | the tenant pays 1,200 USD | deposit balance is 1,200.00; journal credits Security Deposits Liability; no income account is credited | FR-DEP-002, FR-DEP-003 |
| AT-DEP-02 | Deduction requires approval | a deposit of 1,200 and a proposed damage deduction of 300 with photographs | the refund is requested before approval of the deduction | the refund is blocked with PENDING_DEDUCTIONS | FR-DEP-004, FR-DEP-005 |
| AT-DEP-03 | Partial approval | proposed deductions 300 (damage) and 150 (cleaning) | the GM approves damage 200 and rejects cleaning | settlement shows deductions 200 and refund 1,000.00 | FR-DEP-005, FR-DEP-006 |


### 26.2.11 Utility Billing (UTIL)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-UTIL-01 | Lower reading rejected | previous reading 1,250 kWh | a current reading of 1,180 is entered | the reading is rejected with READING_BELOW_PREVIOUS and options for correction or replacement | FR-UTIL-004 |
| AT-UTIL-02 | Consumption charge | previous 1,250, current 1,430 and an illustrative flat rate 0.20 USD/kWh | utility billing runs | consumption 180 kWh and charge 36.00 USD | FR-UTIL-003, FR-UTIL-007 |
| AT-UTIL-03 | Shared allocation rounding | a shared water cost of 100.00 USD across 3 occupied units by unit count | allocation runs | shares are 33.34, 33.33, 33.33 with the rounding cent assigned to the first unit by code (documented rule) and total 100.00 | FR-UTIL-009 |


### 26.2.12 Maintenance Management (MNT)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-MNT-01 | Approval within limit | a Property Manager with limit 300 USD | a work order estimated at 450 USD is approved by the manager | the approval moves to the GM and the work order stays Under Review | FR-MNT-003 |
| AT-MNT-02 | Tenant-responsibility charge | a completed tenant-responsibility repair costing 80 USD | the accountant finalises costs | a tenant charge of 80.00 is proposed for invoicing | FR-MNT-002, FR-MNT-010 |


### 26.2.13 Move-In, Move-Out and Inspection (INS)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-INS-01 | Unit locked until checks complete | a move-out with keys not yet returned | a user tries to set the unit Available | the change is rejected with MOVE_OUT_INCOMPLETE listing “key return” | FR-INS-008 |
| AT-INS-02 | Final rent proration | monthly rent 600 USD paid to 30 June and move-out on 10 June | final settlement is generated | a credit for 20 days (600 × 20/30 = 400.00) is proposed only if the agreement and policy allow refunds of unused rent (D-08); otherwise none | FR-INS-006, FR-INS-007 |


### 26.2.14 Lease Renewal and Termination (REN)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-REN-01 | Renewal preserves original | agreement AG-0101 term 1 at 600 USD ending 31 Dec 2027 | a renewal at 630 USD from 1 Jan 2028 is approved | term 1 remains with 600 USD; term 2 has 630 USD; history shows both | FR-REN-003 |
| AT-REN-02 | Early termination | monthly rent 600 USD, invoiced to 30 June, termination effective 15 June approved with a contractual fee of 600 USD | final billing runs | a credit note for unused rent per policy (D-08) and a termination fee invoice of 600.00 are proposed for approval | FR-REN-006, FR-REN-008 |
| AT-REN-03 | No auto-termination | an agreement past end date with no decision | the nightly job runs | status is unchanged (Active, flagged “past end date”) and the Property Manager is alerted | FR-REN-011 |


### 26.2.15 Property Expenses and Financial Management (EXP)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-EXP-01 | Duplicate vendor invoice | vendor VEN-012 invoice 5531 recorded | the same vendor invoice number is entered again | the save is rejected with DUPLICATE_VENDOR_INVOICE | FR-EXP-001 |
| AT-EXP-02 | Accrual-based summary | June rent invoiced 10,000, collected 8,000, expenses incurred 3,000 of which 1,000 unpaid | the June property summary is run | revenue 10,000.00, expenses 3,000.00, net operating result 7,000.00; collected cash 8,000.00 and receivables shown separately | FR-EXP-010 |


### 26.2.16 Accounting Integration (ACC)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-ACC-01 | Posting failure rollback | the accounting account mapping for the payment method is missing | a payment is recorded | the request fails with ACCOUNT_MAPPING_MISSING; no payment, allocation or receipt exists | FR-ACC-002 |
| AT-ACC-02 | Unbalanced journal rejected | a manual journal debit 100.00 and credit 90.00 | the user posts it | the request is rejected with UNBALANCED_JOURNAL | FR-ACC-004, FR-ACC-006 |
| AT-ACC-03 | Deposit liability reconciles | deposits held totalling 54,300.00 USD in the subledger | the trial balance is run | the Security Deposits Liability account shows 54,300.00 credit and the reconciliation check passes | FR-ACC-008, FR-ACC-011 |


### 26.2.17 Reports and Analytics (RPT)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-RPT-01 | Aging reconciles | receivables at 31 May | the aging report is run | the aging total equals the receivable control account balance | FR-RPT-007, FR-RPT-008 |
| AT-RPT-02 | Export logged | an accountant exports the tenant register | the export completes | an export log with filters and row count exists | FR-RPT-010 |


### 26.2.18 Notifications and Reminders (NTF)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-NTF-01 | Reminder sent | an invoice due 5 June and reminder 3 days before | the scheduler runs on 2 June | an in-app and email reminder are sent in the tenant’s language and delivery is recorded | FR-NTF-001, FR-NTF-009, FR-NTF-010 |
| AT-NTF-02 | Retry on failure | the email provider returns an error | delivery is attempted | the delivery is retried up to 3 times then marked Failed | FR-NTF-010 |


### 26.2.19 Document Management (DOC)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-DOC-01 | Sensitive document access | a tenant ID document classified Restricted | a Maintenance Officer requests it | the API returns 404 and the attempt is logged | FR-DOC-004, FR-DOC-006 |
| AT-DOC-02 | Invalid file | an executable renamed .pdf | it is uploaded | the upload is rejected with INVALID_FILE_TYPE | FR-DOC-007 |


### 26.2.20 Audit and Internal Control (AUD)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-AUD-01 | Rent change audited | an approved amendment changing rent from 600 to 650 USD | the audit trail is viewed | an entry shows user, time, old 600, new 650, reason and approver | FR-AUD-001, FR-AUD-002 |
| AT-AUD-02 | Audit immutable | the application database role | an UPDATE on audit_logs is attempted | the database denies the statement | FR-AUD-003 |


### 26.2.21 Vehicle and Equipment Rental Extension (AST)


| Test ID | Scenario | Given | When | Then | Requirements |
|---|---|---|---|---|---|
| AT-AST-01 | Usage overage | a limit of 200 km per day for 2 days, check-out 10,000 km, check-in 10,550 km and an illustrative overage rate 0.15 USD/km | check-in is completed | overage 150 km and charge 22.50 USD are proposed | FR-AST-003, FR-AST-004 |


# 27. Open Questions and Decisions Required


## 27.1 Business Decisions


| ID | Decision | Recommended default | Alternatives | Consequences | Owner |
|---|---|---|---|---|---|
| D-01 | Invoice and receipt currency policy | USD invoices; KHR accepted at the daily rate entered by the accountant; receipts show both | KHR invoices for selected tenants; fixed monthly rate | Rate source and rounding affect collections and reconciliation | Owner, Accountant |
| D-02 | Billing period anchoring | Calendar month with prorated first month | Anniversary of start date | Simpler month-end reporting vs tenant expectations | GM |
| D-03 | Proration method and move-out day | Actual days in month; move-out day counted as occupied | 30-day basis; move-out day free | Amounts in E1–E5 change | Owner, Accountant |
| D-04 | Payment allocation order | Oldest due first; fees → utilities → services → rent within a due date | Rent first; tenant-specified only | Affects which balances remain and late fees | Accountant |
| D-05 | Unit hold for draft agreements | No hold for drafts; hold from Pending Approval | Tentative hold for 48 h on drafts | Risk of double offers vs blocked inventory | GM |
| D-06 | Late-fee policy | Defined per agreement; proposals reviewed before issue | Automatic issue; no late fees | Revenue vs tenant relations; legal limits (V-03) | Owner |
| D-07 | Hold-over after end date | Continue billing at last rent as month-to-month, flagged for decision | Stop billing at end date; hold-over premium | Revenue and legal position (V-01) | Owner |
| D-08 | Refund of unused prepaid rent on early move-out | Per agreement clause; default no automatic refund, proposal for approval | Always refund pro-rata | Customer fairness vs revenue | Owner |
| D-09 | Shared costs of vacant units | Landlord bears vacant share | Redistribute to occupied units | Tenant charges and contracts must allow | GM |
| D-10 | Book of record for accounting | Built-in ledger for SMEs without accounting software | External accounting system with journal export | Scope of Phase 5; reconciliation responsibilities | Owner, Accountant |
| D-11 | Separation of duties for small teams | Full SoD; reduced-SoD mode only with Owner as approver and RPT-48 review | Always full SoD | Practicality vs control | Owner |
| D-12 | Vehicle and equipment rentals | Phase 6 (AST module) | MVP if core business | Adds date-time bookings and usage charges | Owner |
| D-13 | Tenant transfer to another unit | New agreement plus deposit transfer | Amendment replacing the unit | Contract documentation and reporting history | GM |
| D-14 | Tenant record merge | No merge in MVP; duplicates flagged | Supervised merge tool | Data quality vs risk of mixing histories | GM |
| D-15 | Third-party owner management (owner statements, fees) | Out of scope for release 1 | Add owner entities, statements and payouts | Significant accounting scope | Owner |
| D-16 | Invoice grouping | One invoice per agreement per period (rent + charges + utilities) | Per tenant across agreements; separate utility invoices | Document volume and allocation | Accountant |
| D-17 | Revenue recognition timing | Accrual by period covered (deferral of advance billing) | Recognise on invoice date | Accuracy vs simplicity; framework (V-06) | Accountant |
| D-18 | Hosting | Managed cloud region near Cambodia with encrypted off-site backups | Local data centre; on-premises server | Cost, operations, data residency (V-05) | Owner |
| D-19 | Messaging channels | In-app and email in MVP; SMS/Telegram after provider selection | SMS in MVP | Delivery reach vs integration effort and cost | GM |
| D-20 | Retention periods | Per legal advice (V-05, V-10); default keep financial records 10 years, ID copies until 1 year after relationship ends | Other periods | Storage cost and privacy risk | Owner |


## 27.2 Legal, Tax and Regulatory Items Requiring Professional Verification

No values or legal interpretations are provided for these items; configuration that depends on them stays inactive or is clearly marked until verified by a qualified Cambodian lawyer, tax adviser or accountant.


| ID | Item | Affects |
|---|---|---|
| V-01 | Lease formation, required contract content, registration, renewal, hold-over, notice, termination and eviction rules for residential and commercial leases | AGR, REN, templates |
| V-02 | Joint and several liability of co-tenants and enforceability of guarantees | AGR, TEN |
| V-03 | Limits on late-payment charges, interest and penalties | BILL (late fees) |
| V-04 | Rules on security deposits: amount limits, holding, permitted deductions, refund timing, forfeiture, unclaimed deposits | DEP, INS |
| V-05 | Personal data protection: collection and storage of identification documents, consent, retention, disclosure, cross-border hosting | TEN, DOC, hosting |
| V-06 | Applicable accounting framework and treatment of rent revenue, deposits, advance rent, capital expenditure and bad debts | ACC, EXP, reports |
| V-07 | Re-billing of electricity and water to tenants: supplier rules, permitted charges and tariffs | UTIL |
| V-08 | Validity of electronic signatures and electronic acknowledgements for leases and receipts | AGR, INS |
| V-09 | Vehicle and equipment rental licensing, insurance and liability requirements | AST |
| V-10 | Taxes on rental income and payments (e.g., tax on rental income, withholding on rent paid by business tenants, VAT on commercial rent, property-related taxes) — applicability, rates and filing | ORG tax codes, BILL, ACC |
| V-11 | Invoice and receipt content and numbering requirements, including any electronic invoicing obligations | BILL, PAY, templates |


## 27.3 Dependencies


| ID | Dependency | Needed for |
|---|---|---|
| DP-01 | Agreement, invoice, receipt and settlement templates approved (EN/KM) | Phase 2–3 |
| DP-02 | Payment provider selection and sandbox (card/QR) | Phase 6 online payments |
| DP-03 | Bank statement CSV formats from the business’s banks | Bank reconciliation |
| DP-04 | SMS or messaging provider contract and API | SMS notifications |
| DP-05 | Khmer translator and native-speaker reviewer | UI and documents |
| DP-06 | Clean source data (units, tenants, agreements, balances, deposits) | Migration |


## 27.4 Open Questions

Which properties and rental types will go live first, and how many units each?

Are any properties managed for third-party owners (affects D-15)?

Is there existing accounting software, and who is the accountant of record (D-10)?

Which payment methods are used today, and which banks?

Are utilities re-billed today, and on what basis (own meters, shared, included in rent)?

Which approvals are required today for discounts, refunds and expenses, and at what amounts?

Are any tenants billed quarterly or annually, or in KHR?

What reports does management currently use monthly?


# Appendix A. Functional Requirements Catalogue

Consolidated list of all functional requirements (Deliverable 2). Full context is in Section 6.


| ID | Module | Requirement | Priority | Src | Acceptance |
|---|---|---|---|---|---|
| FR-AUTH-001 | AUTH | Sign in and sign out | Must | C | AT-AUTH-101 |
| FR-AUTH-002 | AUTH | Password storage and policy | Must | C | AT-AUTH-102 |
| FR-AUTH-003 | AUTH | Password reset | Must | C | AT-AUTH-103 |
| FR-AUTH-004 | AUTH | User activation and deactivation | Must | C | AT-AUTH-104 |
| FR-AUTH-005 | AUTH | Roles and permissions | Must | C | AT-AUTH-105 |
| FR-AUTH-006 | AUTH | Company, branch and property scope | Must | C | AT-AUTH-01 |
| FR-AUTH-007 | AUTH | Approval limits | Must | C | AT-AUTH-03 |
| FR-AUTH-008 | AUTH | Separation of administration and finance | Must | C | AT-AUTH-02 |
| FR-AUTH-009 | AUTH | Session management | Must | C | AT-AUTH-106 |
| FR-AUTH-010 | AUTH | Failed sign-in protection | Must | C | AT-AUTH-107 |
| FR-AUTH-011 | AUTH | Optional multi-factor authentication | Should | P | AT-AUTH-108 |
| FR-AUTH-012 | AUTH | Server-side authorisation | Must | C | AT-AUTH-01 |
| FR-AUTH-013 | AUTH | Access review | Should | P | AT-AUTH-109 |
| FR-ORG-001 | ORG | Company profile | Must | C | AT-ORG-101 |
| FR-ORG-002 | ORG | Branch management | Must | C | AT-ORG-102 |
| FR-ORG-003 | ORG | Currencies | Must | C | AT-ORG-103 |
| FR-ORG-004 | ORG | Exchange rates | Must | C | AT-ORG-01 |
| FR-ORG-005 | ORG | Document numbering | Must | C | AT-ORG-104 |
| FR-ORG-006 | ORG | Tax and fee codes | Must | C | AT-ORG-02 |
| FR-ORG-007 | ORG | Cambodian address structure | Must | C | AT-ORG-105 |
| FR-ORG-008 | ORG | Localisation settings | Must | C | AT-ORG-106 |
| FR-ORG-009 | ORG | Document templates | Must | C | AT-ORG-107 |
| FR-ORG-010 | ORG | Rental term defaults | Must | C | AT-ORG-108 |
| FR-DSH-001 | DSH | Management dashboard | Should | C | AT-DSH-01 |
| FR-DSH-002 | DSH | Property Manager dashboard | Should | C | AT-DSH-101 |
| FR-DSH-003 | DSH | Cashier dashboard | Should | C | AT-DSH-102 |
| FR-DSH-004 | DSH | Defined metric sources | Must | C | AT-DSH-01 |
| FR-DSH-005 | DSH | Distinguish income measures | Must | C | AT-DSH-02 |
| FR-DSH-006 | DSH | Drill-down | Should | P | AT-DSH-103 |
| FR-PROP-001 | PROP | Property register | Must | C | AT-PROP-101 |
| FR-PROP-002 | PROP | Buildings and floors | Should | C | AT-PROP-102 |
| FR-PROP-003 | PROP | Unit register | Must | C | AT-PROP-103 |
| FR-PROP-004 | PROP | Configurable unit types and attributes | Must | C | AT-PROP-104 |
| FR-PROP-005 | PROP | Unit status control | Must | C | AT-PROP-02 |
| FR-PROP-006 | PROP | No overlapping occupancy | Must | C | AT-PROP-01 |
| FR-PROP-007 | PROP | Availability search | Must | C | AT-PROP-105 |
| FR-PROP-008 | PROP | Unit inventory | Should | C | AT-PROP-106 |
| FR-PROP-009 | PROP | Photographs and documents | Should | C | AT-PROP-107 |
| FR-PROP-010 | PROP | Base price history | Must | C | AT-PROP-03 |
| FR-PROP-011 | PROP | Inspection and maintenance history | Should | C | AT-PROP-108 |
| FR-PROP-012 | PROP | Unit retirement | Should | P | AT-PROP-109 |
| FR-PROP-013 | PROP | Unit import | Should | P | AT-PROP-110 |
| FR-TEN-001 | TEN | Individual tenant registration | Must | C | AT-TEN-101 |
| FR-TEN-002 | TEN | Business tenant registration | Must | C | AT-TEN-102 |
| FR-TEN-003 | TEN | Tenant code generation | Must | C | AT-TEN-103 |
| FR-TEN-004 | TEN | Contacts and addresses | Must | C | AT-TEN-104 |
| FR-TEN-005 | TEN | Identification information | Must | C | AT-TEN-02 |
| FR-TEN-006 | TEN | Emergency contacts and representatives | Should | C | AT-TEN-105 |
| FR-TEN-007 | TEN | Co-tenants, guarantors and relationships | Must | C | AT-TEN-106 |
| FR-TEN-008 | TEN | Duplicate detection | Must | C | AT-TEN-01 |
| FR-TEN-009 | TEN | Tenant status | Must | C | AT-TEN-107 |
| FR-TEN-010 | TEN | Rental, payment and deposit history | Must | C | AT-TEN-108 |
| FR-TEN-011 | TEN | Tenant documents | Must | C | AT-TEN-109 |
| FR-TEN-012 | TEN | Internal notes and complaints | Should | C | AT-TEN-110 |
| FR-TEN-013 | TEN | Multiple units per tenant | Must | C | AT-TEN-111 |
| FR-AGR-001 | AGR | Draft agreement | Must | C | AT-AGR-101 |
| FR-AGR-002 | AGR | Agreement numbering | Must | C | AT-AGR-102 |
| FR-AGR-003 | AGR | Multiple units and tenants | Must | C | AT-AGR-04 |
| FR-AGR-004 | AGR | Commercial terms | Must | C | AT-AGR-103 |
| FR-AGR-005 | AGR | Availability validation | Must | C | AT-AGR-104 |
| FR-AGR-006 | AGR | Approval workflow | Must | C | AT-AGR-105 |
| FR-AGR-007 | AGR | Agreement document generation | Must | C | AT-AGR-106 |
| FR-AGR-008 | AGR | Signing and acknowledgement | Must | C | AT-AGR-107 |
| FR-AGR-009 | AGR | Activation | Must | C | AT-AGR-03 |
| FR-AGR-010 | AGR | Status control | Must | C | AT-AGR-02 |
| FR-AGR-011 | AGR | Executed versions preserved | Must | C | AT-AGR-01 |
| FR-AGR-012 | AGR | Amendment workflow | Must | C | AT-AGR-01 |
| FR-AGR-013 | AGR | Cancellation before commencement | Must | C | AT-AGR-108 |
| FR-AGR-014 | AGR | Contract history | Must | C | AT-AGR-109 |
| FR-AGR-015 | AGR | End-of-term handling | Must | C | AT-AGR-110 |
| FR-PRC-001 | PRC | Billing frequencies | Must | C | AT-PRC-101 |
| FR-PRC-002 | PRC | Fixed rent | Must | C | AT-PRC-102 |
| FR-PRC-003 | PRC | Variable rent | Could | C | AT-PRC-103 |
| FR-PRC-004 | PRC | Rent increases and escalation | Must | C | AT-PRC-01 |
| FR-PRC-005 | PRC | Promotions, discounts and rent-free periods | Must | C | AT-PRC-104 |
| FR-PRC-006 | PRC | Proration | Must | C | AT-PRC-105 |
| FR-PRC-007 | PRC | Additional recurring charges | Must | C | AT-PRC-106 |
| FR-PRC-008 | PRC | Due dates and month-end | Must | C | AT-PRC-02 |
| FR-PRC-009 | PRC | Versioned schedules | Must | C | AT-PRC-107 |
| FR-PRC-010 | PRC | No silent rewriting of issued invoices | Must | C | AT-PRC-03 |
| FR-PRC-011 | PRC | Retroactive adjustments | Must | C | AT-PRC-03 |
| FR-PRC-012 | PRC | Schedule preview | Should | P | AT-PRC-108 |
| FR-BILL-001 | BILL | Recurring invoice generation | Must | C | AT-BILL-01 |
| FR-BILL-002 | BILL | Batch preview and validation | Must | C | AT-BILL-02 |
| FR-BILL-003 | BILL | Duplicate prevention | Must | C | AT-BILL-01 |
| FR-BILL-004 | BILL | Manual invoices | Must | C | AT-BILL-101 |
| FR-BILL-005 | BILL | Invoice types | Must | C | AT-BILL-102 |
| FR-BILL-006 | BILL | Invoice content | Must | C | AT-BILL-103 |
| FR-BILL-007 | BILL | Invoice numbering on issue | Must | C | AT-BILL-104 |
| FR-BILL-008 | BILL | Backend calculation | Must | C | AT-BILL-105 |
| FR-BILL-009 | BILL | Credit notes | Must | C | AT-BILL-03 |
| FR-BILL-010 | BILL | Controlled cancellation | Must | C | AT-BILL-04 |
| FR-BILL-011 | BILL | Overdue status and late fees | Must | C | AT-BILL-106 |
| FR-BILL-012 | BILL | Invoice printing | Must | C | AT-BILL-107 |
| FR-BILL-013 | BILL | Invoice history | Must | C | AT-BILL-108 |
| FR-BILL-014 | BILL | Outstanding balance tracking | Must | C | AT-BILL-109 |
| FR-BILL-015 | BILL | Accounting posting on issue | Must | C | AT-BILL-110 |
| FR-PAY-001 | PAY | Record payment | Must | C | AT-PAY-101 |
| FR-PAY-002 | PAY | Payment methods | Must | C | AT-PAY-102 |
| FR-PAY-003 | PAY | Partial and full payment | Must | C | AT-PAY-01 |
| FR-PAY-004 | PAY | Payment allocation | Must | C | AT-PAY-02 |
| FR-PAY-005 | PAY | Configurable allocation order | Must | C | AT-PAY-02 |
| FR-PAY-006 | PAY | Advance and unallocated payments | Must | C | AT-PAY-103 |
| FR-PAY-007 | PAY | Overpayment handling | Must | C | AT-PAY-104 |
| FR-PAY-008 | PAY | Duplicate submission prevention | Must | C | AT-PAY-03 |
| FR-PAY-009 | PAY | Receipts | Must | C | AT-PAY-01 |
| FR-PAY-010 | PAY | Payment reversal | Must | C | AT-PAY-04 |
| FR-PAY-011 | PAY | No deletion of finalized payments | Must | C | AT-PAY-04 |
| FR-PAY-012 | PAY | Refund request | Must | C | AT-PAY-105 |
| FR-PAY-013 | PAY | Currency handling | Must | C | AT-PAY-106 |
| FR-PAY-014 | PAY | Cashier sessions and daily reconciliation | Must | C | AT-PAY-107 |
| FR-PAY-015 | PAY | Payment posting | Must | C | AT-PAY-04 |
| FR-DEP-001 | DEP | Deposit requirement | Must | C | AT-DEP-101 |
| FR-DEP-002 | DEP | Deposit receipt | Must | C | AT-DEP-01 |
| FR-DEP-003 | DEP | Deposit balance | Must | C | AT-DEP-01 |
| FR-DEP-004 | DEP | Deduction proposals | Must | C | AT-DEP-02 |
| FR-DEP-005 | DEP | Deduction and refund approval | Must | C | AT-DEP-02, AT-DEP-03 |
| FR-DEP-006 | DEP | Settlement statement | Must | C | AT-DEP-03 |
| FR-DEP-007 | DEP | Refund processing | Must | C | AT-DEP-102 |
| FR-DEP-008 | DEP | Renewal and transfer | Must | C | AT-DEP-103 |
| FR-DEP-009 | DEP | Advance rent | Must | C | AT-DEP-104 |
| FR-DEP-010 | DEP | Deposit history and reconciliation | Must | C | AT-DEP-105 |
| FR-DEP-011 | DEP | Excess deductions | Should | P | AT-DEP-106 |
| FR-UTIL-001 | UTIL | Utility types | Must | C | AT-UTIL-101 |
| FR-UTIL-002 | UTIL | Meters | Must | C | AT-UTIL-102 |
| FR-UTIL-003 | UTIL | Meter readings | Must | C | AT-UTIL-02 |
| FR-UTIL-004 | UTIL | Reading validation | Must | C | AT-UTIL-01 |
| FR-UTIL-005 | UTIL | Meter replacement and correction | Must | C | AT-UTIL-103 |
| FR-UTIL-006 | UTIL | Configurable rates | Must | C | AT-UTIL-104 |
| FR-UTIL-007 | UTIL | Meter-based charges | Must | C | AT-UTIL-02 |
| FR-UTIL-008 | UTIL | Fixed charges | Must | C | AT-UTIL-105 |
| FR-UTIL-009 | UTIL | Shared-cost allocation | Must | C | AT-UTIL-03 |
| FR-UTIL-010 | UTIL | Utility invoicing | Must | C | AT-UTIL-106 |
| FR-UTIL-011 | UTIL | Utility payment tracking | Must | C | AT-UTIL-107 |
| FR-UTIL-012 | UTIL | Reading import | Should | P | AT-UTIL-108 |
| FR-MNT-001 | MNT | Maintenance requests | Must | C | AT-MNT-101 |
| FR-MNT-002 | MNT | Responsibility classification | Must | C | AT-MNT-02 |
| FR-MNT-003 | MNT | Approval of costs | Must | C | AT-MNT-01 |
| FR-MNT-004 | MNT | Work orders and assignment | Must | C | AT-MNT-102 |
| FR-MNT-005 | MNT | Contractors | Should | C | AT-MNT-103 |
| FR-MNT-006 | MNT | Status tracking | Must | C | AT-MNT-104 |
| FR-MNT-007 | MNT | Materials and actual costs | Should | C | AT-MNT-105 |
| FR-MNT-008 | MNT | Completion and verification | Should | C | AT-MNT-106 |
| FR-MNT-009 | MNT | Tenant notification | Should | C | AT-MNT-107 |
| FR-MNT-010 | MNT | Cost linkage | Must | C | AT-MNT-02 |
| FR-MNT-011 | MNT | Preventive maintenance | Could | C | AT-MNT-108 |
| FR-MNT-012 | MNT | Maintenance history | Should | C | AT-MNT-109 |
| FR-INS-001 | INS | Move-in checklist | Must | C | AT-INS-101 |
| FR-INS-002 | INS | Tenant acknowledgement | Must | C | AT-INS-102 |
| FR-INS-003 | INS | Key handover records | Must | C | AT-INS-103 |
| FR-INS-004 | INS | Inspection scheduling | Should | C | AT-INS-104 |
| FR-INS-005 | INS | Condition and damage recording | Must | C | AT-INS-105 |
| FR-INS-006 | INS | Final readings and charges | Must | C | AT-INS-02 |
| FR-INS-007 | INS | Final settlement | Must | C | AT-INS-02 |
| FR-INS-008 | INS | Unit availability control | Must | C | AT-INS-01 |
| FR-INS-009 | INS | Preserved records | Must | C | AT-INS-106 |
| FR-INS-010 | INS | Approval of damage deductions | Must | C | AT-INS-107 |
| FR-REN-001 | REN | Expiry alerts | Must | C | AT-REN-101 |
| FR-REN-002 | REN | Renewal offers and rent adjustment proposals | Must | C | AT-REN-102 |
| FR-REN-003 | REN | Renewal generation | Must | C | AT-REN-01 |
| FR-REN-004 | REN | Extension | Must | C | AT-REN-103 |
| FR-REN-005 | REN | Notice recording | Must | C | AT-REN-104 |
| FR-REN-006 | REN | Early termination | Must | C | AT-REN-02 |
| FR-REN-007 | REN | Termination approval | Must | C | AT-REN-105 |
| FR-REN-008 | REN | Final billing | Must | C | AT-REN-02 |
| FR-REN-009 | REN | Agreement closure | Must | C | AT-REN-106 |
| FR-REN-010 | REN | Unit transfer | Should | C | AT-REN-107 |
| FR-REN-011 | REN | No automatic termination | Must | C | AT-REN-03 |
| FR-EXP-001 | EXP | Expense recording | Must | C | AT-EXP-01 |
| FR-EXP-002 | EXP | Expense categories | Must | C | AT-EXP-101 |
| FR-EXP-003 | EXP | Expense approval | Must | C | AT-EXP-102 |
| FR-EXP-004 | EXP | Expense payment | Must | C | AT-EXP-103 |
| FR-EXP-005 | EXP | Vendors | Should | C | AT-EXP-104 |
| FR-EXP-006 | EXP | Shared cost allocation | Should | C | AT-EXP-105 |
| FR-EXP-007 | EXP | Budgets | Should | C | AT-EXP-106 |
| FR-EXP-008 | EXP | Budget versus actual | Should | C | AT-EXP-107 |
| FR-EXP-009 | EXP | Capital vs operating | Could | C | AT-EXP-108 |
| FR-EXP-010 | EXP | Property financial summary | Should | C | AT-EXP-02 |
| FR-ACC-001 | ACC | Chart of accounts | Must | C | AT-ACC-101 |
| FR-ACC-002 | ACC | Automatic journal posting | Must | C | AT-ACC-01 |
| FR-ACC-003 | ACC | Account mapping | Must | C | AT-ACC-102 |
| FR-ACC-004 | ACC | Balanced journals | Must | C | AT-ACC-02 |
| FR-ACC-005 | ACC | Immutable posted journals | Must | C | AT-ACC-103 |
| FR-ACC-006 | ACC | Manual journals | Must | C | AT-ACC-02 |
| FR-ACC-007 | ACC | Accounts receivable subledger | Must | C | AT-ACC-104 |
| FR-ACC-008 | ACC | Deposit and advance rent liabilities | Must | C | AT-ACC-03 |
| FR-ACC-009 | ACC | Revenue recognition | Must | C | AT-ACC-105 |
| FR-ACC-010 | ACC | Bank accounts and reconciliation | Should | C | AT-ACC-106 |
| FR-ACC-011 | ACC | General ledger and trial balance | Must | C | AT-ACC-03 |
| FR-ACC-012 | ACC | Financial statements | Should | C | AT-ACC-107 |
| FR-ACC-013 | ACC | Accounting period closing | Must | C | AT-ACC-108 |
| FR-ACC-014 | ACC | Write-off | Should | C | AT-ACC-109 |
| FR-ACC-015 | ACC | External accounting export | Should | P | AT-ACC-110 |
| FR-RPT-001 | RPT | Property reports | Must | C | AT-RPT-101 |
| FR-RPT-002 | RPT | Tenant reports | Must | C | AT-RPT-102 |
| FR-RPT-003 | RPT | Rental income reports | Must | C | AT-RPT-103 |
| FR-RPT-004 | RPT | Deposit reports | Must | C | AT-RPT-104 |
| FR-RPT-005 | RPT | Utility reports | Must | C | AT-RPT-105 |
| FR-RPT-006 | RPT | Expense reports | Should | C | AT-RPT-106 |
| FR-RPT-007 | RPT | Financial reports | Must | C | AT-RPT-01 |
| FR-RPT-008 | RPT | Report definition elements | Must | C | AT-RPT-01 |
| FR-RPT-009 | RPT | Exports | Must | C | AT-RPT-107 |
| FR-RPT-010 | RPT | Export control | Must | C | AT-RPT-02 |
| FR-NTF-001 | NTF | Rent due and overdue reminders | Must | C | AT-NTF-01 |
| FR-NTF-002 | NTF | Agreement expiry and renewal deadlines | Must | C | AT-NTF-101 |
| FR-NTF-003 | NTF | Deposit settlement notices | Should | C | AT-NTF-102 |
| FR-NTF-004 | NTF | Maintenance and inspection updates | Should | C | AT-NTF-103 |
| FR-NTF-005 | NTF | Move-in and move-out dates | Should | C | AT-NTF-104 |
| FR-NTF-006 | NTF | Pending approvals | Must | C | AT-NTF-105 |
| FR-NTF-007 | NTF | Unpaid utility bills | Should | C | AT-NTF-106 |
| FR-NTF-008 | NTF | Channels | Must | C | AT-NTF-107 |
| FR-NTF-009 | NTF | Bilingual templates | Must | C | AT-NTF-01 |
| FR-NTF-010 | NTF | Delivery status and retries | Must | C | AT-NTF-01, AT-NTF-02 |
| FR-NTF-011 | NTF | Configurable rules | Should | C | AT-NTF-108 |
| FR-DOC-001 | DOC | Document categories | Must | C | AT-DOC-101 |
| FR-DOC-002 | DOC | Attachments and metadata | Must | C | AT-DOC-102 |
| FR-DOC-003 | DOC | Versioning | Must | C | AT-DOC-103 |
| FR-DOC-004 | DOC | Access restrictions | Must | C | AT-DOC-01 |
| FR-DOC-005 | DOC | Download permissions and signed URLs | Must | C | AT-DOC-104 |
| FR-DOC-006 | DOC | Audit history | Must | C | AT-DOC-01 |
| FR-DOC-007 | DOC | File validation and scanning | Must | C | AT-DOC-02 |
| FR-DOC-008 | DOC | Retention policies | Should | C | AT-DOC-105 |
| FR-DOC-009 | DOC | No public access | Must | C | AT-DOC-106 |
| FR-AUD-001 | AUD | Audited actions | Must | C | AT-AUD-01 |
| FR-AUD-002 | AUD | Audit record content | Must | C | AT-AUD-01 |
| FR-AUD-003 | AUD | Tamper protection | Must | C | AT-AUD-02 |
| FR-AUD-004 | AUD | No sensitive values | Must | C | AT-AUD-101 |
| FR-AUD-005 | AUD | Audit search and export | Must | C | AT-AUD-102 |
| FR-AUD-006 | AUD | Control exceptions report | Should | P | AT-AUD-103 |
| FR-AST-001 | AST | Asset attributes | Could | C | AT-AST-101 |
| FR-AST-002 | AST | Date-time bookings | Could | C | AT-AST-102 |
| FR-AST-003 | AST | Check-out and check-in inspections | Could | C | AT-AST-01 |
| FR-AST-004 | AST | Usage-based charges | Could | C | AT-AST-01 |
| FR-AST-005 | AST | Insurance and document expiry | Could | P | AT-AST-103 |


# Appendix B. Non-Functional Requirements Catalogue

Consolidated list (Deliverable 3). All targets are proposed.


| ID | Category | Target | Verification | Priority |
|---|---|---|---|---|
| NFR-PERF-001 | Performance | p95 ≤ 400 ms; error rate < 0.5 % | k6 load test | Must |
| NFR-PERF-002 | Performance | p95 ≤ 500 ms for first 25 results | Load test with trigram indexes | Must |
| NFR-PERF-003 | Performance | p95 ≤ 700 ms | Load test | Must |
| NFR-PERF-004 | Performance | p95 ≤ 800 ms | Load test | Must |
| NFR-PERF-005 | Performance | 5,500 agreements: preview ≤ 2 min, commit ≤ 5 min | Batch benchmark | Must |
| NFR-PERF-006 | Performance | ≤ 3 s for management dashboard with all widgets | Browser timing | Should |
| NFR-PERF-007 | Performance | ≤ 10 s on screen; full-year company reports as background jobs ≤ 5 min | Report benchmarks | Should |
| NFR-PERF-008 | Performance | ≤ 2 s per document; batch of 5,500 invoices ≤ 20 min with 2 workers | Benchmark | Should |
| NFR-PERF-009 | Performance | ≥ 50 concurrent staff users within PERF-001 targets; design for 200 | Load test | Must |
| NFR-SEC-001 | Security | No plaintext secrets; lockout after 5 failures | Security tests; code review | Must |
| NFR-SEC-002 | Security | 100 % endpoints covered by automated permission tests | Automated test suite | Must |
| NFR-SEC-003 | Security | TLS scan grade A | TLS scanner | Must |
| NFR-SEC-004 | Security | Values unreadable in dumps | Configuration audit; dump inspection | Must |
| NFR-SEC-005 | Security | 0 high findings in DAST | OWASP ZAP; fuzzing | Must |
| NFR-SEC-006 | Security | Sign-in 10/min per IP; exports 20/hour per user | Automated tests | Must |
| NFR-SEC-007 | Security | 0 public objects | Tests; storage audit | Must |
| NFR-SEC-008 | Security | 100 % sensitive document reads logged | Log inspection | Must |
| NFR-SEC-009 | Security | Daily verification passes; tampering detected in test | Integrity test | Must |
| NFR-SEC-010 | Security | 0 secrets detected by scanning | Secret scanning in CI | Must |
| NFR-SEC-011 | Security | No known critical vulnerabilities at release | Dependabot, Trivy | Must |
| NFR-SEC-012 | Security | 0 occurrences in log sampling | Automated log scan | Must |
| NFR-FIN-001 | Financial Integrity | 0 float usages for money (static check); calculation tests pass | Linters; unit tests (Section 21) | Must |
| NFR-FIN-002 | Financial Integrity | 100 % of injected failures leave no partial records | Fault-injection tests | Must |
| NFR-FIN-003 | Financial Integrity | 0 duplicate lines under concurrent and repeated billing runs | Concurrency test (TC-BILL-001) | Must |
| NFR-FIN-004 | Financial Integrity | Nightly check: Σ allocations = applied amounts; invoice outstanding = total − allocations − credits; 0 differences | Reconciliation job | Must |
| NFR-FIN-005 | Financial Integrity | Deposit subledger = liability account, daily | Reconciliation job | Must |
| NFR-FIN-006 | Financial Integrity | 0 deletions of financial records | Audit query; DB privileges | Must |
| NFR-FIN-007 | Financial Integrity | 0 unbalanced journals | Database constraint; nightly check | Must |
| NFR-FIN-008 | Financial Integrity | 0 duplicates in retry tests | TC-PAY-003 | Must |
| NFR-REL-001 | Reliability | ≥ 99.5 % monthly excluding announced maintenance | Uptime monitoring | Must |
| NFR-REL-002 | Reliability | RPO ≤ 15 minutes | Backup monitoring | Must |
| NFR-REL-003 | Reliability | RTO ≤ 4 hours; quarterly restore test with balance verification | Restore drill report | Must |
| NFR-REL-004 | Reliability | 100 % errors in standard format | API tests | Must |
| NFR-REL-005 | Reliability | Alert within 5 minutes | Alert drill | Must |
| NFR-REL-006 | Reliability | No duplicated effects in restart tests | Chaos test | Must |
| NFR-MAINT-001 | Maintainability | import-linter rules pass | CI | Must |
| NFR-MAINT-002 | Maintainability | Backend line coverage ≥ 80 %; billing, payment, deposit and posting services ≥ 95 % branch coverage | CI coverage report | Must |
| NFR-MAINT-003 | Maintainability | 100 % endpoints documented | CI check | Must |
| NFR-MAINT-004 | Maintainability | All schema changes via migrations; upgrade test in CI | CI | Must |
| NFR-MAINT-005 | Maintainability | CI lint and type checks pass | CI | Must |
| NFR-MAINT-006 | Maintainability | 100 % requests logged with correlation ID | Log review | Must |
| NFR-USA-001 | Usability and Localization | 100 % UI strings translated; native-speaker review of templates | Translation check; review | Must |
| NFR-USA-002 | Usability and Localization | Tasks completed in usability test on phone | Usability test | Must |
| NFR-USA-003 | Usability and Localization | Every register supports text search and ≥ 3 filters | UI review | Must |
| NFR-USA-004 | Usability and Localization | Status labels consistent across screens and documents | UI review | Must |
| NFR-USA-005 | Usability and Localization | Native-speaker visual check passes; text extractable | Visual test | Must |
| NFR-USA-006 | Usability and Localization | No critical axe violations | axe-core in CI | Should |
| NFR-USA-007 | Usability and Localization | Formatting tests pass | Unit tests | Must |


# Appendix C. Illustrative Invoice and Receipt Layout

Template fields only; values illustrative. Khmer labels are printed in the bilingual template (shown here as bracketed placeholders). Required invoice content must be confirmed (V-11).

+---------------------------------------------------------------------+
| [LOGO] Demo Rentals Co., Ltd. / [Khmer name]        INVOICE         |
|        #12, St. 000, Sangkat Boeng Keng Kang 1,      [Khmer]        |
|        Khan Boeng Keng Kang, Phnom Penh                             |
|        Tax ID: (if applicable)                                      |
+---------------------------------------------------------------------+
| Invoice No : INV-PP1-2027-00633     Issue date : 25/05/2027         |
| Tenant     : Sok Dara (T-00045)     Due date   : 05/06/2027         |
| Agreement  : AG-0101                Period     : 01/06-30/06/2027   |
| Property   : Riverside Apartments   Unit       : A-305              |
+---------------------------------------------------------------------+
| Description                      Qty / basis       Price     Amount |
| Rent June 2027                   1 month          600.00     600.00 |
| Service charge                   1 month           30.00      30.00 |
| Electricity 1,250-1,430 kWh      180 kWh           0.20       36.00 |
| Water (tiered)                   23 m3                         9.30 |
+---------------------------------------------------------------------+
| Subtotal                                                     675.30 |
| Discount                                                       0.00 |
| Tax (only if verified tax code configured)                     0.00 |
| TOTAL (USD)                                                  675.30 |
| Paid                                                           0.00 |
| Outstanding                                                  675.30 |
| KHR equivalent at 4,100 (information)                     2,768,730 |
+---------------------------------------------------------------------+
| Payment: cash at office or bank transfer to ABA 000 000 000         |
| Please quote invoice number as reference.                            |
+---------------------------------------------------------------------+

RECEIPT / [Khmer]           RC-PP1-2027-00841
Date: 10/06/2027 14:20     Cashier: Chan Sophea   Session: CS-0612
Tenant: Sok Dara (T-00045)        Method: Bank transfer
Reference: ABA-0610-778812
-------------------------------------------------------------
Applied to:
  INV-PP1-2027-00512  utilities              45.50
  INV-PP1-2027-00511  rent May              600.00
  INV-PP1-2027-00633  rent June (part)      254.50
-------------------------------------------------------------
TOTAL RECEIVED (USD)                        900.00
Remaining balance INV-PP1-2027-00633        345.50
-------------------------------------------------------------
        Thank you / [Khmer thank-you text]


# Appendix D. Glossary


| Term | Definition |
|---|---|
| Advance rent | Rent received for future periods; a liability until applied |
| Agreement version | Immutable record of executed agreement terms; amendments create new versions |
| Allocation | Assignment of a payment amount to an invoice |
| Billing run | Supervised generation of recurring invoices for a period and scope |
| Collected cash | Money received in a period regardless of the invoice period |
| Contractual rent | Rent due under the effective schedule version |
| Credit note | Document reducing an issued invoice |
| Deposit settlement | Statement of deposit, deductions and refund at the end of a tenancy |
| Hold-over | Tenant remaining after the end date without renewal |
| Idempotency key | Client key ensuring a repeated request has a single effect |
| Invoiced rent | Rent on issued invoices for a period |
| Outstanding receivable | Unpaid balance of issued invoices |
| Proration | Proportional charge for part of a billing period |
| Recognised revenue | Revenue posted in the ledger for the period it relates to |
| Rental schedule | Versioned list of charges for an agreement |
| Shared-cost pool | Cost to be allocated among several units by a documented method |
| Tenant credit | Unallocated or overpaid amounts held for a tenant (liability) |
| Unit | Rentable space or asset (room, apartment, office, shop, warehouse, vehicle, equipment) |
