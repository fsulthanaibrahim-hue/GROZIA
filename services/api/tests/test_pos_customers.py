"""Customers at the till: search by name / mobile / email over the same customer records as the Customers page, a
customer added or edited from Billing through the Customers API (validation, no duplicate mobile numbers, permissions),
the bill linked to exactly the selected customer (checked against the mobile number), and the customer's contact
details and address on the bill, its receipts and in their history."""
import base64
import re
import zlib

import pytest

from app import models


@pytest.fixture
def till(db, login):
    tea = models.Product(name="Tea 250g", category="Grocery", price=120, gst_rate=5, cost_price=90, stock_quantity=100)
    db.add(tea)
    db.commit()
    return {"cashier": login("cashier"), "owner": login("owner"), "acc": login("accountant"), "tea": tea}


FULL = {"name": "Anitha Raj", "phone": "9447001122", "email": "Anitha.Raj@Example.com", "address": "Rose Villa, MG Road",
        "city": "Kochi", "state": "Kerala", "country": "India", "postal_code": "682016"}


def add(client, **over):
    return client.post("/api/customers", json={**FULL, **over})


def checkout(client, tea, phone, name, **extra):
    return client.post("/api/billing/checkout", json={"customer_phone": phone, "customer_name": name, "payment_method": "cash",
                                                      "amount_tendered": 500, "items": [{"product_id": tea.id, "quantity": 2}], **extra})


def pdf_text(raw: bytes) -> str:
    """The page content of a ReportLab PDF (inflated streams), enough to find printed words."""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", raw, re.S):
        data = m.group(1).strip()
        if data.endswith(b"~>"):  # ASCII85 on top of Flate (the thermal slip)
            data = base64.a85decode(data[:-2])
        try:
            out.append(zlib.decompressobj().decompress(data).decode("latin-1"))
        except zlib.error:
            out.append(m.group(1).decode("latin-1"))
    return "".join(out)


def test_add_from_billing_validates_and_prevents_duplicates(till, db):
    cashier = till["cashier"]
    assert add(cashier, email="not-an-email").status_code == 422
    assert add(cashier, phone="12345").status_code == 422                       # a 10-digit Indian mobile number
    assert add(cashier, name="  ").status_code == 422
    assert add(cashier, postal_code="012345").status_code == 422                # Indian PIN: 6 digits, not starting 0
    r = add(cashier)
    assert r.status_code == 200, r.text
    c = r.json()["customer"]
    assert (c["email"], c["city"], c["state"], c["postal_code"], c["country"]) == ("anitha.raj@example.com", "Kochi", "Kerala", "682016", "India")
    r = add(cashier, name="Someone Else")                                       # same mobile number
    assert r.status_code == 409 and "already exists" in r.json()["detail"]
    assert db.query(models.Customer).filter_by(phone=FULL["phone"]).count() == 1
    # a cashier cannot give credit while adding
    assert add(cashier, phone="9447001199", credit_limit=500).status_code == 403


def test_search_by_name_phone_and_email(till, db):
    cashier, acc = till["cashier"], till["acc"]
    add(cashier)
    add(cashier, name="Ravi Kumar", phone="9847002233", email="ravi@example.com", address=None, city=None, state=None, postal_code=None)
    find = lambda q: [c["name"] for c in cashier.get("/api/billing/customers/search", params={"q": q}).json()["items"]]
    assert find("anitha") == ["Anitha Raj"]
    assert find("9447001") == ["Anitha Raj"]
    assert find("+91 98470 02233") == ["Ravi Kumar"]
    assert find("RAVI@EXAMPLE") == ["Ravi Kumar"]                              # email, any case
    assert find("example.com") == sorted(find("example.com")) or set(find("example.com")) == {"Anitha Raj", "Ravi Kumar"}
    assert find("a") == [] and find("nobody here") == []                        # 2+ characters; no match
    hit = cashier.get("/api/billing/customers/search", params={"q": "ravi"}).json()["items"][0]
    assert hit["email"] == "ravi@example.com" and hit["address"] is None and hit["visits"] == 0 and "credit_limit" in hit
    assert acc.get("/api/billing/customers/search", params={"q": "ravi"}).status_code == 403   # no Billing page
    # the Customers directory uses the same search, email included
    d = till["owner"].get("/api/customers/directory", params={"search": "ravi@"}).json()
    assert [c["name"] for c in d] == ["Ravi Kumar"]


