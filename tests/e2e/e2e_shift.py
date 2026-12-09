"""My Shift end to end on the ISOLATED stack (API 8001 on the test DB, web 3001)."""
from e2e_paths import API_DIR, API_PYTHON  # repo-relative paths (tests/e2e/e2e_paths.py)
import re
import subprocess
import uuid
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from grozia_e2e import bill_panel, complete_button, search_box

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_shift"
OUT.mkdir(exist_ok=True)
subprocess.run([API_PYTHON, str(HERE / "seed_testdb.py")], check=True,
               cwd=API_DIR, capture_output=True)
problems, passed = [], []


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql], check=True, capture_output=True, text=True).stdout.strip()


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:6])[:700]}")
        print("FAIL", problems[-1], flush=True)


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    def login(role, width=1440):
        ctx = browser.new_context(viewport={"width": width, "height": 950})
        ctx.set_default_navigation_timeout(180000)
        p = ctx.new_page()
        p.on("pageerror", lambda e: problems.append(f"[{role}] page error: {e}"))
        p.on("response", lambda r: r.status >= 500 and "/api/" in r.url and problems.append(f"[{role}] HTTP {r.status} {r.url}"))
        p.goto(f"{BASE}/login")
        p.fill("#login-email", f"{role}@e2e.local")
        p.fill("#login-password", "password123")
        p.click("button[type=submit]")
        p.wait_for_url(re.compile(r"/(dashboard|billing|shift)"), timeout=180000)
        return p

    o = login("owner")
    ids = {}
    for name, price in (("Pen", 10), ("Bag", 500)):
        r = o.request.post(f"{BASE}/api/products", data={"name": name, "category": "Stationery", "price": price, "gst_rate": 0})
        assert r.ok, r.text()
        ids[name] = r.json()["id"]
        assert o.request.post(f"{BASE}/api/inventory/products/{ids[name]}/stock", data={"kind": "count", "quantity": 50}).ok

    c = login("cashier")

    def sell(pid, method="cash", tendered=None):
        body = {"customer_phone": "9876500001", "customer_name": "Asha", "payment_method": method, "client_txn_id": str(uuid.uuid4()),
                "items": [{"product_id": pid, "quantity": 1}], **({"amount_tendered": tendered} if tendered else {}),
                **({"payment_reference": "REF-9"} if method != "cash" else {})}
        r = c.request.post(f"{BASE}/api/billing/checkout", data=body)
        assert r.ok, r.text()
        return r.json()["bill"]

    def clock_in():
        c.goto(f"{BASE}/shift")
        expect(c.get_by_role("heading", name="My Shift")).to_be_visible()
        c.get_by_role("button", name="Clock in").click()
        expect(c.locator("#open-err")).to_contain_text("Opening cash is required")
        c.fill("#opening", "100")
        c.get_by_role("button", name="Clock in").click()
        expect(c.get_by_text("Shift active")).to_be_visible()
        sid = int(psql("select max(id) from cashier_shifts"))
        assert psql(f"select opening_cash, status, (select role from users where id=user_id) from cashier_shifts where id={sid}") == "100.00|open|Cashier"
        today = psql("select to_char(now() at time zone 'Asia/Kolkata', 'FMDD Mon YYYY')")
        assert today in c.get_by_test_id("clock-in").inner_text(), (today, c.get_by_test_id("clock-in").inner_text())
        assert re.fullmatch(r"\d+ min", c.get_by_test_id("shift-duration").inner_text())
        expect(c.get_by_role("alert").filter(has_text="was never closed")).to_have_count(0)   # no "open for days" warning on a fresh shift
    check("clock in: opening cash required, saved with the cashier, IST date and a fresh duration", clock_in)

    def excess_780():
        bill = sell(ids["Pen"], tendered=50)
        sell(ids["Bag"], method="upi")                                       # UPI: not drawer cash
        c.reload()
        expect(c.get_by_test_id("expected-cash").first).to_have_text("₹110.00")
        bills = c.get_by_role("list", name="Bills in this shift").get_by_role("button")
        expect(bills).to_have_count(2)
        bills.filter(has_text=bill["bill_number"]).click()
        expect(c.get_by_role("dialog")).to_contain_text(bill["bill_number"])
        c.keyboard.press("Escape")
        expect(c.get_by_role("dialog")).to_have_count(0)                    # the bill dialog has really closed (it covers the page)
        c.get_by_role("button", name="Close shift").click()
        c.fill("#counted", "890")
        expect(c.get_by_test_id("cash-difference").last).to_have_text("+₹780.00")
        expect(c.get_by_text("Cash excess").last).to_be_visible()
        c.get_by_role("button", name="Review and close").click()
        expect(c.get_by_role("alert").filter(has_text="Explain the cash excess")).to_be_visible()
        c.fill("#close-note", "Owner's float added to the drawer")
        c.get_by_role("button", name="Review and close").click()
        d = c.get_by_role("dialog")
        expect(d).to_contain_text("Expected cash")
        expect(d).to_contain_text("₹890.00")
        c.screenshot(path=str(OUT / "review.png"), full_page=True)
        btn = d.get_by_role("button", name="Confirm and close shift")
        btn.dblclick()                                                       # a double click closes once
        expect(c.get_by_text("Shift closed")).to_be_visible()
        assert psql("select count(*) from cashier_shifts where status='closed'") == "1"
        assert psql("select expected_cash, closing_cash, cash_difference, cash_sales, upi_sales from cashier_shifts where status='closed'") == \
            "110.00|890.00|780.00|10.00|500.00"
        c.screenshot(path=str(OUT / "closed.png"), full_page=True)
        c.get_by_role("button", name="Done").click()
        expect(c.get_by_role("button", name="Clock in")).to_be_visible()
        row = c.locator("table tbody tr")
        expect(row).to_have_count(1)
        t = row.inner_text()
        assert all(x in t for x in ("₹100.00", "₹10.00", "₹110.00", "₹890.00", "Cash excess ₹780.00", "Owner's float")), t
    check("cash ₹10 + UPI ₹500, counted ₹890 -> excess ₹780 with a note, review, one close, moved to Past shifts", excess_780)

    def stale_guard():
        clock_in_again = c.fill("#opening", "100") or c.get_by_role("button", name="Clock in").click()
        expect(c.get_by_text("Shift active")).to_be_visible()
        c.get_by_role("button", name="Close shift").click()
        c.fill("#counted", "100")
        sell(ids["Pen"], tendered=10)                                       # a sale lands while the drawer is counted
        c.get_by_role("button", name="Review and close").click()
        c.get_by_role("dialog").get_by_role("button", name="Confirm and close shift").click()
        expect(c.get_by_role("alert").filter(has_text="figures changed")).to_be_visible()
        expect(c.get_by_test_id("expected-cash").first).to_have_text("₹110.00")   # fresh figures loaded
        assert psql("select count(*) from cashier_shifts where status='open'") == "1"
        c.fill("#counted", "110")
        c.get_by_role("button", name="Review and close").click()
        c.get_by_role("dialog").get_by_role("button", name="Confirm and close shift").click()
        expect(c.get_by_text("Shift closed")).to_be_visible()
        expect(c.get_by_test_id("cash-difference").first).to_have_text("₹0.00")
        c.get_by_role("button", name="Done").click()
    check("figures moved while counting -> refused, shift stays open, fresh figures; then closes balanced", stale_guard)

    def long_shift():
        c.fill("#opening", "100")
        c.get_by_role("button", name="Clock in").click()
        expect(c.get_by_text("Shift active")).to_be_visible()
        psql("update cashier_shifts set opened_at = now() - interval '7 days 5 minutes' where status='open'")  # TEST DB only
        for _ in range(2):                                                  # the same on every refresh
            c.reload()
            expect(c.get_by_test_id("shift-duration")).to_have_text(re.compile(r"^7 days 0 h \d+ min$"))
            api = c.request.get(f"{BASE}/api/shifts/current").json()["shift"]["duration_minutes"] - 7 * 1440
            ui = int(re.search(r"(\d+) min", c.get_by_test_id("shift-duration").inner_text()).group(1))
            assert 4 <= api <= 7 and abs(ui - api) <= 1, (ui, api)                 # the page shows the API's own duration
            expect(c.get_by_role("alert").filter(has_text="was never closed")).to_be_visible()
        c.get_by_role("button", name="Close shift").click()
        c.fill("#counted", "100")
        c.get_by_role("button", name="Review and close").click()
        c.get_by_role("dialog").get_by_role("button", name="Confirm and close shift").click()
        expect(c.get_by_text("Shift closed")).to_be_visible()
        c.get_by_role("button", name="Done").click()
        expect(c.locator("table tbody tr").last).to_contain_text(re.compile(r"7 days 0 h \d+ min"))   # oldest clock-in sorts last
    check("a shift left open 7 days reads '7 days 0 h 5 min' with a warning on every refresh; closed duration fixed", long_shift)

    def accountant():
        a = login("accountant")
        nav = a.get_by_role("link", name="Shifts", exact=True)
        expect(nav).to_be_visible()
        nav.click()
        expect(a.get_by_role("heading", name="Shifts", exact=True)).to_be_visible()
        expect(a.get_by_role("button", name="Clock in")).to_have_count(0)
        expect(a.locator("table tbody tr")).to_have_count(3)
        expect(a.locator("table thead")).to_contain_text("Cashier")
        a.locator("table tbody tr").filter(has_text="Cash excess").get_by_role("button").first.click()
        d = a.get_by_role("dialog")
        expect(d).to_contain_text("Expected cash")
        expect(d).to_contain_text("₹780.00")
        expect(d).to_contain_text("Owner's float")
        assert a.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0}).status == 403
    check("accountant: 'Shifts' in the menu, all cashiers read-only, shift details, cannot clock in", accountant)

    def owner_manager():
        for role in ("owner", "manager"):
            p = o if role == "owner" else login("manager")
            p.goto(f"{BASE}/shift")
            expect(p.get_by_role("heading", name="Shifts", exact=True)).to_be_visible()
            p.get_by_role("button", name="All cashiers").click()
            expect(p.locator("table tbody tr")).to_have_count(3)
    check("owner and manager see every cashier's shifts", owner_manager)

    def d1_owner_and_manager_clock_in_before_selling():
        """D1 (2026-12-08): the Owner and Store Manager sell only during their OWN open shift (the cashier's shift does
        not count); a refused sale writes nothing; after clocking in the bill is linked to their shift."""
        sale = {"customer_phone": "9876500002", "customer_name": "Ravi", "payment_method": "cash", "amount_tendered": 10,
                "items": [{"product_id": ids["Pen"], "quantity": 1}]}
        for role, label in (("owner", "Owner"), ("manager", "Store Manager")):
            p = o if role == "owner" else login("manager")
            before = psql("select (select count(*) from bills), (select count(*) from bill_payments), (select count(*) from held_bills), "
                          f"(select stock_quantity from products where id={ids['Pen']})")
            p.goto(f"{BASE}/billing")
            banner = p.get_by_role("alert").filter(has_text="Your shift has not started.")
            expect(banner).to_be_visible(timeout=60000)
            search_box(p).fill("Pen")
            search_box(p).press("Enter")
            expect(bill_panel(p)).to_contain_text("Pen", timeout=30000)
            expect(complete_button(p)).to_be_disabled()
            expect(bill_panel(p).get_by_role("button", name="Hold bill")).to_be_disabled()
            expect(bill_panel(p).get_by_text("Clock in from My Shift before billing")).to_be_visible()
            r = p.request.post(f"{BASE}/api/billing/checkout", data={**sale, "client_txn_id": str(uuid.uuid4())})
            assert r.status == 409 and r.json()["detail"].startswith("Start your shift first"), (role, r.status, r.text())
            r = p.request.post(f"{BASE}/api/billing/held", data={"items": sale["items"]})
            assert r.status == 409, (role, r.status, r.text())
            after = psql("select (select count(*) from bills), (select count(*) from bill_payments), (select count(*) from held_bills), "
                         f"(select stock_quantity from products where id={ids['Pen']})")
            assert after == before, (role, before, after)                      # nothing written, stock unchanged
            banner.get_by_role("link", name="Open My Shift").click()
            p.wait_for_url(re.compile("/shift"))
            p.fill("#opening", "0")
            p.get_by_role("button", name="Clock in").click()
            expect(p.get_by_text("Shift active")).to_be_visible(timeout=30000)
            sid = psql(f"select s.id from cashier_shifts s join users u on u.id=s.user_id where u.email='{role}@e2e.local' and s.status='open'")
            assert psql(f"select role from users where email='{role}@e2e.local'") == label and sid
            p.goto(f"{BASE}/billing")
            expect(search_box(p)).to_be_visible(timeout=60000)
            expect(p.get_by_role("alert").filter(has_text="Your shift has not started.")).to_have_count(0)
            r = p.request.post(f"{BASE}/api/billing/checkout", data={**sale, "client_txn_id": str(uuid.uuid4())})
            assert r.ok, (role, r.text())
            assert psql(f"select shift_id from bills where id={r.json()['bill']['id']}") == sid, role   # linked to their own shift
        p.screenshot(path=str(OUT / "d1_manager_after_clock_in.png"), full_page=True)
    check("D1: owner and manager are blocked until they clock in (nothing written), then sell on their own shift",
          d1_owner_and_manager_clock_in_before_selling)

    def d1_accountant_with_billing_page_cannot_sell():
        # TEST DB only: give the accountant the Billing page, as an Owner could; the role still never sells (D1)
        psql("insert into user_pages (user_id, page) select id, 'billing' from users where email='accountant@e2e.local' "
             "and not exists (select 1 from user_pages up where up.user_id=users.id and up.page='billing')")
        a = login("accountant")
        a.goto(f"{BASE}/billing")
        expect(a.get_by_role("alert").filter(has_text="Your role cannot complete sales.")).to_be_visible(timeout=60000)
        expect(a.get_by_role("alert").filter(has_text="Your shift has not started.")).to_have_count(0)
        r = a.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876500003", "customer_name": "Meena",
                           "payment_method": "cash", "amount_tendered": 10, "client_txn_id": str(uuid.uuid4()),
                           "items": [{"product_id": ids["Pen"], "quantity": 1}]})
        assert r.status == 403 and "cannot complete sales" in r.json()["detail"], (r.status, r.text())
        assert a.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0}).status == 403
        a.goto(f"{BASE}/shift")
        expect(a.get_by_text("Your role does not sell at the till, so it has no shift to open.")).to_be_visible(timeout=60000)
        expect(a.get_by_role("button", name="Clock in")).to_have_count(0)
        assert psql("select count(*) from cashier_shifts s join users u on u.id=s.user_id where u.email='accountant@e2e.local'") == "0"
    check("D1: an accountant given the Billing page still cannot sell or open a shift (UI notice, API 403)",
          d1_accountant_with_billing_page_cannot_sell)

    def phone():
        m = login("cashier", width=390)
        m.goto(f"{BASE}/shift")
        expect(m.get_by_role("button", name="Clock in")).to_be_visible()
        assert m.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "page overflows sideways on a phone"
        m.screenshot(path=str(OUT / "phone.png"), full_page=True)
    check("phone width: no sideways overflow", phone)
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
raise SystemExit(1 if problems else 0)
