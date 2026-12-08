"""Customers at the till, ISOLATED stack (web :3001 -> API :8001 -> throwaway DB, seed_cashier.py).
1 find by name / mobile / email; 2 select: the full profile shows (missing details say "Not recorded");
3 a change made in the Customers module shows when the customer is selected again; 4 Add customer from Billing:
validation, duplicate mobile refused, saved and selected; 5 Edit from Billing; 6 the bill is linked to the selected
customer and the receipt shows the address; 7 Clear (the selection); 8 roles; 9 no 5xx / page errors."""
import re
import subprocess

from playwright.sync_api import expect, sync_playwright

from grozia_e2e import bill_panel, choose_payment, complete, complete_button, customer, search_box


def page_of(x):
    """the Page behind a locator (or the page itself)"""
    return x.page if hasattr(x, "page") and not hasattr(x, "goto") else x

BASE = "http://localhost:3001"
problems: list[str] = []
passed: list[str] = []
statuses: list[tuple[int, str]] = []
st: dict = {}


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {(str(e) or repr(e)).splitlines()[0][:400]}")
        print("FAIL", name, (str(e) or repr(e)).splitlines()[0][:400], flush=True)


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "t", "-tAc", sql], capture_output=True, text=True, check=True).stdout.strip()


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: problems.append(f"[{email}] page error: {e}"))
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(401|403|409|422) \(", m.text) and problems.append(f"[{email}] console: {m.text[:200]}"))
    page.on("response", lambda r: "/api/" in r.url and statuses.append((r.status, r.request.method + " " + r.url.split("3001")[-1])))
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/(dashboard|billing|accounts)"), timeout=120000)
    return ctx, page


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    cctx, c = login(browser, "cashier@e2e.local")
    r = o.request.post(f"{BASE}/api/customers", data={"name": "Meera Nair", "phone": "9447112233", "email": "meera.nair@example.com",
                                                      "address": "12 Lake View, Panampilly Nagar", "city": "Kochi", "state": "Kerala",
                                                      "country": "India", "postal_code": "682036"})
    assert r.ok, r.text()
    st["meera"] = r.json()["id"]
    r = o.request.post(f"{BASE}/api/customers", data={"name": "Joseph Mathew", "phone": "9847334455"})
    assert r.ok, r.text()
    c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 1000})
    sel = c.get_by_label("Selected customer")      # the card under the till's customer fields
    panel = c.get_by_label("Customer details")     # the full saved profile, behind the card's "Details" toggle

    def show_details():
        expect(sel).to_be_visible(timeout=20000)
        toggle = sel.get_by_role("button", name=re.compile(r"^(Details|Hide details)$"))
        if toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        expect(panel).to_be_visible(timeout=20000)

    def picker_search(term):
        c.get_by_role("button", name=re.compile(r"^(Find customer|Change)$")).click()
        d = c.get_by_role("dialog", name="Find a customer")
        d.get_by_label("Name, mobile number or email").fill(term)
        return d

    def search_three_ways():
        c.goto(f"{BASE}/billing")
        for term in ("meera", "94471 12233", "MEERA.NAIR@"):
            d = picker_search(term)
            row = d.get_by_role("button", name=re.compile("Meera Nair"))
            expect(row).to_have_count(1, timeout=20000)
            expect(row).to_contain_text("meera.nair@example.com")
            expect(row).to_contain_text("Kochi")
            expect(d.get_by_role("button", name=re.compile("Joseph Mathew"))).to_have_count(0)
            d.get_by_role("button", name="Close").click() if d.get_by_role("button", name="Close").count() else c.keyboard.press("Escape")
            expect(d).to_have_count(0)
    check("1 the till finds a customer by name, mobile number and email (with email and city in the results)", search_three_ways)

    def select_shows_profile():
        d = picker_search("meera")
        d.get_by_role("button", name=re.compile("Meera Nair")).click()
        show_details()
        for text in (f"#{st['meera']}", "Regular customer", "94471", "meera.nair@example.com", "12 Lake View, Panampilly Nagar",
                     "Kochi", "Kerala", "682036", "India"):
            expect(panel).to_contain_text(text)
        assert c.locator("#cust-name").input_value() == "Meera Nair"
        # a customer with only name + mobile: the rest says so, no blanks or zeros
        d = picker_search("joseph")
        d.get_by_role("button", name=re.compile("Joseph Mathew")).click()
        expect(sel).to_contain_text("Joseph Mathew", timeout=20000)
        show_details()
        expect(panel).to_contain_text("Joseph Mathew")
        expect(panel.get_by_text("Not recorded")).to_have_count(6)  # email, address, city, state, PIN, country
        expect(panel).to_contain_text("No address on record")
    check("2 selecting a customer shows the whole saved profile; missing details say Not recorded", select_shows_profile)

    def customers_module_change_shows():
        r = o.request.patch(f"{BASE}/api/customers/{st['meera']}", data={"city": "Ernakulam"})
        assert r.ok, r.text()
        d = picker_search("meera")
        d.get_by_role("button", name=re.compile("Meera Nair")).click()
        expect(sel).to_contain_text("Meera Nair", timeout=20000)
        show_details()
        expect(panel).to_contain_text("Ernakulam", timeout=20000)
    check("3 a change saved in the Customers module shows when the customer is selected again", customers_module_change_shows)

    def add_from_billing():
        sel.get_by_role("button", name="Clear", exact=True).click()
        expect(sel).to_have_count(0)
        expect(panel).to_have_count(0)
        assert c.locator("#cust-phone").input_value() == ""
        c.locator("#cust-phone").fill("9895667788")
        c.wait_for_timeout(800)
        c.get_by_role("button", name="Add customer").click()
        f = c.get_by_role("dialog", name="Add customer")
        assert f.get_by_label("Mobile number").input_value().replace(" ", "") == "9895667788"   # carried over from the till
        f.get_by_label("Full name").fill("Fathima Beevi")
        f.get_by_label(re.compile("Email address")).fill("fathima@bad")
        f.get_by_role("button", name="Add customer").click()
        expect(f.get_by_text("Enter a valid email address")).to_be_visible()
        f.get_by_label(re.compile("Email address")).fill("fathima.beevi@example.com")
        # a mobile number that already belongs to a customer is refused by the API
        f.get_by_label("Mobile number").fill("9447112233")
        f.get_by_role("button", name="Add customer").click()
        expect(f.get_by_text("A customer with this mobile number already exists")).to_be_visible(timeout=20000)
        f.get_by_label("Mobile number").fill("9895667788")
        f.get_by_label(re.compile("Address")).first.fill("Beevi Manzil, Beach Road")
        f.get_by_label(re.compile("Place / city")).fill("Kozhikode")
        f.get_by_label("State / union territory").select_option("Kerala")
        f.get_by_label("PIN code").fill("673001")
        f.get_by_role("button", name="Add customer").click()
        expect(f).to_have_count(0, timeout=20000)
        expect(sel).to_contain_text("Fathima Beevi", timeout=20000)
        show_details()
        expect(panel).to_contain_text("Fathima Beevi")
        expect(panel).to_contain_text("Kozhikode")
        assert c.locator("#cust-phone").input_value().replace(" ", "") == "9895667788" and c.locator("#cust-name").input_value() == "Fathima Beevi"
        row = psql("SELECT id, name, email, city, state, postal_code, country FROM customers WHERE phone = '9895667788'")
        cid, *rest = row.split("|")
        assert rest == ["Fathima Beevi", "fathima.beevi@example.com", "Kozhikode", "Kerala", "673001", "India"], row
        st["fathima"] = int(cid)
        assert psql("SELECT count(*) FROM customers WHERE phone = '9447112233'") == "1"
    check("4 Add customer from Billing: validated, duplicate mobile refused, saved and selected for the bill", add_from_billing)

    def edit_from_billing():
        sel.get_by_role("button", name="Edit", exact=True).click()
        f = c.get_by_role("dialog", name="Edit Fathima Beevi")
        f.get_by_label("PIN code").fill("673002")
        f.get_by_role("button", name="Save changes").click()
        expect(f).to_have_count(0, timeout=20000)
        show_details()
        expect(panel).to_contain_text("673002", timeout=20000)
        assert psql(f"SELECT postal_code FROM customers WHERE id = {st['fathima']}") == "673002"
    check("5 Edit customer from Billing saves to the customer record and the panel updates", edit_from_billing)

    def bill_linked_and_receipt():
        search_box(c).fill("rice")
        c.get_by_role("button", name=re.compile(r"^Add Basmati Rice")).click()
        d = bill_panel(c)
        d.get_by_label(re.compile("Amount received", re.I)).fill("500")
        complete(page_of(d))
        expect(c.get_by_text("Bill generated successfully")).to_be_visible(timeout=30000)
        row = psql("SELECT customer_id, total FROM bills ORDER BY id DESC LIMIT 1")
        assert row == f"{st['fathima']}|500.00", row
        expect(c.get_by_text(re.compile("Beevi Manzil, Beach Road, Kozhikode, Kerala 673002, India")).first).to_be_attached()
        hist = o.request.get(f"{BASE}/api/customers/{st['fathima']}/history").json()
        assert len(hist["bills"]) == 1 and hist["customer"]["visits"] == 1
        assert hist["bills"][0]["customer"]["address_line"].startswith("Beevi Manzil")
    check("6 the bill is linked to the selected customer; the receipt shows the address; history has the bill", bill_linked_and_receipt)

    def roles():
        actx, a = login(browser, "accountant@e2e.local")
        assert a.request.get(f"{BASE}/api/billing/customers/search?q=meera").status == 403
        a.goto(f"{BASE}/billing")
        expect(a).not_to_have_url(re.compile(r"/billing$"), timeout=20000)
        actx.close()
        mctx, m = login(browser, "manager@e2e.local")
        assert [x["name"] for x in m.request.get(f"{BASE}/api/billing/customers/search?q=meera").json()["items"]] == ["Meera Nair"]
        mctx.close()
        assert c.request.patch(f"{BASE}/api/customers/{st['meera']}", data={"credit_limit": 5000}).status == 403
    check("7 roles: Accountant has no till search; Manager can search; Cashier cannot set credit", roles)

    def no_5xx():
        bad = [s for s in statuses if s[0] >= 500]
        assert not bad, bad
    check("8 no 5xx", no_5xx)
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
