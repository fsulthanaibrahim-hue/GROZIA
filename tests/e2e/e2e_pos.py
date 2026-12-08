"""Billing / POS redesign, the brief's 20 functional checks (ISOLATED stack: API 8001 on the test DB, web 3001)."""
from e2e_paths import API_DIR, API_PYTHON  # repo-relative paths (tests/e2e/e2e_paths.py)
import re
import subprocess
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_pos"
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


def money(v):
    return float(re.sub(r"[^\d.]", "", v))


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
        p.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=180000)
        return p

    o = login("owner")
    ids = {}
    for name, cat, price, gst, qty, barcode in (("Apple", "Produce", 100, 5, 9, "8901234500019"), ("Rice 5kg", "Grocery", 549, 18, 20, None),
                                                 ("Bread", "Bakery", 45, None, 5, None), ("Salt 1kg", "Grocery", 20, 5, 0, None)):
        body = {"name": name, "category": cat, "price": price, "reorder_level": 10, **({"gst_rate": gst} if gst is not None else {}),
                **({"barcode": barcode} if barcode else {})}
        r = o.request.post(f"{BASE}/api/products", data=body)
        assert r.ok, r.text()
        ids[name] = r.json()["id"]
        assert o.request.post(f"{BASE}/api/inventory/products/{ids[name]}/stock", data={"kind": "count", "quantity": qty}).ok
    assert o.request.post(f"{BASE}/api/customers", data={"name": "Anita Rao", "phone": "9876500001", "email": "anita@example.com"}).ok

    c = login("cashier")
    assert c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0}).status in (201, 409)
    c.goto(f"{BASE}/billing")
    search = c.get_by_placeholder(re.compile("Name, barcode or product code"))
    cards = c.get_by_role("list", name="Product results").get_by_role("listitem")
    cart = c.locator("[data-testid=cart-line]")

    def find(term):
        search.fill(term)
        c.wait_for_timeout(700)

    def layout():
        expect(c.get_by_role("heading", name="Billing")).to_be_visible()
        nav = c.get_by_role("navigation", name="Billing actions")
        for label in ("Held bills", "Billing history", "Return request"):
            expect(nav.get_by_text(label)).to_be_visible()
        expect(cards).to_have_count(5)
        apple = cards.filter(has_text="Apple")
        t = apple.inner_text()
        assert all(x.lower() in t.lower() for x in ("Produce", "₹100.00", "GST 5%", "9 pieces available", "LOW STOCK")), t
        salt = cards.filter(has_text="Salt 1kg").get_by_role("button")
        expect(salt).to_be_disabled()
        assert "OUT OF STOCK" in salt.inner_text()
        assert "GST not set" in cards.filter(has_text="Bread").inner_text()
        expect(cards.filter(has_text="Milk 1L")).to_contain_text(re.compile("not counted", re.I))
        assert c.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        c.screenshot(path=str(OUT / "pos_empty.png"), full_page=True)
    check("layout: header tabs, uniform cards with price/GST/Store qty/status, out-of-stock not addable, no overflow", layout)

    def searches():
        find("rice")
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("Rice 5kg")
        find("8901234500019")                                           # barcode
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("Apple")
        search.press("Enter")                                           # Enter adds the match
        expect(cart).to_have_count(1)
        find(f"GRZ-PROD-{ids['Bread']:05d}")                              # product code (SKU)
        expect(cards).to_have_count(1)
        expect(cards.first).to_contain_text("Bread")
        search.fill("")
        c.get_by_label("Category").select_option("Bakery")              # category
        c.wait_for_timeout(700)
        expect(cards).to_have_count(1)
        c.get_by_role("button", name="Clear filters").click()
        c.wait_for_timeout(700)
        expect(cards).to_have_count(5)
    check("search by name, barcode (Enter adds it), product code GRZ-PROD-…, category filter, clear", searches)

    def cart_ops():
        cards.filter(has_text="Rice 5kg").get_by_role("button").click()
        cards.filter(has_text="Bread").get_by_role("button").click()
        expect(cart).to_have_count(3)
        expect(c.locator("text=GST is not configured for Bread")).to_be_visible()
        c.get_by_label("Increase Apple").click()
        c.get_by_label("Increase Apple").click()
        c.get_by_label("Decrease Apple").click()
        expect(c.get_by_label("Quantity of Apple")).to_have_value("2")
        c.get_by_label("Remove Bread").click()
        expect(cart).to_have_count(2)
        expect(c.locator("text=GST is not configured")).to_have_count(0)
    check("add, increase, decrease, remove; missing GST warned", cart_ops)

    def stock_limit():
        c.get_by_label("Quantity of Apple").fill("99")
        expect(c.locator("text=Only 9 of Apple available")).to_be_visible()
        expect(c.get_by_label("Quantity of Apple")).to_have_value("9")
        c.get_by_label("Quantity of Apple").fill("2")
    check("insufficient stock refused (quantity capped at the Store's 9)", stock_limit)

    def customer_existing():
        c.get_by_role("button", name="Find customer").click()
        c.get_by_label("Name, mobile number or email").fill("anita")
        c.wait_for_timeout(1200)                                            # let the debounced search settle
        c.get_by_role("dialog").get_by_role("button", name=re.compile("Anita Rao")).click()
        box = c.get_by_label("Selected customer")
        expect(box).to_contain_text("Anita Rao")
        expect(box).to_contain_text("anita@example.com")
        expect(c.locator("#cust-name")).to_have_value("Anita Rao")
    check("select an existing customer (search by name), details shown", customer_existing)

    def totals_gst_cash():
        c.locator("#bill-disc").fill("10")
        c.wait_for_timeout(900)
        q = c.request.post(f"{BASE}/api/billing/quote", data={"items": [{"product_id": ids["Apple"], "quantity": 2}, {"product_id": ids["Rice 5kg"], "quantity": 1}],
                                                               "bill_discount": "10"}).json()["totals"]
        assert q["grand_total"] == 739.0, q                                # 200 + 549 - 10
        expect(c.get_by_test_id("grand-total")).to_have_text("₹739.00")
        assert money(c.get_by_test_id("total-tax").inner_text()) == q["total_tax"]
        c.locator("#tendered").fill("1000")
        expect(c.get_by_test_id("change")).to_have_text("₹261.00")
        c.screenshot(path=str(OUT / "pos_cart.png"), full_page=True)
        before = int(psql(f"select stock_quantity from products where id={ids['Apple']}"))
        c.get_by_role("button", name=re.compile(r"Complete bill · ₹739\.00")).click()
        dlg = c.get_by_role("dialog")
        expect(dlg).to_contain_text("Bill generated successfully")
        expect(dlg).to_contain_text("₹261.00")
        bid = int(psql("select max(id) from bills"))
        row = psql(f"select total, payment_method, amount_tendered, customer_id = (select id from customers where phone='9876500001') from bills where id={bid}")
        assert row == "739.00|cash|1000.00|t", row
        tax = float(psql(f"select sum(tax_amount) from bill_items where bill_id={bid}"))
        assert round(tax, 2) == q["total_tax"]
        assert int(psql(f"select stock_quantity from products where id={ids['Apple']}")) == before - 2
        assert psql(f"select count(*) from journal_entries where source_key='bill:{bid}:sale'") == "1"
        btn = dlg.get_by_role("button", name=re.compile(r"^(Print|Reprint)"))
        c.evaluate("window.print = () => { window.__printed = (window.__printed || 0) + 1 }")
        btn.click()
        c.wait_for_function("window.__printed === 1", timeout=15000)
        dlg.get_by_role("button", name="New bill").click()
        expect(cart).to_have_count(0)
        expect(cards.filter(has_text="Apple")).to_contain_text("7 pieces available")    # refreshed after the sale
    check("discount, GST from the server, cash received + change, complete bill, receipt printed; DB bill/customer/stock/ledger", totals_gst_cash)

    def new_customer_and_upi():
        cards.filter(has_text="Rice 5kg").get_by_role("button").click()
        c.get_by_role("button", name="Add customer").click()
        d = c.get_by_role("dialog")
        d.get_by_label("Full name").fill("Vikram Shah")
        d.locator("input[inputmode=numeric], input[type=tel]").first.fill("9876500002")
        d.locator("button[type=submit]").click()
        expect(c.get_by_label("Selected customer")).to_contain_text("Vikram Shah")
        assert psql("select count(*) from customers where phone='9876500002'") == "1"
        c.locator("label", has_text="UPI").first.click()
        c.locator("#pay-ref").fill("UPI-778899")
        c.get_by_role("button", name=re.compile(r"Complete bill")).click()
        expect(c.get_by_role("dialog")).to_contain_text("Bill generated successfully")
        bid = int(psql("select max(id) from bills"))
        assert psql(f"select payment_method, payment_reference from bills where id={bid}") == "upi|UPI-778899"
        assert psql("select count(*) from customers where phone='9876500002'") == "1"        # no duplicate created by checkout
        c.get_by_role("dialog").get_by_role("button", name="New bill").click()
    check("add a new customer (Customers form), UPI payment with reference; no duplicate customer", new_customer_and_upi)

    def hold_resume():
        cards.filter(has_text="Bread").get_by_role("button").click()
        c.locator("#cust-phone").fill("9876500001")
        c.wait_for_timeout(800)
        c.get_by_role("button", name="Hold bill").click()
        expect(c.locator("text=Bill held")).to_be_visible()
        expect(cart).to_have_count(0)
        c.get_by_role("navigation", name="Billing actions").get_by_role("button", name=re.compile("Held bills")).click()
        d = c.get_by_role("dialog")
        expect(d).to_contain_text("HB-")
        expect(d).to_contain_text("Bread × 1")
        expect(d).to_contain_text("Anita Rao")
        d.get_by_role("button", name="Resume").click()
        expect(cart).to_have_count(1)
        expect(cart.first).to_contain_text("Bread")
    check("hold a bill, Held bills shows reference/customer/products/total, resume restores it", hold_resume)

    def history():
        bid = int(psql("select max(id) from bills"))
        c.goto(f"{BASE}/billing/history")
        c.get_by_role("searchbox").fill(f"GZ-{bid}")
        c.wait_for_timeout(1000)
        expect(c.locator("table tbody tr")).to_have_count(1)
        expect(c.locator("table")).to_contain_text("₹549.00")
    check("billing history: find the bill by number, amount shown", history)

    def mobile():
        m = login("cashier", width=390)
        m.goto(f"{BASE}/billing")
        m.get_by_role("list", name="Product results").get_by_role("listitem").filter(has_text="Rice 5kg").get_by_role("button").click()
        expect(m.get_by_role("button", name=re.compile("Review & pay"))).to_be_visible()
        assert m.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "horizontal overflow on a phone"
        m.get_by_role("button", name=re.compile("Review & pay")).click()
        m.wait_for_timeout(800)
        expect(m.get_by_role("button", name=re.compile("Complete bill"))).to_be_in_viewport()
        m.screenshot(path=str(OUT / "pos_phone.png"), full_page=True)
    check("phone width: sections stack, no horizontal overflow, the bill is one tap away", mobile)

    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
raise SystemExit(1 if problems else 0)
