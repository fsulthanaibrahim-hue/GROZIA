"""AI Business Insights and the "Ask AI" assistant (Claude, via the Anthropic SDK, server-side only).

Division of labour:
  * insights_data.py calculates every figure from the database (tested, deterministic).
  * Claude only reads those figures - handed over for the dashboard analysis, or requested through the read-only
    tools below for questions - and explains them. It cannot run queries or change any record.

Access: Owner, Store Manager and Accountant (any user with the Accounts page). Profit, cost and expense figures
follow the Accounts page: without it (e.g. a Store Manager) the tools and the analysis cover sales and products only.
Cashiers have no access.

Configuration (services/api/.env): ANTHROPIC_API_KEY (required for AI text; the figures work without it),
GROZIA_AI_MODEL (default claude-opus-5-5), GROZIA_AI_EFFORT (default medium).
"""

import hashlib
import json
import logging
import os
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Literal

import anthropic
from fastapi import Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import get_current_user
from app.db.session import SessionLocal, get_db
from app.services import finance
from app.services import insights_data as data
from app.utils.pagination import PageParams, envelope, paginate

log = logging.getLogger("grozia.ai")


MODEL = os.getenv("GROZIA_AI_MODEL", "claude-opus-5-5")


EFFORT = os.getenv("GROZIA_AI_EFFORT", "medium")


FALLBACK_BETA = "server-side-fallback-2026-07-01"  # a safety-classifier decline is retried on another model


MAX_TOOL_TURNS = 8


QUESTIONS_PER_HOUR = 30


HISTORY_MESSAGES = 16  # earlier questions + answers sent with a follow-up (8 exchanges)


NEW_CHAT_TITLE = "New chat"


AI_ROLES = ("Owner", "Store Manager")


def ai_configured() -> bool:
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


def config_problem() -> str | None:
    """What is wrong with the AI configuration, in words an operator can act on (the key itself is never shown)."""
    key = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
    if not key and not os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return "ANTHROPIC_API_KEY is not set in services/api/.env: AI answers are off (all figures still work)."
    if key and (not key.startswith("sk-ant-") or len(key) < 40 or any(c.isspace() for c in key)):
        return "ANTHROPIC_API_KEY in services/api/.env does not look like an Anthropic API key (they start with sk-ant-)."
    return None


_problem = config_problem()


if _problem:
    logging.getLogger("uvicorn.error").warning("GROZIA AI: %s", _problem)


def make_client() -> anthropic.AsyncAnthropic:
    """One client per process; tests replace this to point the SDK at a stand-in server."""
    # A blank ANTHROPIC_BASE_URL= line in .env would otherwise make the SDK call '' and fail as "cannot reach the AI
    # service": treat blank as unset and use Anthropic's address.
    base_url = (os.getenv("ANTHROPIC_BASE_URL") or "").strip() or "https://api.anthropic.com"
    return anthropic.AsyncAnthropic(base_url=base_url, timeout=180.0, max_retries=2)


_client: anthropic.AsyncAnthropic | None = None


def claude() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = make_client()
    return _client


# ------------------------------------------------------------------ who may use it

@dataclass(frozen=True)
class Scope:
    user_id: int
    email: str
    role: str
    profit: bool  # may see profit, cost and expense figures (the Accounts page)


def scope_for(db: Session, user: dict) -> Scope:
    u = db.query(models.User).filter(models.User.email == user["sub"]).first()
    if u is None:
        raise HTTPException(status_code=401, detail="User no longer exists")
    pages = {p for (p,) in db.query(models.UserPage.page).filter(models.UserPage.user_id == u.id).all()}
    if u.role not in AI_ROLES and "accounts" not in pages:
        raise HTTPException(status_code=403, detail="AI Business Insights are available to the Owner, Store Manager and Accountant.")
    return Scope(u.id, u.email, u.role, u.role == "Owner" or "accounts" in pages)


def ai_scope(db: Session = Depends(get_db), user: dict = Depends(get_current_user)) -> Scope:
    return scope_for(db, user)


