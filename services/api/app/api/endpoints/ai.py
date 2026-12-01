"""HTTP routes for ai; the logic they call lives in app.services.ai."""

import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.services import insights_data as data
from app.services.ai import (
    ASK_SYSTEM,
    CONFIGURED,
    INSIGHTS_SCHEMA,
    INSIGHTS_SYSTEM,
    MODEL,
    STAFF_TEXT,
    AskIn,
    Assistant,
    GenerateIn,
    InsightContent,
    Scope,
    ai_scope,
    ai_status,
    ai_usable,
    conversation_detail,
    conversation_list,
    fingerprint,
    latest_report,
    run_tool,
    serialize_report,
    status_payload,
    stream_answer,
    structured_analysis,
    tool_defs,
    verify_connection,
)
from app.utils.pagination import PageParams, page_params

router = APIRouter(prefix="/api/ai")


@router.get("/status")
async def get_ai_status(verify: bool = False, db: Session = Depends(get_db), user: dict = Depends(get_current_user)):
    """The one AI status every screen shows. An unverified key is checked with Anthropic (Models API, no tokens);
    results are reused for a while. verify=true checks now (Owner only; others get the latest result)."""
    def who():
        u = db.query(models.User).filter(models.User.email == user["sub"]).first()
        if u is None:
            raise HTTPException(status_code=401, detail="User no longer exists")
        pages = {p for (p,) in db.query(models.UserPage.page).filter(models.UserPage.user_id == u.id).all()}
        return u.role, u.role == "Owner" or "accounts" in pages
    role, profit = await run_in_threadpool(who)
    if ai_status() == CONFIGURED or verify:
        await verify_connection(force=verify and role == "Owner")
    payload = status_payload()
    if role != "Owner":  # setup details (key names, files, provider messages) are for the Owner in Settings only
        payload |= {"message": STAFF_TEXT[payload["status"]], "detail": None, "admin_help": None}
    return {**payload, "configured": ai_usable(), "profit_access": profit}


@router.get("/insights")
def get_insights(period: str = Query(default="week", pattern="^(today|week|month|last_30_days)$"),
                 db: Session = Depends(get_db), scope: Scope = Depends(ai_scope)):
    """The calculated figures for the period (always), plus the latest AI analysis written for this period and access level."""
    snap = data.snapshot(db, period, scope.profit)
    fp = fingerprint(snap)
    report = latest_report(db, snap, scope.profit)
    return {"figures": snap, "analysis": serialize_report(report, fp) if report else None,
            "ai": {"configured": ai_usable(), "model": MODEL, "status": ai_status()}}


@router.post("/insights/generate")
async def generate_insights(body: GenerateIn, db: Session = Depends(get_db), scope: Scope = Depends(ai_scope)):
    """Write (or reuse) the AI analysis of the current figures. Unchanged figures reuse the stored analysis - no new AI call.
    Database work runs in the thread pool so the server keeps answering other requests meanwhile."""
    R = models.AIInsightReport

    def prepare():
        snap = data.snapshot(db, body.period, scope.profit)
        fp = fingerprint(snap)
        same = (db.query(R).filter(R.period == body.period, R.include_profit.is_(scope.profit), R.data_fingerprint == fp)
                .order_by(R.created_at.desc()).first())
        return snap, fp, (serialize_report(same, fp) if same else None)

    snap, fp, same = await run_in_threadpool(prepare)
    if same:
        return {"analysis": same, "reused": True}
    content, response = await structured_analysis(INSIGHTS_SYSTEM, INSIGHTS_SCHEMA, InsightContent,
                                                  "Figures for the analysis (JSON, calculated by GROZIA):\n"
                                                  + json.dumps(snap, ensure_ascii=False, default=str))
    if not scope.profit:
        content.profit_insights = []
    period = snap["period"]

    def store() -> dict:
        report = R(period=body.period, date_from=date.fromisoformat(period["date_from"]), date_to=date.fromisoformat(period["date_to"]),
                   include_profit=scope.profit, data_fingerprint=fp, content=content.model_dump(), model=response.model,
                   input_tokens=response.usage.input_tokens, output_tokens=response.usage.output_tokens, created_by=scope.user_id)
        db.add(report)
        db.add(models.AuditLog(user_email=scope.email, action="AI_INSIGHTS", details=f"{body.period} {period['date_from']}..{period['date_to']}"))
        db.commit()
        return serialize_report(report, fp)

    return {"analysis": await run_in_threadpool(store), "reused": False}


@router.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db), scope: Scope = Depends(ai_scope)):
    """Answer a question about the shop's business, streamed as Server-Sent Events:
    conversation -> status (one per data lookup) -> text (chunks) -> done | error.
    Without an AI key the question is answered by GROZIA's built-in rules (assistant_builtin.py), same permissions."""
    if not ai_usable():
        from app.services import assistant_builtin
        return assistant_builtin.respond(db, body, {"sub": scope.email}, "business")
    assistant = Assistant(
        topic="business", system=ASK_SYSTEM, tools=tool_defs(scope),
        run_tool=lambda db_, name, raw: run_tool(db_, scope, name, raw),
        context=(f"My role: {scope.role}. "
                 f"My access includes profit, cost and expense figures: {'yes' if scope.profit else 'no'}."),
        refusal="I can't help with that request. I can answer questions about GROZIA's sales, products, profit and expenses.")
    return stream_answer(db, body, scope.user_id, assistant)


@router.get("/conversations")
def list_conversations(p: PageParams | None = Depends(page_params), db: Session = Depends(get_db), scope: Scope = Depends(ai_scope)):
    return conversation_list(db, scope.user_id, "business", p=p)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db), scope: Scope = Depends(ai_scope)):
    return conversation_detail(db, scope.user_id, "business", conversation_id)
