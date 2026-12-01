"""Everyday inventory answers (AI off): real products, quantities, batches and dates, in plain English with small
tables; never API names, field names, codes or raw data; permissions as everywhere else."""
import re
from datetime import timedelta

import pytest

from app.services import inventory_answers as IA
from app import models
from tests.conftest import TODAY
from tests.test_finance_insights import events

TECHNICAL = re.compile(r"(\bapi\b|/api/|\bjson\b|\b[a-z]+_[a-z_]+\b|\b\d{4}-\d{2}-\d{2}\b|anthropic|\.env|\bhttp\b|\b(?:200|201|404|500)\b|\{|\})", re.I)


@pytest.fixture
def store(db, login, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    owner, manager, cashier, acc = login("owner"), login("manager"), login("cashier"), login("accountant")
    made = {}
    # each product in its own unit: answers must show it and never add different units together
    for name, cat, reorder, stock, unit in (("Biscuit", "Bakery", 10, 5, "pack"), ("Cake", "Bakery", 10, 8, "piece"),
                                            ("Chips", "Snacks", 15, 40, "packet"), ("Milk", "Dairy", 5, 0, "litre")):
        p = models.Product(name=name, category=cat, price=20, reorder_level=reorder, unit=unit)
        db.add(p)
        db.commit()
        made[name] = p.id
        owner.post(f"/api/inventory/products/{p.id}/stock", json={"kind": "count", "quantity": stock})
    shelf = lambda pid, q, no, days: owner.post(f"/api/inventory/products/{pid}/batches",
                                                json={"quantity": q, "batch_number": no, **({"expires_on": str(TODAY + timedelta(days=days))} if days is not None else {})})
    assert shelf(made["Biscuit"], 5, "B001", -3).status_code == 201      # expired
    assert shelf(made["Cake"], 3, "C001", 4).status_code == 201          # within 7 days (5 Cake units have no batch)
    assert shelf(made["Chips"], 25, "CH-A", 20).status_code == 201       # within 30 days
    assert shelf(made["Chips"], 15, "CH-B", 90).status_code == 201       # later
    return {"owner": owner, "manager": manager, "cashier": cashier, "acc": acc}


def ask(client, q):
    ev = events(client.post("/api/ai/assistant/ask", json={"question": q, "page": "inventory"}))
    assert ev[-1][0] == "done" and ev[-1][1]["builtin"] is True
    return "".join(d["delta"] for e, d in ev if e == "text")


def nice(days):
    d = TODAY + timedelta(days=days)
    return f"{d.day} {d:%b %Y}"


def test_answers_use_real_records_in_plain_english(store):
    m = store["manager"]
    low = ask(m, "Check low-stock products")
    assert "| Product | Available stock | Reorder level |" in low and "| Biscuit | 5 packs | 10 packs |" in low and "| Milk | 0 litres | 5 litres |" in low
    assert "Chips" not in low and "restocking **Milk** first because it is out of stock" in low
    assert "| Milk | Dairy | 5 litres |" in ask(m, "Which products are out of stock?")
    expired = ask(m, "Show expired products")
    assert "1 product with expired stock: Biscuit" in expired and f"| Biscuit | B001 | {nice(-3)} | 3 days ago | 5 packs |" in expired
    assert "**What this means:**" in expired and "some stock has no expiry date recorded" in expired  # Cake's unbatched units
    soon = ask(m, "Products expiring soon")
    assert f"| Cake | C001 | {nice(4)} | in 4 days | 3 pieces |" in soon and "CH-A" not in soon and "Biscuit" not in soon.split("Please note")[0]
    month = ask(m, "Show products expiring in the next 30 days")
    assert "CH-A" in month and "CH-B" not in month and "C001" in month
    assert "Cake" in ask(m, "Which products have no expiry date recorded?") and "| Cake | 5 pieces | 8 pieces |" in ask(m, "Which products have no expiry date recorded?")
    batches = ask(m, "Show me the batches of Chips")
    assert "**Chips** has 2 batches in stock (40 packets)" in batches and "**Sell first:** batch **CH-A**" in batches
    assert f"The next expiry date for **Chips** is **{nice(20)}**" in ask(m, "What is the expiry date of Chips?")
    assert "**Attention:** batch **B001** has expired" in ask(m, "Show me the batches of Biscuit")
    assert "Milk** has no batches recorded" in ask(m, "Show me the batches of Milk")
    first = ask(m, "Which batch should I sell first?")
    assert "| Chips | CH-A |" in first and "| Cake | C001 |" in first
    stock = ask(m, "View current stock")
    assert "You have **4 products** on sale" in stock and "| Milk | Dairy | 0 litres | Out of stock |" in stock
    summary = ask(m, "Give me an inventory summary")
    for line in ("Total products on sale: **4**", "Low-stock products: **2**", "Out-of-stock products: **1**",
                 "Products with expired stock: **1**", "Products expiring in the next 7 days: **1**", "Restock Milk (out of stock)",
                 "Remove expired stock of Biscuit from sale"):
        assert line in summary, line
    assert "I couldn't find a product called “pizza”" in ask(m, "Show me the batches of Pizza")


def test_no_technical_text_ever_reaches_the_answer(store):
    for q in ("Check low-stock products", "Show expired products", "Products expiring soon", "View current stock",
              "Give me an inventory summary", "Show me the batches of Biscuit", "Which batch should I sell first?",
              "Which products have no expiry date recorded?", "How many expired items do we have?", "What should I restock first?",
              "Show damaged stock this month", "blah blah"):
        text = ask(store["owner"], q)
        found = TECHNICAL.findall(text)
        assert not found, (q, found, text)


def test_roles_follow_existing_permissions(store):
    # Cashiers have the Products page: stock and expiry answers work for them too
    assert "| Biscuit | 5 packs | 10 packs |" in ask(store["cashier"], "Check low-stock products")
    # the Accountant has no Products page: the permission message, nothing else
    assert ask(store["acc"], "Show expired products") == IA.PERMISSION
    assert ask(store["acc"], "Give me an inventory summary") == IA.PERMISSION


def test_inventory_page_welcome_and_buttons(store):
    info = store["manager"].get("/api/ai/assistant/info?page=inventory").json()
    assert info["greeting"].startswith("Hello! I'm your GROZIA Inventory Assistant.")
    assert info["suggestions"] == ["Give me an inventory summary.", "Which products need restocking?", "Which products are expired?",
                                   "Which products are expiring soon?", "Which products have low stock?"]
    for q in info["suggestions"]:  # each button gets a real answer from the records, not the "not sure" fallback
        assert not ask(store["manager"], q).startswith("I'm not sure")
    assert not store["acc"].get("/api/ai/assistant/info?page=inventory").json()["greeting"].startswith("Hello! I'm your GROZIA Inventory")


def test_how_many_never_adds_different_units(store):
    text = ask(store["manager"], "How many expired items do we have?")
    assert "Products with stock that have passed their expiry date: **Biscuit** (5 packs)." in text
    assert "units" not in text.split("|")[0]
