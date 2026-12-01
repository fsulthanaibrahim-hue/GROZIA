"""Accountant module: every figure is checked against hand-calculated values.

Scenario (all prices GST-inclusive):
  Milk 1L  Rs.62.50  GST 5%   cost 50.00
  Rice 5kg Rs.549.00 GST 18%  cost 480.00
  Bread    Rs.45.00  no GST   no cost recorded

  Bill 1 cash: 2 x Milk (Rs.5 off) + 1 x Rice, bill discount Rs.10 -> total 659.00, GST 88.12, COGS 580.00
  Bill 2 upi : 2 x Bread                                       -> total  90.00, GST  0.00, COGS unknown (1 line, 90.00)
  Bill 3 card: 1 x Milk                                         -> total  62.50, GST  2.98, COGS  50.00
  Expenses   : rent 1000.00 (bank), tea 100.00 (cash)

  gross sales 811.50 | GST 91.10 | net revenue 720.40 | COGS 630.00 | gross profit 90.40
  expenses 1100.00 | net profit -1009.60 | margin -140.14%
"""
import io
from datetime import timedelta

import pytest

from app.services import finance
from app import models

TODAY = finance.today_ist()
YESTERDAY = TODAY - timedelta(days=1)


@pytest.fixture
def shop(db, login):
    milk = models.Product(name="Milk 1L", category="Dairy", price=62.50, gst_rate=5, cost_price=50)
    rice = models.Product(name="Rice 5kg", category="Grocery", price=549, gst_rate=18, cost_price=480)
    bread = models.Product(name="Bread", category="Bakery", price=45)
    db.add_all([milk, rice, bread])
    db.commit()
    cashier = login("cashier")

    def bill(items, method="cash", **extra):
        r = cashier.post("/api/billing/checkout", json={"customer_phone": "9876543210", "customer_name": "Priya",
                                                       "items": items, "payment_method": method, **extra})
        assert r.status_code == 200, r.text
        return r.json()["bill"]

    b1 = bill([{"product_id": milk.id, "quantity": 2, "discount": 5}, {"product_id": rice.id, "quantity": 1}],
              bill_discount=10, amount_tendered=700)
    b2 = bill([{"product_id": bread.id, "quantity": 2}], method="upi")
    b3 = bill([{"product_id": milk.id, "quantity": 1}], method="card")
    acc = login("accountant")
    for e in ({"category": "rent", "description": "Shop rent", "amount": 1000, "payment_mode": "bank"},
              {"category": "supplies", "description": "Tea for staff", "amount": 100, "payment_mode": "cash"}):
        assert acc.post("/api/accounts/expenses", json={**e, "expense_date": TODAY.isoformat()}).status_code == 201
    return {"acc": acc, "cashier": cashier, "bills": (b1, b2, b3), "products": (milk, rice, bread)}


def move_bill(db, bill_id, when):
    b = db.get(models.Bill, bill_id)
    b.created_at = when
    db.commit()


# ------------------------------------------------------------------ profit & loss

def test_profit_and_loss_matches_hand_calculation(shop):
    t = shop["acc"].get("/api/accounts/pnl").json()["totals"]
    assert t["transactions"] == 3
    assert (t["gross_sales"], t["cash_sales"], t["card_sales"], t["upi_sales"]) == (811.5, 659.0, 62.5, 90.0)
    assert (t["discounts"], t["refunds"], t["gst_collected"]) == (15.0, 0.0, 91.1)
    assert (t["net_revenue"], t["cogs"], t["gross_profit"]) == (720.4, 630.0, 90.4)
    assert (t["operating_expenses"], t["net_profit"], t["profit_margin"], t["result"]) == (1100.0, -1009.6, -140.14, "loss")
    assert (t["cogs_complete"], t["uncosted_lines"], t["uncosted_sales_value"]) == (False, 1, 90.0)
    assert t["expenses_by_category"] == {"rent": 1000.0, "supplies": 100.0}


def test_cost_is_snapshotted_at_sale_time(shop, db, login):
    milk = shop["products"][0]
    owner = login("owner")
    r = owner.put(f"/api/products/{milk.id}", json={"name": "Milk 1L", "category": "Dairy", "price": 62.5, "gst_rate": 5,
                                                    "cost_price": 55})
    assert r.json()["cost_price"] == 55.0
    assert shop["acc"].get("/api/accounts/pnl").json()["totals"]["cogs"] == 630.0  # old bills keep old cost


def test_products_missing_cost_are_listed(shop):
    assert [p["name"] for p in shop["acc"].get("/api/accounts/pnl").json()["products_without_cost"]] == ["Bread"]


