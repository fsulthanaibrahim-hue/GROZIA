# GROZIA — ShopOps Copilot

An AI Business Operations Manager for a neighbourhood supermarket.

![CI](https://github.com/fsulthanaibrahim-hue/GROZIA/actions/workflows/ci.yml/badge.svg)

## What it does
- **Knows:** Answers from shop policies with citations
- **Checks:** Reads live sales, stock, invoices, and complaints
- **Acts:** Prepares purchase orders, reminders, and replies that require human approval
- **Works without AI:** Every screen works with `AGENT_ENABLED=false`

## Architecture
Next.js · FastAPI · PostgreSQL · Redis · MongoDB · Flask · Nginx · Docker

## Week 1 Deliverables (v0.1)
- [x] Proposal, data model, 5 ADRs
- [x] 3 AI Spikes (tool calling, retrieval, streaming)
- [x] Walking Skeleton (Docker Compose)
- [x] JWT Auth + 3 Roles + Audit Log
- [x] Seed data with a planted story
- [x] CI Pipeline (green)
## Development setup

```bash
# 1. Database (Postgres 15 on 127.0.0.1:5433)
docker compose --profile core up -d db

# 2. API
cd services/api
cp .env.example .env            # then fill in SECRET_KEY, DB_PASSWORD (and ANTHROPIC_API_KEY for the AI assistant)
pip install -r requirements-dev.txt
alembic upgrade head            # creates/updates the schema
uvicorn main:app --reload --port 8000 --timeout-keep-alive 75   # main.py re-exports app.main:app; see services/api/README.md for the code layout

# 3. Web
cd apps/web && npm install && npm run dev   # http://localhost:3000
```

### Database migrations (Alembic)
The schema is managed only by Alembic; the API no longer creates tables on startup.
- After changing a model in `app/models/`: `alembic revision --autogenerate -m "describe change"`, review the file, then `alembic upgrade head`.
- A database created before Alembic was introduced: back it up, then `alembic stamp 0001` once.
- The Docker image runs `alembic upgrade head` automatically before starting.

### Stock and the AI Inventory Assistant
- A product's stock is unknown until it is counted: **Inventory → Record stock** (Owner / Store Manager) records a count,
  goods received or an adjustment. Checkout then deducts sold units, and a paid refund of a resellable return adds them back.
  Every change is in the `stock_movements` ledger.
- **Inventory → AI Inventory Assistant** shows stock health, stock-out predictions, reorder suggestions, slow-moving stock
  and demand forecasts, all calculated in `services/api/app/services/inventory_data.py` (the method is shown on the page). The Q&A
  uses the same Claude configuration as AI Business Insights, and its tools only read these figures. Suggestions are
  advisory: nothing changes stock automatically.
- The page ends with the shared **GROZIA AI Assistant** chat (Owner and Store Manager: conversation history, follow-ups,
  inventory suggestions). Besides the analysis it can look up the stock ledger (`get_stock_movements`) and units sold per
  product for any period, with an optional comparison period (`get_product_sales`: paid bills only, refunds netted).
- Average daily sales, stock-out dates, reorder quantities and forecasts need at least 7 days of sales history per
  product; with less, GROZIA says so instead of guessing.

### Expiry dates and batches
- Every **Goods received** entry is a batch (batch number, optional manufacturing and expiry dates). **Inventory →
  Expiry & batches** lists batches by expiry: expired, expires today, within 7 days, valid, no expiry date (IST date;
  only batches with units left count). Products can be filtered by the status of their earliest-expiring batch.
- Batch quantities follow the stock ledger (`services/api/app/services/batches.py`): sales use stock counted before batches existed
  first, then the batch that expires first; a refunded resellable return goes back to its batch; a lower count reduces
  the earliest-expiring batches; an adjustment can write off one batch. Batches never hold more than the stock on hand.
- Products have an optional, unique barcode / SKU. The AI Assistant answers expiry questions from the same data.
- **Add product** can record the opening stock as the first batch (through the ledger: count 0, then goods received).
  **Edit product** shows the product's batches: edit a batch's number and dates, add a delivery (adds stock), or record
  the batch and expiry of units already on the shelf (`POST /api/inventory/products/{id}/batches`, stock unchanged).
  Saving product details never changes stock or batches.
- **Next expiry** in the product list is the nearest date that has not passed (or Expired / No expiry date / No
  batches recorded), and the expiry filters read it the same way.

### AI Financial Insights
**Accounts → AI insights** (users with the Accounts page) shows, for any date range up to 366 days, P&L against the
period before, revenue by time / payment method / category, profitable and loss-making products, expenses, a six-month
trend and cash verification. All figures come from `services/api/app/services/finance_insights.py` (the same rules as Profit & loss).
The AI analysis and the question assistant read only those figures and cannot change any record.

### AI Financial Assistant (chat)
**Accounts → AI assistant** is a chat about the shop's finances for users with the Accounts page. Questions go to
`POST /api/ai/finance/ask`; Claude answers only through read-only backend lookups (`ai_finance.py` tools over
`finance_insights.py`), with relative dates ("last week", "this year") resolved by the API in IST. Conversations are
stored per user in `ai_conversations` / `ai_messages` and can be reopened, renamed, cleared and deleted. Stock answers
are available only to users who also have the Inventory page.

### AI status (one source for every screen)
`GET /api/ai/status` (any signed-in user) is the only AI status the app shows: Settings, the Dashboard analysis, the AI
Assistant and Accounts all read it. States: `NOT_CONFIGURED` (no key), `CONFIGURED` (key set, not verified yet),
`CONNECTED`, `INVALID_KEY`, `SERVICE_ERROR`, `RATE_LIMITED`. A key is verified with Anthropic's Models API (no tokens),
the result is reused for a while, every real AI request updates it, and the Owner can re-check in Settings. With no key
or a rejected key the chat answers from GROZIA's records and the figures keep working. The key is never returned.
To turn AI on: put `ANTHROPIC_API_KEY=sk-ant-...` in `services/api/.env` (git-ignored) and restart the API.

### GROZIA AI Assistant (universal chat)
One assistant for every module and every role. Open it from **AI Assistant** in the menu, or from the **Ask GROZIA AI**
button on any page (the page you are on steers its suggestions). It answers questions about the business overview,
sales and bills, products and stock, inventory analysis, customers, accounts (profit, expenses, cash verification),
alerts, notifications, complaints, returns and refunds, and staff accounts.
- **Permissions:** `services/api/app/services/ai_assistant.py` derives what a user may ask about from their role and assigned
  pages, using the same rules as each module's own API (for example profit needs the Accounts page; a Cashier sees only
  their own return requests). Lookups for other areas are not offered to the model and are refused if requested, and the
  user gets: "You don't have permission to access this information. Please contact your administrator if you need access."
