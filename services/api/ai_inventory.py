"""AI Inventory Assistant - questions about stock and demand, answered by Claude from GROZIA's own figures.

Claude gets six read-only tools backed by inventory_data.py (validated inputs, fixed queries, no SQL of its own) and
explains their results. It cannot change stock, prices, bills or orders: every suggestion is advisory, and stock
changes go through the Inventory page's stock form (stock.py), which checks the user's permission.

Uses the provider configuration of AI Business Insights (ai.py): ANTHROPIC_API_KEY, GROZIA_AI_MODEL, GROZIA_AI_EFFORT.
Access: staff with the Inventory page, except Cashiers. Conversations are kept apart from the business assistant's.
"""
import json
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy.orm import Session

import inventory_data as inv
import models
from ai import AskIn, Assistant, ai_configured, conversation_detail, conversation_list, stream_answer
from database import get_db
from inventory_insights import require_inventory_analyst

router = APIRouter(prefix="/api/ai/inventory")

TOPIC = "inventory"

SYSTEM = """You are GROZIA Inventory AI, the stock assistant inside GROZIA, the management system of a neighbourhood supermarket in India. You answer the Owner's and Store Manager's questions about stock levels, stock-outs, reordering, slow-moving stock and demand.

How you work:
- Every figure you state must come from a tool result in this conversation. Look figures up with the tools; never estimate, calculate new quantities, extrapolate or invent stock levels, sales, dates, suppliers, delivery times or prices. Quote the tools' figures as given (they are calculated by GROZIA).
- Explain the reasoning in simple words using the inputs the tools return: stock on hand, average daily sales, days of cover, lead time, safety stock, reorder point, history length and confidence. For "why" questions about one product, use explain_product.
- Say plainly when data is missing: a product whose stock was never counted ("not recorded"), a lead time that was assumed (say it was assumed and that recording the real lead time on the product makes the suggestion exact), or too little sales history for a forecast. Never fill such gaps with guesses.
- Demand means units on paid bills minus refunded returns. Stock adjustments (damage, expiry) are not demand.
- Your suggestions are advisory only. You cannot change stock, create purchase orders, change prices or edit any record. If asked, say that stock is updated with "Record stock" on the Inventory page by an Owner or Store Manager.
- Analysis periods are 30, 60 or 90 days (default 30). "This week" for stock-outs means within 7 days: use within_days.
- For questions that are not about this shop's stock and demand, say briefly that you can only help with GROZIA's inventory.
- Answer concisely: the direct answer first, then the key figures. Use short "- " bullet lists for several products and **bold** sparingly; no tables, headings or code."""

REFUSAL = "I can't help with that request. I can answer questions about GROZIA's stock levels, reorders and product demand."


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")
    window_days: Literal[30, 60, 90] = 30
    category: str | None = Field(default=None, max_length=80)


class ListIn(_In):
    limit: int = Field(default=10, ge=1, le=25)


class StockoutIn(ListIn):
    risk: Literal["critical", "high", "medium", "low", "at_risk"] | None = "at_risk"
    within_days: int | None = Field(default=None, ge=1, le=90)


class ForecastIn(ListIn):
    trend: Literal["increasing", "decreasing", "stable", "insufficient"] | None = None


class ProductIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=80)
    window_days: Literal[30, 60, 90] = 30

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip()


COMMON = {"window_days": {"type": "integer", "enum": [30, 60, 90], "description": "Analysis period in days, default 30."},
          "category": {"type": "string", "description": "Optional exact category, e.g. Dairy."},
          "limit": {"type": "integer", "description": "1-25, default 10."}}

TOOLS = [
    {"name": "get_stock_health", "input": _In,
     "description": "Counts of products on sale: out of stock, low stock, sufficient, excess, stock not recorded, declining demand; "
                    "how much sales history exists; data limitations; and the calculation method.",
     "schema": {"type": "object", "properties": {k: COMMON[k] for k in ("window_days", "category")}, "additionalProperties": False}},
    {"name": "get_stockout_risks", "input": StockoutIn,
     "description": "Counted products with their stock, average daily sales, days until stock-out, predicted stock-out date, risk "
                    "(critical/high/medium/low) and the reason. risk 'at_risk' = critical+high+medium (default). within_days keeps "
                    "products predicted to run out within that many days (out-of-stock included).",
     "schema": {"type": "object", "properties": {**COMMON,
                "risk": {"type": "string", "enum": ["critical", "high", "medium", "low", "at_risk"]},
                "within_days": {"type": "integer", "description": "1-90"}}, "additionalProperties": False}},
    {"name": "get_reorder_suggestions", "input": ListIn,
     "description": "Products that have reached their reorder point: suggested quantity, average daily demand, reorder point, safety "
                    "stock, lead time (and whether it was assumed), stock coverage after the order, confidence, completeness and reason. "
                    "'incomplete' suggestions have no quantity because demand data is insufficient.",
     "schema": {"type": "object", "properties": COMMON, "additionalProperties": False}},
    {"name": "get_slow_moving", "input": ListIn,
     "description": "Slow-moving, excess and possible dead stock among products known for 30+ days: units sold, last sale, days of "
                    "stock, flags and reason. Also how many products are too new to judge.",
     "schema": {"type": "object", "properties": COMMON, "additionalProperties": False}},
    {"name": "get_demand_forecast", "input": ForecastIn,
     "description": "Expected units for the next 7 and 30 days per product, totals, and demand trend (increasing/decreasing/stable) "
                    "with recent vs earlier daily sales and confidence. Products without enough history have no forecast.",
     "schema": {"type": "object", "properties": {**COMMON,
                "trend": {"type": "string", "enum": ["increasing", "decreasing", "stable", "insufficient"],
                          "description": "insufficient = products without enough sales history for a forecast"}}, "additionalProperties": False}},
    {"name": "explain_product", "input": ProductIn,
     "description": "Everything GROZIA knows about products matching a name: stock, status, history, stock-out prediction, reorder "
                    "suggestion, slow-moving flags and forecast, with the inputs behind each figure. Use it for 'why' questions.",
     "schema": {"type": "object", "properties": {"name": {"type": "string"}, "window_days": COMMON["window_days"]},
                "required": ["name"], "additionalProperties": False}},
]
TOOL_BY_NAME = {t["name"]: t for t in TOOLS}
TOOL_DEFS = [{"name": t["name"], "description": t["description"], "input_schema": t["schema"], "eager_input_streaming": True}
             for t in TOOLS]


