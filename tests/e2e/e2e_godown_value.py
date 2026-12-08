"""Godown valuation and in-page Add product / Add stock forms (ISOLATED stack, fresh seed_cashier.py)."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_godown_value"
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


def godown_value_db():
    """Godown value straight from the tables: batches at their own cost + units in no batch at the product cost."""
    return float(psql("""
      SELECT coalesce((SELECT sum(b.remaining_quantity * b.unit_cost) FROM stock_batches b JOIN products p ON p.id=b.product_id
                       WHERE b.location_id=2 AND b.remaining_quantity>0 AND b.unit_cost IS NOT NULL AND p.is_active), 0)
           + coalesce((SELECT sum((l.quantity - coalesce((SELECT sum(remaining_quantity) FROM stock_batches WHERE product_id=l.product_id AND location_id=2), 0)) * p.cost_price)
                       FROM location_stock l JOIN products p ON p.id=l.product_id WHERE l.location_id=2 AND p.is_active AND p.cost_price IS NOT NULL), 0)"""))


def money(text):
    return float(re.search(r"₹([\d,]+\.\d\d)", text).group(1).replace(",", ""))


NO_NESTED_SCROLL = """(el) => {
  const all = [el, ...el.querySelectorAll('*')];
  return all.filter(n => { const s = getComputedStyle(n); return /(auto|scroll)/.test(s.overflowY) && n.scrollHeight > n.clientHeight + 1
                           && n.tagName !== 'SELECT' && n.tagName !== 'TEXTAREA'; }).map(n => n.tagName + '.' + n.className.slice(0, 60));
}"""


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    ctx.set_default_navigation_timeout(120000)
    o = ctx.new_page()
    o.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(|ERR_NAME_NOT_RESOLVED", m.text) and problems.append(f"console: {m.text[:200]}"))
    o.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    o.on("response", lambda r: r.status >= 500 and "/api/" in r.url and problems.append(f"HTTP {r.status} {r.url}"))
    o.goto(f"{BASE}/login")
    o.fill("#login-email", "owner@e2e.local")
    o.fill("#login-password", "password123")
    o.click("button[type=submit]")
    o.wait_for_url(re.compile("/dashboard"), timeout=120000)

    def panel_position_and_scroll(name):
        panel = o.get_by_role("region", name=name)
        expect(panel).to_be_visible(timeout=15000)
        assert o.get_by_role("dialog").count() == 0, "opened as a pop-up"
        table_or_list = o.get_by_role("region", name="Godown inventory")
        pb, lb = panel.bounding_box(), table_or_list.bounding_box()
        header = o.get_by_role("heading", name="Godown inventory").bounding_box()
        assert header["y"] < pb["y"] < lb["y"], (header, pb, lb)             # below the header, above the list
        nested = panel.evaluate(NO_NESTED_SCROLL)
        assert nested == [], f"inner scroll areas: {nested}"
        return panel

    def add_stock_inline():
        o.goto(f"{BASE}/products/godown")
        expect(o.get_by_role("heading", name="Godown inventory")).to_be_visible(timeout=60000)
        o.get_by_role("button", name="Add stock", exact=True).first.click()
        panel = panel_position_and_scroll("Add stock to the Godown")
        o.screenshot(path=OUT / "01_add_stock_inline.png", full_page=True)
        for batch, n, cost in (("RICE-A", 60, 400), ("RICE-B", 40, 410)):
            if batch == "RICE-B":
                o.get_by_role("button", name="Add stock", exact=True).first.click()
                panel = panel_position_and_scroll("Add stock to the Godown")
            panel.get_by_label("Search products").fill("Basmati Rice 5kg")
            panel.get_by_role("button", name=re.compile("Basmati Rice 5kg")).first.click()
            panel.get_by_label(re.compile("Quantity to add")).fill(str(n))
            panel.get_by_label(re.compile("Batch number")).fill(batch)
            panel.get_by_label(re.compile("Expiry date")).fill((date.today() + timedelta(days=90)).isoformat())
            panel.get_by_label(re.compile("Purchase cost")).fill(str(cost))
            btn = panel.get_by_role("button", name="Add stock", exact=True)
            btn.scroll_into_view_if_needed()                                   # reached with the page's own scrolling
            btn.click()
            expect(o.get_by_text(re.compile(rf"\(batch {batch}\)"))).to_be_visible(timeout=20000)
            expect(o.get_by_role("region", name="Add stock to the Godown")).to_have_count(0)   # closed after saving
    check("Add stock opens in the page (below the header, above the list), no inner scrolling; two batches at ₹400 and ₹410", add_stock_inline)

    def batch_valuation():
        row = o.locator("tbody > tr", has_text="Basmati Rice 5kg").first
        expect(row).to_contain_text("100 pieces", timeout=20000)
        expect(row).to_contain_text("₹400.00 – ₹410.00")
        expect(row).to_contain_text("₹40,400.00")                            # 60 x 400 + 40 x 410, not 100 x average
        row.get_by_role("button", name=re.compile("Show batches")).click()
        detail = o.locator("tbody > tr").nth(1)
        expect(detail).to_contain_text("₹24,000.00")
        expect(detail).to_contain_text("₹16,400.00")
        total = money(o.get_by_role("definition").filter(has_text="₹").first.inner_text())
        assert abs(total - godown_value_db()) < 0.01 and total == 40400.0, (total, godown_value_db())
        o.screenshot(path=OUT / "02_values.png", full_page=True)
    check("Values batch by batch: ₹24,000 + ₹16,400 = ₹40,400; the Godown total equals the database", batch_valuation)

    def add_product_inline():
        o.get_by_role("button", name="Add product").click()
        panel = panel_position_and_scroll("Add product")
        o.screenshot(path=OUT / "03_add_product_inline.png", full_page=True)
        panel.get_by_label("Product name").fill("Toor Dal 1kg")
        panel.get_by_label(re.compile(r"Price \(₹")).fill("160")
        save = panel.get_by_role("button", name="Save product")
        save.scroll_into_view_if_needed()
        save.click()
        stock = o.get_by_role("region", name="Add stock to the Godown")
        expect(stock).to_be_visible(timeout=20000)                             # carries on to receiving its stock
        expect(stock.get_by_text("Toor Dal 1kg")).to_be_visible()
        expect(o.get_by_text(re.compile("Now add its stock to the Godown"))).to_be_visible()
        stock.get_by_label(re.compile("Quantity to add")).fill("10")
        stock.get_by_label(re.compile("Purchase cost")).fill("120")
        stock.get_by_role("button", name="Add stock", exact=True).click()
        expect(o.get_by_text(re.compile(r"Added 10 pieces of Toor Dal 1kg"))).to_be_visible(timeout=20000)
        expect(o.locator("tbody > tr", has_text="Toor Dal 1kg").first).to_contain_text("₹1,200.00", timeout=20000)
        assert psql("SELECT count(*) FROM products WHERE name='Toor Dal 1kg'") == "1"
        total = money(o.get_by_role("definition").filter(has_text="₹").first.inner_text())
        assert total == 41600.0 == round(godown_value_db(), 2), (total, godown_value_db())
    check("Add product opens in the page, saves once, then Add stock for it; total ₹41,600 = database", add_product_inline)

    def missing_cost():
        o.get_by_role("button", name="Add stock", exact=True).first.click()
        panel = o.get_by_role("region", name="Add stock to the Godown")
        panel.get_by_label("Search products").fill("Brown Bread")
        panel.get_by_role("button", name=re.compile("Brown Bread")).first.click()
        panel.get_by_label(re.compile("Quantity to add")).fill("8")
        panel.get_by_role("button", name="Add stock", exact=True).click()             # no purchase cost: refused
        expect(panel.get_by_text("Enter the purchase cost per unit: what the shop paid for these goods.")).to_be_visible()
        assert psql("SELECT count(*) FROM stock_batches WHERE product_id=3 AND location_id=2") == "0"
        r = o.request.post(f"{BASE}/api/inventory/products/3/stock", data={"kind": "received", "location": "godown", "quantity": 8})
        assert r.status == 422 and "purchase cost" in r.text()
        panel.get_by_label(re.compile("Purchase cost per unit")).fill("30")
        panel.get_by_role("button", name="Add stock", exact=True).click()
        expect(o.get_by_text(re.compile(r"Added 8 pieces of Brown Bread"))).to_be_visible(timeout=20000)
        # a batch saved while the cost was optional (like the live records): flagged, never priced at 0
        psql("UPDATE stock_batches SET unit_cost = NULL WHERE product_id=3 AND location_id=2")
        o.reload()
        expect(o.get_by_text(re.compile(r"8 unit\(s\) of 1 product\(s\) have no purchase cost"))).to_be_visible(timeout=30000)
        row = o.locator("tbody > tr", has_text="Brown Bread").first
        expect(row).to_contain_text("Purchase cost missing")
        expect(row).to_contain_text("Not valued")
        assert money(o.get_by_role("definition").filter(has_text="₹").first.inner_text()) == 41600.0
    check("Add stock without a cost is refused; a legacy batch without a cost shows 'Purchase cost missing', not valued at ₹0", missing_cost)

    def record_cost():
        row = o.locator("tbody > tr", has_text="Brown Bread").first
        row.get_by_role("button", name="Record cost").click()
        bid = psql("SELECT id FROM stock_batches WHERE product_id=3 AND location_id=2")
        cr = pw.request.new_context()   # a Cashier session: refused by the server
        assert cr.post(f"{BASE}/api/login", data={"email": "cashier@e2e.local", "password": "password123"}).ok
        assert cr.put(f"{BASE}/api/inventory/batches/{bid}/cost", data={"unit_cost": 1, "reason": "cashier try"}).status == 403
        cr.dispose()
        o.get_by_role("button", name=re.compile(r"^Record the purchase cost of batch")).click()
        d = o.get_by_role("dialog", name="Record purchase cost")
        expect(d).to_contain_text("Purchase cost missing")
        d.get_by_label("Purchase cost per unit (₹)").fill("30")
        expect(d.get_by_text(re.compile(r"Batch value: ₹240\.00"))).to_be_visible()
        d.get_by_label("Where the cost comes from").fill("Supplier bill BB-118")
        d.get_by_role("button", name="Save purchase cost").dblclick()
        expect(o.get_by_text(re.compile(r"Brown Bread batch .*: purchase cost recorded at ₹30\.00 per unit"))).to_be_visible(timeout=20000)
        assert psql(f"SELECT unit_cost FROM stock_batches WHERE id={bid}") == "30.00"
        assert psql(f"SELECT count(*) FROM audit_log WHERE action='BATCH_COST_SET' AND entity_id='{bid}'") == "1"
        assert psql(f"SELECT count(*) FROM journal_entries WHERE source_key LIKE 'batch:{bid}:cost:%'") == "1"   # one, despite the double click
        expect(o.get_by_role("definition").filter(has_text="₹").first).to_have_text(re.compile(r"₹41,840\.00"), timeout=20000)
        assert round(godown_value_db(), 2) == 41840.0
    check("Owner records the missing cost (value preview ₹240, once on double click); total ₹41,840 = database; Cashier refused", record_cost)

    def row_add_stock_and_move():
        row = o.locator("tbody > tr", has_text="Toor Dal 1kg").first
        row.get_by_role("button", name="More actions for Toor Dal 1kg").click()
        o.get_by_role("menuitem", name="Add stock").click()
        panel = panel_position_and_scroll("Add stock to the Godown")
        expect(panel.get_by_text("Toor Dal 1kg")).to_be_visible()
        panel.get_by_role("button", name="Cancel").click()
        expect(o.get_by_role("region", name="Add stock to the Godown")).to_have_count(0)
        row.get_by_role("button", name="Move to Store").click()
        d = o.get_by_role("dialog", name="Move to Store")
        d.get_by_label("Move all available stock of this batch").check()
        d.get_by_role("button", name=re.compile("Move 10 pieces now")).click()
        expect(o.get_by_text(re.compile(r"Moved 10 pieces of Toor Dal 1kg"))).to_be_visible(timeout=20000)
        r = o.locator("tbody > tr", has_text="Toor Dal 1kg").first
        expect(r).to_contain_text("0 pieces")
        expect(r).to_contain_text("Out of stock")
        total = money(o.get_by_role("definition").filter(has_text="₹").first.inner_text())
        assert total == 40640.0 == round(godown_value_db(), 2), (total, godown_value_db())   # 41,840 less the ₹1,200 that left with it
        o.goto(f"{BASE}/products/store")
        st = o.get_by_role("region", name="Store inventory")
        expect(st.locator("tbody > tr", has_text="Toor Dal 1kg").first).to_contain_text("10 pieces", timeout=60000)
        expect(st.get_by_role("definition").filter(has_text="₹").first).to_contain_text("₹", timeout=10000)
    check("Row Add stock opens the same in-page form (Cancel closes it); Move all to Store: row stays at 0, Godown value -₹1,200 (₹41,840 -> ₹40,640)", row_add_stock_and_move)

    def phone():
        pctx = browser.new_context(viewport={"width": 390, "height": 844})
        p = pctx.new_page()
        p.goto(f"{BASE}/login")
        p.fill("#login-email", "owner@e2e.local"); p.fill("#login-password", "password123"); p.click("button[type=submit]")
        p.wait_for_url(re.compile("/dashboard"), timeout=120000)
        p.goto(f"{BASE}/products/godown")
        p.get_by_role("button", name="Add stock", exact=True).first.click()
        panel = p.get_by_role("region", name="Add stock to the Godown")
        expect(panel).to_be_visible(timeout=20000)
        assert panel.evaluate(NO_NESTED_SCROLL) == []
        btn = panel.get_by_role("button", name="Add stock", exact=True)
        btn.scroll_into_view_if_needed()
        expect(btn).to_be_in_viewport()
        p.screenshot(path=OUT / "04_phone.png", full_page=True)
        pctx.close()
    check("Phone width: the form is in the page, no inner scrolling, its button reachable by scrolling the page", phone)

    ctx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for x in problems:
    print(" -", x)
sys.exit(1 if problems else 0)