def test_ist_day_boundaries_and_series(shop, db):
    b3 = shop["bills"][2]
    midnight = finance.day_start(TODAY)
    move_bill(db, b3["id"], midnight - timedelta(minutes=1))  # 23:59 IST yesterday
    acc = shop["acc"]
    today = acc.get("/api/accounts/pnl").json()["totals"]
    assert today["gross_sales"] == 749.0 and today["card_sales"] == 0.0
    yday = acc.get("/api/accounts/pnl", params={"date_from": YESTERDAY.isoformat()}).json()["totals"]
    # date_to defaults to date_from, so this is yesterday only: the 23:59 IST card bill belongs here
    assert (yday["gross_sales"], yday["card_sales"]) == (62.5, 62.5)
    rng = acc.get("/api/accounts/pnl", params={"date_from": YESTERDAY.isoformat(), "date_to": TODAY.isoformat()}).json()
    assert rng["totals"]["gross_sales"] == 811.5
    assert [s["gross_sales"] for s in rng["series"]] == [62.5, 749.0]
    assert round(sum(s["net_profit"] for s in rng["series"]), 2) == rng["totals"]["net_profit"]

    move_bill(db, b3["id"], midnight + timedelta(minutes=1))  # 00:01 IST today
    assert acc.get("/api/accounts/pnl").json()["totals"]["gross_sales"] == 811.5


def test_pnl_grouping_is_consistent(shop):
    acc = shop["acc"]
    start = TODAY - timedelta(days=40)
    for group in ("day", "week", "month"):
        r = acc.get("/api/accounts/pnl", params={"date_from": start.isoformat(), "date_to": TODAY.isoformat(), "group": group}).json()
        assert round(sum(s["net_profit"] for s in r["series"]), 2) == r["totals"]["net_profit"] == -1009.6
        assert round(sum(s["gross_sales"] for s in r["series"]), 2) == 811.5


def test_range_validation(shop):
    acc = shop["acc"]
    assert acc.get("/api/accounts/pnl", params={"date_from": TODAY.isoformat(), "date_to": YESTERDAY.isoformat()}).status_code == 422
    assert acc.get("/api/accounts/pnl", params={"date_from": "2020-01-01", "date_to": TODAY.isoformat()}).status_code == 422
    assert acc.get("/api/accounts/pnl", params={"group": "year"}).status_code == 422


def test_empty_period_has_no_margin(login):
    t = login("accountant").get("/api/accounts/pnl").json()["totals"]
    assert (t["gross_sales"], t["net_profit"], t["profit_margin"], t["result"]) == (0.0, 0.0, None, "break_even")


# ------------------------------------------------------------------ daily sales

def test_daily_sales_list_and_filters(shop):
    acc = shop["acc"]
    r = acc.get("/api/accounts/sales").json()
    assert r["total_count"] == 3 and r["summary"]["gross_sales"] == 811.5 and r["statuses"] == ["paid"]
    first = next(t for t in r["transactions"] if t["payment_method"] == "cash")
    assert (first["subtotal"], first["discount"], first["tax"], first["total"]) == (674.0, 15.0, 88.12, 659.0)
    assert first["customer_name"] == "Priya"
    assert [t["payment_method"] for t in acc.get("/api/accounts/sales", params={"payment_method": "upi"}).json()["transactions"]] == ["upi"]
    b2 = shop["bills"][1]
    assert [t["id"] for t in acc.get("/api/accounts/sales", params={"search": b2["bill_number"]}).json()["transactions"]] == [b2["id"]]
    assert acc.get("/api/accounts/sales", params={"search": "98765"}).json()["total_count"] == 3
    assert acc.get("/api/accounts/sales", params={"status": "cancelled"}).json()["total_count"] == 0
    assert acc.get("/api/accounts/sales", params={"payment_method": "cheque"}).status_code == 422


def test_accountant_can_open_bill_details_but_not_print(shop):
    acc = shop["acc"]
    bid = shop["bills"][0]["id"]
    assert acc.get(f"/api/bills/{bid}").json()["total"] == 659.0
    assert acc.get(f"/api/bills/{bid}/pdf").status_code == 403  # printing is for cashiers


def test_owner_dashboard_and_accounts_agree(shop, login):
    owner = login("owner")
    stats = owner.get("/api/dashboard/stats").json()
    overview = owner.get("/api/accounts/overview").json()
    assert stats["sales_today"] == overview["today"]["gross_sales"] == 811.5
    assert overview["products_without_cost"] == 1


# ------------------------------------------------------------------ expenses

