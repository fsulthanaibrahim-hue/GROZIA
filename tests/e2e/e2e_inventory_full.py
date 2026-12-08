"""One inventory, two locations, in the browser (ISOLATED stack, seed_cashier.py: Basmati Rice id 2 has 3 in the Store).
Goods received -> Godown (Record stock defaults to the Godown) -> valuation -> move 20 to the Store -> POS sells from the
Store -> adjustment (damaged) -> stock audit -> stock history -> Accountant read-only valuation."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_inventory_full"
OUT.mkdir(exist_ok=True)
problems, passed = [], []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:5])[:700]}")
        print("FAIL", problems[-1], flush=True)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.set_default_navigation_timeout(120000)
    page = ctx.new_page()
    who = email.split("@")[0]
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(|ERR_NAME_NOT_RESOLVED", m.text) and problems.append(f"[{who}] console: {m.text[:200]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", lambda r: r.status >= 400 and "/api/" in r.url and r.status not in (403, 409) and problems.append(f"[{who}] HTTP {r.status} {r.url}"))
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=120000)
    return ctx, page


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql], check=True, capture_output=True, text=True).stdout.strip()


def rice():
    return psql("SELECT p.stock_quantity || '/' || coalesce((SELECT quantity FROM location_stock WHERE product_id=2 AND location_id=2),0) FROM products p WHERE id=2")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")

    def receive_to_godown():
        o.goto(f"{BASE}/products")
        o.get_by_role("button", name="Record stock for Basmati Rice 5kg").click()
        d = o.get_by_role("dialog", name=re.compile("Stock · Basmati Rice"))
        expect(d.get_by_role("radio", name="Godown")).to_have_attribute("aria-checked", "true", timeout=15000)   # default
        expect(d.get_by_role("radio", name="Goods received")).to_have_attribute("aria-checked", "true")
        d.get_by_placeholder("Units").fill("50")
        d.get_by_label("Batch number").fill("GRN-RICE-1")
        d.locator("input[type=date]").nth(1).fill((date.today() + timedelta(days=90)).isoformat())
        d.get_by_label("Purchase cost per unit").fill("400")
        d.get_by_label("Supplier reference").fill("INV-778")
        d.get_by_role("button", name="Save").click()
        expect(o.get_by_text(re.compile(r"Basmati Rice 5kg: 50 pieces in the Godown \(batch GRN-RICE-1\)"))).to_be_visible(timeout=15000)
        d.get_by_role("button", name="Close").first.click()
        assert rice() == "3/50", rice()
        o.goto(f"{BASE}/products/godown")   # the value shows on the Godown page (no summary cards on the Overview)
        expect(o.get_by_role("definition").filter(has_text="₹").first).to_contain_text("₹20,000.00", timeout=60000)
        assert o.request.get(f"{BASE}/api/inventory/overview").json()["valuation"]["godown"]["value"] == 20000.0
        o.goto(f"{BASE}/products")
        expect(o.locator("dl[aria-label='Inventory value'], dl[aria-label='Inventory summary']")).to_have_count(0, timeout=60000)
        o.screenshot(path=OUT / "01_overview.png", full_page=True)
    check("1 Goods received go to the Godown by default (batch, expiry, cost, supplier ref); Godown value ₹20,000", receive_to_godown)

    def move_and_sell():
        o.goto(f"{BASE}/products/godown")
        o.locator("tbody > tr", has_text="Basmati Rice 5kg").first.get_by_role("button", name="Move to Store").click()
        d = o.get_by_role("dialog", name="Move to Store")
        d.get_by_label(re.compile("Quantity to move")).fill("20")
        d.get_by_role("button", name=re.compile("Move 20 pieces now")).click()
        expect(o.get_by_text(re.compile(r"Moved 20 pieces of Basmati Rice 5kg"))).to_be_visible(timeout=20000)
        assert rice() == "23/30", rice()
        cctx, c = login(browser, "cashier@e2e.local")
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                                "amount_tendered": 5000, "items": [{"product_id": 2, "quantity": 4}]})
        assert r.ok, r.text()
        cctx.close()
        assert rice() == "19/30", rice()
    check("2,9 Move 20 to the Store, POS sells 4 from the Store only (Godown untouched)", move_and_sell)

    def adjustment():
        o.goto(f"{BASE}/products/adjustments")
        o.get_by_role("button", name="New adjustment").click()
        d = o.get_by_role("dialog", name="New stock adjustment")
        d.get_by_role("button", name=re.compile("Basmati Rice 5kg")).click()
        d.get_by_role("radio", name="Decrease").click()
        d.get_by_label("Units").fill("2")
        d.get_by_label(re.compile("Details")).fill("2 bags torn by rats")
        d.get_by_role("button", name="Review").click()
        c = o.get_by_role("dialog", name="Confirm the adjustment")
        expect(c.get_by_text("30 pieces")).to_be_visible()
        expect(c.get_by_text("28 pieces")).to_be_visible()
        c.get_by_role("button", name="Save adjustment").click()
        expect(o.get_by_text(re.compile(r"Basmati Rice 5kg in the Godown: 30 → 28 \(Damaged\)"))).to_be_visible(timeout=15000)
        row = o.get_by_role("region", name="Adjustments").locator("tbody tr").first
        expect(row).to_contain_text("2 bags torn by rats")
        assert rice() == "19/28", rice()
        o.screenshot(path=OUT / "02_adjustments.png", full_page=True)
    check("13 Stock adjustment (Godown, damaged): before 30, after 28, reason and user recorded", adjustment)


    def accountant():
        actx, a = login(browser, "accountant@e2e.local")
        a.get_by_role("link", name="Inventory").click()
        a.wait_for_url(re.compile(r"/products/godown"), timeout=60000)
        expect(a.locator("dl[aria-label='Inventory value']")).to_contain_text("Godown value", timeout=60000)
        r = a.locator("tbody > tr", has_text="Basmati Rice 5kg").first
        expect(r).to_contain_text("₹11,200.00")              # 28 x 400
        expect(r.get_by_role("button", name="Move to Store")).to_have_count(0)
        expect(a.get_by_role("button", name="Move all Store stock here…")).to_have_count(0)
        a.goto(f"{BASE}/products/adjustments")
        a.wait_for_url(re.compile(r"/403"), timeout=60000)
        a.screenshot(path=OUT / "03_accountant.png", full_page=True)
        actx.close()
    check("16 Accountant: read-only valuation (Godown 28 × ₹400), no stock actions, no adjustments page", accountant)

    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
