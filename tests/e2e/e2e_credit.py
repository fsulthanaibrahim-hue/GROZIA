"""Credit sales in the browser, ISOLATED stack (web :3001 -> API :8001 -> throwaway DB, seed_cashier.py).
1 the Owner gives a customer a credit limit and days to pay (customer form);
2 the cashier sells on account at the till ("On account" shows only for that customer; the bill says what is due);
3 a part-on-account split bill; 4 the cashier records a payment on the customer's Credit account tab (double click:
one receipt), the receipt PDF opens; 5 the Accountant sees it in Receivables, voids the receipt and downloads the
statement; 6 the ledger balances and receivables equal what is owed; no 5xx, no page errors."""
import re
import subprocess
import sys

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
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: problems.append(f"[{email}] page error: {e}"))
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(401|409|422) \(", m.text) and problems.append(f"[{email}] console: {m.text[:200]}"))
    page.on("response", lambda r: "/api/" in r.url and statuses.append((r.status, r.request.method + " " + r.url.split("3001")[-1])))
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=120000)
    return ctx, page


def open_profile(page, name):
    page.goto(f"{BASE}/customers")
    page.get_by_placeholder(re.compile("Search", re.I)).first.fill(name)
    page.get_by_role("button", name=re.compile(name)).first.click()
    return page.get_by_role("dialog", name=name)


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    cctx, c = login(browser, "cashier@e2e.local")

    def owner_sets_credit():
        r = o.request.post(f"{BASE}/api/customers", data={"name": "Anita Stores", "phone": "9812345670"})
        assert r.ok, r.text()
        d = open_profile(o, "Anita Stores")
        d.get_by_role("button", name="Edit customer").click()
        f = o.get_by_role("dialog", name="Edit Anita Stores")
        f.get_by_label(re.compile(r"Credit limit")).fill("3000")
        f.get_by_label("Days to pay a bill on account").fill("15")
        f.get_by_role("button", name=re.compile("Save")).click()
        expect(o.get_by_text(re.compile(r"₹3,000\.00 · 15 days to pay"))).to_be_visible(timeout=30000)
        assert psql("SELECT credit_limit, credit_days FROM customers WHERE phone = '9812345670'") == "3000.00|15"
    check("1 Owner sets a credit limit and days to pay on the customer form", owner_sets_credit)

    def sell(phone, name, qty_clicks=1):
        c.goto(f"{BASE}/billing")
        search_box(c).fill("rice")
        for _ in range(qty_clicks):
            c.get_by_role("button", name=re.compile(r"^Add Basmati Rice")).click()
        customer(c, phone, name)  # waits for the lookup (New / Returning) before typing the name
        return bill_panel(c)     # the payment section is part of the bill panel

    def cashier_sells_on_account():
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 1000})
        # a walk-in has no On account option
        d = sell("9876543210", "Priya")
        expect(d.locator('input[name="payment"][value="credit"]')).to_have_count(0)
        d = sell("9812345670", "Anita Stores")
        expect(c.get_by_label("Selected customer")).to_contain_text(re.compile(r"Owes ₹0\.00 · available ₹3,000\.00"), timeout=20000)
        choose_payment(page_of(d), "On account")
        # the credit account line shows once On account (or Split) is chosen
        expect(d.get_by_text(re.compile(r"Credit account: owes ₹0\.00"))).to_be_visible(timeout=20000)
        expect(d.get_by_text(re.compile("The whole bill goes on Anita Stores’s account, due in 15 days"))).to_be_visible()
        complete(page_of(d))
        expect(c.get_by_text("Bill generated successfully")).to_be_visible(timeout=30000)
        expect(c.get_by_text(re.compile(r"On account · ₹500\.00 on account, due"))).to_be_visible()
        row = psql("SELECT id, payment_method, credit_amount, due_date = (now() AT TIME ZONE 'Asia/Kolkata')::date + 15 FROM bills ORDER BY id DESC LIMIT 1")
        bid, method, credit, due_ok = row.split("|")
        assert (method, credit, due_ok) == ("credit", "500.00", "t"), row
        st["b1"] = int(bid)
    check("2 cashier sells on account (option only for the credit customer); bill shows the amount due and date", cashier_sells_on_account)

    def part_on_account():
        d = sell("9812345670", "Anita Stores")
        expect(c.get_by_label("Selected customer")).to_contain_text(re.compile(r"Owes ₹500\.00"), timeout=20000)
        choose_payment(page_of(d), "Split")
        expect(d.get_by_text(re.compile(r"Credit account: owes ₹500\.00"))).to_be_visible(timeout=20000)
        d.locator("#split-cash").fill("200")
        d.locator("#split-account").fill("300")
        complete(page_of(d))
        expect(c.get_by_text(re.compile(r"Cash ₹200\.00 \+ On account ₹300\.00 · ₹300\.00 on account"))).to_be_visible(timeout=30000)
        st["b2"] = int(psql("SELECT max(id) FROM bills"))
        assert psql(f"SELECT payment_method, credit_amount FROM bills WHERE id = {st['b2']}") == "cash|300.00"
    check("3 split bill: ₹200 cash + ₹300 on account", part_on_account)

    def cashier_records_payment():
        d = open_profile(c, "Anita Stores")
        d.get_by_role("tab", name="Credit account").click()
        expect(d.get_by_text("Owes now")).to_be_visible(timeout=20000)
        expect(d.locator("dd", has_text="₹800.00").first).to_be_visible()
        d.get_by_role("button", name="Record payment").click()
        form = d.get_by_role("form", name="Record payment")
        form.get_by_label("Amount received ₹").fill("600")
        form.get_by_role("button", name="Save payment").dblclick()
        expect(d.get_by_text(re.compile(r"RCP-\d{5} saved: ₹600\.00 received by Cash"))).to_be_visible(timeout=30000)
        assert psql("SELECT count(*) FROM customer_receipts") == "1"
        assert psql("SELECT string_agg(bill_id || ':' || amount, ',' ORDER BY bill_id) FROM customer_receipt_allocations") == f"{st['b1']}:500.00,{st['b2']}:100.00"
        expect(d.get_by_role("button", name="Void")).to_have_count(0)                 # cashiers cannot void
        with c.expect_popup() as pop:
            d.get_by_role("link", name="Receipt PDF").click()
        pdf = pop.value
        pdf.wait_for_load_state()
        assert "/api/customer-receipts/" in pdf.url
        r = c.request.get(pdf.url)
        assert r.ok and r.body()[:4] == b"%PDF"
        pdf.close()
    check("4 cashier records a payment (double click: one receipt), oldest bill first; receipt PDF opens", cashier_records_payment)

    def accountant_receivables_void_statement():
        actx, a = login(browser, "accountant@e2e.local")
        a.goto(f"{BASE}/accounts/receivables")
        row = a.locator("tr", has_text="Anita Stores")
        expect(row).to_contain_text("₹200.00", timeout=30000)
        row.get_by_role("button", name="Anita Stores").click()
        d = a.get_by_role("dialog", name="Anita Stores")
        expect(d.get_by_text("Payments received")).to_be_visible(timeout=20000)
        d.get_by_role("button", name="Void").click()
        d.get_by_label(re.compile("Reason for voiding")).fill("Cash counted short, recorded by mistake")
        d.get_by_role("button", name="Void receipt").click()
        expect(d.get_by_text(re.compile(r"RCP-\d{5} voided"))).to_be_visible(timeout=30000)
        assert psql("SELECT status FROM customer_receipts") == "voided"
        d.get_by_role("button", name="Show statement").click()
        expect(d.get_by_text(re.compile(r"voided: Cash counted short"))).to_be_visible(timeout=20000)
        expect(d.locator("tr", has_text="Closing balance")).to_contain_text("₹800.00")
        with a.expect_download() as dl:
            d.get_by_role("button", name="CSV").click()
        assert "Opening balance" in open(dl.value.path(), encoding="utf-8-sig").read()
        actx.close()
    check("5 Accountant: receivables list, voids the receipt, statement shows it, CSV downloads", accountant_receivables_void_statement)

    def ledger_balances():
        dr, cr = psql("SELECT sum(debit), sum(credit) FROM journal_lines").split("|")
        assert dr == cr, (dr, cr)
        ar = psql("SELECT sum(l.debit - l.credit) FROM journal_lines l JOIN ledger_accounts a ON a.id = l.account_id WHERE a.system_key = 'receivables'")
        assert ar == "800.00", ar
    check("6 ledger balances; receivables = ₹800 owed", ledger_balances)

    def no_5xx():
        print("404s:", [s for s in statuses if s[0] == 404][:5])
        bad = [s for s in statuses if s[0] >= 500]
        assert not bad, bad[:5]
    check("7 no 5xx", no_5xx)
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
