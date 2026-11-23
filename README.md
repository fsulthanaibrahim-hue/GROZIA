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
uvicorn main:app --reload --port 8000

# 3. Web
cd apps/web && npm install && npm run dev   # http://localhost:3000
```

### Database migrations (Alembic)
The schema is managed only by Alembic; the API no longer creates tables on startup.
- After changing `models.py`: `alembic revision --autogenerate -m "describe change"`, review the file, then `alembic upgrade head`.
- A database created before Alembic was introduced: back it up, then `alembic stamp 0001` once.
- The Docker image runs `alembic upgrade head` automatically before starting.

### Tests
Tests run against a disposable Postgres (never the real `grozia` database):
```bash
docker run -d --rm --name grozia-test-db -e POSTGRES_USER=t -e POSTGRES_PASSWORD=t \
  -e POSTGRES_DB=t -p 127.0.0.1:55439:5432 postgres:15-alpine
cd services/api && python -m pytest
```