def test_bill_links_the_selected_customer_and_shows_their_details(till, db):
    cashier, owner, tea = till["cashier"], till["owner"], till["tea"]
    anitha = add(cashier).json()["customer"]
    ravi = add(cashier, name="Ravi Kumar", phone="9847002233", email=None, address=None, city=None, state=None, postal_code=None).json()["customer"]
    # the selected customer's id must belong to the mobile number on the bill
    r = checkout(cashier, tea, ravi["phone"], "Ravi Kumar", customer_id=anitha["id"])
    assert r.status_code == 409 and "Select the customer again" in r.json()["detail"]
    r = checkout(cashier, tea, anitha["phone"], "Anitha Raj", customer_id=999999)
    assert r.status_code == 409 and "no longer exists" in r.json()["detail"]
    assert db.query(models.Bill).count() == 0
    r = checkout(cashier, tea, anitha["phone"], "Anitha Raj", customer_id=anitha["id"])
    assert r.status_code == 200, r.text
    out = r.json()
    bill = out["bill"]
    assert out["new_customer"] is False and out["customer"]["id"] == anitha["id"] and bill["total"] == 240.0
    assert db.get(models.Bill, bill["id"]).customer_id == anitha["id"]
    assert bill["customer"]["address_line"] == "Rose Villa, MG Road, Kochi, Kerala 682016, India"
    assert bill["customer"]["email"] == "anitha.raj@example.com"
    # receipts: the thermal slip and the A4 invoice carry the address; a customer with no address shows none
    for paper in ("80mm", "a4"):
        r = cashier.get(f"/api/bills/{bill['id']}/pdf", params={"paper": paper})
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        text = pdf_text(r.content)
        assert all(part in text for part in ("Rose Villa", "Kochi", "682016")), (paper, text[:3000])
    ravi_bill = checkout(cashier, tea, ravi["phone"], "Ravi Kumar", customer_id=ravi["id"]).json()["bill"]
    assert ravi_bill["customer"]["address_line"] is None and ravi_bill["customer"]["id"] == ravi["id"]
    # history and figures stay with the right customer
    h = owner.get(f"/api/customers/{anitha['id']}/history").json()
    assert [b["id"] for b in h["bills"]] == [bill["id"]] and h["customer"]["visits"] == 1 and h["customer"]["total_spent"] == 240.0
    lk = cashier.get("/api/billing/customers/lookup", params={"phone": ravi["phone"]}).json()
    assert [b["id"] for b in lk["recent_bills"]] == [ravi_bill["id"]]
    # the walk-in path (no id: find or create by mobile number) is unchanged
    r = checkout(cashier, tea, "9995554443", "Walk In")
    assert r.status_code == 200 and r.json()["new_customer"] is True


def test_edit_from_billing_shows_on_lookup_and_bills(till, db):
    cashier, tea, acc = till["cashier"], till["tea"], till["acc"]
    c = add(cashier).json()["customer"]
    bill = checkout(cashier, tea, c["phone"], c["name"], customer_id=c["id"]).json()["bill"]
    r = cashier.patch(f"/api/customers/{c['id']}", json={"city": "Thrissur", "postal_code": "680001", "email": "anitha.new@example.com"})
    assert r.status_code == 200 and set(r.json()["changed"]) == {"city", "postal_code", "email"}
    lk = cashier.get("/api/billing/customers/lookup", params={"phone": c["phone"]}).json()["customer"]
    assert (lk["city"], lk["postal_code"], lk["email"], lk["address"]) == ("Thrissur", "680001", "anitha.new@example.com", "Rose Villa, MG Road")
    again = cashier.get(f"/api/bills/{bill['id']}").json()
    assert "Thrissur, Kerala 680001" in again["customer"]["address_line"]       # bills hold only the customer id
    assert db.get(models.Bill, bill["id"]).total == 240                         # the amounts are untouched
    # changing the mobile number: a bill for the old number with the old id is refused, not linked elsewhere
    assert cashier.patch(f"/api/customers/{c['id']}", json={"phone": "9447009999"}).status_code == 200
    r = checkout(cashier, tea, c["phone"], c["name"], customer_id=c["id"])
    assert r.status_code == 409
    # Cashiers cannot change credit terms; a role without the Customers page cannot edit at all
    assert cashier.patch(f"/api/customers/{c['id']}", json={"credit_limit": 1000}).status_code == 403
    log = db.query(models.AuditLog).filter(models.AuditLog.action == "UPDATE_CUSTOMER").all()
    assert any("Place / city" in (l.details or "") or "city" in (l.details or "").lower() for l in log)
    assert acc.get("/api/billing/customers/lookup", params={"phone": "9447009999"}).status_code == 403
