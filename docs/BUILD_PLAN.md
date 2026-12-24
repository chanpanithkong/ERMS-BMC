# Build plan: Rental Management System (ERMS)

The phases follow SRS chapter 23.

| Phase | Modules | Acceptance | Status |
|---|---|---|---|
| 1 Foundation | AUTH, ORG, TEN, DOC, AUD, properties (basic) | AC-01, AC-02, AC-15 | **Built** |
| 2 Units and Rental Agreements | PROP, AGR, INS (move-in) | AC-03, AC-04 | **Built** |
| 3 Billing and Payments | PRC, BILL, PAY, DEP, ACC posting core | AC-05 to AC-11 | **Built** |
| 4 Utilities and Maintenance | UTIL, MNT, INS (move-out), REN | AC-12 to AC-14 | **Built** |
| 5 Reports and Accounting | RPT, DSH, EXP, ACC | AC-16 to AC-18 | **Built** |
| 6 Advanced Features | NTF channels, tenant portal, online payments, AST | AC-19, AC-20 | **Built**; both criteria are open |

[TRACEABILITY.md](TRACEABILITY.md) shows each requirement with its tests.

## Not built

- Variable rent per period (FR-PRC-003, priority Could). Use a manual invoice for the variable part.
- Owner statements (D-15) and advanced analytics. The SRS names them for Phase 6 without requirements.
- Automatic deletion of old documents (FR-DOC-008): the system lists what is due; deleting waits for decision D-20.
- Editable layouts for invoices and receipts (FR-ORG-009). The agreement texts can be edited.

## Before the first real use

| Who | What |
|---|---|
| Lawyer | Agreement texts, electronic signature, late fees, deposit deductions, notice and termination rules (A-07, V-01, V-03, V-04, V-08, V-09) |
| Accountant | Chart of accounts, account mapping, revenue recognition, statements, capital or operating expenses (V-06) |
| Accountant | Tax rates and utility prices (V-07, V-10, V-11). None is preset; the demo data are examples |
| Native speaker | All Khmer texts and printed documents (DP-05, AC-19) |
| Owner | The defaults chosen for D-02 to D-20, for example: a draft does not hold a unit (D-05), short-term rentals are billed by nights (D-02) |
| Owner | Contracts with a payment provider and an SMS provider (DP-02, DP-04), then a test with their test accounts |
| IT | HTTPS, SMTP, ClamAV if wanted, copies of the backups on another computer, one practice restore |
| IT | Load test with the amounts of workload W1 (AC-20) |
| Security | A penetration test before the tenant portal is open to the internet (RK-09) |

## Database changes

Missing tables are created at the start. A change to an existing table needs an Alembic migration. The migrations 0001 to 0006
follow the phases and only add tables.
