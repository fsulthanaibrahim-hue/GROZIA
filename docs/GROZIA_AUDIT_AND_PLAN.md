# GROZIA – Project audit, POS market comparison and implementation plan

Audit date: 2026-12-04 · Branch: `feature/print-bill` · Live DB migration: `0032`

Evidence used for every status below:
- Backend test suite: `python -m pytest` (536 tests passing on 2026-12-04, real PostgreSQL test database).
- Browser end-to-end suites run against an isolated stack (web :3001 → API :8001 → throwaway DB), see "Test evidence".
- Code inspection of `services/api/app` (214 routes, about 40 tables) and `apps/web/app` (about 45 pages).
- Live database counts (read only): 5 bills, 15 products, 7 journal entries, 1 vendor, 1 purchase invoice.

Status key: **Completed and tested** · **Partially implemented** · **Implemented but broken** · **Missing** · **Needs verification**

---

## 1. Feature audit

### 1.1 Billing and POS

| Feature | Status | Current implementation / evidence |
|---|---|---|
| Checkout (cash, card, UPI, split) | Completed and tested | `POST /api/billing/checkout`; `bills`, `bill_items`, `bill_payments`; e2e_billing_full, e2e_cashier |
| Duplicate-checkout protection | Completed and tested | `bills.client_txn_id` unique (idempotency key from the till) |
| Discounts with manager approval | Completed and tested | `discount_approved_by`; tests in backend suite |
| Bill cancellation (same day, reason, reversal posting) | Completed and tested | `bill_cancelled` journal entry; stock restored |
| Print bill / receipt PDF | Completed and tested | `services/receipt_pdf.py`, billing history page |
| Shifts, opening cash, cash verification | Completed and tested | `cashier_shifts`, `cash_verifications`; e2e_cashier |
| Barcode / scanner | Completed and tested | e2e_scanner |
| Credit sale (sell on account, pay later) | Completed and tested (2026-12-04, see log) | Was missing: A bill is created only when fully paid (`payment_status` always `paid`). `customers.credit_limit` exists but checkout never uses it. Root cause: no "on account" tender and no receivable posting. Tables: `bills`, `bill_payments`, `customers`. Required: `credit` tender, limit and due-date checks, Dr Accounts Receivable / Cr Sales. Test: credit checkout, limit refusal, ledger balance. |
| **Bill email to customer** | **Missing** | Only return emails use SMTP. Required: reuse `services/email.py` + an outbox row. |
| Offline billing | Missing | Out of scope for this release (needs a service worker + sync queue); documented. |
| Loyalty points | Missing | No table; see plan (P3). |

### 1.2 Inventory

| Feature | Status | Notes |
|---|---|---|
| Products, units, GST, codes | Completed and tested | e2e_inventory_full, e2e_godown_add |
| Godown / Store locations, per-location stock | Completed and tested | e2e_locations, e2e_godown_value |
| Batches, expiry | Completed and tested | `batches`; e2e_inventory_full |
| Transfers inside Inventory (Transfer History tab) | Completed and tested | `/products/transfers`; `/transfers` redirects; e2e_transfers2, e2e_invnav |
| Separate Stock Transfers page | Removed (as requested) | sidebar entry gone; DB tables and records kept |
| Stock audit page | Not shown (as requested) | backend service kept, no UI entry |
| Damage write-off | Completed and tested | `damage_write_off` journal posting |
| Summary cards on Inventory | Removed (as requested) | |

### 1.3 Purchases and vendors

