"""Browser test of Accountant phase A1 (double-entry ledger) against the ISOLATED stack only
(web :3001 -> API :8001 -> throwaway test DB seeded by seed_cashier.py)."""
import re
import subprocess
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_a1"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []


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
    def on_response(r):
        if r.status >= 400 and "/api/" in r.url and not (r.status == 403 and who == "manager"):
            problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b403 \(", m.text) and problems.append(f"[{who}] console error: {m.text[:300]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", on_response)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
    ctx.set_default_navigation_timeout(180000)
    page = ctx.new_page()
    watch(page, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=120000)
    return ctx, page


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql],
                          check=True, capture_output=True, text=True).stdout.strip()


def tab(page, name):
    page.get_by_role("tab", name=name).click()


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    cctx, c = login(browser, "cashier@e2e.local")
    actx, a = login(browser, "accountant@e2e.local")

    def business_happens():
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "Priya",
                                                                "payment_method": "cash", "amount_tendered": 200,
                                                                "items": [{"product_id": 1, "quantity": 2}]})
        assert r.ok, r.text()
        r = a.request.post(f"{BASE}/api/accounts/expenses", data={"category": "rent", "description": "Shop rent", "amount": 1000,
                                                                 "payment_mode": "bank", "expense_date": date.today().isoformat()})
        assert r.status == 201, r.text()
        assert psql("SELECT count(*) FROM journal_entries WHERE status='posted'") == "3"   # sale, its COGS, the expense
    check("A cash sale and an expense are posted to the ledger in the same save (3 entries)", business_happens)

    def journal_tab():
        a.goto(f"{BASE}/accounts/ledger")
        expect(a.get_by_role("button", name=re.compile(r"Sale GZ-\d+"))).to_be_visible(timeout=60000)
        a.get_by_role("button", name=re.compile(r"Sale GZ-\d+")).click()
        for code, name, amount in (("1010", "Cash in Hand", "₹120.00"), ("2100", "GST Payable", "₹5.71"), ("4010", "Sales Revenue", "₹114.29")):
            expect(a.locator("tr", has_text=code).filter(has_text=name).filter(has_text=amount)).to_be_visible()
        expect(a.get_by_role("button", name=re.compile(r"Cost of goods sold, GZ-"))).to_be_visible()
        expect(a.get_by_role("button", name=re.compile(r"Expense: Shop rent"))).to_be_visible()
        a.screenshot(path=OUT / "01_journal.png", full_page=True)
    check("Journal: the sale (Cash / GST Payable / Sales), its cost of goods and the expense are listed", journal_tab)

    def manual_entry():
        a.goto(f"{BASE}/accounts/ledger")
        a.get_by_role("button", name="Manual entry").click()
        d = a.get_by_role("dialog", name="Manual journal entry")
        d.get_by_label("Description").fill("Opening stock value")
        d.get_by_label("Account, line 1").select_option(label="1200 Inventory")
        d.get_by_label("Debit, line 1").fill("1000")
        d.get_by_label("Account, line 2").select_option(label="3200 Opening Balance Equity")
        d.get_by_label("Credit, line 2").fill("999")
        expect(d.get_by_text(re.compile(r"Difference: ₹1\.00"))).to_be_visible()
        expect(d.get_by_role("button", name="Post entry")).to_be_disabled()          # unbalanced: cannot post
        d.get_by_label("Credit, line 2").fill("1000")
        expect(d.get_by_text("Balanced: debits equal credits.")).to_be_visible()
        d.get_by_role("button", name="Post entry").click()
        expect(a.get_by_text(re.compile(r"✓ JE-\d{6} posted: ₹1,000\.00 debit = ₹1,000\.00 credit"))).to_be_visible(timeout=15000)
    check("Manual entry: unbalanced cannot be posted; balanced is posted", manual_entry)

    def statements():
        a.goto(f"{BASE}/accounts/statements")
        p = a.get_by_role("region", name="Profit and loss")
        expect(p.get_by_text("Net revenue")).to_be_visible(timeout=60000)
        for label, value in (("Net revenue", r"₹114\.29"), ("Gross profit", r"₹14\.29"), ("Net loss", r"985\.71")):
            expect(p.locator("tr", has_text=label).get_by_text(re.compile(value))).to_be_visible()
        a.screenshot(path=OUT / "02_pnl.png", full_page=True)
        tab(a, "Balance sheet")
        bs = a.get_by_role("region", name="Balance sheet")
        expect(bs.get_by_text("Assets = Liabilities + Equity")).to_be_visible(timeout=30000)
        a.screenshot(path=OUT / "03_balance_sheet.png", full_page=True)
        tab(a, "Trial balance")
        expect(a.get_by_text("Totals (balanced)")).to_be_visible(timeout=30000)
        tab(a, "General ledger")
        gl = a.get_by_role("region", name="General ledger")
        expect(gl.locator("tr", has_text="Closing balance").get_by_text("₹120.00")).to_be_visible(timeout=30000)   # cash account
    check("Statements: P&L (114.29 / 14.29 / -985.71), balance sheet balances, trial balance balanced, cash ledger 120", statements)

    def owner_closes_last_month_manager_blocked():
        octx, o = login(browser, "owner@e2e.local")
        o.goto(f"{BASE}/accounts/ledger")
        tab(o, "Periods")
        last = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        o.locator("li", has_text=last).get_by_role("button", name="Close").click()
        expect(o.get_by_text(f"{last} closed.")).to_be_visible(timeout=15000)
        r = a.request.post(f"{BASE}/api/accounts/expenses", data={"category": "rent", "description": "Backdated", "amount": 10,
                                                                 "payment_mode": "cash", "expense_date": f"{last}-15"})
        assert r.status == 409 and "is closed" in r.json()["detail"], r.text()
        octx.close()
        mctx, m = login(browser, "manager@e2e.local")
        assert m.request.get(f"{BASE}/api/ledger/journals").status == 403
        m.goto(f"{BASE}/accounts/ledger")
        m.wait_for_url(re.compile(r"/403"), timeout=60000)
        mctx.close()
    check("Owner closes last month (backdated expense refused); Manager has no ledger access", owner_closes_last_month_manager_blocked)

    def survives_restart():
        before = psql("SELECT count(*), sum(debit), sum(credit) FROM journal_lines")
        subprocess.run(["docker", "restart", "grozia-test-db"], check=True, capture_output=True)
        for _ in range(30):
            try:
                if a.request.get(f"{BASE}/api/ledger/trial-balance").ok:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2)
        assert psql("SELECT count(*), sum(debit), sum(credit) FROM journal_lines") == before, before
        assert a.request.get(f"{BASE}/api/ledger/trial-balance").json()["balanced"]
    check("After a database restart every journal line is unchanged and the books balance", survives_restart)

    actx.close()
    cctx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