- **Data:** every figure comes from read-only backend lookups (the existing sales, finance and inventory calculations
  plus fixed queries for products, bills, customers, complaints, returns, alerts, notifications and users). Claude only
  chooses the lookups and explains the results. Every ₹ amount in an answer is checked against the data looked up; an
  amount that cannot be matched is flagged under the answer.
- **API:** `GET /api/ai/assistant/info?page=…`, `POST /api/ai/assistant/ask` (Server-Sent Events), and
  `GET/POST /api/ai/assistant/conversations`, `GET/PATCH/DELETE /api/ai/assistant/conversations/{id}`,
  `DELETE /api/ai/assistant/conversations/{id}/messages`. Conversations are private to their owner.
- **Read-only:** it cannot create bills or change stock, prices, refunds, expenses or permissions.
- **Without an AI key:** every chat still answers common questions (summary, sales, profit, stock, bills, customers,
  complaints, returns, alerts, notifications, staff) from the same lookups and permissions, using fixed rules in
  `services/api/app/services/assistant_builtin.py`. Each such answer says "Answered by GROZIA from your records - AI is off". Adding
  `ANTHROPIC_API_KEY` to `services/api/.env` and restarting the API switches the chat to Claude.

### Cashier module
- **Sidebar (Cashier):** Dashboard, AI Assistant, Billing, Customers, Returns, Inventory, My Shift, Notifications.
- **My Shift:** a Cashier clocks in with the opening cash before billing (one open shift per person). Clock-out compares
  the counted cash with expected cash = opening + cash part of the shift's paid bills - cash refunds paid in the shift;
  UPI and card are never counted as cash. A difference needs a note; closed shifts are never edited.
- **Payments:** cash, UPI, card or split (each method once, parts must equal the total), stored in `bill_payments`.
  There is no card/UPI gateway: those parts are recorded as the cashier confirmed them on the machine/app.
- **Discounts:** above `CASHIER_DISCOUNT_LIMIT_PERCENT` (default 10) an Owner or Store Manager signs in at the till to
  approve; the approver is stored on the bill.