| Feature | Status | Notes |
|---|---|---|
| Vendors (create, edit, GSTIN, opening balance) | Completed and tested | e2e_vendor_full. Duplicate name / GSTIN is refused with 409 on purpose. |
| Goods received → GRNI posting | Completed and tested | Dr Inventory / Cr GRNI |
| Purchase invoices (partial invoicing, cancellation) | Completed and tested | Dr GRNI + Input GST / Cr Payables |
| Supplier payments with allocation, void | Completed and tested | e2e_purchases |
| Vendor ledger, statement | Completed and tested | |
| Cash vs credit purchase | Partially implemented | Every invoice goes to Payables; a cash purchase is invoice + immediate payment (two steps). |
| **Purchase orders** | **Missing** | No table. Required: PO with lines, statuses (draft → sent → partly received → received / cancelled), receive against PO. |
| **Supplier returns / debit notes** | **Missing** | No table. Required: return to vendor reduces stock and Payables (Dr Payables / Cr Inventory + Input GST reversal). |
| Vendor invoice 409 | Needs verification | Every 409 source found is a deliberate guard: duplicate invoice number for the vendor, over-invoicing a received batch, overpayment, inactive vendor. The exact message the user saw is needed to tell which one; each message already says what to change. |
| Vendor creation validation errors | Needs verification | 422 comes from schema validation (GSTIN format, phone, email); same – need the exact message. |

### 1.4 Customers

| Feature | Status | Notes |
|---|---|---|
| Directory, search, edit, purchase history | Completed and tested | e2e_customers |
| Credit limit and days to pay | Completed and tested | Enforced at checkout, with a hold while anything is overdue. |
| Customer ledger, outstanding, due dates, receipts, statements | Completed and tested (2026-12-04, see log) | |
| Loyalty | Missing | P3. |

### 1.5 Returns

| Feature | Status | Notes |
|---|---|---|
| Return request, approval, refund, cancel | Completed and tested | e2e_return_cancel, backend suite |
| Return emails over SMTP (5 kinds, retry, outbox) | Implemented but not fully verified | Tested against a real local SMTP server; no SMTP credentials in `.env` yet, so real-inbox delivery is unverified. |

### 1.6 Accounting

| Feature | Status | Notes |
|---|---|---|
| Chart of accounts (cash, bank, UPI/card clearing, AR, inventory, input GST, AP, GRNI, GST payable, equity, sales, returns, COGS, write-offs, expenses) | Completed and tested | `ledger_accounts` |
| Double entry with idempotent `source_key`, reversals, periods | Completed and tested | `journal_entries`, `journal_lines`; backend suite checks every posting balances |
| Manual journal + reverse | Completed and tested | |
| Trial balance, general ledger, P&L, balance sheet | Completed and tested | e2e_finance |
| Expenses, cash movements, cash verification | Completed and tested | e2e_a1 |
| Voucher register | Partially implemented | Only purchase / payment / journal types; no numbering series. |
| **Receipt, contra, sales, credit-note, debit-note vouchers** | **Missing** | |
| **Cash book, bank book, sales / purchase / journal books** | **Missing** | Data exists in `journal_lines`; no views. |
| Receivables / payables ageing | Receivables completed and tested; payables per vendor exist (no ageing yet) | |
| **Cash flow statement** | **Missing** | |
| Bank reconciliation | Missing | P3. |

### 1.7 Reports

| Feature | Status | Notes |
|---|---|---|
| Financial report with PDF / XLSX export | Completed and tested | `finance_reports.py` |
| Sales by product / category / cashier / payment method | Missing | |
| Inventory and purchase reports | Partially implemented | Valuation and movements exist on pages, not as exports. |
| CSV export | Missing (one admin export only) | |
| Scheduled email reports | Missing | No scheduler. |

### 1.8 AI

| Feature | Status | Notes |
|---|---|---|
| Inventory insights: stockout, reorder, slow-moving, forecast (labelled estimate), daily summary | Completed and tested | `inventory_insights.py`, read-only, computed from real data |
| Finance insights | Completed and tested | `finance_insights.py` |
| Assistant (built-in answers without a key) | Completed and tested | Claude key not configured; answers labelled built-in |
| Waste / profitability / anomaly | Partially implemented | Damage and margin data exist; no dedicated insight. |

### 1.9 Permissions and audit

| Feature | Status | Notes |
|---|---|---|
| Roles Owner, Store Manager, Accountant, Cashier enforced on backend | Completed and tested | `require_role` on every router; e2e role suites |
| Audit log with old/new values | Completed and tested | `audit_logs` (user, role, module, entity, old_value, new_value, reason) |