def test_expense_edit_and_void(shop, db):
    acc = shop["acc"]
    rows = acc.get("/api/accounts/expenses").json()
    tea = next(e for e in rows if e["category"] == "supplies")
    r = acc.put(f"/api/accounts/expenses/{tea['id']}", json={"expense_date": TODAY.isoformat(), "category": "supplies",
                                                              "description": "Tea and snacks", "amount": 150, "payment_mode": "cash"})
    assert r.status_code == 200 and r.json()["amount"] == 150.0
    assert acc.get("/api/accounts/pnl").json()["totals"]["operating_expenses"] == 1150.0
    assert acc.post(f"/api/accounts/expenses/{tea['id']}/void", json={"reason": "x"}).status_code == 422  # reason too short
    assert acc.post(f"/api/accounts/expenses/{tea['id']}/void", json={"reason": "Entered twice"}).status_code == 200
    assert acc.post(f"/api/accounts/expenses/{tea['id']}/void", json={"reason": "Entered twice"}).status_code == 409
    assert acc.get("/api/accounts/pnl").json()["totals"]["operating_expenses"] == 1000.0
    assert len(acc.get("/api/accounts/expenses", params={"include_void": True}).json()) == 2
    assert db.query(models.AuditLog).filter(models.AuditLog.action.in_(["UPDATE_EXPENSE", "VOID_EXPENSE"])).count() == 2


@pytest.mark.parametrize("bad", [
    {"amount": 0}, {"amount": -5}, {"amount": 10.555}, {"category": "lunch"}, {"payment_mode": "cheque"},
    {"description": ""}, {"expense_date": (TODAY + timedelta(days=1)).isoformat()},
])
def test_expense_validation(login, bad):
    body = {"expense_date": TODAY.isoformat(), "category": "rent", "description": "x", "amount": 10, "payment_mode": "cash", **bad}
    assert login("accountant").post("/api/accounts/expenses", json=body).status_code == 422


# ------------------------------------------------------------------ cash verification

def cash_setup(acc):
    for d, amt, why in (("in", 200, "Float top-up"), ("out", 300, "Bank deposit")):
        assert acc.post("/api/accounts/cash-movements", json={"movement_date": TODAY.isoformat(), "direction": d,
                                                              "amount": amt, "reason": why}).status_code == 201


def test_expected_cash(shop):
    acc = shop["acc"]
    cash_setup(acc)
    day = acc.get("/api/accounts/cash").json()
    f = day["figures"]
    assert (f["cash_sales"], f["cash_refunds"], f["cash_inflows"], f["cash_outflows"], f["cash_expenses"]) == (659.0, 0.0, 200.0, 300.0, 100.0)
    assert day["current"] is None and day["suggested_opening"] is None
    # expected = 500 + 659 - 0 + 200 - 300 - 100 = 959
    r = acc.post("/api/accounts/cash/verifications", json={"business_date": TODAY.isoformat(), "opening_cash": 500, "actual_cash": 959})
    assert r.status_code == 201
    v = r.json()
    assert (v["expected_cash"], v["difference"], v["status"], v["verified_by"]) == (959.0, 0.0, "matched", "accountant@test.local")


@pytest.mark.parametrize("actual, status, diff", [(950, "shortage", -9.0), (1000, "excess", 41.0)])
def test_shortage_and_excess(shop, actual, status, diff):
    acc = shop["acc"]
    cash_setup(acc)
    v = acc.post("/api/accounts/cash/verifications", json={"business_date": TODAY.isoformat(), "opening_cash": 500,
                                                           "actual_cash": actual}).json()
    assert (v["status"], v["difference"]) == (status, diff)


def test_one_verification_per_day_and_owner_corrections(shop, login, db):
    acc = shop["acc"]
    cash_setup(acc)
    body = {"business_date": TODAY.isoformat(), "opening_cash": 500, "actual_cash": 959}
    first = acc.post("/api/accounts/cash/verifications", json=body).json()
    assert acc.post("/api/accounts/cash/verifications", json=body).status_code == 409

    fix = {**body, "actual_cash": 950, "reason": "Recounted the 50s"}
    assert acc.post(f"/api/accounts/cash/verifications/{first['id']}/correct", json=fix).status_code == 403  # accountant
    owner = login("owner")
    r = owner.post(f"/api/accounts/cash/verifications/{first['id']}/correct", json=fix)
    assert r.status_code == 201
    new = r.json()
    assert (new["status"], new["supersedes_id"], new["correction_reason"]) == ("shortage", first["id"], "Recounted the 50s")
    assert owner.post(f"/api/accounts/cash/verifications/{first['id']}/correct", json=fix).status_code == 409  # superseded
    day = acc.get("/api/accounts/cash").json()
    assert day["current"]["id"] == new["id"] and len(day["history"]) == 2
    assert [h["is_current"] for h in day["history"]] == [True, False]
    assert db.query(models.AuditLog).filter_by(action="CORRECT_CASH_VERIFICATION").count() == 1


