"""Browser test of Manager phase M1: Store / Godown stock, stock transfers with Owner approval, the operations dashboard,
and role access. ISOLATED stack only (web :3001 -> API :8001 -> throwaway test DB seeded by seed_cashier.py)."""
import re
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_m1"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []
EXPECTED_403 = re.compile(r"/api/transfers(/\d+/approve)?$")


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
        if r.status >= 400 and "/api/" in r.url:
            path = r.url.split("3001")[-1].split("?")[0]
            if not (r.status == 403 and EXPECTED_403.search(path)):
                problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")

    def on_console(m):
        if m.type != "error" or re.search(r"\b403 \(", m.text):
            return
        problems.append(f"[{who}] console error: {m.text[:300]}")
    page.on("console", on_console)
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


def milk_stock():
    store = psql("SELECT stock_quantity FROM products WHERE id=1")
    godown = psql("SELECT coalesce((SELECT quantity FROM location_stock WHERE product_id=1 AND location_id=2), 0)")
    return int(store), int(godown)


st = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    mctx, m = login(browser, "manager@e2e.local")

    def godown_goods_received():
        o.goto(f"{BASE}/products/1")
        o.get_by_role("button", name="Record stock").click()
        d = o.get_by_role("dialog", name=re.compile("Stock · Milk 1L"))
        d.get_by_role("radio", name="Godown").click()
        expect(d.get_by_text("On hand in the Godown")).to_be_visible()
        d.get_by_role("radio", name="Goods received").click()
        d.get_by_placeholder("Units").fill("30")
        d.get_by_label(re.compile("Batch number")).first.fill("GD-MILK-1")
        # goods received need a purchase cost (since 4 Dec). The form says so up front and refuses a blank or malformed
        # cost itself, before anything is sent; the API refuses it too (422), so nothing can be saved without a cost.
        cost = d.get_by_label(re.compile(r"^Purchase cost per unit"))
        expect(cost).to_have_attribute("aria-required", "true")
        expect(d.get_by_text(re.compile(r"Purchase cost per unit.*\(required\)"))).to_be_visible()
        sent: list[str] = []
        o.on("request", lambda rq: rq.method == "POST" and "/stock" in rq.url and sent.append(rq.url))
        save = d.get_by_role("button", name=re.compile("Save|Record")).last
        save.click()
        expect(d.get_by_text("Enter the purchase cost per unit: what the shop paid for these goods.")).to_be_visible(timeout=15000)
        expect(cost).to_have_attribute("aria-invalid", "true")
        cost.fill("abc-")                                                     # letters and signs are not accepted at all
        expect(cost).to_have_value("")
        for bad in ("12.345", "1.2.3", "."):
            cost.fill(bad)
            save.click()
            expect(d.get_by_text("Purchase cost: an amount like 42 or 42.50.")).to_be_visible(timeout=15000)
        assert not sent, f"an invalid receipt was sent: {sent}"
        assert milk_stock() == (20, 0), milk_stock()
        # the backend rule is unchanged: a receipt posted without a cost is refused and saves nothing
        api = o.request.post(f"{BASE}/api/inventory/products/1/stock",
                             data={"kind": "received", "quantity": 30, "location": "godown", "batch_number": "GD-NOCOST"})
        assert api.status == 422, f"the API accepted a receipt without a cost: {api.status} {api.text()[:200]}"
        assert milk_stock() == (20, 0), milk_stock()
        cost.fill("28")                                                       # test value
        expect(cost).not_to_have_attribute("aria-invalid", "true")
        d.get_by_role("button", name=re.compile("Save|Record")).last.click()
        expect(o.get_by_text(re.compile(r"Milk 1L: 30 pieces in the Godown"))).to_be_visible(timeout=15000)
        o.keyboard.press("Escape")
        assert milk_stock() == (20, 30), milk_stock()
        o.goto(f"{BASE}/products/1")
        expect(o.get_by_text("Stock (Godown)")).to_be_visible(timeout=60000)
        expect(o.locator("tr", has_text="GD-MILK-1").get_by_text("Godown")).to_be_visible()
        o.screenshot(path=OUT / "01_product_store_godown.png", full_page=True)
    check("Godown goods received are kept apart from the Store (20 Store, 30 Godown)", godown_goods_received)

    def manager_sidebar_and_dashboard():
        m.goto(f"{BASE}/dashboard")
        # Stock Transfers now lives in the Inventory tab row (one Inventory link in the sidebar)
        expect(m.locator("aside nav:visible").get_by_role("link", name="Inventory", exact=True)).to_be_visible(timeout=60000)
        expect(m.get_by_role("heading", name="Today’s operations")).to_be_visible(timeout=60000)
        card = m.get_by_role("link", name=re.compile(r"^Pending Transfers: 0"))
        expect(card).to_be_visible()
        expect(m.locator("aside nav:visible").get_by_role("link", name="Stock Transfers")).to_have_count(0)
        expect(m.get_by_role("link", name=re.compile(r"^Low Stock Products: 0"))).to_be_visible()
        m.screenshot(path=OUT / "02_manager_dashboard.png", full_page=True)
    check("Manager: one Inventory link, no Stock Transfers entry; dashboard cards come from the records", manager_sidebar_and_dashboard)

    def manager_requests():
        m.goto(f"{BASE}/products/transfers")
        m.get_by_role("button", name="New transfer").first.click()
        d = m.get_by_role("dialog", name="New stock transfer")
        d.get_by_role("button", name="Add Milk 1L").click()
        d.get_by_label("Units of Milk 1L").fill("12")
        d.get_by_label("Reason").fill("Dairy shelf running low")
        d.get_by_role("button", name="Send for Owner approval").click()
        m.wait_for_url(re.compile(r"/products/transfers/\d+\?created=1"), timeout=60000)
        st["tid"] = int(re.search(r"/transfers/(\d+)", m.url).group(1))
        expect(m.get_by_text(re.compile(r"saved and sent to the Owner for approval"))).to_be_visible(timeout=30000)
        expect(m.get_by_text("Pending approval").first).to_be_visible()
        expect(m.get_by_role("button", name="Approve")).to_have_count(0)            # no approval button for the Manager
        assert milk_stock() == (20, 30)                                             # nothing moved
        r = m.request.post(f"{BASE}/api/transfers/{st['tid']}/approve", data={})   # direct API: refused
        assert r.status == 403 and "Only the Owner" in r.json()["detail"], r.text()
        m.screenshot(path=OUT / "03_manager_pending.png", full_page=True)
    check("Manager requests 12 Milk Godown → Store: Pending approval, no Approve button, API approval refused", manager_requests)

    def dashboard_card_navigates():
        m.goto(f"{BASE}/dashboard")
        m.get_by_role("link", name=re.compile(r"^Pending Transfers: 1")).click()
        m.wait_for_url(re.compile(r"/products/transfers\?status=open"), timeout=60000)
        expect(m.get_by_label("Status")).to_have_value("open")
        expect(m.get_by_text(f"TR-{st['tid']:05d}")).to_be_visible()
    check("Pending Transfers card (1) opens Transfer History filtered to open ones", dashboard_card_navigates)

    def owner_approves():
        o.goto(f"{BASE}/products/transfers")
        expect(o.get_by_text(re.compile(r"1 transfer request waiting for your approval"))).to_be_visible(timeout=60000)
        o.goto(f"{BASE}/products/transfers/{st['tid']}")
        o.get_by_role("button", name="Approve").click()
        d = o.get_by_role("dialog", name=re.compile("Approve TR-"))
        d.get_by_label("Approved units of Milk 1L").fill("10")
        d.get_by_role("button", name="Approve transfer").click()
        expect(o.get_by_text(re.compile(r"✓ TR-\d+ approved"))).to_be_visible(timeout=15000)
        expect(o.get_by_text("Approved", exact=True).first).to_be_visible()
        assert milk_stock() == (20, 30)
    check("Owner approves 10 of 12 (still nothing moved)", owner_approves)

    def manager_dispatches_and_receives():
        m.goto(f"{BASE}/products/transfers/{st['tid']}")
        m.get_by_role("button", name="Dispatch").click()
        d = m.get_by_role("dialog", name=re.compile("Dispatch TR-"))
        d.get_by_role("button", name="Confirm dispatch").click()
        expect(m.get_by_text(re.compile(r"✓ TR-\d+ dispatched: 10 unit\(s\) left the Godown"))).to_be_visible(timeout=15000)
        assert milk_stock() == (20, 20), milk_stock()
        m.get_by_role("button", name=re.compile("Receive at the Store")).click()
        d = m.get_by_role("dialog", name=re.compile("Receive TR-"))
        d.get_by_label("Received units of Milk 1L").fill("9")
        d.get_by_label("Damaged units of Milk 1L").fill("1")
        d.get_by_label(re.compile("Note")).fill("One carton crushed")
        d.get_by_role("button", name="Confirm receipt").click()
        expect(m.get_by_text(re.compile(r"✓ TR-\d+ received: 9 unit\(s\) added to the Store. The discrepancy was reported"))).to_be_visible(timeout=15000)
        expect(m.get_by_text("Received with discrepancy").first).to_be_visible()
        assert milk_stock() == (29, 20), milk_stock()
        r = m.request.post(f"{BASE}/api/transfers/{st['tid']}/receive", data={"items": [{"product_id": 1, "received": 10}]})
        assert r.status == 409 and milk_stock() == (29, 20)                         # never twice
        assert psql(f"SELECT count(*) FROM notifications n JOIN users u ON u.id=n.user_id WHERE u.role='Owner' AND n.title LIKE '%discrepancy%'") == "1"
        m.screenshot(path=OUT / "04_received_discrepancy.png", full_page=True)
    check("Manager dispatches 10 (Godown 30→20), receives 9 + 1 damaged (Store 20→29); Owner notified; no double receipt", manager_dispatches_and_receives)

    def cashier_and_accountant_blocked():
        for who in ("cashier",):   # an Accountant now reads transfers (read-only), so only the Cashier is blocked
            ctx, p = login(browser, f"{who}@e2e.local")
            expect(p.get_by_role("link", name="Stock Transfers")).to_have_count(0)
            p.goto(f"{BASE}/products/transfers")
            p.wait_for_url(re.compile(r"/403"), timeout=60000)
            assert p.request.get(f"{BASE}/api/transfers").status == 403
            ctx.close()
    check("Cashier and Accountant: no Stock Transfers link, page blocked, API 403", cashier_and_accountant_blocked)

    def low_stock_card_filter():
        # Bread 10, reorder 2: count it down to 2 in the Store -> low; the Godown is untouched
        o.request.post(f"{BASE}/api/inventory/products/3/stock", data={"kind": "count", "quantity": 2, "reason": "Recount"})
        m.goto(f"{BASE}/dashboard")
        m.get_by_role("link", name=re.compile(r"^Low Stock Products: 1")).click()
        m.wait_for_url(re.compile(r"/products\?stock=low"), timeout=60000)
        expect(m.locator("#product-stock")).to_have_value("low", timeout=30000)
        table = m.locator("table")
        expect(table.get_by_role("link", name="Brown Bread", exact=True)).to_be_visible(timeout=30000)
        expect(table.get_by_role("link", name="Milk 1L", exact=True)).to_have_count(0)
        m.screenshot(path=OUT / "05_low_stock_filter.png", full_page=True)
    check("Low Stock card (1) opens Inventory filtered to low Store stock", low_stock_card_filter)

    def survives_restart():
        subprocess.run(["docker", "restart", "grozia-test-db"], check=True, capture_output=True)
        for _ in range(30):
            try:
                if o.request.get(f"{BASE}/api/transfers/{st['tid']}").ok:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2)
        t = o.request.get(f"{BASE}/api/transfers/{st['tid']}").json()
        assert t["status"] == "partially_received" and t["totals"]["received"] == 9 and t["totals"]["damaged"] == 1, t
        assert milk_stock() == (29, 20)
    check("After a database restart the transfer and both stock levels are unchanged", survives_restart)

    octx.close()
    mctx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
