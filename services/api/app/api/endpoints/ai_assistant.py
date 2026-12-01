"""HTTP routes for ai assistant; the logic they call lives in app.services.ai_assistant."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app import models
from app.db.session import get_db
from app.services import ai
from app.services import finance_insights as fin
from app.services.ai import (
    MODEL,
    NEW_CHAT_TITLE,
    Assistant,
    conversation_detail,
    conversation_list,
    owned_conversation,
    stream_answer,
)
from app.services.ai_assistant import (
    AREA_LABEL,
    GREETING_NAME,
    REFUSAL,
    SYSTEM,
    TOPIC,
    Access,
    AssistantAskIn,
    ConversationIn,
    PageKey,
    areas_of,
    assistant_user,
    context_text,
    run_tool,
    suggestions,
    tool_defs,
    validate_answer,
)
from app.utils.pagination import PageParams, page_params

router = APIRouter(prefix="/api/ai/assistant")


@router.post("/ask")
def ask(body: AssistantAskIn, db: Session = Depends(get_db), acc: Access = Depends(assistant_user)):
    """Answer a question about any GROZIA module the user may access, streamed as Server-Sent Events:
    conversation -> status (one per lookup) -> text (chunks) -> done | error. Earlier turns are sent along.
    Without an AI key the question is answered by GROZIA's built-in rules from the same lookups (assistant_builtin.py)."""
    if not ai.ai_usable():
        from app.services import assistant_builtin
        return assistant_builtin.respond(db, body, {"sub": acc.email}, TOPIC)
    return stream_answer(db, body, acc.user_id, Assistant(
        topic=TOPIC, system=SYSTEM, tools=tool_defs(acc),
        run_tool=lambda db_, name, raw: run_tool(db_, acc, name, raw),
        context=context_text(acc, body.page), refusal=REFUSAL, validate=validate_answer))


@router.get("/info")
def info(page: PageKey | None = Query(default=None), acc: Access = Depends(assistant_user)):
    """What the chat needs to start: whether AI is set up, the greeting, what this user can ask about and suggestions
    for the current page."""
    allowed, _ = areas_of(acc)
    topics = [GREETING_NAME[k] for k in allowed if k in GREETING_NAME]
    greeting = ("Hello! I'm GROZIA AI Assistant. I can answer questions about "
                + (", ".join(topics[:-1]) + " and " + topics[-1] if len(topics) > 1 else topics[0])
                + " using your supermarket's own records. What would you like to know?")
    if page == "inventory" and acc.products:
        greeting = ("Hello! I'm your GROZIA Inventory Assistant.\n\nI can help you understand your store's stock, check product "
                    "expiry dates, identify low-stock products, and review batches.\n\nWhat would you like to know about your inventory?")
    return {"configured": ai.ai_usable(), "ai_status": ai.status_payload(), "setup_problem": ai.config_problem(), "model": MODEL, "role": acc.role, "greeting": greeting,
            "areas": [{"key": k, "label": AREA_LABEL[k]} for k in allowed], "suggestions": suggestions(acc, page),
            "calendar": fin.named_periods()}


@router.get("/conversations")
def list_conversations(limit: int = Query(default=50, ge=1, le=100), p: PageParams | None = Depends(page_params),
                       db: Session = Depends(get_db), acc: Access = Depends(assistant_user)):
    return conversation_list(db, acc.user_id, TOPIC, limit, p)


@router.post("/conversations", status_code=201)
def create_conversation(db: Session = Depends(get_db), acc: Access = Depends(assistant_user)):
    """Open an empty chat ("New chat"), named after its first question. An existing empty chat is reused."""
    C, M = models.AIConversation, models.AIMessage
    empty = (db.query(C).filter(C.user_id == acc.user_id, C.topic == TOPIC, C.title == NEW_CHAT_TITLE,
                                ~db.query(M.id).filter(M.conversation_id == C.id).exists()).first())
    conv = empty or C(user_id=acc.user_id, topic=TOPIC, title=NEW_CHAT_TITLE)
    if empty is None:
        db.add(conv)
    conv.updated_at = models.utcnow()
    db.commit()
    return {"id": conv.id, "title": conv.title, "updated_at": conv.updated_at.isoformat(), "messages": 0}


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db), acc: Access = Depends(assistant_user)):
    return conversation_detail(db, acc.user_id, TOPIC, conversation_id)


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, body: ConversationIn, db: Session = Depends(get_db),
                        acc: Access = Depends(assistant_user)):
    conv = owned_conversation(db, acc.user_id, TOPIC, conversation_id)
    conv.title = body.title
    db.commit()
    return {"id": conv.id, "title": conv.title}


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: int, db: Session = Depends(get_db), acc: Access = Depends(assistant_user)):
    """Delete the chat and its messages (only the user's own). Business records are not affected."""
    conv = owned_conversation(db, acc.user_id, TOPIC, conversation_id)
    db.query(models.AIMessage).filter(models.AIMessage.conversation_id == conv.id).delete(synchronize_session=False)
    db.delete(conv)
    db.commit()


@router.delete("/conversations/{conversation_id}/messages", status_code=204)
def clear_conversation(conversation_id: int, db: Session = Depends(get_db), acc: Access = Depends(assistant_user)):
    """Clear the messages but keep the chat (it starts over, so earlier context is forgotten)."""
    conv = owned_conversation(db, acc.user_id, TOPIC, conversation_id)
    db.query(models.AIMessage).filter(models.AIMessage.conversation_id == conv.id).delete(synchronize_session=False)
    conv.title, conv.updated_at = NEW_CHAT_TITLE, models.utcnow()
    db.commit()
