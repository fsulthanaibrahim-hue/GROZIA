"""Accountant module additions: refunds and cancelled returns in P&L and reports, report totals equal the records,
UPI/card expenses kept out of physical cash, expense filters, date ranges, bill filters, permissions, and the
schema-mismatch guard behind the reported 500 on POST /api/returns/{id}/approve.

Uses the bill scenario of tests/test_accounts.py (cash 659.00, UPI 90.00, card 62.50; rent 1000 by bank, tea 100 cash)."""
from datetime import timedelta

import pytest
from sqlalchemy.exc import ProgrammingError

from app import models
from tests import test_accounts as TA

shop = TA.shop
TODAY, YESTERDAY = TA.TODAY, TA.YESTERDAY


def lines(w, bill):
    return w["cashier"].get(f"/api/returns/bills/{bill['id']}").json()["lines"]


def ret(w, bill, name, qty=1):
    line = next(l for l in lines(w, bill) if l["name"] == name)
    r = w["cashier"].post("/api/returns", json={"bill_id": bill["id"], "bill_item_id": line["bill_item_id"], "quantity": qty,
                                                "reason": "damaged", "item_condition": "resellable"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture
def returns(shop, login):
    """One completed cash refund (1 Milk from the cash bill: Rs.59.11) and one cancelled return (Bread, UPI bill)."""
    mgr = login("manager")
    b1, b2, _ = shop["bills"]
    done = ret(shop, b1, "Milk 1L")
    assert mgr.post(f"/api/returns/{done}/approve", json={}).status_code == 200
    assert shop["cashier"].post(f"/api/returns/{done}/complete", json={"refund_method": "cash"}).status_code == 200
    gone = ret(shop, b2, "Bread")
    assert shop["cashier"].post(f"/api/returns/{gone}/cancel", json={"reason": "Customer changed their mind"}).status_code == 200
    return {**shop, "mgr": mgr, "done": done, "gone": gone}


def test_refunds_count_once_and_cancelled_returns_never(returns):
    acc = returns["acc"]
    t = acc.get("/api/accounts/pnl").json()["totals"]
    assert (t["refunds"], t["refund_count"], t["cash_refunds"]) == (59.11, 1, 59.11)
    assert t["gross_sales"] == 811.5 and t["transactions"] == 3          # the bills themselves are unchanged
    s = acc.get("/api/accounts/sales").json()["summary"]
    assert (s["refunds"], s["refund_count"]) == (59.11, 1)
    r = acc.get("/api/accounts/reports?period=daily").json()["returns"]
    assert [x["number"] for x in r["refunds"]] == [f"RR-{returns['done']:06d}"] and r["refund_total"] == 59.11
    assert r["refunds"][0]["method"] == "cash" and r["refunds"][0]["amount"] == 59.11
    assert [x["number"] for x in r["cancelled"]] == [f"RR-{returns['gone']:06d}"]
    assert r["cancelled"][0]["reason"] == "Customer changed their mind" and r["pending_now"] == 0


def test_report_totals_equal_the_individual_records(returns):
    acc = returns["acc"]
    rep = acc.get("/api/accounts/reports?period=daily").json()
    bills = acc.get(f"/api/accounts/sales?date_from={TODAY}&date_to={TODAY}").json()["transactions"]
    assert rep["summary"]["gross_sales"] == round(sum(b["total"] for b in bills), 2)
    for m in ("cash", "upi", "card"):
        listed = round(sum(b["total"] for b in bills if b["payment_method"] == m), 2)
        assert next(p for p in rep["payment_methods"] if p["method"].lower() == m)["amount"] == listed
    expenses = acc.get(f"/api/accounts/expenses?date_from={TODAY}&date_to={TODAY}").json()
    assert rep["summary"]["operating_expenses"] == sum(e["amount"] for e in expenses)
    assert rep["summary"]["refunds"] == sum(x["amount"] for x in rep["returns"]["refunds"])
    s = rep["summary"]  # the P&L arithmetic holds exactly
    assert round(s["gross_sales"] - s["refunds"] - s["gst_collected"], 2) == s["net_revenue"]
    assert round(s["net_revenue"] - s["cogs"], 2) == s["gross_profit"]
    assert round(s["gross_profit"] - s["operating_expenses"], 2) == s["net_profit"]
    for fmt in ("pdf", "xlsx"):  # exports include the refunds section without failing
        assert acc.get(f"/api/accounts/reports/export?format={fmt}&period=daily").status_code == 200


def test_only_cash_counts_as_physical_cash(returns):
    acc = returns["acc"]
    for mode in ("upi", "card", "bank"):
        acc.post("/api/accounts/expenses", json={"expense_date": TODAY.isoformat(), "category": "other",
                                                 "description": f"Paid by {mode}", "amount": 300, "payment_mode": mode})
    f = acc.get("/api/accounts/cash").json()["figures"]
    # cash sales 659 (UPI 90 and card 62.50 excluded), cash refund 59.11, only the Rs.100 tea was paid from the till
    assert (f["cash_sales"], f["cash_refunds"], f["cash_expenses"]) == (659.0, 59.11, 100.0)
    v = acc.post("/api/accounts/cash/verifications", json={"business_date": TODAY.isoformat(), "opening_cash": 1000, "actual_cash": 1499.89})
    assert v.status_code == 201 and v.json()["expected_cash"] == 1499.89 and v.json()["status"] == "matched"   # 1000+659-59.11-100
    assert acc.get(f"/api/accounts/sales?date_from={TODAY}&date_to={TODAY}").json()["verification"]["status"] == "matched"
    # opening cash is never assumed: it is required
    assert acc.post("/api/accounts/cash/verifications", json={"business_date": YESTERDAY.isoformat(), "actual_cash": 10}).status_code == 422


def test_expense_filters_and_validation(shop):
    acc = shop["acc"]
    q = f"date_from={TODAY}&date_to={TODAY}"
    assert [e["description"] for e in acc.get(f"/api/accounts/expenses?{q}&payment_mode=cash").json()] == ["Tea for staff"]
    assert [e["description"] for e in acc.get(f"/api/accounts/expenses?{q}&search=rent").json()] == ["Shop rent"]
    page = acc.get(f"/api/accounts/expenses?{q}&search=tea&page=1&page_size=10").json()
    assert (page["active_count"], page["active_total"]) == (1, 100.0)
    for bad in (-5, 0):
        assert acc.post("/api/accounts/expenses", json={"expense_date": TODAY.isoformat(), "category": "other", "description": "x",
                                                        "amount": bad, "payment_mode": "cash"}).status_code == 422
    assert acc.get(f"/api/accounts/expenses?{q}&payment_mode=cheque").status_code == 422


def test_date_ranges_like_the_presets(shop, db):
    acc = shop["acc"]
    b1 = shop["bills"][0]
    TA.move_bill(db, b1["id"], db.get(models.Bill, b1["id"]).created_at - timedelta(days=1))  # the cash bill was yesterday
    y = acc.get(f"/api/accounts/pnl?date_from={YESTERDAY}&date_to={YESTERDAY}").json()["totals"]
    t = acc.get(f"/api/accounts/pnl?date_from={TODAY}&date_to={TODAY}").json()["totals"]
    last7 = acc.get(f"/api/accounts/pnl?date_from={TODAY - timedelta(days=6)}&date_to={TODAY}").json()["totals"]
    assert (y["gross_sales"], t["gross_sales"], last7["gross_sales"]) == (659.0, 152.5, 811.5)
    assert acc.get(f"/api/accounts/pnl?date_from={TODAY}&date_to={YESTERDAY}").status_code == 422


def test_bill_list_filters_by_payment_method(shop):
    c = shop["cashier"]
    assert [b["payment_method"] for b in c.get("/api/bills?payment_method=upi").json()] == ["upi"]
    assert len(c.get("/api/bills?payment_method=cash").json()) == 1
    assert c.get("/api/bills?payment_method=cheque").status_code == 422


def test_role_boundaries(returns, login):
    acc, cashier = returns["acc"], returns["cashier"]
    pid = returns["products"][0].id
    bid = returns["bills"][0]["id"]
    # Accountant: reads money, cannot print, change products or stock, decide returns or manage staff
    assert acc.get(f"/api/bills/{bid}").status_code == 200
    assert acc.post(f"/api/bills/{bid}/print", json={"copy": "original"}).status_code == 403
    assert acc.post(f"/api/inventory/products/{pid}/stock", json={"kind": "count", "quantity": 1}).status_code == 403
    assert acc.post(f"/api/returns/{returns['done']}/approve", json={}).status_code == 403
    assert acc.get("/api/users").status_code == 403
    assert acc.get("/api/cashier/today").status_code == 403
    # Cashier: no accounts, no cash verification, no expenses, no reports
    for path in ("/api/accounts/pnl", "/api/accounts/cash", "/api/accounts/expenses", "/api/accounts/reports?period=daily"):
        assert cashier.get(path).status_code == 403, path
    assert cashier.post("/api/accounts/expenses", json={"expense_date": TODAY.isoformat(), "category": "other", "description": "x",
                                                        "amount": 5, "payment_mode": "cash"}).status_code == 403
    # Only the Owner corrects a verification
    v = acc.post("/api/accounts/cash/verifications", json={"business_date": TODAY.isoformat(), "opening_cash": 0, "actual_cash": 0}).json()
    body = {"business_date": TODAY.isoformat(), "opening_cash": 0, "actual_cash": 1, "reason": "Recounted the till"}
    assert acc.post(f"/api/accounts/cash/verifications/{v['id']}/correct", json=body).status_code == 403


def test_schema_behind_the_code_is_a_clear_503_not_a_500(app, login, monkeypatch):
    """The reported 500 on approve: the API (running with --reload) loaded new model columns before the database was
    migrated, so every return query failed with 'column ... does not exist'. Now users get a plain 503 and the log
    names the missing migration."""
    from app.services import returns as R

    class Undefined(Exception):
        pgcode = "42703"

        def __str__(self):
            return "column return_requests.cancelled_by does not exist"

    def broken(*a, **k):
        raise ProgrammingError("SELECT ...", {}, Undefined())

    monkeypatch.setattr(R, "locked_request", broken)
    r = login("manager").post("/api/returns/1/approve", json={})
    assert r.status_code == 503 and r.json()["detail"] == "The system is being updated. Please try again in a minute."
