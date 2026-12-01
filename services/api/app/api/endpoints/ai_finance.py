"""HTTP routes for ai finance; the logic they call lives in app.services.ai_finance."""

import json
from datetime import date

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app import models
from app.db.session import get_db
from app.services import finance_insights as fin
from app.services.ai import (
    MODEL,
    NEW_CHAT_TITLE,
    AskIn,
    Assistant,
    ai_status,
    ai_usable,
    conversation_detail,
    conversation_list,
    fingerprint,
    owned_conversation,
    serialize_report,
    stream_answer,
    structured_analysis,
)
from app.services.ai_finance import (
    ANALYSIS_SCHEMA,
    ANALYSIS_SYSTEM,
    ASK_SYSTEM,
    GREETING,
    KIND,
    REFUSAL,
    TOPIC,
    ConversationIn,
    FinanceAnalysis,
    RangeIn,
    calendar_text,
    can_see_stock,
    finance_user,
    latest,
    range_or_month,
    run_tool,
    tool_defs,
    with_evidence,
)
from app.utils.pagination import PageParams, page_params

router = APIRouter(prefix="/api/ai/finance")


@router.get("/insights")
def get_insights(date_from: date | None = None, date_to: date | None = None, db: Session = Depends(get_db),
                 _u: models.User = Depends(finance_user)):
    """All figures for the range (always calculated fresh) and the latest AI analysis written for exactly this range."""
    rng = range_or_month(date_from, date_to)
    snap = fin.snapshot(db, rng.date_from, rng.date_to)
    report = latest(db, rng)
    return {"figures": snap, "analysis": serialize_report(report, fingerprint(snap)) if report else None,
            "ai": {"configured": ai_usable(), "model": MODEL, "status": ai_status()}}


@router.post("/insights/generate")
async def generate(body: RangeIn, db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    """Write (or reuse) the AI analysis and recommendations for a range. Unchanged figures reuse the stored analysis."""
    R = models.AIInsightReport

    def prepare():
        snap = fin.snapshot(db, body.date_from, body.date_to)
        fp = fingerprint(snap)
        same = (db.query(R).filter(R.period == KIND, R.date_from == body.date_from, R.date_to == body.date_to,
                                   R.data_fingerprint == fp).order_by(R.created_at.desc()).first())
        return snap, fp, (serialize_report(same, fp) if same else None)

    snap, fp, same = await run_in_threadpool(prepare)
    if same:
        return {"analysis": same, "reused": True}
    content, response = await structured_analysis(
        ANALYSIS_SYSTEM, ANALYSIS_SCHEMA, FinanceAnalysis,
        "Financial figures for the analysis (JSON, calculated by GROZIA):\n" + json.dumps(snap, ensure_ascii=False, default=str))

    def store() -> dict:
        report = R(period=KIND, date_from=body.date_from, date_to=body.date_to, include_profit=True, data_fingerprint=fp,
                   content=with_evidence(content, snap), model=response.model, input_tokens=response.usage.input_tokens,
                   output_tokens=response.usage.output_tokens, created_by=user.id)
        db.add(report)
        db.add(models.AuditLog(user_email=user.email, action="AI_FINANCE_INSIGHTS", details=f"{body.date_from}..{body.date_to}"))
        db.commit()
        return serialize_report(report, fp)

    return {"analysis": await run_in_threadpool(store), "reused": False}


@router.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    """Answer a financial question, streamed as Server-Sent Events: conversation -> status (one per data lookup) ->
    text (chunks) -> done | error. The conversation's earlier turns are sent along, so follow-ups keep their context."""
    if not ai_usable():  # built-in answers from the same lookups, same permissions (assistant_builtin.py)
        from app.services import assistant_builtin
        return assistant_builtin.respond(db, body, {"sub": user.email}, TOPIC)
    stock = can_see_stock(db, user)
    return stream_answer(db, body, user.id, Assistant(
        topic=TOPIC, system=ASK_SYSTEM, tools=tool_defs(stock),
        run_tool=lambda db_, name, raw: run_tool(db_, name, raw, stock),
        context=f"My role: {user.role}. Stock figures available to me: {'yes' if stock else 'no'}. {calendar_text()}",
        refusal=REFUSAL))


@router.get("/chat-info")
def chat_info(db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    """What the chat screen needs to start: whether AI is set up, the greeting and the calendar it uses."""
    return {"configured": ai_usable(), "model": MODEL, "greeting": GREETING, "calendar": fin.named_periods(),
            "stock_access": can_see_stock(db, user)}


@router.get("/conversations")
def list_conversations(limit: int = Query(default=50, ge=1, le=100), p: PageParams | None = Depends(page_params),
                       db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    return conversation_list(db, user.id, TOPIC, limit, p)


@router.post("/conversations", status_code=201)
def create_conversation(db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    """Open an empty chat ("New chat"); it is named after its first question. An existing empty chat is reused."""
    C, M = models.AIConversation, models.AIMessage
    empty = (db.query(C).filter(C.user_id == user.id, C.topic == TOPIC, C.title == NEW_CHAT_TITLE,
                                ~db.query(M.id).filter(M.conversation_id == C.id).exists()).first())
    conv = empty or C(user_id=user.id, topic=TOPIC, title=NEW_CHAT_TITLE)
    if empty is None:
        db.add(conv)
    conv.updated_at = models.utcnow()
    db.commit()
    return {"id": conv.id, "title": conv.title, "updated_at": conv.updated_at.isoformat(), "messages": 0}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    return conversation_detail(db, user.id, TOPIC, conversation_id)


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, body: ConversationIn, db: Session = Depends(get_db),
                        user: models.User = Depends(finance_user)):
    conv = owned_conversation(db, user.id, TOPIC, conversation_id)
    conv.title = " ".join(body.title.split())
    db.commit()
    return {"id": conv.id, "title": conv.title}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    """Delete the chat and its messages (only the user's own). Financial records are not affected."""
    conv = owned_conversation(db, user.id, TOPIC, conversation_id)
    db.query(models.AIMessage).filter(models.AIMessage.conversation_id == conv.id).delete(synchronize_session=False)
    db.delete(conv)
    db.commit()


@router.delete("/conversations/{conversation_id}/messages", status_code=204)
def clear_conversation(conversation_id: int, db: Session = Depends(get_db), user: models.User = Depends(finance_user)):
    """Clear the messages but keep the chat (it starts over, so earlier context is forgotten)."""
    conv = owned_conversation(db, user.id, TOPIC, conversation_id)
    db.query(models.AIMessage).filter(models.AIMessage.conversation_id == conv.id).delete(synchronize_session=False)
    conv.title, conv.updated_at = NEW_CHAT_TITLE, models.utcnow()
    db.commit()