def provider_error(exc: Exception) -> tuple[int, str]:
    """A clear, user-facing message for each way the AI provider can fail (most specific first)."""
    # Shown to every user, so plain words only; the technical cause goes to the server log (and the Owner sees the
    # exact AI status and what to fix in Settings).
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.NotFoundError)):
        return 503, "The AI service could not sign in, so it is not available right now. The shop owner can check this in Settings."
    if isinstance(exc, anthropic.RateLimitError):
        return 429, "The AI service is busy right now. Please try again in a minute."
    if isinstance(exc, anthropic.BadRequestError):
        return 502, "The AI service could not handle this question. Please try asking it in a different way."
    if isinstance(exc, anthropic.APIStatusError):
        return 502, "The AI service had a temporary problem. Please try again in a minute."
    if isinstance(exc, anthropic.APITimeoutError):
        return 504, "The AI service took too long to answer. Please try again."
    if isinstance(exc, anthropic.APIConnectionError):
        return 503, "The AI service cannot be reached right now. Please check the internet connection and try again."
    return 500, "Something went wrong while preparing the answer. Please try again."


# ------------------------------------------------------------------ AI status: the single source of truth
#
# Every screen (Settings, Dashboard analysis, AI Assistant, Accounts, Inventory) and every AI feature asks this one
# place whether AI can be used. Having a key is not "connected": the key is verified with Anthropic's Models API
# (GET /v1/models/{model} - checks the key and access to the model, no tokens are used), and every real AI request
# updates the status with its outcome. Nothing here ever returns or logs the key.

NOT_CONFIGURED, CONFIGURED, CONNECTED = "NOT_CONFIGURED", "CONFIGURED", "CONNECTED"


INVALID_KEY, SERVICE_ERROR, RATE_LIMITED = "INVALID_KEY", "SERVICE_ERROR", "RATE_LIMITED"


RECHECK_AFTER = {CONNECTED: 15 * 60, INVALID_KEY: 10 * 60, SERVICE_ERROR: 60, RATE_LIMITED: 60}  # seconds


SETUP = ("Add ANTHROPIC_API_KEY=<your key> to services/api/.env (the key starts with sk-ant-; create one at "
         "console.anthropic.com > Settings > API Keys), then restart the API. With Docker, the api service reads the same file.")


STATUS_TEXT = {
    NOT_CONFIGURED: ("Not configured", "AI is not configured: no ANTHROPIC_API_KEY is set for the API."),
    CONFIGURED: ("Not verified yet", "An API key is set; the connection to Anthropic has not been verified yet."),
    CONNECTED: ("Connected", "Connected to Anthropic: AI services are working."),
    INVALID_KEY: ("Invalid key", "Anthropic rejected the API key, or the key cannot use the configured model."),
    SERVICE_ERROR: ("Service unavailable", "Anthropic cannot be reached right now (network or provider problem)."),
    RATE_LIMITED: ("Rate limited", "Anthropic's rate limit was reached; AI requests will work again shortly."),
}


# What everyone except the Owner sees: plain words, no configuration details.
STAFF_TEXT = {
    NOT_CONFIGURED: "AI chat is temporarily unavailable.", INVALID_KEY: "AI chat is temporarily unavailable.",
    SERVICE_ERROR: "AI chat is temporarily unavailable.", RATE_LIMITED: "AI is busy right now. Please try again in a minute.",
    CONFIGURED: "AI is being checked.", CONNECTED: "AI is working.",
}


_state: dict = {"status": None, "detail": None, "checked_at": None, "key": None}


