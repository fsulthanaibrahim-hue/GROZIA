"""Stock Transfers page in the browser (ISOLATED stack, seed_cashier.py; Basmati Rice id 2 has 3 in the Store).
Godown gets 100 (batch G-R). Manager requests 30 of batch G-R with the New transfer form -> Owner approves -> Manager
dispatches -> Manager receives 27 + 2 damaged + 1 missing. A second request is rejected with a reason. Accountant reads
only, Cashier has no access; an API failure shows an error with Retry, not an empty list."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_transfers2"
OUT.mkdir(exist_ok=True)
problems, passed = [], []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        msg = " | ".join(str(e).splitlines()[:5])[:700] or repr(e)
        problems.append(f"{name}: {msg}")
        print("FAIL", name, msg, flush=True)


def login(browser, email, w=1440):
    ctx = browser.new_context(viewport={"width": w, "height": 950})
    ctx.set_default_navigation_timeout(120000)
    page = ctx.new_page()
    who = email.split("@")[0]
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409|503) \(", m.text) and problems.append(f"[{who}] console: {m.text[:250]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", lambda r: r.status >= 400 and "/api/" in r.url and r.status not in (403, 409, 503)
            and problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}"))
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


st = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    mctx, m = login(browser, "manager@e2e.local")

    def setup():
        r = o.request.post(f"{BASE}/api/inventory/products/2/stock", data={
            "kind": "received", "location": "godown", "quantity": 100, "batch_number": "G-R", "unit_cost": "52",
            "manufactured_on": (date.today() - timedelta(days=5)).isoformat(), "expires_on": (date.today() + timedelta(days=60)).isoformat()})
        assert r.ok, r.text()
        assert stock() == "3/100"
    check("Setup: Godown 100 (batch G-R), Store 3", setup)

    def create():
        m.goto(f"{BASE}/products/transfers")
        expect(m.get_by_role("heading", name="Transfer History")).to_be_visible(timeout=60000)
        m.get_by_role("button", name="New transfer").first.click()
        d = m.get_by_role("dialog", name="New stock transfer")
        expect(d.get_by_text("Given when saved (TR-…)")).to_be_visible()
        expect(d.get_by_text("manager@e2e.local")).to_be_visible()
        d.get_by_role("button", name="Add Basmati Rice 5kg").click()
        sel = d.get_by_label("Batch of Basmati Rice 5kg")
        expect(sel.locator("option", has_text="G-R")).to_have_count(1, timeout=15000)
        sel.select_option(value=sel.locator("option", has_text="G-R").get_attribute("value"))
        d.get_by_label("Units of Basmati Rice 5kg").fill("101")
        d.get_by_label("Reason").fill("Shelf running low")
        d.get_by_role("button", name="Send for Owner approval").click()
        expect(d.get_by_text("Basmati Rice 5kg: batch G-R has only 100 left.")).to_be_visible()
        d.get_by_label("Units of Basmati Rice 5kg").fill("30")
        m.screenshot(path=OUT / "01_new_transfer.png")
        d.get_by_role("button", name="Send for Owner approval").click()
        m.wait_for_url(re.compile(r"/products/transfers/\d+\?created=1"), timeout=30000)
        st["tid"] = m.url.split("/transfers/")[1].split("?")[0]
        expect(m.get_by_text(re.compile(r"Transfer TR-\d{5} saved and sent to the Owner"))).to_be_visible()
        expect(m.get_by_text("Requested batch:")).to_be_visible()
        assert stock() == "3/100"
    check("1 Manager creates Godown -> Store 30 of batch G-R (101 refused in the form); nothing moves yet", create)

    def approve():
        o.goto(f"{BASE}/products/transfers")
        o.get_by_role("button", name=re.compile("waiting for your approval")).click()
        o.locator("main tbody tr", has_text=f"TR-{int(st['tid']):05d}").get_by_role("link", name=re.compile("View transfer")).click()
        o.get_by_role("button", name="Approve", exact=True).click()
        o.get_by_role("dialog").get_by_role("button", name="Approve transfer").click()
        expect(o.get_by_text(re.compile(r"approved\. The Manager can dispatch it now"))).to_be_visible(timeout=15000)
        assert stock() == "3/100"
    check("Owner approves from the list (pending banner -> detail -> confirm)", approve)

    def dispatch_receive():
        m.goto(f"{BASE}/products/transfers/{st['tid']}")
        m.get_by_role("button", name="Dispatch").click()
        m.get_by_role("dialog").get_by_role("button", name="Confirm dispatch").click()
        expect(m.get_by_text(re.compile(r"dispatched: 30 unit\(s\) left the Godown"))).to_be_visible(timeout=15000)
        assert stock() == "3/70", stock()
        m.get_by_role("button", name="Receive at the Store").click()
        d = m.get_by_role("dialog")
        d.get_by_label("Received units of Basmati Rice 5kg").fill("27")
        d.get_by_role("button", name="Confirm receipt").click()
        expect(d.get_by_text(re.compile("must equal the 30 dispatched"))).to_be_visible()
        d.get_by_label("Damaged units of Basmati Rice 5kg").fill("2")
        d.get_by_label("Missing units of Basmati Rice 5kg").fill("1")
        d.get_by_label(re.compile("Note")).fill("2 bags torn, 1 short")
        d.get_by_role("button", name="Confirm receipt").click()
        expect(m.get_by_text(re.compile(r"received: 27 unit\(s\) added to the Store\. The discrepancy was reported"))).to_be_visible(timeout=15000)
        assert stock() == "30/70", stock()                    # 103 - 3 lost in transit; nothing created
        expect(m.get_by_text("Received with discrepancy").first).to_be_visible()
        expect(m.get_by_text(re.compile(r"Godown: 100 pieces → 70 pieces"))).to_be_visible()
        expect(m.get_by_text(re.compile(r"Store: 3 pieces → 30 pieces"))).to_be_visible()
        assert psql("SELECT remaining_quantity FROM stock_batches WHERE product_id=2 AND batch_number='G-R' AND location_id=1") == "27"
        assert m.request.post(f"{BASE}/api/transfers/{st['tid']}/receive", data={"items": [{"product_id": 2, "received": 30}]}).status == 409
        assert m.request.post(f"{BASE}/api/transfers/{st['tid']}/dispatch", data={}).status == 409
        m.screenshot(path=OUT / "02_detail.png", full_page=True)
    check("4-7,10-12 Dispatch then receive 27 + 2 damaged + 1 missing; before/after shown; repeat dispatch/receipt refused", dispatch_receive)

    def reject():
        r = m.request.post(f"{BASE}/api/transfers", data={"from_location": "store", "to_location": "godown", "reason": "Too much on the shelf",
                                                         "items": [{"product_id": 2, "quantity": 5}]})
        assert r.status == 201
        o.goto(f"{BASE}/products/transfers/{r.json()['id']}")
        o.get_by_role("button", name="Reject").click()
        d = o.get_by_role("dialog")
        d.get_by_role("button", name="Reject transfer").click()
        expect(d.get_by_text("Give the reason (at least 3 characters).")).to_be_visible()
        d.get_by_label("Reason").fill("Keep it on the shelf this week")
        d.get_by_role("button", name="Reject transfer").click()
        expect(o.get_by_text(re.compile("rejected. The requester has been told why"))).to_be_visible(timeout=15000)
        assert stock() == "30/70"
    check("2-3 Store -> Godown request, rejected with a mandatory reason; stock unchanged", reject)

    def filters_and_search():
        o.goto(f"{BASE}/products/transfers")
        sel = o.get_by_label("Status")
        expect(sel.locator("option", has_text="With discrepancy (1)")).to_have_count(1, timeout=60000)
        expect(sel.locator("option", has_text="Rejected (1)")).to_have_count(1)
        expect(sel.locator("option", has_text="All transfers (2)")).to_have_count(1)
        # every column of the history: ref, products, quantity, from -> to, date, status
        row = o.locator("main tbody tr", has_text=f"TR-{int(st['tid']):05d}")
        for txt in ("Basmati Rice 5kg", "27 units", "Godown", "Store", "Received with discrepancy", "2 damaged, 1 missing"):
            expect(row).to_contain_text(txt)
        expect(o.locator("main tbody tr", has_text="Rejected")).to_contain_text("Keep it on the shelf this week")
        sel.select_option("rejected")
        expect(o.locator("main tbody tr")).to_have_count(1, timeout=15000)
        sel.select_option("")
        o.get_by_placeholder("TR-00012 or product").fill(f"TR-{int(st['tid']):05d}")
        expect(o.locator("main tbody tr")).to_have_count(1, timeout=15000)
        o.get_by_placeholder("TR-00012 or product").fill("no such thing")
        expect(o.get_by_text("No transfer matches")).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "03_list.png", full_page=True)
    check("Status counts from the database, filters and search work", filters_and_search)

    def api_error():
        o.route(re.compile(r".*/api/transfers\?.*"), lambda route: route.fulfill(status=503, content_type="application/json",
                                                                                   body='{"detail":"Database is unavailable. Please try again shortly."}'))
        o.goto(f"{BASE}/products/transfers")
        expect(o.get_by_text(re.compile("The transfers could not be loaded: Database is unavailable"))).to_be_visible(timeout=60000)
        expect(o.get_by_text("No transfers here")).to_have_count(0)
        expect(o.get_by_label("Status").locator("option", has_text="(0)")).to_have_count(0)
        o.unroute(re.compile(r".*/api/transfers\?.*"))
        o.get_by_role("button", name="Try again").click()
        expect(o.locator("main tbody tr").first).to_be_visible(timeout=30000)
    check("An API failure shows the error with Try again (no empty list, no zero counts); retry recovers", api_error)

    def roles():
        actx, a = login(browser, "accountant@e2e.local")
        a.goto(f"{BASE}/products/transfers")
        expect(a.locator("main tbody tr").first).to_be_visible(timeout=60000)
        expect(a.get_by_role("button", name="New transfer")).to_have_count(0)
        a.goto(f"{BASE}/products/transfers/{st['tid']}")
        expect(a.get_by_text("Received with discrepancy").first).to_be_visible(timeout=60000)
        for name in ("Approve", "Dispatch", "Receive at the Store", "Cancel transfer"):
            expect(a.get_by_role("button", name=name)).to_have_count(0)
        assert a.request.post(f"{BASE}/api/transfers", data={"from_location": "godown", "to_location": "store", "reason": "test",
                                                            "items": [{"product_id": 2, "quantity": 1}]}).status == 403
        actx.close()
        cctx, c = login(browser, "cashier@e2e.local")
        expect(c.get_by_role("link", name="Stock Transfers")).to_have_count(0)
        assert c.request.get(f"{BASE}/api/transfers").status == 403
        c.goto(f"{BASE}/products/transfers")
        c.wait_for_url(re.compile(r"/403"), timeout=60000)
        cctx.close()
    check("13 Accountant reads only (no buttons, POST 403); Cashier has no access", roles)

    mctx.close()
    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
