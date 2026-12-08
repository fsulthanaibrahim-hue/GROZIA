"""Browser test of customer profiles and the returns workflow, against the ISOLATED stack (web :3001 -> API :8001 ->
throwaway test DB). Never points at the live app."""
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).with_name("shots")
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {str(e).splitlines()[0][:400]}")
        print("FAIL", name, str(e).splitlines()[0][:400])


EXPECTED = {(409, 'POST', '/api/customers')}  # the duplicate-mobile check in test 2


def watch(page, who):
    page.on("console", lambda m: m.type == "error" and "409 (Conflict)" not in m.text and problems.append(f"[{who}] console error: {m.text[:300]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", lambda r: r.status >= 400 and "/api/" in r.url and (r.status, r.request.method, r.url.split('3001')[-1]) not in EXPECTED and problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}"))


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    watch(page, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/(dashboard|billing|customers|accounts)"), timeout=60000)
    return ctx, page


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # ------------------------------------------------------------------ Owner: add / view / edit
    octx, owner = login(browser, "owner@e2e.local")
    owner.goto(f"{BASE}/customers")
    expect(owner.get_by_role("tab", name="All customers")).to_have_attribute("aria-selected", "true", timeout=60000)

    def add_full():
        owner.get_by_role("button", name="Add customer").click()
        d = owner.get_by_role("dialog", name="Add customer")
        d.get_by_role("button", name="Add customer").click()  # empty form: validation
        expect(d.get_by_text("Enter the customer’s full name.")).to_be_visible()
        d.get_by_label("Full name").fill("  Priya   Menon ")
        d.get_by_label("Mobile number").fill("9876543210")
        d.get_by_label("Email address").fill("priya@")
        d.get_by_label("Address / house name").fill("Rose Villa, MG Road")
        d.get_by_label("Place / city").fill("Kochi")
        d.get_by_label("State / union territory").select_option("Kerala")
        d.get_by_label("PIN code").fill("6820")
        d.get_by_label("Date of birth").fill("1990-05-17")
        d.get_by_label("Customer notes").fill("Prefers UPI")
        d.get_by_role("button", name="Add customer").click()
        expect(d.get_by_text("Enter a valid email address")).to_be_visible()
        expect(d.get_by_text("An Indian PIN code is 6 digits")).to_be_visible()
        owner.screenshot(path=OUT / "1_add_validation.png")
        d.get_by_label("Email address").fill("Priya.Menon@Example.com")
        d.get_by_label("PIN code").fill("682016")
        d.get_by_role("button", name="Add customer").click()
        prof = owner.get_by_role("dialog", name="Priya Menon")
        expect(prof).to_be_visible()
        for t in ("priya.menon@example.com", "Rose Villa, MG Road, Kochi, Kerala 682016, India", "Prefers UPI", "17 May 1990"):
            expect(prof.get_by_text(t, exact=False).first).to_be_visible()
        owner.screenshot(path=OUT / "2_profile.png")
    check("1. create customer with all details (+ validation)", add_full)

    def edit_email():
        prof = owner.get_by_role("dialog", name="Priya Menon")
        prof.get_by_role("button", name="Edit customer").click()
        d = owner.get_by_role("dialog", name="Edit Priya Menon")
        expect(d.get_by_label("Place / city")).to_have_value("Kochi")
        d.get_by_label("Email address").fill("priya.new@example.com")
        d.get_by_role("button", name="Save changes").click()
        prof = owner.get_by_role("dialog", name="Priya Menon")
        expect(prof.get_by_text("details were saved")).to_be_visible()
        expect(prof.get_by_text("priya.new@example.com").first).to_be_visible()
        expect(prof.get_by_text("Kochi", exact=False).first).to_be_visible()
    check("3. edit existing customer's email (other details kept)", edit_email)

    def edit_address():
        prof = owner.get_by_role("dialog", name="Priya Menon")
        prof.get_by_role("button", name="Edit customer").click()
        d = owner.get_by_role("dialog", name="Edit Priya Menon")
        d.get_by_label("Address / house name").fill("12 Lake View")
        d.get_by_label("Place / city").fill("Chennai")
        d.get_by_label("State / union territory").select_option("Tamil Nadu")
        d.get_by_label("PIN code").fill("600001")
        d.get_by_role("button", name="Save changes").click()
        prof = owner.get_by_role("dialog", name="Priya Menon")
        expect(prof.get_by_text("12 Lake View, Chennai, Tamil Nadu 600001, India")).to_be_visible()
        prof.get_by_role("button", name="Close").click()
    check("4. update address and location", edit_address)

    def persist():
        owner.reload()
        row = owner.get_by_role("button", name="Priya Menon")
        expect(row).to_be_visible(timeout=60000)
        expect(owner.get_by_text("priya.new@example.com")).to_be_visible()
        row.click()
        prof = owner.get_by_role("dialog", name="Priya Menon")
        expect(prof.get_by_text("12 Lake View, Chennai, Tamil Nadu 600001, India")).to_be_visible()
        prof.get_by_role("button", name="Close").click()
    check("11. details persist after page refresh", persist)

    def add_minimal():
        owner.get_by_role("button", name="Add customer").click()
        d = owner.get_by_role("dialog", name="Add customer")
        d.get_by_label("Full name").fill("Anu")
        d.get_by_label("Mobile number").fill("9123456780")
        d.get_by_role("button", name="Add customer").click()
        prof = owner.get_by_role("dialog", name="Anu")
        expect(prof.get_by_text("Not added").first).to_be_visible()
        prof.get_by_role("button", name="Close").click()
        owner.get_by_role("button", name="Add customer").click()  # same mobile again -> refused, no duplicate
        d = owner.get_by_role("dialog", name="Add customer")
        d.get_by_label("Full name").fill("Anu Again")
        d.get_by_label("Mobile number").fill("9123456780")
        d.get_by_role("button", name="Add customer").click()
        expect(d.get_by_text("already exists")).to_be_visible()
        d.get_by_role("button", name="Cancel").click()
    check("2. create customer without optional details (+ duplicate mobile refused)", add_minimal)

    # ------------------------------------------------------------------ Cashier: bills, permissions, returns
    cctx, cashier = login(browser, "cashier@e2e.local")
    api = cctx.request
    api.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})   # cashiers bill only during a shift

    def bill(phone, name):
        prods = api.get(f"{BASE}/api/billing/products?q=Milk").json()
        prods = prods["items"] if isinstance(prods, dict) else prods
        r = api.post(f"{BASE}/api/billing/checkout", data={"customer_phone": phone, "customer_name": name, "payment_method": "cash",
                                                            "amount_tendered": 500, "items": [{"product_id": prods[0]["id"], "quantity": 3}]})
        assert r.ok, r.text()
        return r.json()["bill"]

    b1 = bill("9876543210", "Priya Menon")   # existing customer with email
    b2 = bill("9988776655", "Ravi")          # new walk-in, no email

    def cashier_readonly():
        cashier.goto(f"{BASE}/customers")
        expect(cashier.get_by_role("button", name="Priya Menon")).to_be_visible(timeout=60000)
        # cashiers add and update customers at the till (contact details only; no credit limit, no delete)
        expect(cashier.get_by_role("button", name="Add customer")).to_have_count(1)
        cashier.get_by_role("button", name="Priya Menon").click()
        prof = cashier.get_by_role("dialog", name="Priya Menon")
        expect(prof.get_by_text("Registered", exact=False).first).to_be_visible()
        expect(prof.get_by_role("button", name="Edit customer")).to_have_count(1)
        prof.get_by_role("tab", name=re.compile("Purchases")).click()
        expect(prof.get_by_text(b1["bill_number"], exact=False).first).to_be_visible()
        prof.get_by_role("tab", name="Payments").click()
        expect(prof.get_by_role("button", name=b1["bill_number"])).to_be_visible()
        prof.get_by_role("button", name="Close").click()
    check("12a. cashier: profile visible; may add/edit contact details (not credit)", cashier_readonly)

    def pick(bill_number):
        cashier.goto(f"{BASE}/returns/new")
        cashier.get_by_placeholder("Bill number").fill(bill_number)
        cashier.get_by_role("button", name=re.compile(bill_number)).click()
        expect(cashier.get_by_role("heading", name="Customer")).to_be_visible()

    def return_with_email():
        pick(b1["bill_number"])
        expect(cashier.get_by_text("priya.new@example.com")).to_be_visible()
        expect(cashier.get_by_text("No email on file")).to_have_count(0)
        expect(cashier.get_by_text("12 Lake View", exact=False)).to_be_visible()
    check("5. return for a customer who already has an email", return_with_email)

    def return_missing_email():
        pick(b2["bill_number"])
        expect(cashier.get_by_text("No email on file")).to_be_visible()
        # fill the return first
        cashier.get_by_label(re.compile(r"^Quantity of .* to return")).first.fill("2")
        cashier.select_option("#reason", "damaged")
        cashier.fill("#desc", "Packet leaking")
        box = cashier.get_by_label(re.compile("Add the customer"))
        box.fill("ravi@")
        cashier.get_by_role("button", name="Save email").click()
        expect(cashier.get_by_text("Enter a valid email address").first).to_be_visible()
        box.fill("Ravi@Example.com")
        cashier.get_by_role("button", name="Save email").click()
        expect(cashier.get_by_text("Email saved to the customer’s profile.")).to_be_visible()
        expect(cashier.get_by_text("ravi@example.com")).to_be_visible()
        expect(cashier.get_by_text("No email on file")).to_have_count(0)
        cashier.screenshot(path=OUT / "3_return_email_added.png", full_page=True)
        # 9. the return being prepared is untouched
        expect(cashier.get_by_label(re.compile(r"^Quantity of .* to return")).first).to_have_value("2")
        expect(cashier.locator("#reason")).to_have_value("damaged")
        expect(cashier.locator("#desc")).to_have_value("Packet leaking")
    check("6-7. return for customer without email; add email in place; return kept", return_missing_email)

    def edit_during_return():
        cashier.get_by_role("button", name="Edit customer details").click()
        d = cashier.get_by_role("dialog", name="Edit customer details")
        expect(d.get_by_label("Email address")).to_have_value("ravi@example.com")
        expect(d.get_by_label(re.compile("Credit limit"))).to_have_count(0)
        d.get_by_label("Address / house name").fill("Green House")
        d.get_by_label("Place / city").fill("Thrissur")
        d.get_by_label("State / union territory").select_option("Kerala")
        d.get_by_label("PIN code").fill("680001")
        cashier.screenshot(path=OUT / "4_return_edit_modal.png")
        d.get_by_role("button", name="Save changes").click()
        expect(cashier.get_by_text("Green House, Thrissur, Kerala 680001, India")).to_be_visible()
        expect(cashier.get_by_label(re.compile(r"^Quantity of .* to return")).first).to_have_value("2")
        expect(cashier.locator("#reason")).to_have_value("damaged")
        expect(cashier.locator("#desc")).to_have_value("Packet leaking")
        expect(cashier.get_by_text("₹120.00", exact=False).first).to_be_visible()  # estimated refund: 2 x Rs.60
    check("8-9. edit customer during return; selected bill/qty/reason/refund kept", edit_during_return)

    def submit_return():
        cashier.get_by_role("button", name="Submit for approval").click()
        cashier.get_by_role("dialog", name="Submit return request?").get_by_role("button", name="Submit").click()
        cashier.wait_for_url(re.compile(r"/returns/\d+"), timeout=60000)
        try:
            expect(cashier.get_by_text("ravi@example.com").first).to_be_visible(timeout=60000)   # also in the Customer emails panel
            expect(cashier.get_by_text("Green House", exact=False)).to_be_visible()
            expect(cashier.get_by_text("Packet leaking").first).to_be_visible()
        finally:
            cashier.screenshot(path=OUT / "5_return_detail.png", full_page=True)
        cashier.screenshot(path=OUT / "5_return_detail.png", full_page=True)
    check("return submitted with the updated customer shown on its detail page", submit_return)

    def no_duplicates():
        rows = octx.request.get(f"{BASE}/api/customers/directory").json()
        phones = sorted(r["phone"] for r in rows)
        assert phones == ["9123456780", "9876543210", "9988776655"], phones
        ravi = next(r for r in rows if r["phone"] == "9988776655")
        assert (ravi["email"], ravi["city"], ravi["postal_code"]) == ("ravi@example.com", "Thrissur", "680001"), ravi
    check("10. no duplicate customer records", no_duplicates)

    def consistency():
        owner.goto(f"{BASE}/billing/history")
        expect(owner.get_by_text("Ravi").first).to_be_visible(timeout=60000)
        owner.goto(f"{BASE}/customers")
        owner.get_by_role("tab", name="Purchase history").click()
        owner.get_by_role("button", name="Ravi").first.click()
        prof = owner.get_by_role("dialog", name="Ravi")
        expect(prof.get_by_text("Green House, Thrissur, Kerala 680001, India")).to_be_visible()
        prof.get_by_role("tab", name=re.compile("Returns")).click()
        expect(prof.get_by_text("Milk 1L", exact=False).first).to_be_visible()
        owner.screenshot(path=OUT / "6_profile_returns.png")
    check("consistency: billing history and purchase-history profile show the updated customer", consistency)

    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