def _key_fingerprint() -> str:
    raw = (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN") or "").strip()
    return hashlib.sha256(raw.encode()).hexdigest()  # only to notice a changed key; never stored or shown


def classify(exc: Exception) -> tuple[str, str]:
    """(status, detail) for a provider error - most specific first."""
    if isinstance(exc, anthropic.AuthenticationError):
        return INVALID_KEY, "Anthropic rejected the API key (authentication failed)."
    if isinstance(exc, anthropic.PermissionDeniedError):
        return INVALID_KEY, f"This API key is not allowed to use {MODEL}."
    if isinstance(exc, anthropic.NotFoundError):
        return INVALID_KEY, f"The model {MODEL} is not available to this API key."
    if isinstance(exc, anthropic.RateLimitError):
        return RATE_LIMITED, "Anthropic's rate limit was reached."
    if isinstance(exc, anthropic.APIStatusError):
        return SERVICE_ERROR, f"Anthropic returned an error ({exc.status_code})."
    if isinstance(exc, anthropic.APITimeoutError):
        return SERVICE_ERROR, "Anthropic did not answer in time."
    if isinstance(exc, anthropic.APIConnectionError):
        return SERVICE_ERROR, "Cannot reach Anthropic (network problem)."
    return SERVICE_ERROR, "The AI request failed."


def record_outcome(exc: Exception | None) -> None:
    """Called after every real request to Anthropic (verification, analysis, chat)."""
    import time
    status, detail = (CONNECTED, None) if exc is None else classify(exc)
    _state.update(status=status, detail=detail, checked_at=time.time(), key=_key_fingerprint())


def ai_status() -> str:
    """The current status, without contacting Anthropic."""
    if not ai_configured():
        return NOT_CONFIGURED
    if config_problem():  # set, but not shaped like an Anthropic key: it can only fail
        return INVALID_KEY
    if _state["status"] and _state["key"] == _key_fingerprint():
        return _state["status"]
    return CONFIGURED


def ai_usable() -> bool:
    """Whether to send questions and analyses to Anthropic. With no key or a rejected key the chat answers from
    GROZIA's own lookups instead (assistant_builtin.py); service errors and rate limits are temporary, so AI is tried."""
    return ai_status() not in (NOT_CONFIGURED, INVALID_KEY)


async def verify_connection(force: bool = False) -> str:
    """Check the key and model with Anthropic's Models API (no tokens used). Results are reused for a while
    (RECHECK_AFTER) so pages do not call Anthropic on every load; force=True checks now."""
    import time
    status = ai_status()
    if status == NOT_CONFIGURED or (status == INVALID_KEY and config_problem()):
        return status
    fresh = (_state["checked_at"] is not None and _state["key"] == _key_fingerprint()
             and time.time() - _state["checked_at"] < RECHECK_AFTER.get(_state["status"], 60))
    if fresh and not force:
        return status
    try:
        await claude().with_options(timeout=15.0, max_retries=0).models.retrieve(MODEL)
        record_outcome(None)
    except anthropic.APIError as exc:
        log.warning("AI connection check failed: %s", exc.__class__.__name__)
        record_outcome(exc)
    return ai_status()


def status_payload() -> dict:
    """Safe status information for any screen (never the key, the base URL or other configuration values)."""
    import datetime as _dt
    status = ai_status()
    label, message = STATUS_TEXT[status]
    detail = (config_problem() if status == INVALID_KEY and config_problem() else _state["detail"]) if status != CONNECTED else None
    usable = ai_usable()
    help_text = {NOT_CONFIGURED: SETUP,
                 INVALID_KEY: "Check ANTHROPIC_API_KEY in services/api/.env (a current key from console.anthropic.com with access "
                              f"to {MODEL} and billing credit), then restart the API.",
                 SERVICE_ERROR: "Check the internet connection and status.anthropic.com; GROZIA retries automatically.",
                 RATE_LIMITED: "Wait a minute and try again, or raise the limits for this key in the Anthropic Console.",
                 CONFIGURED: "Use Check connection in Settings to verify it now.", CONNECTED: None}[status]
    checked = _state["checked_at"] if _state["key"] == _key_fingerprint() else None
    return {
        "status": status, "label": label, "message": message, "detail": detail, "enabled": usable,
        "connected": status == CONNECTED, "provider": "Anthropic", "model": MODEL, "admin_help": help_text,
        "checked_at": _dt.datetime.fromtimestamp(checked, _dt.timezone.utc).isoformat() if checked else None,
        # What each screen does in this state (one wording everywhere):
        "analysis_note": (None if usable else "AI-written analysis is unavailable. The figures on this panel are calculated by GROZIA "
                                              "from your records and work without AI."),
        "chat_note": (None if usable else "Full AI conversation is unavailable, so GROZIA answers common questions directly from "
                                          "your records."),
    }


def require_configured() -> None:
    if not ai_usable():
        p = status_payload()
        log.warning("AI request refused: %s", p["message"])  # the setup details stay in the server log and Settings
        raise HTTPException(status_code=503, detail="AI is temporarily unavailable. The figures shown come from your store records.")


# ------------------------------------------------------------------ dashboard analysis

INSIGHTS_SYSTEM = """You are the business analyst inside GROZIA, the management system of a neighbourhood supermarket in India.
You receive figures that GROZIA has already calculated from the shop's own database for one period, and you write a short analysis for the owner and managers.

Rules:
- Use only numbers that appear in the figures. Never estimate, extrapolate or invent figures, products or trends. If something is needed but missing, say it is not available.
- Percentages: use the change_pct values given. A null change means there was nothing to compare against - say "no sales in the previous period" rather than a percentage.
- Prices include GST. gross_sales = what customers paid after discounts. net_revenue excludes GST and refunds. Profit figures exist only when scope.profit is true; when it is false, leave profit_insights empty and do not mention profit, cost or expenses.
- Stock levels are not part of these figures (they are analysed by the AI Inventory Assistant on the Inventory page). Phrase stock advice as demand-based ("demand for X rose 40% - check it is well stocked"), never as a stock fact.
- Turn every item in data_notes that matters for this period into a data_gaps entry.
- Be specific: name products, periods and figures. Write money as ₹ with Indian digit grouping (₹1,23,456.50). One or two plain sentences per item, no markdown.
- Give 2-5 sales insights, 0-4 profit insights, 2-5 product insights and 2-5 recommendations, fewer when the data is thin. With no sales at all in the period, say so in the headline and keep the rest short."""


INSIGHTS_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string", "description": "One sentence: the most important thing about this period."},
        "sales_insights": {"type": "array", "items": {"type": "string"}},
        "profit_insights": {"type": "array", "items": {"type": "string"}},
        "product_insights": {"type": "array", "items": {"type": "string"}},
        "recommendations": {"type": "array", "items": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "detail": {"type": "string"},
                           "priority": {"type": "string", "enum": ["high", "medium", "low"]}},
            "required": ["title", "detail", "priority"], "additionalProperties": False}},
        "data_gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["headline", "sales_insights", "profit_insights", "product_insights", "recommendations", "data_gaps"],
    "additionalProperties": False,
}


