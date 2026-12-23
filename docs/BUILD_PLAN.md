# Build plan: Rental Management System (ERMS)

The phases follow SRS chapter 23. Each phase ends with a version that is tested and can be used.

| Phase | Modules | Acceptance | Status |
|---|---|---|---|
| 1 Foundation | AUTH, ORG, TEN, DOC (basic), AUD, properties (basic) | AC-01, AC-02, AC-15 | **Built** |
| 2 Units and Rental Agreements | PROP, AGR, INS (move-in) | AC-03, AC-04 | Next |
| 3 Billing and Payments | PRC, BILL, PAY, DEP, ACC posting core | AC-05 to AC-11 | |
| 4 Utilities and Maintenance | UTIL, MNT, INS (move-out), REN | AC-12 to AC-14 | |
| 5 Reports and Accounting | RPT, DSH, EXP, ACC | AC-16 to AC-18 | |
| 6 Advanced Features | NTF channels, tenant portal, online payments, AST | AC-19, AC-20 | |

## Phase 2, in this order

1. Unit types with configurable attributes, unit register, base price history, inventory, import.
2. Unit status changes with allowed transitions; search of available units for a period.
3. Agreements: parties, units, terms, check for overlapping periods (AT-PROP-01), approval, signing, activation, amendments.
4. Agreement document in English and Khmer from the template settings.
5. Move-in inspection.
6. Finish the Phase 1 items marked `partial` that wait for agreements: tenant status Active and Former, rental history,
   roles of tenants in agreements, tenant scope through properties.

Before Phase 2 goes live, the SRS asks for:

- agreement templates reviewed by a legal adviser (A-07, V-01, V-08)
- decisions D-02 and D-05

## Before the first real use of Phase 1

- The Khmer texts need a review by a native speaker (DP-05).
- Decisions D-01, D-11, D-18 and D-20 (how long documents are kept).
- HTTPS, SMTP and, if wanted, a ClamAV server.
- Database changes: tables are created at the first start. From Phase 2 on, changes to existing tables need an Alembic
  migration, so that an installation with real data can be updated.
