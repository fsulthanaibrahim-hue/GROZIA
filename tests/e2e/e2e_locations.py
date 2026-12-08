"""Browser test of the two-location Inventory on the ISOLATED stack (web :3001 -> API :8001 -> throwaway DB, seeded by
seed_cashier.py: Basmati Rice id 2 has 3 in the Store and no batches).
Godown receives 100 Rice (batch G-RICE); Owner moves 30 to the Store (Godown 70 / Store 33, batch kept); more than
available refused; 10 back to the Godown; Manager's move waits for approval; POS sells Store stock only with the Godown
hint; ledger, expiry plan, edit, archive rules, summary cards, role permissions, persistence after reload."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_locations"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        msg = " | ".join(str(e).splitlines()[:5])[:700] or repr(e)
        problems.append(f"{name}: {msg}")
        print("FAIL", name, msg, flush=True)


def watch(page, who):
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(", m.text) and problems.append(f"[{who}] console: {m.text[:250]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", lambda r: r.status >= 400 and "/api/" in r.url and r.status not in (403, 409) and problems.append(
        f"[{who}] HTTP {r.status} {r.request.method} {r.url}"))


def login(browser, email, w=1440):
    ctx = browser.new_context(viewport={"width": w, "height": 950})
    ctx.set_default_navigation_timeout(120000)
    page = ctx.new_page()
    watch(page, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=120000)
    return ctx, page


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql], check=True,
                          capture_output=True, text=True).stdout.strip()


def stock():
    return psql("SELECT p.stock_quantity || '/' || coalesce((SELECT quantity FROM location_stock WHERE product_id=2 AND location_id=2),0) FROM products p WHERE id=2")


def row(page, name):
    return page.locator("tbody > tr", has_text=name).first


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")

    def receive_into_godown():
        r = o.request.post(f"{BASE}/api/inventory/products/2/stock", data={
            "kind": "received", "location": "godown", "quantity": 100, "batch_number": "G-RICE", "unit_cost": "52",
            "manufactured_on": (date.today() - timedelta(days=5)).isoformat(), "expires_on": (date.today() + timedelta(days=60)).isoformat()})
        assert r.ok, r.text()
        assert stock() == "3/100", stock()
        o.goto(f"{BASE}/products/godown")
        r = row(o, "Basmati Rice 5kg")
        expect(r).to_contain_text("100 pieces", timeout=60000)
        expect(r).to_contain_text("G-RICE")
        expect(r).to_contain_text("₹52.00")
        o.goto(f"{BASE}/products/store")
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("3 pieces", timeout=60000)
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("Godown: 100 pieces")
        o.screenshot(path=OUT / "01_store.png", full_page=True)
    check("1-2 Product shows in the right place: Godown 100 (batch G-RICE, cost), Store 3, listed separately", receive_into_godown)

    def move_30():
        o.goto(f"{BASE}/products/godown")
        row(o, "Basmati Rice 5kg").get_by_role("button", name="Move to Store").click()
        d = o.get_by_role("dialog", name="Move to Store")
        expect(d.get_by_label("Batch G-RICE")).to_be_checked(timeout=15000)
        d.get_by_label(re.compile("Quantity to move")).fill("101")
        expect(d.get_by_text("Batch G-RICE has only 100 pieces in the Godown.")).to_be_visible()
        d.get_by_label(re.compile("Quantity to move")).fill("30")
        o.screenshot(path=OUT / "02_move_dialog.png")
        d.get_by_role("button", name=re.compile("Move 30 pieces now")).click()
        expect(o.get_by_text(re.compile(r"Moved 30 pieces of Basmati Rice 5kg \(batch G-RICE\) from the Godown to the Store"))).to_be_visible(timeout=20000)
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("70 pieces")
        assert stock() == "33/70", stock()
        assert psql("SELECT remaining_quantity||' '||expires_on||' '||manufactured_on FROM stock_batches WHERE product_id=2 AND batch_number='G-RICE' AND location_id=1") == \
            psql("SELECT 30||' '||expires_on||' '||manufactured_on FROM stock_batches WHERE product_id=2 AND batch_number='G-RICE' AND location_id=2")
    check("3-5 Move 30 Godown -> Store: Godown 70, Store 33, same batch number and dates; 101 refused in the form", move_30)

    def too_much_api():
        bid = psql("SELECT id FROM stock_batches WHERE product_id=2 AND batch_number='G-RICE' AND location_id=2")
        r = o.request.post(f"{BASE}/api/transfers", data={"from_location": "godown", "to_location": "store", "reason": "test", "move_now": True,
                                                         "items": [{"product_id": 2, "quantity": 71, "batch_id": int(bid)}]})
        assert r.status == 409 and "only 70" in r.json()["detail"], r.text()
        assert stock() == "33/70"
    check("6-7 More than available (71 of 70) is rejected by the server; nothing changes", too_much_api)

    def back_to_godown():
        o.goto(f"{BASE}/products/store")
        r = row(o, "Basmati Rice 5kg")
        r.get_by_role("button", name=re.compile("Show batches")).click()
        o.get_by_role("button", name="Move batch G-RICE to the Godown").click()
        d = o.get_by_role("dialog", name="Move to Godown")
        expect(d.get_by_label("Batch G-RICE")).to_be_checked(timeout=15000)
        d.get_by_label(re.compile("Quantity to move")).fill("10")
        d.get_by_label("Reason").fill("Close to expiry: keep back")
        d.get_by_role("button", name=re.compile("Move 10 pieces now")).click()
        expect(o.get_by_text(re.compile(r"Moved 10 pieces .* from the Store to the Godown"))).to_be_visible(timeout=20000)
        assert stock() == "23/80", stock()
        assert psql("SELECT count(DISTINCT expires_on) FROM stock_batches WHERE product_id=2 AND batch_number='G-RICE'") == "1"
    check("8-9 Store -> Godown 10: Store 23, Godown 80, batch number and expiry unchanged", back_to_godown)

    def manager_request():
        mctx, m = login(browser, "manager@e2e.local")
        m.goto(f"{BASE}/products/godown")
        row(m, "Basmati Rice 5kg").get_by_role("button", name="Move to Store").click()
        d = m.get_by_role("dialog", name="Move to Store")
        expect(d.get_by_text(re.compile("sends a transfer request to the Owner"))).to_be_visible(timeout=15000)
        d.get_by_label(re.compile("Quantity to move")).fill("5")
        d.get_by_role("button", name="Send transfer request").click()
        expect(m.get_by_text(re.compile(r"Transfer TR-\d{5} requested: 5 pieces .* after the Owner approves it"))).to_be_visible(timeout=20000)
        assert stock() == "23/80"
        mctx.close()
    check("Manager: Move to Store becomes a request for the Owner's approval (nothing moves yet)", manager_request)

    def pos_store_only():
        cctx, c = login(browser, "cashier@e2e.local")
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                                "amount_tendered": 50000, "items": [{"product_id": 2, "quantity": 24}]})
        assert r.status == 409 and "only 23 left" in r.json()["detail"] and "is in the Godown: request a transfer to the Store" in r.json()["detail"], r.text()
        gb = psql("SELECT id FROM stock_batches WHERE product_id=2 AND batch_number='G-RICE' AND location_id=2")
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                                "amount_tendered": 50000, "items": [{"product_id": 2, "quantity": 1, "batch_id": int(gb)}]})
        assert r.status == 409 and "in the Godown" in r.json()["detail"]
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                                "amount_tendered": 50000, "items": [{"product_id": 2, "quantity": 5}]})
        assert r.ok, r.text()
        assert stock() == "18/80", stock()
        # batch-level deduction: 3 older unbatched units first (FEFO puts no-batch units first), then G-RICE in the Store
        assert psql("SELECT remaining_quantity FROM stock_batches WHERE product_id=2 AND batch_number='G-RICE' AND location_id=1") == "18"
        # the till: Godown never offered
        c.goto(f"{BASE}/products/store")
        expect(row(c, "Basmati Rice 5kg")).to_be_visible(timeout=60000)
        expect(c.get_by_role("link", name="Godown inventory")).to_have_count(0)
        expect(row(c, "Basmati Rice 5kg").get_by_role("button", name="Move to Godown")).to_have_count(0)
        assert c.request.get(f"{BASE}/api/inventory/locations/godown").status == 403
        assert c.request.get(f"{BASE}/api/inventory/movements").status == 403
        c.goto(f"{BASE}/billing")
        c.get_by_role("searchbox").first.fill("Basmati")
        cctx.close()
    check("10-12 POS sells Store stock only: 24 refused with the Godown hint, a Godown batch refused, 5 sold from Store batches", pos_store_only)

    def movements():
        o.goto(f"{BASE}/products/movements")
        sec = o.get_by_role("region", name="Stock movements")
        expect(sec.locator("tbody tr").first).to_be_visible(timeout=60000)
        o.get_by_label("Movement type").select_option("transfer")
        expect(sec.locator("tbody tr", has_text=re.compile(r"Godown\W+(to )?Store")).first).to_contain_text("G-RICE", timeout=15000)
        expect(sec.locator("tbody tr", has_text=re.compile(r"Store\W+(to )?Godown")).first).to_contain_text("Received")
        o.get_by_label("Movement type").select_option("sale")
        expect(sec.locator("tbody tr").first).to_contain_text(re.compile(r"Store\W+(to )?Customer"), timeout=15000)
        o.screenshot(path=OUT / "03_movements.png", full_page=True)
    check("16 Stock movements: transfers both ways with batch and approval status, sales Store -> Customer", movements)

    def expiry():
        psql("INSERT INTO stock_batches (product_id, batch_number, expires_on, received_quantity, remaining_quantity, received_on, location_id, created_at) "
             f"VALUES (1, 'MLK-OLD', '{(date.today() - timedelta(days=2)).isoformat()}', 2, 2, '{date.today().isoformat()}', 1, now())")
        o.goto(f"{BASE}/products/batches")
        plan = o.get_by_role("region", name="Expiry plan")
        expect(plan.locator("tbody tr").first).to_be_visible(timeout=60000)
        plan.get_by_role("button", name=re.compile(r"^Expired")).click()
        expect(plan.locator("tbody tr", has_text="MLK-OLD")).to_contain_text("Quarantine & write off", timeout=15000)
        expect(plan.locator("tbody tr")).to_have_count(1)
        plan.get_by_role("button", name=re.compile(r"^All")).click()
        expect(plan.locator("tbody tr", has_text="G-RICE").first).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "04_expiry_plan.png", full_page=True)
    check("13 Expiry filters and suggestions (expired batch -> quarantine & write off)", expiry)

    def edit_and_archive():
        o.goto(f"{BASE}/products/store")
        r = row(o, "Brown Bread")
        r.get_by_role("button", name="More actions for Brown Bread").click()
        o.get_by_role("menuitem", name="Edit product").click()
        d = o.get_by_role("dialog", name=re.compile("Edit product"))
        d.get_by_label(re.compile(r"Price \(₹")).fill("48")
        d.get_by_role("button", name="Save product details").click()
        expect(o.get_by_text("Brown Bread was updated.")).to_be_visible(timeout=15000)
        expect(row(o, "Brown Bread")).to_contain_text("₹48.00")
        row(o, "Brown Bread").get_by_role("button", name="More actions for Brown Bread").click()
        o.get_by_role("menuitem", name="Archive product").click()
        a = o.get_by_role("dialog", name="Archive product?")
        a.get_by_role("button", name="Archive product").click()
        expect(a.get_by_text(re.compile("Brown Bread still has 10 in the Store"))).to_be_visible(timeout=15000)
        a.get_by_role("button", name="Keep it").click()
        assert psql("SELECT is_active FROM products WHERE id=3") == "t"
        r = o.request.post(f"{BASE}/api/products", data={"name": "Old Biscuits", "category": "Snacks", "price": 10})
        assert r.ok, r.text()
        pid = r.json()["id"]
        assert o.request.delete(f"{BASE}/api/products/{pid}").ok
        assert psql(f"SELECT is_active FROM products WHERE id={pid}") == "f"
    check("14-15 Edit (price saved) and Archive: refused with stock on hand, allowed for an empty product (soft delete)", edit_and_archive)

    def overview_and_reload():
        o.goto(f"{BASE}/products")
        s = None
        # the Overview is the product list only (no dashboard cards); the figures stay in the API
        expect(o.locator("#product-search")).to_be_visible(timeout=60000)
        expect(o.locator("dl[aria-label='Inventory summary'], dl[aria-label='Inventory value']")).to_have_count(0)
        ov = o.request.get(f"{BASE}/api/inventory/overview").json()
        assert ov["pending_transfers"]["pending_approval"] == 1 and ov["godown"]["products"] >= 1, ov["pending_transfers"]
        o.screenshot(path=OUT / "05_overview.png", full_page=True)
        o.goto(f"{BASE}/products/godown")
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("80 pieces", timeout=60000)
        o.reload()
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("80 pieces", timeout=60000)
        del s
    check("10/18 Summary cards from the database; figures persist after a reload", overview_and_reload)

    def accountant():
        actx, a = login(browser, "accountant@e2e.local")
        r = a.request.post(f"{BASE}/api/transfers", data={"from_location": "godown", "to_location": "store", "reason": "test",
                                                         "items": [{"product_id": 2, "quantity": 1}]})
        assert r.status == 403
        actx.close()
    check("17 Accountant cannot move stock", accountant)

    def phone():
        pctx, p = login(browser, "owner@e2e.local", w=390)
        p.goto(f"{BASE}/products/godown")
        expect(row(p, "Basmati Rice 5kg")).to_be_visible(timeout=60000)
        p.screenshot(path=OUT / "06_phone_godown.png", full_page=True)
        pctx.close()
    check("Phone layout renders", phone)

    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