class Recommendation(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    detail: str = Field(min_length=1, max_length=800)
    priority: Literal["high", "medium", "low"]


LIST_LIMIT = 8


class InsightContent(BaseModel):
    headline: str = Field(min_length=1, max_length=400)
    sales_insights: list[str] = Field(max_length=LIST_LIMIT)
    profit_insights: list[str] = Field(max_length=LIST_LIMIT)
    product_insights: list[str] = Field(max_length=LIST_LIMIT)
    recommendations: list[Recommendation] = Field(max_length=LIST_LIMIT)
    data_gaps: list[str] = Field(max_length=LIST_LIMIT)


def fingerprint(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, default=str).encode()).hexdigest()


def serialize_report(r: models.AIInsightReport, current_fp: str | None) -> dict:
    return {"id": r.id, "period": r.period, "date_from": r.date_from.isoformat(), "date_to": r.date_to.isoformat(),
            "content": r.content, "model": r.model, "created_at": r.created_at.isoformat(),
            "up_to_date": current_fp is not None and r.data_fingerprint == current_fp}


def latest_report(db: Session, snap: dict, profit: bool) -> models.AIInsightReport | None:
    """The newest analysis written for exactly this period's dates (today's "Today", never yesterday's)."""
    R, p = models.AIInsightReport, snap["period"]
    return (db.query(R).filter(R.period == p["key"], R.include_profit.is_(profit),
                               R.date_from == date.fromisoformat(p["date_from"]), R.date_to == date.fromisoformat(p["date_to"]))
            .order_by(R.created_at.desc(), R.id.desc()).first())


class GenerateIn(BaseModel):
    period: Literal["today", "week", "month", "last_30_days"] = "week"


async def structured_analysis(system: str, schema: dict, model_cls: type[BaseModel], prompt: str):
    """One AI call that must return JSON matching `schema`; validated into `model_cls`. Lists longer than LIST_LIMIT are
    trimmed rather than rejected. Provider failures become clear HTTP errors. Returns (content, raw response)."""
    require_configured()
    try:
        response = await claude().beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            system=system,
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}],
        )
    except anthropic.APIError as exc:
        record_outcome(exc)
        status, message = provider_error(exc)
        raise HTTPException(status_code=status, detail=message)
    record_outcome(None)
    if response.stop_reason == "refusal":
        raise HTTPException(status_code=502, detail="The AI declined to analyse these figures. Please try again later.")
    if response.stop_reason == "max_tokens":
        raise HTTPException(status_code=502, detail="The AI analysis was cut off. Please try again.")
    text = next((b.text for b in response.content if b.type == "text"), None)
    try:
        raw = json.loads(text or "")
        if isinstance(raw, dict):  # keep the first LIST_LIMIT items of each list rather than rejecting a long analysis
            raw = {k: v[:LIST_LIMIT] if isinstance(v, list) else v for k, v in raw.items()}
        return model_cls.model_validate(raw), response
    except (ValueError, ValidationError):
        raise HTTPException(status_code=502, detail="The AI returned an analysis GROZIA could not read. Please try again.")


