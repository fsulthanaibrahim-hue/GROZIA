"""Browser test of the Cashier module against the ISOLATED stack (web :3001 -> API :8001 -> throwaway test DB, seeded by
seed_cashier.py). Never points at the live app. Records console errors and unexpected HTTP errors on every page."""
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from fake_camera import qr_video

from grozia_e2e import bill_panel, choose_payment, complete, complete_button, customer, search_box


def page_of(x):
    """the Page behind a locator (or the page itself)"""
    return x.page if hasattr(x, "page") and not hasattr(x, "goto") else x

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_cashier"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []
# refusals the test provokes on purpose (method, path prefix, status)
EXPECTED = {("GET", "/api/billing/products/scan", 404)}


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        msg = " | ".join(str(e).splitlines()[:4])[:600] or repr(e)
        problems.append(f"{name}: {msg}")
        print("FAIL", name, msg, flush=True)


def watch(page, who):
    def on_console(m):
        if m.type == "error" and not any(f"{code} (" in m.text for code in ("404",)):  # the deliberate unknown-code scan
            problems.append(f"[{who}] console error: {m.text[:300]}")

    def on_response(r):
        if r.status >= 400 and "/api/" in r.url:
            path = r.url.split("3001")[-1].split("?")[0]
            if not any(r.request.method == m and path.startswith(pre) and r.status == st for m, pre, st in EXPECTED):
                problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", on_console)
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", on_response)


def login(browser, email, **ctx_args):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, **ctx_args)
    ctx.set_default_navigation_timeout(180000)  # first compile of a page in next dev can be slow
    page = ctx.new_page()
    watch(page, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=90000)
    return ctx, page


def api(page, path):
    r = page.request.get(f"{BASE}{path}")
    assert r.ok, (path, r.status, r.text()[:200])
    return r.json()


