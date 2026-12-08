# GROZIA POS completion checklist

Status values: Not started / In progress / Implemented (unverified) / Verified (evidence linked) / Blocked.
Gate: Phase 1 starts only after the audit report is approved; Phase 2 only after Phase 1 is verified and approved.

Total: **50 requirements** (Phase 1: 20, Phase 2: 20, Regression: 10). The checklist was first written with 48 rows
(8 regression rows) and was reported as 49 by mistake; on 2026-12-07 R.9 and R.10 were added from Step 5 of the POS
brief ("Test every affected module", "Fix all confirmed regressions"). The 48 original rows are unchanged.

## Owner decisions for Phase 1 (confirmed 2026-12-08)

- **D1 – Open shift for every sales role.** Owner, Store Manager and Cashier can check out only while their own shift
  is open; checkout is blocked otherwise. Applies to P1.15.
- **D2 – Mandatory UPI and card references.** A UPI or card payment (alone or as part of a split) needs its
  transaction / approval reference, validated in the frontend and the backend, with tests. Applies to P1.8 and P1.9.
- **D3 – Bill / receipt email is part of Phase 1.** Email configuration, delivery, error handling and tests must be
  verified. Recorded under P1.20.

## Phase 1 – Professional POS

| # | Requirement | Status | Files / tables changed | Backend/API tests | Browser tests | PostgreSQL evidence | Remaining defects |
|---|---|---|---|---|---|---|---|
| P1.1 | Product search: fast search + category filter | Not started | – | – | – | – | – |
| P1.2 | Barcode and QR scanning resolve the correct product | Not started | – | – | – | – | – |
| P1.3 | Add / update / remove cart items | Not started | – | – | – | – | – |
| P1.4 | Correct quantity, price, subtotal, discount, GST, final total | Not started | – | – | – | – | – |
| P1.5 | Customer search and selection (Customers module) | Not started | – | – | – | – | – |
| P1.6 | Add new customer without duplicates | Not started | – | – | – | – | – |
| P1.7 | Cash payment: amount received + change | Not started | – | – | – | – | – |
| P1.8 | UPI payment, with a mandatory reference (D2) | Not started | – | – | – | – | – |
| P1.9 | Card payment, with a mandatory reference (D2) | Not started | – | – | – | – | – |
| P1.10 | Split payments with accurate payment records | Not started | – | – | – | – | – |
| P1.11 | Held bills, resume, refresh-safe persistence | Not started | – | – | – | – | – |
| P1.12 | Bill cancellation with authorization + mandatory reason | Not started | – | – | – | – | – |
| P1.13 | Receipt generation, print, reprint with the original bill number | Not started | – | – | – | – | – |
| P1.14 | Cashier shift integration: clock-in / clock-out | Not started | – | – | – | – | – |
| P1.15 | Billing blocked while the shift is closed, for every sales role: Owner, Manager, Cashier (D1) | Not started | – | – | – | – | – |
| P1.16 | Cashier / Manager / Owner / Accountant permissions | Not started | – | – | – | – | – |
| P1.17 | Store-only stock deduction after successful checkout; Godown never deducted by POS | Not started | – | – | – | – | – |
| P1.18 | No negative stock; no duplicate checkout / payment submission | Not started | – | – | – | – | – |
| P1.19 | Transaction history and audit trails preserved | Not started | – | – | – | – | – |
| P1.20 | Additional Phase 1 gaps found by the audit (listed in the audit report), including bill / receipt email (D3) | Not started | – | – | – | – | – |

## Phase 2 – Decimal and weight quantities

| # | Requirement | Status | Files / tables changed | Backend/API tests | Browser tests | PostgreSQL evidence | Remaining defects |
|---|---|---|---|---|---|---|---|
| P2.1 | Inventory of every integer quantity column and int() conversion | Not started | – | – | – | – | – |
| P2.2 | Affected tables/models/schemas/APIs/services/calculations/UI identified | Not started | – | – | – | – | – |
| P2.3 | Quantity storage migrated to NUMERIC(14,3) where suitable | Not started | – | – | – | – | – |
| P2.4 | Existing integer quantities and history preserved | Not started | – | – | – | – | – |
| P2.5 | DB backup before migration + verified restore | Not started | – | – | – | – | – |
| P2.6 | POS cart and checkout | Not started | – | – | – | – | – |
| P2.7 | Product and inventory quantities | Not started | – | – | – | – | – |
| P2.8 | Godown and Store stock | Not started | – | – | – | – | – |
| P2.9 | Batches and expiry calculations | Not started | – | – | – | – | – |
| P2.10 | Purchases and goods receipts | Not started | – | – | – | – | – |
| P2.11 | Stock transfers and receiving | Not started | – | – | – | – | – |
| P2.12 | Returns, damage and loss | Not started | – | – | – | – | – |
| P2.13 | Vendor invoices and quantity-related accounting | Not started | – | – | – | – | – |
| P2.14 | Reports, dashboards, AI inventory calculations | Not started | – | – | – | – | – |
| P2.15 | Validation, forms, displays, filters, exports | Not started | – | – | – | – | – |
| P2.16 | No floating-point errors | Not started | – | – | – | – | – |
| P2.17 | Exact decimal arithmetic for quantities and money | Not started | – | – | – | – | – |
| P2.18 | No unit conversion without a configured rule | Not started | – | – | – | – | – |
| P2.19 | Batch quantities never double-counted in overall stock | Not started | – | – | – | – | – |
| P2.20 | Stock movement and audit history preserved | Not started | – | – | – | – | – |

## Regression (after Phase 2)

| # | Requirement | Status | Files / tables changed | Backend/API tests | Browser tests | PostgreSQL evidence | Remaining defects |
|---|---|---|---|---|---|---|---|
| R.1 | Full backend suite | Not started | – | – | – | – | – |
| R.2 | Frontend checks + production build | Not started | – | – | – | – | – |
| R.3 | API integration tests | Not started | – | – | – | – | – |
| R.4 | Browser E2E, all four roles | Not started | – | – | – | – | – |
| R.5 | Database integrity + stock reconciliation | Not started | – | – | – | – | – |
| R.6 | Accounting balances + payment records | Not started | – | – | – | – | – |
| R.7 | Existing integer products still work | Not started | – | – | – | – | – |
| R.8 | Decimal quantities work end to end | Not started | – | – | – | – | – |
| R.9 | Test every affected module after Phase 2, including cross-module workflows and data consistency | Not started | – | – | – | – | – |
| R.10 | Fix and retest every confirmed regression before declaring Phase 2 complete | Not started | – | – | – | – | – |