---

## 2. POS market comparison

Sources: Square help 8258 and 8362, Square customer directory; Shopify POS offline features; Lightspeed retail features; Zoho POS features (India); Odoo POS features and reordering rules (v18 docs); GoFrugal supermarket POS.

| Feature | Market applications | GROZIA status | Required improvement |
|---|---|---|---|
| Split tender | Square, Shopify, Lightspeed, Zoho, Odoo | Done | – |
| Credit sale with limit and due date | Zoho POS, GoFrugal, Odoo (customer account) | Missing | Credit tender, limit check, due date, AR posting (P1) |
| Customer receipts and statements | Zoho, Odoo, GoFrugal | Missing | Receipt voucher with allocation, PDF statement (P1) |
| Email receipts | Square, Shopify, Lightspeed | Missing | Bill email through existing SMTP outbox (P2) |
| Purchase orders | Square (Plus), Shopify admin, Lightspeed, Odoo | Missing | PO module receiving into GRNI (P2) |
| Supplier returns / debit notes | Odoo, Zoho Books, GoFrugal | Missing | Return to vendor with debit note (P2) |
| Transfers between locations | Square (Plus), Shopify, Odoo | Done | – |
| Reorder points / suggestions | Lightspeed, Odoo reordering rules | Done (AI reorder) | – |
| Lot / expiry tracking | Odoo, GoFrugal | Done | – |
| Cash control / session closing | Zoho, Odoo | Done (shifts, verification) | – |
| Sales by item / category / employee / payment | Square, Lightspeed | Missing | Reports catalogue with CSV/XLSX/PDF (P2) |
| Scheduled / emailed reports | Square (email reports), Lightspeed | Missing | Scheduler + delivery log (P3) |
| Loyalty | Square, Lightspeed, Odoo, GoFrugal | Missing | Points ledger (P3) |
| Offline mode | Shopify (cash only), Odoo | Missing | Documented as out of scope this release |
| Integrated double-entry accounting | GoFrugal, Odoo | Done (stronger than Square/Shopify) | Add books, cash flow, voucher types (P1–P2) |

---

## 3. Prioritised implementation plan

P1 (accounting correctness, most-requested gaps)
1. Credit sales: `credit` tender (whole or part of a bill), credit-limit and due-date checks, posting Dr Accounts Receivable / Cr Sales + GST.
2. Customer receipts: record payment against open bills (allocation, partial), posting Dr Cash/Bank/UPI / Cr Accounts Receivable, void with reversal, numbered RCP vouchers.
3. Customer ledger, outstanding and ageing, statement.
4. Books: cash book, bank book, sales book, purchase book, journal book; receivables and payables; cash flow statement.

P2
5. Purchase orders; supplier returns with debit notes.
6. Contra voucher (cash ↔ bank) and voucher numbering per type.
7. Reports catalogue with filters and CSV/XLSX/PDF.
8. Bill and receipt emails (generalise the return-email outbox).

P3
9. Scheduled reports; loyalty; bank reconciliation; offline mode.

Rules followed: migration first (backup, apply, then code); no deletion of financial records; every posting balanced and idempotent; permissions on the backend; each feature ships with backend tests and an end-to-end check.

---

## 4. Test evidence (2026-12-04)

Backend: 536 passed. Browser suites passing: transfers2, invnav, m1, consolidate, locations, customers, cashier, a1, auto, billing_full, finance, godown_add, godown_value, inventory_full, morebtn, multi, owner1, purchases, scanner, vendor_full, return_emails, return_cancel.
Stale (selectors from removed UI, not product bugs): e2e_codes, e2e_codes2, e2e_v1.

Progress on the plan is appended below as each item lands.

## 5. Implementation log

### 2026-12-04 – P1 items 1–3: credit sales, customer receipts, customer ledger and receivables