with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                       f"--use-file-for-fake-video-capture={qr_video()}"])
    cctx, c = login(browser, "cashier@e2e.local", permissions=["camera"])

    # ------------------------------------------------------------------ 1. sidebar and dashboard before the shift
    def sidebar_and_dashboard():
        expect(c.get_by_role("link", name="My Shift").first).to_be_visible(timeout=60000)
        labels = [t.strip() for t in c.locator("aside nav a:visible").all_inner_texts()]
        assert labels == ["Dashboard", "AI Assistant", "Billing", "Customers", "Returns", "Inventory", "My Shift", "Notifications"], labels
        expect(c.get_by_text("Your shift has not started")).to_be_visible(timeout=30000)
        for card in ("Today's sales", "Bills generated", "Returns requested", "Shift status"):
            expect(c.get_by_text(card, exact=True).first).to_be_visible()
        expect(c.get_by_text("Not started").first).to_be_visible()
        c.screenshot(path=OUT / "01_dashboard_no_shift.png", full_page=True)
    check("Cashier sidebar has the 8 items in order; dashboard shows shift not started", sidebar_and_dashboard)

    def billing_blocked():
        c.goto(f"{BASE}/billing")
        expect(c.get_by_text("Your shift has not started.")).to_be_visible(timeout=60000)
        expect(complete_button(c)).to_be_disabled()
    check("Billing is blocked until the shift starts", billing_blocked)

    # ------------------------------------------------------------------ 2. clock in
    def clock_in():
        c.goto(f"{BASE}/shift")
        c.get_by_label("Opening cash in the drawer ₹").fill("1000")
        c.get_by_role("button", name="Clock in").click()
        expect(c.get_by_text("Shift active")).to_be_visible(timeout=30000)
        expect(c.get_by_test_id("expected-cash").first).to_have_text("₹1,000.00")   # opening cash, no sales yet
        c.screenshot(path=OUT / "02_shift_active.png", full_page=True)
    check("Clock in with opening cash", clock_in)

    # ------------------------------------------------------------------ 3. POS: search, scan, quantity, discount approval, split
    def split_bill_with_approval():
        c.goto(f"{BASE}/billing")
        expect(c.get_by_text("Your shift has not started.")).to_have_count(0, timeout=30000)
        search_box(c).fill("milk")
        c.get_by_role("button", name=re.compile(r"^Add Milk 1L")).click()
        # a barcode scanner types the code and Enter faster than the search: looked up directly
        box = search_box(c)
        box.fill("8909876543210")
        box.press("Enter")
        expect(c.get_by_role("textbox", name="Quantity of Basmati Rice 5kg")).to_be_visible(timeout=15000)
        c.get_by_role("button", name="Increase Milk 1L").click()          # 2 x 60 + 1 x 500 = 620
        c.locator("#cust-phone").fill("9876543210")
        c.locator("#cust-name").fill("Priya Menon")
        c.locator("#bill-disc").fill("100")                                 # above 10% (62.00): needs approval
        expect(c.get_by_text(re.compile("above your 10% limit"))).to_be_visible()
        d = bill_panel(c)
        choose_payment(page_of(d), "Split")
        d.locator("#split-cash").fill("300")
        d.locator("#split-tendered").fill("500")
        d.locator("#split-upi").fill("220")
        d.locator("#split-upi-ref").fill("UPI-77881")
        expect(d.get_by_text("Parts add up to ₹520.00")).to_be_visible()
        d.locator("#appr-email").fill("manager@e2e.local")
        d.locator("#appr-pass").fill("password123")
        c.screenshot(path=OUT / "03_split_payment.png")
        complete(page_of(d))
        done = c.get_by_role("dialog", name="Bill generated")
        expect(done.get_by_text("Bill generated successfully")).to_be_visible(timeout=30000)
        expect(done.get_by_text("Cash ₹300.00 + UPI ₹220.00").first).to_be_visible()
        expect(done.get_by_text("₹200.00").first).to_be_visible()          # change: 500 - 300
        expect(done.get_by_text("Discount approved by manager@e2e.local")).to_be_visible()
        c.screenshot(path=OUT / "04_bill_generated.png")
        bills = api(c, "/api/bills?limit=5")
        b = bills[0]
        assert b["payment_method"] == "split" and b["total"] == 520.0 and b["discount_approved_by"] == "manager@e2e.local", b
        assert [(p["method"], p["amount"]) for p in b["payments"]] == [("cash", 300.0), ("upi", 220.0)], b["payments"]
        done.get_by_role("button", name="New bill").click()
    check("POS: search + barcode Enter, quantity, discount above limit approved by manager, split cash+UPI", split_bill_with_approval)

    def camera_scan_and_card():
        c.get_by_role("button", name="Scan").click()
        d = c.get_by_role("dialog", name="Scan a barcode or QR code")
        expect(d.get_by_text("Added Brown Bread")).to_be_visible(timeout=30000)   # decoded from the camera feed
        c.screenshot(path=OUT / "05_camera_scan.png")
        d.get_by_role("button", name="Done").click()
        c.locator("#cust-phone").fill("9123456780")
        c.locator("#cust-name").fill("Ravi Kumar")
        d = bill_panel(c)
        choose_payment(page_of(d), "Card")
        d.locator("#pay-ref").fill("AUTH-5521")
        complete(page_of(d))
        done = c.get_by_role("dialog", name="Bill generated")
        expect(done.get_by_text("Bill generated successfully")).to_be_visible(timeout=30000)
        expect(done.locator("dd", has_text="Card · Paid")).to_be_visible()
        done.get_by_role("button", name="New bill").click()
    check("Camera QR scan adds the product (ZXing decode); card bill", camera_scan_and_card)

    def unknown_code():
        box = search_box(c)
        lines = bill_panel(c).get_by_role("button", name=re.compile(r"^Increase "))
        before = lines.count()
        box.fill("WIFI:S:Shop;T:WPA;P:secret;;")
        box.press("Enter")
        # reported as an error, and the results area says the same (two places, both checked)
        expect(c.get_by_role("alert").filter(has_text=re.compile("No product matches “WIFI:S:Shop"))).to_be_visible(timeout=15000)
        expect(c.get_by_text(re.compile("No product matches “WIFI:S:Shop"))).to_have_count(2)
        c.wait_for_timeout(1000)
        assert lines.count() == before, (before, lines.count())       # nothing was added
        box.fill("")
    check("Unknown / unsupported code is reported, nothing added", unknown_code)

    # ------------------------------------------------------------------ 4. hold, refresh, resume, cash bill
    def hold_and_resume():
        search_box(c).fill("bread")
        c.get_by_role("button", name=re.compile(r"^Add Brown Bread")).click()
        c.get_by_role("button", name="Increase Brown Bread").click()
        c.locator("#cust-phone").fill("9988776655")
        c.locator("#cust-name").fill("Anil")
        c.get_by_role("button", name="Hold bill").click()
        expect(c.get_by_text(re.compile("Bill held for Anil"))).to_be_visible(timeout=15000)
        c.reload()                                                          # held bills live in the database
        c.get_by_role("button", name=re.compile("Held bills")).click()
        d = c.get_by_role("dialog", name="Held bills")
        expect(d.get_by_text("Anil")).to_be_visible(timeout=15000)
        c.screenshot(path=OUT / "06_held_bills.png")
        d.get_by_role("button", name="Resume").click()
        expect(c.get_by_role("textbox", name="Quantity of Brown Bread")).to_have_value("2", timeout=15000)
        expect(c.locator("#cust-name")).to_have_value("Anil")
        d = bill_panel(c)
        d.locator("#tendered").fill("100")
        expect(d.get_by_text("Change to return")).to_be_visible()
        expect(c.get_by_test_id("change")).to_have_text("₹10.00")
        complete(page_of(d))
        done = c.get_by_role("dialog", name="Bill generated")
        expect(done.get_by_text("Bill generated successfully")).to_be_visible(timeout=30000)
        done.get_by_role("button", name="New bill").click()
        assert api(c, "/api/billing/held") == [], "held bill should be completed"
    check("Hold bill, survives a page refresh, resume, complete as cash with change", hold_and_resume)

    def find_customer():
        c.get_by_role("button", name="Find customer").click()
        d = c.get_by_role("dialog", name="Find a customer")
        d.get_by_label("Name, mobile number or email").fill("Priya")
        d.get_by_role("button", name=re.compile("Priya Menon")).click()
        expect(c.locator("#cust-phone")).to_have_value("9876543210")
        expect(c.locator("#cust-name")).to_have_value("Priya Menon", timeout=15000)
        expect(c.get_by_text("Returning")).to_be_visible()
        c.get_by_role("button", name="New bill").click()
    check("Find an existing customer by name and select them on the bill", find_customer)

    # ------------------------------------------------------------------ 5. cancel a bill from history
    def cancel_bill():
        c.goto(f"{BASE}/billing/history")
        row = c.locator("tr", has_text="Ravi Kumar")
        row.get_by_role("button", name="View / reprint").click()
        d = c.get_by_role("dialog", name=re.compile("Bill GZ-"))
        d.get_by_role("button", name="Cancel this bill").click()
        d.locator("#cancel-reason").fill("Customer changed their mind at the till")
        d.get_by_role("button", name="Cancel bill", exact=True).click()
        expect(d.get_by_text("Bill cancelled")).to_be_visible(timeout=15000)
        expect(d.get_by_role("button", name=re.compile("Print"))).to_have_count(0)   # no receipt for a voided bill
        c.screenshot(path=OUT / "07_bill_cancelled.png")
        d.get_by_role("button", name="Close").first.click()
        expect(c.locator("tr", has_text="Ravi Kumar").get_by_text("cancelled")).to_be_visible(timeout=15000)
        bread = next(p for p in api(c, "/api/billing/products?q=bread") if p["name"] == "Brown Bread")
        assert bread["stock"] == 8, bread   # 10 - 1 (card bill, cancelled -> back) - 2 (held -> cash bill)
    check("Cancel own bill with a reason: stock restored, marked cancelled, no print", cancel_bill)

    # ------------------------------------------------------------------ 6. returns: two products, conditions
    def multi_return():
        c.goto(f"{BASE}/returns/new")
        c.get_by_placeholder("Bill number (GZ-000123), customer phone or name").fill("Priya")
        c.get_by_role("button", name=re.compile("GZ-000001")).click()
        c.get_by_role("checkbox", name="Return Basmati Rice 5kg").check()
        c.get_by_role("textbox", name=re.compile("Quantity of Milk 1L")).fill("5")
        c.get_by_label("Return reason").select_option("quality")
        c.get_by_role("button", name="Submit for approval").click()
        expect(c.get_by_text("Only 2 unit(s) of Milk 1L can be returned.")).to_be_visible()
        c.get_by_role("textbox", name=re.compile("Quantity of Milk 1L")).fill("1")
        c.get_by_label("Condition of Basmati Rice 5kg").select_option("opened")
        c.get_by_label("Proposed refund method").select_option("cash")
        c.get_by_label(re.compile(r"^Customer email")).fill("priya.c@example.com")   # required: the customer's return updates go there
        c.get_by_role("button", name="Submit for approval").click()
        d = c.get_by_role("dialog", name="Submit return request?")
        c.screenshot(path=OUT / "08_return_confirm.png")
        d.get_by_role("button", name="Submit").click()
        expect(c.get_by_text("2 return requests submitted")).to_be_visible(timeout=30000)
        expect(c.get_by_text("Pending").first).to_be_visible()
        c.screenshot(path=OUT / "09_returns_list.png", full_page=True)
    check("Return request for two products (quantity checked, conditions, proposed refund method)", multi_return)

    # ------------------------------------------------------------------ 7. manager approves one; cashier cancels the other
    mctx, m = login(browser, "manager@e2e.local")

    def manager_decides():
        reqs = api(m, "/api/returns?scope=all")
        rice = next(r for r in reqs if r["product"]["name"].startswith("Basmati"))
        milk = next(r for r in reqs if r["product"]["name"] == "Milk 1L")
        m.goto(f"{BASE}/alerts")
        m.goto(f"{BASE}/returns/{milk['id']}")  # opens via the alert for approvers
        r = m.request.post(f"{BASE}/api/returns/{milk['id']}/approve", data={"remarks": "OK"})
        assert r.ok, r.text()
        # the cashier sees the decision in notifications and cancels the other (still pending)
        c.goto(f"{BASE}/notifications")
        expect(c.get_by_text(f"Return {milk['number']} approved")).to_be_visible(timeout=30000)
        c.goto(f"{BASE}/returns/{rice['id']}")
        c.get_by_role("button", name=re.compile("Cancel")).first.click()
        dlg = c.get_by_role("dialog")
        dlg.locator("textarea").fill("Customer kept the rice")
        dlg.get_by_role("button", name=re.compile("Cancel")).last.click()
        expect(c.get_by_text("Cancelled").first).to_be_visible(timeout=15000)
        assert c.request.post(f"{BASE}/api/returns/{milk['id']}/approve", data={}).status == 403  # cashier cannot approve
    check("Manager approves; cashier is notified, cancels the pending one, cannot approve", manager_decides)

    def manager_message():
        m.goto(f"{BASE}/notifications")
        m.get_by_role("button", name="Message staff").click()
        m.locator("#msg-title").fill("Count the drawer at 6 pm")
        m.get_by_label("Mark as important").check()
        m.get_by_role("button", name="Send").click()
        expect(m.get_by_text(re.compile(r"Sent to 2 people"))).to_be_visible(timeout=15000)
        c.goto(f"{BASE}/notifications")
        expect(c.get_by_text("Count the drawer at 6 pm")).to_be_visible(timeout=15000)
    check("Manager message reaches the cashiers' notifications", manager_message)

    # ------------------------------------------------------------------ 8. inventory read-only, customers
    def inventory_read_only():
        c.goto(f"{BASE}/products")
        expect(c.get_by_text("Milk 1L").first).to_be_visible(timeout=30000)
        expect(c.get_by_role("button", name=re.compile("Add product"))).to_have_count(0)
        rows = api(c, "/api/products")
        assert all(r["cost_price"] is None for r in rows)
        assert c.request.post(f"{BASE}/api/inventory/products/1/stock", data={"kind": "count", "quantity": 1}).status == 403
        batches = api(c, "/api/inventory/products/1/batches")
        assert "MLK-2611" in str(batches), batches
        c.screenshot(path=OUT / "10_inventory_read_only.png", full_page=True)
    check("Inventory is read-only for the cashier (no edit, no cost price, batches visible)", inventory_read_only)

    def cashier_adds_customer():
        c.goto(f"{BASE}/customers")
        c.get_by_role("button", name="Add customer").click()
        d = c.get_by_role("dialog", name="Add customer")
        expect(d.get_by_label("Credit limit (₹)")).to_have_count(0)
        d.get_by_label("Full name").fill("Meera Nair")
        d.get_by_label("Mobile number").fill("9123400001")
        d.get_by_label("Email address").fill("meera@example.com")
        d.get_by_role("button", name="Add customer").click()
        expect(c.get_by_role("dialog", name="Meera Nair")).to_be_visible(timeout=15000)
    check("Cashier adds a customer (no credit limit field)", cashier_adds_customer)

    # ------------------------------------------------------------------ 9. AI assistant (built-in answers: no key)
    def assistant_shift():
        c.goto(f"{BASE}/assistant")
        box = c.get_by_role("textbox").first
        box.fill("How is my shift going?")
        box.press("Enter")
        expect(c.get_by_text(re.compile("Your shift is open since")).first).to_be_visible(timeout=60000)
        expect(c.get_by_text(re.compile("Expected cash in the drawer")).first).to_be_visible()
        c.screenshot(path=OUT / "11_assistant_shift.png")
    check("AI Assistant answers about the cashier's own shift from the records", assistant_shift)

    # ------------------------------------------------------------------ 10. dashboard and clock out
    def dashboard_and_clock_out():
        c.goto(f"{BASE}/dashboard")
        expect(c.get_by_text("Active", exact=True)).to_be_visible(timeout=30000)
        day = api(c, "/api/cashier/today")
        assert (day["bills"], day["sales"], day["cancelled_bills"]) == (2, 610.0, 1), day
        c.screenshot(path=OUT / "12_dashboard.png", full_page=True)
        c.goto(f"{BASE}/shift")
        live = api(c, "/api/shifts/current")["shift"]["live"]
        assert (live["cash_sales"], live["upi_sales"], live["card_sales"]) == (390.0, 220.0, 0.0), live
        assert live["expected_cash"] == 1390.0, live
        c.get_by_role("button", name="Close shift").click()
        c.get_by_label("Actual cash counted in the drawer ₹").fill("1380")
        expect(c.get_by_test_id("cash-difference").last).to_have_text("−₹10.00")
        expect(c.get_by_text("Cash shortage").last).to_be_visible()
        c.get_by_role("button", name="Review and close").click()
        expect(c.get_by_role("alert").filter(has_text="Explain the cash shortage of ₹10.00")).to_be_visible()   # note required
        c.locator("#close-note").fill("Gave Rs.10 extra change")
        c.get_by_role("button", name="Review and close").click()
        d = c.get_by_role("dialog")
        expect(d).to_contain_text("₹1,380.00")
        d.get_by_role("button", name="Confirm and close shift").click()
        expect(c.get_by_text("Shift closed")).to_be_visible(timeout=15000)
        c.get_by_role("button", name="Done").click()
        expect(c.locator("table tbody tr").first).to_contain_text("Cash shortage ₹10.00", timeout=15000)   # in Past shifts at once
        c.screenshot(path=OUT / "13_shift_closed.png", full_page=True)
        assert c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "X",
                                                                    "items": [{"product_id": 1, "quantity": 1}]}).status == 409
    check("Dashboard figures; clock out with a shortage needs a note; no billing after clock-out", dashboard_and_clock_out)

    # ------------------------------------------------------------------ 11. other roles
    def accountant_cannot_open_shift():
        actx, a = login(browser, "accountant@e2e.local")
        expect(a.get_by_role("link", name="Accounts").first).to_be_visible(timeout=60000)
        a.goto(f"{BASE}/shift")
        expect(a.get_by_role("heading", name="Shifts", exact=True)).to_be_visible(timeout=30000)   # read-only view
        expect(a.get_by_role("button", name="Clock in")).to_have_count(0)
        expect(a.get_by_role("button", name="Close shift")).to_have_count(0)
        assert a.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0}).status == 403
        assert a.request.get(f"{BASE}/api/billing/held").status == 403
        assert len(api(a, "/api/shifts?scope=all")) == 1                 # Accounts: view shifts only
        labels = [t.strip() for t in a.locator("aside nav a:visible").all_inner_texts()]
        assert "My Shift" not in labels and "Shifts" in labels, labels
        actx.close()
    check("Accountant: cannot clock in or see held bills (403); the Shifts page is read-only", accountant_cannot_open_shift)

    def owner_sidebar_unchanged():
        octx, o = login(browser, "owner@e2e.local")
        expect(o.get_by_role("link", name="Settings").first).to_be_visible(timeout=60000)
        labels = [t.strip() for t in o.locator("aside nav a:visible").all_inner_texts()]
        # the seeded Owner has no Returns page; Shifts (all cashiers) sits after Accounts; no My Shift / Notifications
        assert labels == ["Dashboard", "AI Assistant", "Billing", "Inventory", "Customers", "Alerts", "Accounts", "Shifts",
                          "Purchases", "Vendors", "Damage & Loss", "Complaints", "Staff Management", "Settings", "Audit Logs"], labels  # Owner module, phase 1
        o.goto(f"{BASE}/accounts/sales")
        expect(o.get_by_text("Split").first).to_be_visible(timeout=60000)
        o.screenshot(path=OUT / "14_owner_sales.png", full_page=True)
        octx.close()
    check("Owner's sidebar is unchanged; Accounts shows the split bill", owner_sidebar_unchanged)

    mctx.close()
    cctx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