# ------------------------------------------------------------------ Ask AI: read-only tools

class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RangeIn(_In):
    date_from: date
    date_to: date


class CompareIn(_In):
    period: Literal["today", "week", "month", "last_30_days"]


class ProductsIn(RangeIn):
    sort_by: Literal["units", "revenue", "profit"] = "revenue"
    limit: int = Field(default=10, ge=1, le=20)
    category: str | None = Field(default=None, max_length=80)


class TrendsIn(_In):
    window_days: int = Field(default=30, ge=7, le=90)


class FindIn(_In):
    name: str = Field(min_length=2, max_length=80)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


RANGE_PROPS = {"date_from": {"type": "string", "description": "First day, YYYY-MM-DD (IST)."},
               "date_to": {"type": "string", "description": "Last day, YYYY-MM-DD (IST). Not in the future; at most 366 days after date_from."}}


TOOLS = [
    {"name": "get_sales_summary", "profit_only": False, "input": RangeIn,
     "description": "Totals for a date range: gross sales (incl. GST, after discounts), bills, average bill, sales by payment method, "
                    "discounts, refunds paid, GST, net revenue. With profit access also COGS, gross profit, operating expenses, "
                    "net profit and margin, and how complete the cost data is.",
     "schema": {"type": "object", "properties": RANGE_PROPS, "required": ["date_from", "date_to"], "additionalProperties": False}},
    {"name": "compare_periods", "profit_only": False, "input": CompareIn,
     "description": "A period so far compared with the same span just before it, with % changes: today vs yesterday, "
                    "week (Monday-today vs the same days last week), month (1st-today vs the same days last month), last_30_days vs the 30 before.",
     "schema": {"type": "object", "properties": {"period": {"type": "string", "enum": ["today", "week", "month", "last_30_days"]}},
                "required": ["period"], "additionalProperties": False}},
    {"name": "get_top_products", "profit_only": False, "input": ProductsIn,
     "description": "Products sold in a date range ranked by units, revenue (what customers paid, after discounts and refunds) or "
                    "profit (needs profit access; only products with a purchase cost). Optional category filter.",
     "schema": {"type": "object", "properties": {**RANGE_PROPS,
                "sort_by": {"type": "string", "enum": ["units", "revenue", "profit"]},
                "limit": {"type": "integer", "description": "1-20, default 10"},
                "category": {"type": "string", "description": "Exact category name, e.g. Dairy"}},
                "required": ["date_from", "date_to", "sort_by"], "additionalProperties": False}},
    {"name": "get_product_trends", "profit_only": False, "input": TrendsIn,
     "description": "Rising and declining products (units in the latest window vs the window before) and slow movers "
                    "(products on sale that sold 0-1 units in the latest window). Window 7-90 days, default 30.",
     "schema": {"type": "object", "properties": {"window_days": {"type": "integer"}}, "required": ["window_days"], "additionalProperties": False}},
    {"name": "get_sales_patterns", "profit_only": False, "input": RangeIn,
     "description": "When customers buy in a date range: sales by weekday and by hour (IST), the peak weekday, peak hour and best day.",
     "schema": {"type": "object", "properties": RANGE_PROPS, "required": ["date_from", "date_to"], "additionalProperties": False}},
    {"name": "find_product", "profit_only": False, "input": FindIn,
     "description": "Find products by (part of) their name and show each one's sales in the last 30 days and the 30 days before.",
     "schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"], "additionalProperties": False}},
    {"name": "get_expense_breakdown", "profit_only": True, "input": RangeIn,
     "description": "Operating expenses in a date range, total and by category (voided entries excluded).",
     "schema": {"type": "object", "properties": RANGE_PROPS, "required": ["date_from", "date_to"], "additionalProperties": False}},
]


TOOL_BY_NAME = {t["name"]: t for t in TOOLS}


def tool_defs(scope: Scope) -> list[dict]:
    return [{"name": t["name"], "description": t["description"], "input_schema": t["schema"], "eager_input_streaming": True}
            for t in TOOLS if scope.profit or not t["profit_only"]]