**Design.** `bills.payment_status = 'paid'` is used in 53 places to mean "a completed sale, not cancelled", so it keeps
that meaning. The part sold on account is stored separately:
- `bills.credit_amount` holds the part on account; `bills.due_date` holds its due date.
- Receipts (`customer_receipts`) are allocated to bills (`customer_receipt_allocations`).
- A bill's outstanding amount = credit_amount − posted allocations. It is never stored twice.

**Migration 0033** (additive; the live DB was backed up to `backups/grozia-before-0033-*.sql` before it was applied):
- `customers.credit_days` (default 30, range 0–365);
- `bills.credit_amount` and `bills.due_date`, with CHECKs (credit ≤ total; a due date whenever credit > 0);
- `'credit'` added to the allowed payment methods;
- the two receipt tables, with void columns and a unique `client_txn_id`.

Every existing bill has credit_amount 0, so no existing figure changes.

**Rules enforced on the backend:**
- No credit without a credit limit. Total owed must stay within the limit.
- No new credit while anything is overdue.
- Cashiers cannot change the credit limit or days to pay.
- A receipt is never larger than the amount owed. It is applied to the oldest due bills first, or to named bills.
- Receipts are idempotent through `client_txn_id`.
- Card, UPI and bank receipts need a reference.
- A cash receipt cannot be dated on a day whose cash is already verified.
- A receipt is voided, never deleted. Only the Owner, Store Manager or Accountant can void, and must give a reason.
- A bill with a receipt applied cannot be cancelled until that receipt is voided.
- No refund is paid on a bill that still has an unpaid balance on account.

**Ledger:**
- A credit sale posts Dr Customer Receivables for the part on account.
- A receipt posts Dr Cash / UPI clearing / Card clearing / Bank and Cr Customer Receivables.
- A void reverses the receipt's entry.
- Cancelling the bill reverses its sale entry, including the receivable.

**Cash:** cash receipts count in the shift's expected cash and in the day's expected cash (cash verification).

**API:**
- `GET /api/customers/{id}/account`
- `GET /api/customers/{id}/statement` (JSON, PDF or CSV)
- `POST /api/customers/{id}/receipts`
- `GET /api/customer-receipts`, plus `/{id}` and `/{id}/pdf`
- `POST /api/customer-receipts/{id}/void`
- `GET /api/receivables` (JSON or CSV, aged by due date)

**UI:**
- POS: an "On account" tender and an "Account" part in split payments. Both appear only for credit customers, with
  the amount owed, overdue and available credit shown.
- Customer profile: a "Credit account" tab with bills not yet paid, Record payment, payments received (receipt PDF,
  Void) and an account statement (on screen, PDF, CSV).
- Accounts: a "Receivables" page (ageing, CSV export).
- The customer form has a "Days to pay" field.
- Printed bills show the amount on account and its due date.

**Tests:**
- Backend: `tests/test_customer_accounts.py`, 7 tests, passing.
- Browser: `e2e_credit.py` on the isolated stack, 7 of 7 checks passing:
  1. the Owner sets the credit terms;
  2. the cashier makes a full on-account sale;
  3. the cashier makes a cash + account split sale;
  4. the cashier records a payment (a double click saves one receipt) and the receipt PDF opens;
  5. the Accountant opens Receivables, voids the receipt, views the statement and downloads the CSV;
  6. the ledger balances and receivables equal the amount owed;
  7. no 5xx responses.

**Known limits:**
- No advance payments: a receipt cannot exceed the amount owed.
- Receipt emails are not built yet (P2, item 8).
- Payables ageing is not built yet.

### 2026-12-04 – Godown purchase costs and stock valuation

**Root cause.** The valuation logic was already right: remaining batch quantity × that batch's own cost, with units
that have no cost counted, never priced at ₹0. The missing value came from batches saved without a cost:
1. **Add product with opening stock** saved `products.cost_price` but never passed a cost to the opening batch.
   `OpeningStockIn` had no cost and `create_product` called `apply_entry` without one. Every opening batch has
   `unit_cost` NULL; Lays (₹10) and Cucumber (₹7) show it clearly.
