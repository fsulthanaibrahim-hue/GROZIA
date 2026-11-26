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
uvicorn main:app --reload --port 8000 --timeout-keep-alive 75

# 3. Web
cd apps/web && npm install && npm run dev   # http://localhost:3000
```

### Database migrations (Alembic)
The schema is managed only by Alembic; the API no longer creates tables on startup.
- After changing `models.py`: `alembic revision --autogenerate -m "describe change"`, review the file, then `alembic upgrade head`.
- A database created before Alembic was introduced: back it up, then `alembic stamp 0001` once.
- The Docker image runs `alembic upgrade head` automatically before starting.

### Stock and the AI Inventory Assistant
- A product's stock is unknown until it is counted: **Inventory → Record stock** (Owner / Store Manager) records a count,
  goods received or an adjustment. Checkout then deducts sold units, and a paid refund of a resellable return adds them back.
  Every change is in the `stock_movements` ledger.
- **Inventory → AI Inventory Assistant** shows stock health, stock-out predictions, reorder suggestions, slow-moving stock
  and demand forecasts, all calculated in `services/api/inventory_data.py` (the method is shown on the page). The Q&A
  uses the same Claude configuration as AI Business Insights, and its tools only read these figures. Suggestions are
  advisory: nothing changes stock automatically.
- The page ends with the shared **GROZIA AI Assistant** chat (Owner and Store Manager: conversation history, follow-ups,
  inventory suggestions). Besides the analysis it can look up the stock ledger (`get_stock_movements`) and units sold per
  product for any period, with an optional comparison period (`get_product_sales`: paid bills only, refunds netted).
- Average daily sales, stock-out dates, reorder quantities and forecasts need at least 7 days of sales history per
  product; with less, GROZIA says so instead of guessing.

### AI Financial Insights
**Accounts → AI insights** (users with the Accounts page) shows, for any date range up to 366 days, P&L against the
period before, revenue by time / payment method / category, profitable and loss-making products, expenses, a six-month
trend and cash verification. All figures come from `services/api/finance_insights.py` (the same rules as Profit & loss).
The AI analysis and the question assistant read only those figures and cannot change any record.

### AI Financial Assistant (chat)
**Accounts → AI assistant** is a chat about the shop's finances for users with the Accounts page. Questions go to
`POST /api/ai/finance/ask`; Claude answers only through read-only backend lookups (`ai_finance.py` tools over
`finance_insights.py`), with relative dates ("last week", "this year") resolved by the API in IST. Conversations are
stored per user in `ai_conversations` / `ai_messages` and can be reopened, renamed, cleared and deleted. Stock answers
are available only to users who also have the Inventory page.

### GROZIA AI Assistant (universal chat)
One assistant for every module and every role. Open it from **AI Assistant** in the menu, or from the **Ask GROZIA AI**
button on any page (the page you are on steers its suggestions). It answers questions about the business overview,
sales and bills, products and stock, inventory analysis, customers, accounts (profit, expenses, cash verification),
alerts, notifications, complaints, returns and refunds, and staff accounts.
- **Permissions:** `services/api/ai_assistant.py` derives what a user may ask about from their role and assigned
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
  `services/api/assistant_builtin.py`. Each such answer says "Answered by GROZIA from your records - AI is off". Adding
  `ANTHROPIC_API_KEY` to `services/api/.env` and restarting the API switches the chat to Claude.

### Tests
Tests run against a disposable Postgres (never the real `grozia` database):
```bash
docker run -d --rm --name grozia-test-db -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t \
  -e POSTGRES_DB=t -p 127.0.0.1:55439:5432 postgres:15-alpine
cd services/api && python -m pytest
```