def tool_label(name: str, a: BaseModel) -> str:
    rng = data.label_range(a.date_from, a.date_to) if isinstance(a, RangeIn) else ""
    return {
        "get_sales_summary": f"Checking sales for {rng}",
        "compare_periods": f"Comparing {data.PERIOD_LABEL.get(getattr(a, 'period', ''), '').lower()} with the period before",
        "get_top_products": f"Ranking products by {getattr(a, 'sort_by', '')} for {rng}",
        "get_product_trends": f"Comparing product sales over the last {getattr(a, 'window_days', '')} days",
        "get_sales_patterns": f"Finding peak days and hours for {rng}",
        "find_product": f"Looking up “{getattr(a, 'name', '')}”",
        "get_expense_breakdown": f"Checking expenses for {rng}",
    }.get(name, "Looking up data")


def run_tool(db: Session, scope: Scope, name: str, raw) -> tuple[dict, str, bool]:
    """Validate the model's input, run the read-only lookup. Returns (result, label, is_error)."""
    spec = TOOL_BY_NAME.get(name)
    if spec is None or (spec["profit_only"] and not scope.profit):
        return {"error": f"Unknown tool {name}"}, "Looking up data", True
    try:
        args = spec["input"].model_validate(raw if isinstance(raw, dict) else {})
    except ValidationError as exc:
        return {"error": "Invalid input", "details": json.loads(exc.json(include_url=False, include_context=False))}, "Looking up data", True
    label = tool_label(name, args)
    try:
        if name == "get_sales_summary":
            result = data.summary(db, args.date_from, args.date_to, scope.profit)
        elif name == "compare_periods":
            result = data.compare(db, args.period, scope.profit)
        elif name == "get_top_products":
            result = data.product_performance(db, args.date_from, args.date_to, scope.profit, args.sort_by, args.limit, args.category)
        elif name == "get_product_trends":
            result = data.product_trends(db, args.window_days)
        elif name == "get_sales_patterns":
            result = data.sales_patterns(db, args.date_from, args.date_to)
        elif name == "find_product":
            result = data.find_products(db, args.name, scope.profit)
        else:
            result = data.expense_breakdown(db, args.date_from, args.date_to)
    except HTTPException as exc:  # e.g. a future date or a range over 366 days
        return {"error": exc.detail}, label, True
    if not scope.profit:
        result = {**result, "note": "Profit, cost and expense figures are not included for this user (they need the Accounts page)."}
    return result, label, False


# ------------------------------------------------------------------ Ask AI: the conversation