def test_stale_flag_and_next_day_opening(shop, db):
    acc = shop["acc"]
    cash_setup(acc)
    acc.post("/api/accounts/cash/verifications", json={"business_date": YESTERDAY.isoformat(), "opening_cash": 0, "actual_cash": 0})
    assert acc.get("/api/accounts/cash").json()["suggested_opening"] == 0.0
    acc.post("/api/accounts/cash/verifications", json={"business_date": TODAY.isoformat(), "opening_cash": 500, "actual_cash": 959})
    assert acc.get("/api/accounts/cash").json()["recorded_figures_changed"] is False
    acc.post("/api/accounts/cash-movements", json={"movement_date": TODAY.isoformat(), "direction": "in", "amount": 50,
                                                   "reason": "Late change top-up"})
    assert acc.get("/api/accounts/cash").json()["recorded_figures_changed"] is True


def test_denominations_and_validation(shop):
    acc = shop["acc"]
    base = {"business_date": TODAY.isoformat(), "opening_cash": 500}
    bad_sum = acc.post("/api/accounts/cash/verifications", json={**base, "actual_cash": 1059, "denominations": {"500": 2}})
    assert bad_sum.status_code == 422 and "adds up to" in bad_sum.json()["detail"]
    assert acc.post("/api/accounts/cash/verifications", json={**base, "actual_cash": 10, "denominations": {"3": 1}}).status_code == 422
    assert acc.post("/api/accounts/cash/verifications", json={**base, "actual_cash": -1}).status_code == 422
    future = (TODAY + timedelta(days=1)).isoformat()
    assert acc.post("/api/accounts/cash/verifications", json={**base, "business_date": future, "actual_cash": 1}).status_code == 422
    ok = acc.post("/api/accounts/cash/verifications", json={**base, "actual_cash": 1059, "denominations": {"500": 2, "50": 1, "5": 1, "2": 2}})
    assert ok.status_code == 201 and ok.json()["denominations"] == {"500": 2, "50": 1, "5": 1, "2": 2}


def test_void_cash_movement(shop):
    acc = shop["acc"]
    m = acc.post("/api/accounts/cash-movements", json={"movement_date": TODAY.isoformat(), "direction": "out",
                                                       "amount": 999, "reason": "Typo entry"}).json()
    assert acc.get("/api/accounts/cash").json()["figures"]["cash_outflows"] == 999.0
    assert acc.post(f"/api/accounts/cash-movements/{m['id']}/void", json={"reason": "Wrong amount"}).status_code == 200
    assert acc.get("/api/accounts/cash").json()["figures"]["cash_outflows"] == 0.0


# ------------------------------------------------------------------ reports

@pytest.mark.parametrize("period, unit", [("daily", "day"), ("weekly", "day"), ("monthly", "week")])
def test_reports(shop, period, unit):
    r = shop["acc"].get("/api/accounts/reports", params={"period": period}).json()
    assert r["summary"]["net_profit"] == -1009.6 and r["breakdown_unit"] == unit
    assert round(sum(b["gross_sales"] for b in r["breakdown"]), 2) == 811.5
    assert [p["amount"] for p in r["payment_methods"]] == [659.0, 62.5, 90.0]
    assert r["cash"]["unverified_dates_with_cash_sales"] == [TODAY.isoformat()]
    if period == "weekly":
        assert len(r["breakdown"]) == 7


def test_custom_report_needs_dates(shop):
    acc = shop["acc"]
    assert acc.get("/api/accounts/reports", params={"period": "custom"}).status_code == 422
    r = acc.get("/api/accounts/reports", params={"period": "custom", "date_from": YESTERDAY.isoformat(), "date_to": TODAY.isoformat()})
    assert r.json()["summary"]["gross_sales"] == 811.5


def test_report_exports(shop):
    acc = shop["acc"]
    pdf = acc.get("/api/accounts/reports/export", params={"format": "pdf", "period": "monthly"})
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    xlsx = acc.get("/api/accounts/reports/export", params={"format": "xlsx", "period": "daily"})
    assert xlsx.status_code == 200 and xlsx.content[:2] == b"PK"
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx.content))
    assert wb.sheetnames == ["Summary", "Breakdown", "Payment methods", "Expenses", "Refunds", "Cash verification"]
    values = {r[0]: r[1] for r in wb["Summary"].iter_rows(values_only=True) if r and r[0]}
    assert values["Net revenue"] == 720.4 and values["Net profit / loss"] == -1009.6
    assert acc.get("/api/accounts/reports/export", params={"format": "csv"}).status_code == 422


