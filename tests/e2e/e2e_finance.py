"""Accounts and complaints through the real screens (ISOLATED stack, fresh seed_cashier.py). Real bills are made first
(cash ₹120: 2 Milk at 5% GST; UPI ₹45: 1 Bread at 0%); then the Accountant checks daily sales, verifies the cash
(₹10 short), records an expense, reads profit & loss and downloads the reports; the Manager works a complaint."""
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_finance"
OUT.mkdir(exist_ok=True)
problems, passed = [], []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:6])[:800]}")
        print("FAIL", problems[-1], flush=True)


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql], check=True, capture_output=True, text=True).stdout.strip()


def login(browser, who):
    ctx = browser.new_context(viewport={"width": 1440, "height": 950}, accept_downloads=True)
    ctx.set_default_navigation_timeout(120000)
    p = ctx.new_page()
    p.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(|ERR_NAME_NOT_RESOLVED", m.text) and problems.append(f"[{who}] console: {m.text[:200]}"))
    p.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    p.on("response", lambda r: r.status >= 500 and "/api/" in r.url and problems.append(f"[{who}] HTTP {r.status} {r.url}"))
    p.goto(f"{BASE}/login")
    p.fill("#login-email", f"{who}@e2e.local")
    p.fill("#login-password", "password123")
    p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard"), timeout=120000)
    return ctx, p


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    def sales_made():
        cctx, c = login(browser, "cashier")
        assert c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0}).status in (200, 201)
        for body in ({"payment_method": "cash", "amount_tendered": 200, "items": [{"product_id": 1, "quantity": 2}]},
                     {"payment_method": "upi", "payment_reference": "UTR-1", "items": [{"product_id": 3, "quantity": 1}]}):
            r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "Priya", **body})
            assert r.ok, r.text()
        # the cashier cannot open the accounts or verify cash
        assert c.request.get(f"{BASE}/api/accounts/overview").status == 403
        assert c.request.post(f"{BASE}/api/accounts/cash/verify", data={"actual_cash": 1}).status in (403, 404, 405, 422)
        cctx.close()
        assert psql("SELECT count(*)||'|'||sum(total) FROM bills WHERE payment_status='paid'") == "2|165.00"
    check("Real bills: cash ₹120 + UPI ₹45; the Cashier is refused the accounts", sales_made)

    actx, a = login(browser, "accountant")

    def daily_sales():
        a.goto(f"{BASE}/accounts/sales")
        main = a.locator("main")
        for label, value in (("Total daily sales", "₹165.00"), ("Cash sales", "₹120.00"), ("UPI sales", "₹45.00"), ("Transactions", "2")):
            expect(main.locator("div", has_text=label).filter(has_text=value).first).to_be_visible(timeout=60000)
        expect(main.locator("tbody tr")).to_have_count(2)
        a.screenshot(path=OUT / "01_sales.png", full_page=True)
    check("Daily sales: ₹165 total, ₹120 cash, ₹45 UPI, 2 bills listed (= database)", daily_sales)

    def cash_verification():
        a.goto(f"{BASE}/accounts/cash")
        expect(a.get_by_text(re.compile("Expected cash")).first).to_be_visible(timeout=60000)
        a.fill("#opening", "0")
        a.fill("#verify-actual", "110")
        expect(a.get_by_text("Shortage").first).to_be_visible(timeout=10000)
        a.fill("#cash-notes", "One ₹10 note missing")
        a.get_by_role("button", name="Submit verification").click()
        d = a.get_by_role("dialog")
        expect(d.get_by_text(re.compile(r"Expected ₹120\.00, counted ₹110\.00"))).to_be_visible(timeout=10000)
        d.get_by_role("button", name=re.compile("Confirm|Submit|Lock|Verify")).last.click()
        expect(a.get_by_role("dialog")).to_have_count(0, timeout=15000)
        row = psql("SELECT expected_cash||'|'||actual_cash||'|'||difference||'|'||status FROM cash_verifications WHERE is_current ORDER BY id DESC LIMIT 1")
        assert row == "120.00|110.00|-10.00|shortage", row
        a.screenshot(path=OUT / "02_cash.png", full_page=True)
    check("Cash verification: expected ₹120, counted ₹110 → shortage −₹10 saved after confirmation", cash_verification)

    def expense_and_pnl():
        a.goto(f"{BASE}/accounts/expenses")
        a.get_by_role("button", name="Add expense").click()
        d = a.get_by_role("dialog", name="Add expense")
        d.locator("#ex-amount").fill("500")
        d.locator("#ex-desc").fill("Electricity bill for November")
        d.get_by_role("button", name="Save expense").click()
        expect(a.get_by_role("dialog")).to_have_count(0, timeout=15000)
        expect(a.get_by_role("region", name="Expenses").get_by_text("Electricity bill for November")).to_be_visible(timeout=15000)
        assert psql("SELECT count(*)||'|'||sum(amount) FROM expenses") == "1|500.00"
        pnl = a.request.get(f"{BASE}/api/accounts/pnl?date_from={date.today()}&date_to={date.today()}").json()
        a.goto(f"{BASE}/accounts/profit-loss")
        main = a.locator("main")
        net = pnl.get("net_profit", pnl.get("totals", {}).get("net_profit"))
        assert net is not None, list(pnl)[:20]
        shown = f"{'−' if net < 0 else ''}₹{abs(net):,.2f}"
        expect(main.get_by_text(re.compile(re.escape(shown).replace("−", "[−-]?"))).first).to_be_visible(timeout=60000)
        expect(main.get_by_text("₹500.00").first).to_be_visible()
        a.screenshot(path=OUT / "03_pnl.png", full_page=True)
        print("   P&L net profit today:", net, flush=True)
    check("Expense ₹500 saved and listed; Profit & loss shows it and the same net profit as the API", expense_and_pnl)

    def reports():
        a.goto(f"{BASE}/accounts/reports")
        expect(a.get_by_role("heading", name="Daily financial report")).to_be_visible(timeout=60000)
        expect(a.locator("main").get_by_text("₹165.00").first).to_be_visible(timeout=30000)
        for fmt in ("Excel", "PDF"):
            with a.expect_download(timeout=60000) as dl:
                a.get_by_role("button", name=fmt).click()
            f = dl.value
            path = OUT / f.suggested_filename
            f.save_as(path)
            assert path.stat().st_size > 500, (fmt, path.stat().st_size)
            print(f"   {fmt}: {f.suggested_filename} ({path.stat().st_size} bytes)", flush=True)
    check("Reports: daily report shows ₹165; Excel and PDF download real files", reports)
    actx.close()

    def complaints():
        mctx, m = login(browser, "manager")
        m.goto(f"{BASE}/complaints")
        m.get_by_role("button", name="Log complaint").click()
        d = m.get_by_role("dialog")
        d.locator("#c-name").fill("Priya")
        d.locator("#c-issue").fill("Milk packet was leaking")
        d.get_by_role("button", name=re.compile("Log|Save")).last.click()
        expect(m.get_by_text("Milk packet was leaking")).to_be_visible(timeout=15000)
        m.get_by_role("button", name="Mark replied").first.click()
        expect(m.get_by_text(re.compile(r"marked replied"))).to_be_visible(timeout=15000)
        m.get_by_role("button", name="Resolve").first.click()
        expect(m.get_by_text(re.compile(r"marked resolved"))).to_be_visible(timeout=15000)
        assert psql("SELECT status FROM complaints ORDER BY id DESC LIMIT 1") == "resolved"
        m.screenshot(path=OUT / "04_complaints.png", full_page=True)
        mctx.close()
    check("Complaint logged by the Manager, marked replied, resolved (saved in the database)", complaints)

    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for x in problems:
    print(" -", x)
sys.exit(1 if problems else 0)