- **Held bills** are saved in the database and priced and stock-checked again when completed.
- **Cancelling a bill** (reason required): only on the day it was made, before that day's cash is verified, and when it
  has no return request. Cashiers cancel their own bills from their current shift; the Owner/Store Manager any of
  today's bills. The bill stays in the records as cancelled, stops counting as a sale, and its units go back in stock.
- **Returns:** several products of one bill in one request (`POST /api/returns/batch`), condition unopened / opened /
  damaged / defective (only unopened is restocked), proposed refund method. Cashiers cannot approve; they can cancel
  only while the request waits for a decision.
- **Scanning:** the camera reads barcodes and QR codes in the browser; the API decides what a code identifies
  (`GET /api/billing/products/scan`): a barcode/SKU, a GROZIA product QR `grozia:product:<id>`, or a GS1 Digital Link.

### Owner administration (Staff Management, Settings, Audit Logs)
- **Owner-only by role** (never by page ticks): Staff Management (`/api/staff`), business settings (`/api/settings`),
  Audit Logs (`/api/audit-logs`), page assignment.
- **Staff:** bcrypt passwords, never returned; one login per email (case-insensitive); accounts are deactivated, not
  deleted; at least one active Owner always remains; an Owner cannot deactivate or re-role themselves. A deactivation,
  password reset or role change ends that person's sessions at once (the session token carries `ver`, checked against
  `users.token_version` on every request).
- **Audit log:** append-only (a database trigger refuses UPDATE/DELETE). Every entry gets user, role and module
  automatically; new actions also store the record, old/new values and reason. Secret-looking keys are never stored.
- **Settings:** business profile (printed on receipts/invoices; falls back to the `SHOP_*` variables), hours and holidays,
  GST display and the slab suggested for new products, receipt footer/terms, payment methods (enforced at checkout).
  Prices stay GST-inclusive and bill numbers stay `GZ-<id>`, so saving settings never changes an existing bill.