2. **Add stock** had the purchase cost optional. The 3 Dec receipts at 11:32–11:40 IST (Banana, Cake ×2, Coca cola,
   Lays, Butter, Cucumber) were saved with no cost; the 21:00 IST receipts were saved with one.
3. **Transfers** copy the cost of the source batch, which is correct. A Store batch without a cost therefore produced
   a Godown batch without one (TR-00003).

**Fix (no migration needed: the columns already exist):**
- Goods received now requires a purchase cost (API schema and Add stock form).
- Opening stock takes the cost entered on the Add product form, or a cost for the delivery itself. Without either
  it is refused, and nothing is saved.
- New `PUT /api/inventory/batches/{id}/cost` for the Owner, Store Manager and Accountant (never Cashiers). It
  records or corrects a cost for the whole purchase lot (the batch plus the same lot moved to the other location),
  only where the cost matches, so different batch costs are never overwritten.
- That endpoint refuses a batch on a supplier invoice: the cost comes from the invoice.
- It writes an audit row (old and new value, reason, who and when) and posts a separate, labelled adjustment
  today. The adjustment is Dr Inventory / Cr GRNI for the original delivery's quantity × the difference, as goods
  received would have posted at the time. Nothing historical is rewritten.
- The Godown table shows "Purchase cost missing" (not "Not recorded"), and "Not valued" instead of ₹0.00. Each
  batch row has a Record cost / Correct action that opens a modal with the batch, quantity left, a cost field, a
  live batch value and a reason.
- The product-level purchase cost no longer falls back to the product master cost as if it were a batch cost.

**Existing records.** Nothing could be recovered from records: the one purchase invoice covers only batches 41 and
42, which already have costs; the audit log records quantities only; the Store source batches never had costs.

**Still needing a verified cost.** These 12 Godown batches (151 units) can be entered with Record cost:
- Apple 20261127-1 (20)
- Banana 20261203-3 (20)
- Butter 20261127-1 (10) and 20261203-3 (10)
- Cake 20261203-3 (10) and 20261203-4 (12)
- Chips 20261126-1 (5)
- Coca cola 20261203-3 (10)
- Coconut Oil 20261127-2 (10)
- Cucumber 20261130-1 (14)
- Lays 20261129-1 (10) and 20261203-3 (20)

A batch moved from the Store gets the same cost as its Store batch. 4 more units (Cake 3, Chips 1) are in no batch:
they are valued at the product's purchase cost, which is not set for these two products.

**Tests:**
- Backend: `tests/test_batch_costs.py`, 4 tests, plus the existing inventory, transfer, vendor and ledger tests, all
  passing.
- Browser: `e2e_godown_value` 7 of 7 (a delivery without a cost is refused; a legacy batch shows "Purchase cost
  missing"; Record cost with a value preview saves once on a double click; total ₹41,840 = database; a Cashier gets
  403; moving a batch changes the Godown value by exactly that batch).
- Also passing: e2e_vendor_full, e2e_godown_add, e2e_inventory_full, e2e_transfers2, e2e_locations, e2e_consolidate
  and e2e_purchases.

### 2026-12-04 — Customer details at the till (Billing/POS)
- Search by name, mobile or email: `GET /api/billing/customers/search` (Billing page, 2+ characters, at most 25 results). It uses the same `search_filter` as the Customers directory, which now also matches email.
- The selected customer's full profile is shown in a panel (ID, type, mobile, email, address, city, state, PIN, country, credit account). Missing details show "Not recorded".
- Change customer, Add customer, Edit customer and Clear selection. Add and Edit use the Customers module's own form and `POST`/`PATCH /api/customers`, under the same permissions.
- Checkout sends `customer_id`. The API refuses with 409 if that customer no longer exists or no longer has the mobile number on the bill.
- Bills carry the customer's email and address (`address_line`). The 80 mm, 58 mm and A4 receipts and the on-screen receipt print them.
- Tests: `tests/test_pos_customers.py` (4) and the e2e script `e2e_pos_customers.py` (8 checks).
