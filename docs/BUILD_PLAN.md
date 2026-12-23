# Build plan: Rental Management System (ERMS)

The phases follow SRS chapter 23. Each phase ends with a version that is tested and can be used.

| Phase | Modules | Acceptance | Status |
|---|---|---|---|
| 1 Foundation | AUTH, ORG, TEN, DOC (basic), AUD, properties (basic) | AC-01, AC-02, AC-15 | **Built** |
| 2 Units and Rental Agreements | PROP, AGR, INS (move-in) | AC-03, AC-04 | **Built** |
| 3 Billing and Payments | PRC, BILL, PAY, DEP, ACC posting core | AC-05 to AC-11 | Next |
| 4 Utilities and Maintenance | UTIL, MNT, INS (move-out), REN | AC-12 to AC-14 | |
| 5 Reports and Accounting | RPT, DSH, EXP, ACC | AC-16 to AC-18 | |
| 6 Advanced Features | NTF channels, tenant portal, online payments, AST | AC-19, AC-20 | |

## Phase 3, in this order

1. Charge codes and accounts, tax on charges, invoices from the rental schedule (daily job), credit notes and adjustments
   after a change in the past.
2. Payments with receipts, allocation, exchange rate on the payment, `Idempotency-Key`; refunds with approval limits.
3. Deposits as their own ledger. The entries under **Deposits and advance rent** (`agreement_funds`) move into it.
4. Late fees, tenant statement, posting core for accounting.
5. Finish the Phase 2 items marked `partial` that wait for money: payment history of tenants, money paid before a cancellation.

Phase 4 finishes move-out, renewal, termination and the tenant status Former. Not planned yet: custom billing periods
(FR-PRC-001) and variable rent (FR-PRC-003).

## Before the first real use of Phase 2

- A legal adviser has to review the agreement texts and electronic signatures (A-07, V-01, V-08).
- Confirm the two defaults that were chosen: a draft does not hold a unit (D-05), and short-term agreements are billed by
  nights while the others use calendar months (D-02).
- Check the unit types, their attributes, the move-in checklist and the 36-month approval rule for your company.

## Before the first real use of Phase 1

- The Khmer texts need a review by a native speaker (DP-05).
- Decisions D-01, D-11, D-18 and D-20 (how long documents are kept).
- HTTPS, SMTP and, if wanted, a ClamAV server.
- Database changes: missing tables are created at the start. Changes to existing tables need an Alembic migration. Phase 2
  only adds tables, so a Phase 1 database works after the update; see "Update" in the README.