# ------------------------------------------------------------------ permissions

def test_only_accounts_page_holders(login):
    for role in ("cashier", "manager"):
        c = login(role)
        for path in ("/api/accounts/overview", "/api/accounts/sales", "/api/accounts/pnl", "/api/accounts/cash",
                     "/api/accounts/expenses", "/api/accounts/reports"):
            assert c.get(path).status_code == 403, (role, path)
        assert c.post("/api/accounts/expenses", json={}).status_code in (403, 422)
    assert login("owner").get("/api/accounts/overview").status_code == 200


def test_money_is_exact_to_the_paisa(login):
    acc = login("accountant")
    for amt in (0.1, 0.2):
        acc.post("/api/accounts/expenses", json={"expense_date": TODAY.isoformat(), "category": "other",
                                                 "description": "Float check", "amount": amt, "payment_mode": "bank"})
    assert acc.get("/api/accounts/pnl").json()["totals"]["operating_expenses"] == 0.3  # not 0.30000000000000004




def test_verify_cash_from_daily_sales_for_a_past_day(shop, db):
    """Daily Sales (a past day) -> 'Verify cash' -> Cash Verification for that date -> save -> Daily Sales shows it."""
    acc, (b1, b2) = shop["acc"], shop["bills"][:2]
    move_bill(db, b1["id"], finance.day_start(YESTERDAY) + timedelta(hours=11))  # the cash bill, 659.00
    move_bill(db, b2["id"], finance.day_start(YESTERDAY) + timedelta(hours=12))  # UPI: never physical cash
    day = YESTERDAY.isoformat()
    for e in ({"category": "supplies", "description": "Milk crates", "amount": 40, "payment_mode": "cash"},
              {"category": "utilities", "description": "Power bill", "amount": 900, "payment_mode": "bank"},
              {"category": "supplies", "description": "Entered twice", "amount": 70, "payment_mode": "cash"}):
        r = acc.post("/api/accounts/expenses", json={**e, "expense_date": day})
        assert r.status_code == 201
    acc.post(f"/api/accounts/expenses/{r.json()['id']}/void", json={"reason": "Duplicate entry"})

    sales = acc.get("/api/accounts/sales", params={"date_from": day, "date_to": day}).json()
    assert sales["verification"] is None and sales["summary"]["cash_sales"] == 659.0

    cash = acc.get("/api/accounts/cash", params={"business_date": day}).json()
    f = cash["figures"]
    # only the cash bill, only the non-voided cash expense; today's bills and the bank expense are not in this drawer
    assert (cash["business_date"], f["cash_sales"], f["cash_bills"], f["cash_refunds"], f["cash_expenses"]) == (day, 659.0, 1, 0.0, 40.0)
    assert cash["current"] is None

    # expected = 200 + 659 - 40 = 819
    v = acc.post("/api/accounts/cash/verifications", json={"business_date": day, "opening_cash": 200, "actual_cash": 819}).json()
    assert (v["business_date"], v["expected_cash"], v["status"]) == (day, 819.0, "matched")

    after = acc.get("/api/accounts/sales", params={"date_from": day, "date_to": day}).json()["verification"]
    assert after == {"id": v["id"], "status": "matched", "difference": 0.0, "expected_cash": 819.0, "actual_cash": 819.0,
                     "verified_at": v["verified_at"], "verified_by": "accountant@test.local", "corrected": False, "figures_changed": False}
    # opening the same date again shows the saved record; a second verification is refused
    again = acc.get("/api/accounts/cash", params={"business_date": day}).json()
    assert again["current"]["id"] == v["id"] and len(again["history"]) == 1
    assert acc.post("/api/accounts/cash/verifications", json={"business_date": day, "opening_cash": 200, "actual_cash": 819}).status_code == 409
    assert db.query(models.CashVerification).filter_by(business_date=YESTERDAY).count() == 1
    # other days are unaffected
    assert acc.get("/api/accounts/sales").json()["verification"] is None
    # a cash entry recorded later for that day is flagged on Daily Sales
    acc.post("/api/accounts/cash-movements", json={"movement_date": day, "direction": "out", "amount": 25, "reason": "Late petty cash"})
    assert acc.get("/api/accounts/sales", params={"date_from": day, "date_to": day}).json()["verification"]["figures_changed"] is True
    # ranges have no single drawer to verify
    assert acc.get("/api/accounts/sales", params={"date_from": day, "date_to": TODAY.isoformat()}).json()["verification"] is None