def label(name: str, a: BaseModel) -> str:
    cat = f" in {a.category}" if getattr(a, "category", None) else ""
    return {
        "get_stock_health": f"Checking stock health{cat}",
        "get_stockout_risks": f"Predicting stock-outs{cat}",
        "get_reorder_suggestions": f"Calculating reorder suggestions{cat}",
        "get_slow_moving": f"Finding slow-moving stock{cat}",
        "get_demand_forecast": f"Forecasting demand{cat}",
        "explain_product": f"Looking up “{getattr(a, 'name', '')}”",
    }.get(name, "Looking up stock data")


def run_tool(db: Session, name: str, raw) -> tuple[dict, str, bool]:
    """Validate the model's input and run one read-only calculation. Returns (result, label, is_error)."""
    spec = TOOL_BY_NAME.get(name)
    if spec is None:
        return {"error": f"Unknown tool {name}"}, "Looking up stock data", True
    try:
        a = spec["input"].model_validate(raw if isinstance(raw, dict) else {})
    except ValidationError as exc:
        return {"error": "Invalid input", "details": json.loads(exc.json(include_url=False, include_context=False))}, "Looking up stock data", True
    lab = label(name, a)
    try:
        rows, facts = inv.analyse(db, a.window_days, category=getattr(a, "category", None))
    except HTTPException as exc:
        return {"error": exc.detail}, lab, True
    t = date.fromisoformat(facts["today"])
    period = {"window_days": a.window_days, "date_from": facts["date_from"], "date_to": facts["date_to"]}
    notes = inv.data_notes(rows, facts)
    if name == "get_stock_health":
        _, totals = inv.forecast(rows)
        result = {"health": inv.health(rows, facts), "forecast_totals": totals, "method": inv.METHOD}
    elif name == "get_stockout_risks":
        items = inv.stockout(rows, a.risk)
        undated = []
        if a.within_days is not None:
            # Products already at risk whose run-out date cannot be predicted (too little sales history) are reported
            # separately, so "nothing will run out" is never said just because the data is too thin to tell.
            undated = [{k: i[k] for k in ("name", "category", "stock", "reorder_level", "risk", "reason")}
                       for i in items if i["days_until_stockout"] is None and i["risk"] in ("critical", "high", "medium")]
            items = [i for i in items if i["days_until_stockout"] is not None and i["days_until_stockout"] <= a.within_days]
        result = {"matching": len(items), "items": items[:a.limit], "risk_rule": inv.METHOD["risk"]}
        if undated:
            result["at_risk_without_prediction"] = undated[:a.limit]
    elif name == "get_reorder_suggestions":
        items = inv.reorder(rows)
        result = {"matching": len(items), "items": items[:a.limit], "method": {k: inv.METHOD[k] for k in ("lead_time", "safety_stock", "order_quantity")}}
    elif name == "get_slow_moving":
        items, too_new = inv.slow_moving(rows, a.window_days, t)
        result = {"matching": len(items), "items": items[:a.limit], "too_new_to_judge": too_new, "rule": inv.METHOD["slow_moving"]}
    elif name == "get_demand_forecast":
        items, totals = inv.forecast(rows, a.trend)
        result = {"totals": totals, "matching": len(items), "items": items[:a.limit],
                  "method": {k: inv.METHOD[k] for k in ("demand", "rate", "trend", "confidence")}}
    else:
        matches = inv.find(rows, a.name, a.window_days, t)
        result = {"query": a.name, "matches": matches,
                  "note": None if matches else "No product on sale with that name (removed products are not analysed)."}
    return {**result, "period": period, "data_notes": notes}, lab, False


@router.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db), user: models.User = Depends(require_inventory_analyst)):
    """Answer a stock or demand question, streamed as Server-Sent Events (same events as /api/ai/ask)."""
    if not ai_configured():  # built-in answers from the same lookups, same permissions (assistant_builtin.py)
        import assistant_builtin
        return assistant_builtin.respond(db, body, {"sub": user.email}, TOPIC)
    assistant = Assistant(topic=TOPIC, system=SYSTEM, tools=TOOL_DEFS, run_tool=run_tool,
                          context=f"My role: {user.role}.", refusal=REFUSAL)
    return stream_answer(db, body, user.id, assistant)


@router.get("/conversations")
def list_conversations(db: Session = Depends(get_db), user: models.User = Depends(require_inventory_analyst)):
    return conversation_list(db, user.id, TOPIC)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_inventory_analyst)):
    return conversation_detail(db, user.id, TOPIC, conversation_id)