ASK_SYSTEM = """You are GROZIA AI, the business assistant inside GROZIA, the management system of a neighbourhood supermarket in India. You answer questions from the shop's Owner, Store Manager or Accountant about the shop's own business.

How you work:
- Every figure you state must come from a tool result in this conversation. Look figures up with the tools; never estimate, extrapolate or invent figures, products or trends. When a tool says something is unavailable - such as profit for products without a purchase cost - say so plainly. find_product reports a product's recorded stock on hand; for stock-out dates, reorder quantities and demand forecasts, point the user to the AI Inventory Assistant on the Inventory page.
- Work out date ranges from the question, relative to today's date given in the user's message. Dates are in IST. A range cannot be in the future or longer than 366 days.
- Prices include GST. Gross sales = what customers paid after discounts; net revenue excludes GST and refunds; net profit = gross profit minus operating expenses.
- If the user's access does not include profit, costs or expenses, say those figures are available to the Owner and the Accountant, and answer the rest.
- You can only read figures. You cannot change records, make sales, issue refunds or run queries of your own; say so if asked.
- For questions that are not about this shop's business, say briefly that you can only help with GROZIA's business data.
- Answer concisely: the direct answer first, then the key supporting figures and the period they cover. Money as ₹ with Indian digit grouping (₹1,23,456.50). Use short "- " bullet lists for several items and **bold** sparingly; no tables, headings or code.
- Base every recommendation on a specific figure you looked up."""


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    conversation_id: int | None = None

    @field_validator("question")
    @classmethod
    def _q(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Ask a question")
        return v


def sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def history(db: Session, conversation_id: int) -> list[dict]:
    """Earlier questions and answers of this conversation, as plain text turns (most recent HISTORY_MESSAGES)."""
    M = models.AIMessage
    rows = (db.query(M).filter(M.conversation_id == conversation_id, M.status == "ok")
            .order_by(M.id.desc()).limit(HISTORY_MESSAGES).all())[::-1]
    turns: list[dict] = []
    for m in rows:
        if turns and turns[-1]["role"] == m.role:  # keep strict user/assistant alternation
            turns[-1]["content"] += "\n\n" + m.content
        else:
            turns.append({"role": m.role, "content": m.content})
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    if turns and turns[-1]["role"] != "assistant":
        turns.pop()
    return turns


@dataclass(frozen=True)
class Assistant:
    """One question-answering assistant: its instructions, read-only tools and how to run them."""
    topic: str                                                  # ai_conversations.topic
    system: str
    tools: list[dict]
    run_tool: Callable[[Session, str, object], tuple[dict, str, bool]]  # (db, name, raw input) -> result, label, is_error
    context: str                                                # facts about the asker, sent with each question
    refusal: str
    # Optional check of the finished answer against the data it was based on (tool results of this answer and the
    # earlier turns). Returns a note to append to the answer, or None when everything matches.
    validate: Callable[[str, list[str]], str | None] | None = None


def start_question(db: Session, body: "AskIn", user_id: int, topic: str) -> tuple[int, list[dict]]:
    """Rate-limit, find or open the conversation, store the question. Returns (conversation id, earlier turns)."""
    M, C = models.AIMessage, models.AIConversation
    recent = db.query(M).filter(M.user_id == user_id, M.role == "user",
                                M.created_at >= models.utcnow() - timedelta(hours=1)).count()
    if recent >= QUESTIONS_PER_HOUR:
        raise HTTPException(status_code=429, detail=f"You have asked {QUESTIONS_PER_HOUR} questions in the last hour. Please wait a little.")
    if body.conversation_id is not None:
        conv = db.query(C).filter(C.id == body.conversation_id, C.user_id == user_id, C.topic == topic).first()
        if conv is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
        if conv.title == NEW_CHAT_TITLE:  # an empty chat opened with "New chat" is named after its first question
            conv.title = body.question[:200]
    else:
        conv = C(user_id=user_id, title=body.question[:200], topic=topic)
        db.add(conv)
        db.flush()
    prior = history(db, conv.id)
    db.add(M(conversation_id=conv.id, user_id=user_id, role="user", content=body.question))
    conv.updated_at = models.utcnow()
    db.commit()
    return conv.id, prior


def stream_answer(db: Session, body: "AskIn", user_id: int, assistant: Assistant) -> StreamingResponse:
    """Run the question through Claude with the assistant's read-only tools, streaming the answer as SSE."""
    M, C = models.AIMessage, models.AIConversation
    conv_id, prior = start_question(db, body, user_id, assistant.topic)
    today = finance.today_ist()
    context = f"Today is {today:%A, %d %B %Y} (IST). {assistant.context}"
    messages: list = [*prior, {"role": "user", "content": [{"type": "text", "text": context}, {"type": "text", "text": body.question}]}]
    tools = assistant.tools

    async def events():
        yield sse("conversation", {"id": conv_id})
        db2 = SessionLocal()
        answer, used, status = "", [], "ok"
        evidence = [t["content"] for t in prior if isinstance(t["content"], str)]
        model_used, tokens_in, tokens_out = MODEL, 0, 0
        try:
            for _turn in range(MAX_TOOL_TURNS):
                parse_retries = 0
                while True:
                    try:
                        turn_text = ""
                        async with claude().beta.messages.stream(
                            model=MODEL,
                            max_tokens=16000,
                            betas=[FALLBACK_BETA],
                            fallbacks="default",
                            system=assistant.system,
                            tools=tools,
                            cache_control={"type": "ephemeral"},
                            output_config={"effort": EFFORT},
                            messages=messages,
                        ) as stream:
                            async for event in stream:
                                if event.type == "text" and event.text:
                                    chunk = event.text
                                    if not turn_text and answer:  # an earlier turn already wrote text: new paragraph
                                        chunk = "\n\n" + chunk
                                    turn_text += chunk
                                    yield sse("text", {"delta": chunk})
                            final = await stream.get_final_message()
                        break
                    except ValueError:  # a tool input the SDK could not parse at all: re-issue the turn (bounded)
                        parse_retries += 1
                        if parse_retries > 2:
                            raise
                        if turn_text:
                            yield sse("reset", {})
                model_used = final.model
                record_outcome(None)
                tokens_in += final.usage.input_tokens
                tokens_out += final.usage.output_tokens
                answer += turn_text
                if final.stop_reason == "refusal":
                    status = "refused"
                    msg = assistant.refusal
                    answer = msg
                    yield sse("reset", {})
                    yield sse("text", {"delta": msg})
                    break
                tool_uses = [b for b in final.content if b.type == "tool_use"]
                if final.stop_reason == "pause_turn":
                    messages.append({"role": "assistant", "content": final.content})
                    continue
                if not tool_uses:
                    break
                if final.stop_reason == "max_tokens":
                    raise RuntimeError("tool input truncated")
                messages.append({"role": "assistant", "content": final.content})
                results = []
                for block in tool_uses:
                    result, label, is_error = await run_in_threadpool(assistant.run_tool, db2, block.name, block.input)
                    yield sse("status", {"text": label})
                    used.append({"tool": block.name, "input": block.input if isinstance(block.input, dict) else {}, "label": label,
                                 "error": result.get("error") if is_error else None})
                    results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": is_error,
                                    "content": json.dumps(result, ensure_ascii=False, default=str)})
                    if not is_error:
                        evidence.append(results[-1]["content"])
                messages.append({"role": "user", "content": results})
            else:
                status = "error"
                note = ("\n\n" if answer else "") + "I needed too many lookups to answer that. Please ask a narrower question."
                answer += note
                yield sse("text", {"delta": note})
            if not answer.strip():
                status, answer = "error", "I could not produce an answer. Please rephrase the question."
                yield sse("text", {"delta": answer})
            elif status == "ok" and assistant.validate is not None:
                note = assistant.validate(answer, evidence)
                if note:
                    answer += note
                    yield sse("text", {"delta": note})
        except anthropic.APIError as exc:
            log.warning("AI provider error: %s", exc.__class__.__name__)
            record_outcome(exc)
            status, answer = "error", provider_error(exc)[1]
            yield sse("error", {"message": answer})
        except Exception:
            log.exception("Ask AI failed")
            status, answer = "error", "Something went wrong while preparing the answer. Please try again."
            yield sse("error", {"message": answer})
        def save() -> int:
            msg = M(conversation_id=conv_id, user_id=user_id, role="assistant", content=answer, tools=used or None,
                    status=status, model=model_used, input_tokens=tokens_in or None, output_tokens=tokens_out or None)
            db2.add(msg)
            db2.query(C).filter(C.id == conv_id).update({C.updated_at: models.utcnow()})
            db2.commit()
            return msg.id

        try:
            message_id = await run_in_threadpool(save)
            if status != "error":
                yield sse("done", {"message_id": message_id, "status": status, "data_used": [u["label"] for u in used if not u["error"]]})
        finally:
            db2.close()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def conversation_list(db: Session, user_id: int, topic: str, limit: int = 20, p: PageParams | None = None) -> list[dict] | dict:
    """The user's conversations, newest first: the latest `limit` (a plain list, as before), or with `page` one page
    of all of them in the standard envelope, so older conversations stay reachable."""
    C, M = models.AIConversation, models.AIMessage
    query = db.query(C).filter(C.user_id == user_id, C.topic == topic).order_by(C.updated_at.desc(), C.id.desc())
    if p is not None:
        rows, total, p = paginate(query, p)
    else:
        rows = query.limit(limit).all()
    counts = dict(db.query(M.conversation_id, func.count(M.id)).filter(M.conversation_id.in_([c.id for c in rows]))
                  .group_by(M.conversation_id).all()) if rows else {}
    out = [{"id": c.id, "title": c.title, "updated_at": c.updated_at.isoformat(), "created_at": c.created_at.isoformat(),
            "messages": counts.get(c.id, 0)} for c in rows]
    return envelope(out, total, p) if p is not None else out


def owned_conversation(db: Session, user_id: int, topic: str, conversation_id: int) -> models.AIConversation:
    """The user's own conversation of this assistant, or 404 (another user's conversation is never revealed)."""
    C = models.AIConversation
    conv = db.query(C).filter(C.id == conversation_id, C.user_id == user_id, C.topic == topic).first()
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


def conversation_detail(db: Session, user_id: int, topic: str, conversation_id: int) -> dict:
    C, M = models.AIConversation, models.AIMessage
    conv = db.query(C).filter(C.id == conversation_id, C.user_id == user_id, C.topic == topic).first()
    if conv is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    msgs = db.query(M).filter(M.conversation_id == conv.id).order_by(M.id).all()
    return {"id": conv.id, "title": conv.title, "messages": [
        {"id": m.id, "role": m.role, "content": m.content, "status": m.status, "created_at": m.created_at.isoformat(),
         "builtin": m.model == "grozia-builtin",  # answered from the records without AI (assistant_builtin.MODEL_TAG)
         "data_used": [t["label"] for t in (m.tools or []) if not t.get("error")]} for m in msgs]}