### Vendors, purchase invoices, supplier payments, internal damage (phase V1)
- `vendors` (GRZ-VEN-#####): Owner / Accountant add and edit (audited); the Store Manager can view; an opening balance owed
  is Owner-only. Goods received can name the vendor (`stock_batches.vendor_id`).
- `purchase_invoices` + lines: for goods already received (each line names a received batch, one invoice per batch);
  recording an invoice never changes stock. Ledger: Dr Goods Received Not Invoiced (delivery cost), Dr/Cr Inventory
  (cost difference), Dr Input GST, Cr Supplier Payables.
- `supplier_payments` + allocations to invoices / the opening balance: no overpayment, double-submit safe. Ledger:
  Dr Supplier Payables, Cr Cash / Bank. Vendor ledger: `/api/vendors/{id}/ledger`.
- Partial invoicing (migration 0028): a delivery can be invoiced in parts, never beyond what was received
  (`received-batches` shows received / invoiced / still to invoice). GST split from the shop's and the vendor's GSTIN
  state codes: same state CGST + SGST, other state IGST, otherwise one GST total (set the shop GSTIN in Settings).
- Corrections never edit or delete: `POST /api/purchase-invoices/{id}/cancel` (unpaid invoices) and
  `POST /api/supplier-payments/{id}/void` reverse their ledger entries and keep the originals. The vendor ledger shows
  both, and checks itself against the general ledger (Supplier Payables for that vendor's documents).
- `damage_reports` (internal damage): Manager / Owner report, only the Owner approves; approval removes the units once
  (one stock entry keyed by the report) and writes off their cost (Dr Inventory Write-offs, Cr Inventory).
- Pages: `/vendors`, `/vendors/{id}` (overview, products, purchases, payments, ledger), `/damage`. Cashiers: 403.

### Cash and credit purchases (migration 0029)
- `purchase_invoices.purchase_type`: **cash** = the invoice and its full payment are saved together (Paid at once);
  **credit** = payable later, optionally with a part paid now. Both post the purchase (Supplier Payables) and each payment
  (Dr Supplier Payables, Cr Cash / Bank), so the supplier ledger shows every purchase and payment.
- Sales tracking of purchased stock: per invoiced delivery (batch) from the stock ledger's batch allocations (sales take
  units in no batch first, then the earliest-expiring batch), including copies moved between Store and Godown. Selling
  never settles a supplier invoice.
- `/purchases` (Owner, Accountant): summary with date / supplier filters, purchase register (cash / credit, payment and
  sales status), payment receipts (SPAY-#####, printable) and the voucher register (PV- purchase, PAY- payment,
  JV- journal). API: `/api/purchases`, `/api/purchases/summary`, `/api/supplier-receipts`, `/api/vouchers`.

### Double-entry ledger (Accountant module, phase A1)
- Chart of accounts (`ledger_accounts`, created on first use by `services/ledger.ensure_chart`), journal entries and lines
  (`journal_entries`, `journal_lines`), monthly periods (`accounting_periods`). Debits must equal credits; a line is a
  positive debit or credit; posted entries are never edited or deleted (database triggers) - they are reversed.
- Automatic postings (`services/postings.py`), in the same transaction as the record, once per event (`source_key`):
  sales by payment method with GST and cost of goods sold, bill cancellations (reversal), refunds paid (Sales Returns,
  GST, restocked items back to inventory), expenses (edits and voids reverse), cash movements, goods received at cost
  (Inventory / Goods Received Not Invoiced). Lines sold without a recorded cost post no COGS (flagged, never guessed).
- Older records: Accounts > Ledger > Older records previews and (Owner only) posts them from their own records.
- Statements from posted entries: P&L, balance sheet, trial balance, general ledger (`/api/ledger/...`). Owner closes /
  reopens past months. Owner and Accountant only.

### Store, Godown and stock transfers (Manager module, phase M1)
- Two locations (`stock_locations`): **Store** (id 1, the shop floor) and **Godown** (id 2). Store stock stays
  `products.stock_quantity` (billing, returns and counts sell and move only Store stock); Godown stock is `location_stock`
  (no row = 0). Batches and ledger entries carry `location_id`, so the two are never added together. Record stock has a
  Store / Godown switch.
- Transfers (`stock_transfers`, `stock_transfer_items`, `stock_transfer_batches`): request (Store Manager / Owner) ->
  **Owner-only** approval or rejection -> dispatch (units leave the source: `transfer_out`, batches first-expiry-first-out,
  expired batches never sent) -> receipt (accepted units arrive: `transfer_in`, into batches with the same number and dates;
  damaged / missing units recorded, the Owner notified) -> `received` or `partially_received`. Every step locks the
  transfer and checks its status, so nothing is dispatched or received twice. Cancel: pending by the requester or Owner,
  approved by the Owner only; goods in transit cannot be cancelled.
- API: `/api/transfers` (list, create, approve, reject, dispatch, receive, cancel), `/api/locations`,
  `/api/locations/stock`, `/api/dashboard/operations` (Manager dashboard cards). Pages: `/transfers`, `/transfers/{id}`.
- Cashiers and Accountants have no access (page and API, 403).

### Product codes, batch codes and scanning
- A product has any number of barcodes / QR codes (`product_codes`); an active code belongs to one product only
  (unique index `uq_product_codes_active_code`). QR codes compare exactly (short links are case-sensitive; GROZIA's own
  `GRZ-QR-…` are stored in capitals), barcodes ignore capitals. Adding a code a product already has is a "Duplicate"
  (409); another product's code is refused naming that product. `GET /api/product-codes/check` applies the same rule
  before saving. Codes are disabled, never deleted. The primary barcode is mirrored in
  `products.barcode`.
- Every new product is saved with one QR code and one barcode in the same transaction (all or nothing): the codes
  typed / scanned from the pack when given, otherwise generated. "Regenerate" replaces a code with a new generated
  value and keeps the old one inactive in the history.
- Product IDs `GRZ-PROD-00012` and batch IDs `GRZ-BATCH-00007` come from the record id. Generated codes: QR
  `GRZ-QR-00001`, EAN-13 in the in-store range (`200…`), numbered by `product_code_seq`.
- EAN-13 / EAN-8 / UPC-A check digits are verified; a number that looks like one with a wrong check digit is refused.
- A batch code (`batch_id` set) identifies the product and that exact batch; a product code never picks a batch.
- `GET /api/codes/lookup?code=` resolves any code (also GS1 Digital Links, JSON / link payloads, older
  `grozia:product:<id>`); unknown text identifies nothing.
- Selling: stock is deducted once, with the bill. Lines with a scanned batch take that batch; others go
  first-expiry-first-out. Expired units are never sold (the till says how many are expired).

### Tests
Tests run against a disposable Postgres (never the real `grozia` database):
```bash
docker run -d --rm --name grozia-test-db -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t \
  -e POSTGRES_DB=t -p 127.0.0.1:55439:5432 postgres:15-alpine
cd services/api && python -m pytest
```
