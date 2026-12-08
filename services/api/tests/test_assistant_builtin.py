"""Built-in chat answers when no AI key is configured: same lookups and permissions as the AI, figures equal to the
modules' own calculations, follow-ups, honest fallbacks, clear labelling, and Claude taking over once a key is set."""
import pytest

from app.services import assistant_builtin as B
from app.services import finance_insights as fin
from app.services import insights_data as data
from app import models
from tests import fake_claude as fc
from tests.conftest import TODAY
from tests.test_finance_insights import events


@pytest.fixture
def no_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)


def ask(client, question, conversation_id=None, path="/api/ai/assistant/ask"):
    ev = events(client.post(path, json={"question": question, "conversation_id": conversation_id}))
    text = "".join(d["delta"] for e, d in ev if e == "text")
    return ev, text


def test_greeting_and_capabilities_follow_each_role(books, no_key, login):
    _, owner = ask(books["owner"], "Hi")
    assert owner.startswith("Hello! I'm GROZIA AI Assistant") and "profit and expenses" in owner and "staff accounts" in owner
    _, cashier = ask(books["cashier"], "hello!")
    assert "products" in cashier and "profit" not in cashier.split("(Answered")[0] and "sales" not in cashier.split("For example")[0]
    _, can = ask(login("manager"), "What can you do?")
    assert "Inventory analysis" in can and "Accounts:" not in can and "ANTHROPIC" not in can


def test_business_figures_equal_the_modules(books, no_key, db, login):
    ev, summary = ask(books["owner"], "Give me today's business summary.")
    s = data.summary(db, TODAY, TODAY, True)
    assert ev[-1][1]["builtin"] is True and ev[-1][1]["data_used"] == ["Preparing the business overview for today"]
    assert f"Sales: {B.inr(s['gross_sales'])} from {s['transactions']} bill(s)" in summary and f"Net profit: {B.inr(s['net_profit'])}" in summary
    _, sales = ask(books["owner"], "What are today's total sales?")
    assert sales.startswith(f"Sales for {TODAY:%d %b %Y}: {B.inr(709)} from 2 bill(s)")
    _, profit = ask(books["acc"], "How much profit did we make this month?")
    month = fin.overview(db, TODAY.replace(day=1), TODAY)["current"]
    assert f"Net profit: {B.inr(month['net_profit'])}" in profit and f"Operating expenses: {B.inr(month['operating_expenses'])}" in profit
    assert "no purchase cost" in profit  # Bread has no cost: the answer says profit is overstated
    _, denied = ask(login("manager"), "How much profit did we make this month?")
    assert denied == "You don't have permission to access this information. Please contact your administrator if you need access."


def test_stock_follow_ups_and_fallbacks(books, no_key, db):
    owner = books["owner"]
    milk = db.query(models.Product).filter_by(name="Milk 1L").one()
    assert owner.post(f"/api/inventory/products/{milk.id}/stock", json={"kind": "count", "quantity": 2}).status_code == 200
    ev, low = ask(owner, "Which products are low in stock?")
    conv = ev[0][1]["id"]
    assert "| Milk 1L | 2 pieces | 10 pieces |" in low and "restocking **Milk 1L** first" in low
    _, about = ask(owner, "What about Rice?", conv)
    assert "Rice 5kg (Grocery): stock not recorded (never counted)" in about  # missing stock is never shown as 0
    _, sold = ask(owner, "How many were sold this month?", conv)  # follow-up: the product discussed last
    assert sold.startswith("Units sold, ") and "Rice 5kg: 1 sold, 0 returned, 1 net" in sold
    _, joke = ask(owner, "Tell me a joke", conv)
    assert joke.startswith("I'm here for your shop's business information") and "Rice" not in joke
    _, unknown = ask(owner, "What about Pizza?", conv)
    assert "couldn't find that product" in unknown
    _, odd = ask(owner, "xyz qwerty", conv)
    # the fallback says plainly that full AI chat is off (no key) and then lists questions it can answer
    assert odd.startswith("I'm not sure I understood that. Full AI conversation is off until an AI key is configured")
    assert "I can answer questions like these:\n- " in odd
    stored = db.query(models.AIMessage).filter_by(conversation_id=conv, role="assistant").all()
    assert len(stored) == 6 and {m.model for m in stored} == {"grozia-builtin"} and not any(".env" in m.content for m in stored)


def test_every_chat_endpoint_answers_without_a_key(books, no_key, login):
    for client, path in ((books["owner"], "/api/ai/ask"), (books["acc"], "/api/ai/finance/ask"),
                         (login("manager"), "/api/ai/inventory/ask"), (books["cashier"], "/api/ai/assistant/ask")):
        ev, text = ask(client, "Give me today's business summary.", path=path)
        assert ev[-1][0] == "done" and ev[-1][1]["builtin"] is True and text.startswith("Business summary for"), path
    # the Accountant has no Inventory page: the built-in answer refuses stock analysis just like the AI path
    _, text = ask(books["acc"], "Which products should we reorder?", path="/api/ai/finance/ask")
    assert text.startswith("You don't have permission")


def test_claude_takes_over_when_a_key_is_set(books, claude):
    install, rec = claude
    install(lambda body, n: fc.respond([fc.text("Hello from Claude.")], stream=True))
    ev, text = ask(books["owner"], "Hi")
    assert text == "Hello from Claude." and "builtin" not in ev[-1][1] and len(rec.requests) == 1


def test_saved_history_marks_built_in_answers(books, no_key):
    """The Accounts assistant labels answers made without AI, also after reopening the conversation."""
    ev, _ = ask(books["acc"], "What is my net profit this month?", path="/api/ai/finance/ask")
    conv_id = next(d["id"] for e, d in ev if e == "conversation")
    msgs = books["acc"].get(f"/api/ai/finance/conversations/{conv_id}").json()["messages"]
    assert [m["builtin"] for m in msgs] == [False, True]
