"""HTTP routes for ai inventory; the logic they call lives in app.services.ai_inventory."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app import models
from app.db.session import get_db
from app.services.ai import AskIn, Assistant, ai_usable, conversation_detail, conversation_list, stream_answer
from app.services.ai_inventory import REFUSAL, SYSTEM, TOOL_DEFS, TOPIC, run_tool
from app.services.inventory_insights import require_inventory_analyst
from app.utils.pagination import PageParams, page_params

router = APIRouter(prefix="/api/ai/inventory")


@router.post("/ask")
def ask(body: AskIn, db: Session = Depends(get_db), user: models.User = Depends(require_inventory_analyst)):
    """Answer a stock or demand question, streamed as Server-Sent Events (same events as /api/ai/ask)."""
    if not ai_usable():  # built-in answers from the same lookups, same permissions (assistant_builtin.py)
        from app.services import assistant_builtin
        return assistant_builtin.respond(db, body, {"sub": user.email}, TOPIC)
    assistant = Assistant(topic=TOPIC, system=SYSTEM, tools=TOOL_DEFS, run_tool=run_tool,
                          context=f"My role: {user.role}.", refusal=REFUSAL)
    return stream_answer(db, body, user.id, assistant)


@router.get("/conversations")
def list_conversations(p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                       user: models.User = Depends(require_inventory_analyst)):
    return conversation_list(db, user.id, TOPIC, p=p)


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: Session = Depends(get_db), user: models.User = Depends(require_inventory_analyst)):
    return conversation_detail(db, user.id, TOPIC, conversation_id)
