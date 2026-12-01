# GROZIA API (FastAPI)

The backend of the GROZIA supermarket system. All URLs are under `/api/...`; interactive docs at `/docs`.

## Run

```bash
cd services/api
cp .env.example .env              # fill in SECRET_KEY, DB_PASSWORD (ANTHROPIC_API_KEY for AI)
pip install -r requirements-dev.txt
alembic upgrade head
uvicorn main:app --reload --port 8000 --timeout-keep-alive 75
```

`main.py` at this level only re-exports `app.main:app`, so the start command above keeps working; the Docker image
starts `app.main:app` directly.

## Layout

```
services/api/
├── main.py                  entry point (re-exports app.main:app)
├── app/
│   ├── main.py              FastAPI app: middleware, error handlers, the router
│   ├── core/                config (.env, shop details, IST), security (passwords, JWT),
│   │                        permissions (roles, pages), exceptions (503 handlers)
│   ├── db/                  session (engine, SessionLocal, get_db), base (declarative Base)
│   ├── api/
│   │   ├── dependencies.py  get_current_user, require_role, require_page, require_any_page, forbid_roles
│   │   ├── router.py        includes every endpoint module (order matters where paths overlap)
│   │   └── endpoints/       one module per area: auth, users, products, inventory (stock ledger), batches,
│   │                        billing, customers, returns, complaints, alerts, notifications, accounts,
│   │                        cashier, dashboard, health, image_check, ai, ai_inventory, ai_finance, ai_assistant
│   ├── services/            business logic: billing, stock, batches, returns, finance (P&L rules),
│   │                        finance_reports, finance_insights, customer_credit, inventory_data, AI (ai*,
│   │                        assistant_builtin), receipt_pdf, audit, products, complaints, dashboard, ...
│   ├── models/              SQLAlchemy models, one module per area (`from app import models` → models.Bill)
│   ├── schemas/             Pydantic request bodies, one module per area (`from app.schemas import CheckoutIn`)
│   ├── middleware/          close_connections (Connection: close on every response)
│   └── utils/               pagination (page/page_size envelope)
├── alembic/                 migrations (env.py imports app.models so autogenerate sees every table)
├── scripts/                 one-off admin scripts: create_cashier, assign_pages, seed_sample
└── tests/                   pytest suite (needs the throwaway Postgres described in tests/conftest.py)
```

### Where things go

- **A new endpoint:** add the route to the right module in `app/api/endpoints/` (or a new module, then include it in
  `app/api/router.py`). Keep the handler to request handling; put calculations in `app/services/`.
- **A new table or column:** edit the model in `app/models/<area>.py`, export new names from `app/models/__init__.py`,
  then `alembic revision --autogenerate -m "..."`, review, `alembic upgrade head`.
- **A new request body:** `app/schemas/<area>.py`, exported from `app/schemas/__init__.py`.
- **Settings:** read environment variables in `app/core/config.py` (it loads `.env` once).

### Notes

- There is no separate repository layer: services query through SQLAlchemy sessions directly, which keeps the code
  short; a repository module is worth adding only where the same queries are reused in many places.
- The AI modules keep their tool-input classes next to the AI logic in `app/services/ai*.py`, because the AI loop
  builds its tool definitions from them.

## Tests

```bash
docker run -d --rm --name grozia-test-db -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t -e POSTGRES_DB=t \
    -p 127.0.0.1:55439:5432 postgres:15-alpine
cd services/api && python -m pytest
```

The suite refuses to run against the application database (`grozia` / port 5433).
