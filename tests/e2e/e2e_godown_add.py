"""Godown Add Stock + Move to Store + zero-stock rows (ISOLATED stack; seed_cashier.py: Basmati Rice id 2 has 3 in
the Store). Scenarios 1-12 of the brief."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_godown_add"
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


def levels(pid):
    return psql(f"SELECT coalesce(p.stock_quantity,-1) || '/' || coalesce((SELECT quantity FROM location_stock WHERE product_id={pid} AND location_id=2),0) FROM products p WHERE id={pid}")


def row(page, name):
    return page.locator("tbody > tr", has_text=name).first


def add_stock(page, name, qty_, batch, exp_days, cost):
    d = page.get_by_role("region", name="Add stock to the Godown")
    if name:
        d.get_by_label("Search products").fill(name)
        d.get_by_role("button", name=re.compile(re.escape(name))).first.click()
    d.get_by_label(re.compile("Quantity to add")).fill(str(qty_))
    d.get_by_label(re.compile("Batch number")).fill(batch)
    d.get_by_label(re.compile("Manufacturing date")).fill((date.today() - timedelta(days=3)).isoformat())
    d.get_by_label(re.compile("Expiry date")).fill((date.today() + timedelta(days=exp_days)).isoformat())
    d.get_by_label(re.compile("Purchase cost")).fill(str(cost))
    d.get_by_role("button", name="Add stock", exact=True).click()


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")

    def s1_s2():
        o.goto(f"{BASE}/products/godown")
        o.get_by_role("button", name="Add stock").first.click()
        add_stock(o, "Basmati Rice 5kg", 60, "RICE-A", 40, 400)
        expect(o.get_by_text(re.compile(r"Added 60 pieces of Basmati Rice 5kg to the Godown \(batch RICE-A\): 60 pieces there now"))).to_be_visible(timeout=20000)
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("60 pieces", timeout=15000)
        # a second batch for the same product, from the row menu
        row(o, "Basmati Rice 5kg").get_by_role("button", name="More actions for Basmati Rice 5kg").click()
        o.get_by_role("menuitem", name="Add stock").click()
        add_stock(o, None, 40, "RICE-B", 120, 410)
        expect(o.get_by_text(re.compile(r"Added 40 pieces .* \(batch RICE-B\): 100 pieces there now"))).to_be_visible(timeout=20000)
        assert levels(2) == "3/100", levels(2)
        assert psql("SELECT string_agg(batch_number||':'||remaining_quantity||':'||unit_cost, ',' ORDER BY batch_number) FROM stock_batches WHERE product_id=2 AND location_id=2") == "RICE-A:60:400.00,RICE-B:40:410.00"
        # the same batch number again is refused (no duplicate stock)
        row(o, "Basmati Rice 5kg").get_by_role("button", name="More actions for Basmati Rice 5kg").click()
        o.get_by_role("menuitem", name="Add stock").click()
        add_stock(o, None, 5, "RICE-B", 120, 410)
        panel = o.get_by_role("region", name="Add stock to the Godown")
        expect(panel.get_by_text(re.compile("already has a batch numbered RICE-B in the Godown"))).to_be_visible(timeout=15000)
        panel.get_by_role("button", name="Cancel").click()
        assert levels(2) == "3/100"
    check("1-2 Add Stock to an existing product (header and row), a second batch; duplicate batch refused", s1_s2)

    def s3():
        o.goto(f"{BASE}/products/godown")
        o.get_by_role("button", name="Add stock").first.click()
        d = o.get_by_role("region", name="Add stock to the Godown")
        d.get_by_role("button", name="New product").click()
        f = o.get_by_role("region", name="Add product")
        f.get_by_label("Product name").fill("Sunflower Oil 1L")
        f.get_by_label(re.compile(r"Price \(₹")).fill("180")
        f.get_by_role("button", name="Save product").click()
        expect(d.get_by_text("Category: Dairy")).to_be_visible(timeout=20000)    # the new product is selected
        add_stock(o, None, 24, "SUN-1", 200, 140)
        expect(o.get_by_text(re.compile(r"Added 24 pieces of Sunflower Oil 1L to the Godown"))).to_be_visible(timeout=20000)
        pid = psql("SELECT id FROM products WHERE name='Sunflower Oil 1L'")
        assert levels(pid) == "-1/24", levels(pid)                                # not for sale: Store never stocked
        assert psql("SELECT count(*) FROM products WHERE name='Sunflower Oil 1L'") == "1"
    check("3 New product through the product form, then its stock into the Godown", s3)

    def s4_to_s7():
        o.goto(f"{BASE}/products/godown")
        row(o, "Basmati Rice 5kg").get_by_role("button", name="Move to Store").click()
        d = o.get_by_role("dialog", name="Move to Store")
        expect(d.get_by_label("Batch RICE-A")).to_be_checked(timeout=15000)
        d.get_by_label(re.compile("Quantity to move")).fill("25")
        d.get_by_role("button", name=re.compile("Move 25 pieces now")).click()
        expect(o.get_by_text(re.compile(r"Moved 25 pieces of Basmati Rice 5kg \(batch RICE-A\)"))).to_be_visible(timeout=20000)
        assert levels(2) == "28/75"
        # move ALL of each remaining batch
        for b, n in (("RICE-A", 35), ("RICE-B", 40)):
            row(o, "Basmati Rice 5kg").get_by_role("button", name="Move to Store").click()
            d = o.get_by_role("dialog", name="Move to Store")
            d.get_by_label(f"Batch {b}").check()
            d.get_by_label("Move all available stock of this batch").check()
            expect(d.get_by_label(re.compile("Quantity to move"))).to_have_value(str(n))
            d.get_by_role("button", name=re.compile(f"Move {n} pieces now")).click()
            expect(o.get_by_text(re.compile(rf"Moved {n} pieces"))).to_be_visible(timeout=20000)
        assert levels(2) == "103/0", levels(2)
        r = row(o, "Basmati Rice 5kg")
        expect(r).to_contain_text("0 pieces")
        expect(r).to_contain_text("Out of stock")
        expect(r).to_contain_text("used up")
        expect(r.get_by_role("button", name="Move to Store")).to_be_disabled()
        o.reload()
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("Out of stock", timeout=60000)
        o.screenshot(path=OUT / "01_godown_zero.png", full_page=True)
        assert psql("SELECT count(*) FROM stock_batches WHERE product_id=2 AND location_id=2") == "2"   # batches kept, at 0
        o.goto(f"{BASE}/products/store")
        expect(row(o, "Basmati Rice 5kg")).to_contain_text("103 pieces", timeout=60000)
    check("4-7 Move part, then all (Move all available stock); Godown row stays at 0, Out of stock; Store shows 103", s4_to_s7)

    def s8_s9_s10():
        o.goto(f"{BASE}/products/godown")
        row(o, "Basmati Rice 5kg").get_by_role("button", name="More actions for Basmati Rice 5kg").click()
        o.get_by_role("menuitem", name="Add stock").click()
        add_stock(o, None, 10, "RICE-C", 60, 405)
        expect(o.get_by_text(re.compile(r"\(batch RICE-C\): 10 pieces there now"))).to_be_visible(timeout=20000)
        row(o, "Basmati Rice 5kg").get_by_role("button", name="Move to Store").click()
        d = o.get_by_role("dialog", name="Move to Store")
        d.get_by_label(re.compile("Quantity to move")).fill("4")
        d.get_by_role("button", name=re.compile("Move 4 pieces now")).click()
        expect(o.get_by_text(re.compile(r"Moved 4 pieces .* \(batch RICE-C\)"))).to_be_visible(timeout=20000)
        assert levels(2) == "107/6"
        row(o, "Basmati Rice 5kg").get_by_role("button", name="More actions for Basmati Rice 5kg").click()
        o.get_by_role("menuitem", name="Stock history").click()
        o.wait_for_url(re.compile(r"/products/movements\?product_id=2"), timeout=30000)
        sec = o.get_by_role("region", name="Stock movements")
        expect(sec.locator("tbody tr").first).to_contain_text("RICE-C", timeout=20000)
        expect(sec).not_to_contain_text("Brown Bread")
        assert psql("SELECT expires_on FROM stock_batches WHERE product_id=2 AND batch_number='RICE-B' AND location_id=1") == \
            psql("SELECT expires_on FROM stock_batches WHERE product_id=2 AND batch_number='RICE-B' AND location_id=2")
    check("8-10 Re-stock the zero row, move again; stock history per product; batch expiry kept", s8_s9_s10)

    def s11():
        mctx, m = login(browser, "manager@e2e.local")
        m.goto(f"{BASE}/products/godown")
        row(m, "Basmati Rice 5kg").get_by_role("button", name="Move to Store").click()
        d = m.get_by_role("dialog", name="Move to Store")
        d.get_by_label("Move all available stock of this batch").check()
        d.get_by_role("button", name="Send transfer request").click()
        expect(m.get_by_text(re.compile(r"Transfer TR-\d{5} requested: 6 pieces"))).to_be_visible(timeout=20000)
        assert levels(2) == "107/6"                        # waits for the Owner
        mctx.close()
        cctx, c = login(browser, "cashier@e2e.local")
        c.goto(f"{BASE}/products/godown")
        expect(c.get_by_text("The Godown is managed by the Owner and the Store Manager.")).to_be_visible(timeout=60000)
        assert c.request.post(f"{BASE}/api/inventory/products/2/stock", data={"kind": "received", "location": "godown", "quantity": 1}).status == 403
        cctx.close()
    check("11 Manager's move waits for approval; Cashier cannot add stock or see the Godown", s11)

    def s12():
        o.goto(f"{BASE}/products/godown")
        ui = {}
        for name in ("Basmati Rice 5kg", "Sunflower Oil 1L"):
            text = row(o, name).inner_text()
            ui[name] = int(re.search(r"(\d+) pieces", text).group(1))
        db = {"Basmati Rice 5kg": int(levels(2).split("/")[1]),
              "Sunflower Oil 1L": int(levels(psql("SELECT id FROM products WHERE name='Sunflower Oil 1L'")).split("/")[1])}
        assert ui == db, (ui, db)
    check("12 Godown figures on screen match the database", s12)

    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
