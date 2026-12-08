"""Browser test of AUTOMATIC QR code + barcode generation for new products, against the ISOLATED stack
(web :3001 -> API :8001 -> throwaway test DB seeded by seed_cashier.py). Never points at the live app."""
import re
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from grozia_e2e import bill_panel, choose_payment, complete, complete_button, customer, search_box


def page_of(x):
    """the Page behind a locator (or the page itself)"""
    return x.page if hasattr(x, "page") and not hasattr(x, "goto") else x

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_auto"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []
EXPECTED = {("GET", "/api/codes/lookup", 200), ("POST", "/api/products", 409)}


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
            path = re.sub(r"/\d+(/|$)", r"/{id}\1", r.url.split("3001")[-1].split("?")[0])
            if (r.request.method, path, r.status) not in EXPECTED and not (path == "/api/codes/lookup" and r.status == 404):
                problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(404|409) \(", m.text) and problems.append(f"[{who}] console error: {m.text[:300]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", on_response)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True)
    ctx.set_default_navigation_timeout(180000)
    page = ctx.new_page()
    watch(page, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=120000)
    expect(page.get_by_role("link", name="Dashboard").first).to_be_visible(timeout=60000)
    return ctx, page


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql],
                          check=True, capture_output=True, text=True).stdout.strip()


def scan_page(page, code):
    page.goto(f"{BASE}/products/scan")
    page.get_by_label("Barcode, QR code or product ID").fill(code)
    page.get_by_label("Barcode, QR code or product ID").press("Enter")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    st = {}

    def add_product_codes_automatic():
        o.goto(f"{BASE}/products")
        o.get_by_role("button", name="Add product").click()
        d = o.get_by_role("dialog", name="Add product")
        expect(d.get_by_text("one QR code and one barcode", exact=False)).to_be_visible()
        d.get_by_label("Product name").fill("Dairy Milk")
        d.get_by_label("Category").select_option(index=1)
        d.locator("#p-price").fill("40")
        d.screenshot(path=OUT / "01_add_form.png")
        d.get_by_role("button", name="Save product").click()            # no code options touched
        o.wait_for_url(re.compile(r"/products/\d+\?added=1"), timeout=60000)
        st["pid"] = int(re.search(r"/products/(\d+)", o.url).group(1))
        banner = o.get_by_text(re.compile(r"✓ Product added successfully\. Saved: "))
        expect(banner).to_be_visible(timeout=30000)
        expect(o.get_by_role("heading", name="QR codes (1)")).to_be_visible()
        expect(o.get_by_role("heading", name="Barcodes (1)")).to_be_visible()
        codes = o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json()
        st["qr"] = next(c["code"] for c in codes if c["kind"] == "qr")
        st["bc"] = next(c["code"] for c in codes if c["kind"] == "barcode")
        text = banner.inner_text()
        assert st["qr"] in text and st["bc"] in text, text
        assert re.fullmatch(r"GRZ-QR-\d{5}", st["qr"]) and re.fullmatch(r"200\d{10}", st["bc"]), st
        o.screenshot(path=OUT / "02_product_page.png", full_page=True)
    check("1-3. Add a product: a QR code and a barcode are generated automatically and confirmed", add_product_codes_automatic)

    def saved_in_postgres():
        rows = psql(f"SELECT kind, code, is_active, batch_id IS NULL FROM product_codes WHERE product_id={st['pid']} ORDER BY kind")
        assert rows.splitlines() == [f"barcode|{st['bc']}|t|t", f"qr|{st['qr']}|t|t"], rows
        assert psql(f"SELECT barcode FROM products WHERE id={st['pid']}") == st["bc"]
        assert psql("SELECT count(*) FROM products WHERE name='Dairy Milk'") == "1"
    check("4. Both codes are rows in PostgreSQL, linked to the product, no batch", saved_in_postgres)

    def scan_both_inventory():
        for kind, code, title in (("qr", st["qr"], "QR code"), ("bc", st["bc"], "Barcode")):
            scan_page(o, code)
            v = o.get_by_role("dialog", name=f"{title} {code}")
            expect(v).to_be_visible(timeout=60000)
            assert f"/products/{st['pid']}" in o.url, o.url
            for t in ("Dairy Milk", "Active"):
                expect(v.get_by_text(t, exact=False).first).to_be_visible()
            o.screenshot(path=OUT / f"03_scanned_{kind}.png")
    check("5-7. Scanning the QR code and the barcode both open the same product", scan_both_inventory)

    def regenerate_from_product_page():
        o.goto(f"{BASE}/products/{st['pid']}")
        sec = o.locator("section", has=o.get_by_role("heading", name=re.compile(r"^QR codes \(\d+\)")))
        sec.get_by_role("button", name="Regenerate").click()
        d = o.get_by_role("dialog", name=re.compile(r"Regenerate QR code"))
        d.get_by_label(re.compile("reason|why", re.I)).first.fill("Label damaged")
        d.get_by_role("button", name=re.compile("Replace QR code")).click()
        expect(o.get_by_text(re.compile(r"✓ QR code regenerated: GRZ-QR-\d{5} is saved"))).to_be_visible(timeout=15000)
        codes = o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json()
        old = next(c for c in codes if c["code"] == st["qr"])
        new = [c for c in codes if c["kind"] == "qr" and c["is_active"]]
        assert old["is_active"] is False and len(new) == 1 and new[0]["code"] != st["qr"], codes
        st["qr"] = new[0]["code"]
        expect(o.get_by_role("heading", name="QR codes (1)")).to_be_visible()
    check("Regenerate a QR code (Owner): the old one is kept inactive, the new one is saved", regenerate_from_product_page)

    def pos_scan_both():
        o.request.post(f"{BASE}/api/inventory/products/{st['pid']}/stock", data={"kind": "count", "quantity": 10})
        cctx, c = login(browser, "cashier@e2e.local")
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        c.goto(f"{BASE}/billing")
        box = search_box(c)
        for code in (st["qr"], st["bc"]):                              # a USB scanner types the code and presses Enter
            box.fill(code)
            box.press("Enter")
            expect(c.get_by_role("button", name="Increase Dairy Milk")).to_be_visible(timeout=15000)
            c.wait_for_timeout(800)
        customer(c, "9876543210", "Priya")
        d = bill_panel(c)
        d.locator("#tendered").fill("100")
        c.screenshot(path=OUT / "04_till.png")
        complete(page_of(d))
        expect(c.get_by_role("dialog", name="Bill generated").get_by_text("Bill generated successfully")).to_be_visible(timeout=30000)
        assert psql(f"SELECT sum(quantity) FROM bill_items WHERE product_id={st['pid']}") == "2"   # both scans
        assert psql(f"SELECT stock_quantity FROM products WHERE id={st['pid']}") == "8"
        cctx.close()
    check("8-9. POS: scanning the QR code and the barcode adds Dairy Milk to the bill (2 units, stock 10 -> 8)", pos_scan_both)

    def duplicate_is_refused_and_nothing_saved():
        before = psql("SELECT count(*) FROM products") + "/" + psql("SELECT count(*) FROM product_codes")
        o.goto(f"{BASE}/products")
        o.get_by_role("button", name="Add product").click()
        d = o.get_by_role("dialog", name="Add product")
        d.get_by_label("Product name").fill("Copy")
        d.get_by_label("Category").select_option(index=1)
        d.locator("#p-price").fill("10")
        d.get_by_label("Use the QR code printed on the pack instead").check()
        d.get_by_label("QR code text").fill(st["qr"])
        d.locator("#p-price").click()                                   # blur: GROZIA says who has it
        expect(d.get_by_text(re.compile("is already registered to"))).to_be_visible(timeout=15000)
        d.get_by_role("button", name="Save product").click()
        expect(d.get_by_text(re.compile("already registered to Dairy Milk")).first).to_be_visible(timeout=15000)
        assert "?added=1" not in o.url, o.url
        after = psql("SELECT count(*) FROM products") + "/" + psql("SELECT count(*) FROM product_codes")
        assert before == after, (before, after)
        o.keyboard.press("Escape")
    check("A taken QR code: the real error, no success message, nothing saved", duplicate_is_refused_and_nothing_saved)

    def survives_db_restart():
        subprocess.run(["docker", "restart", "grozia-test-db"], check=True, capture_output=True)
        for _ in range(30):
            r = o.request.get(f"{BASE}/api/codes/lookup?code={st['bc']}")
            if r.ok:
                break
            time.sleep(2)
        for code in (st["qr"], st["bc"]):
            r = o.request.get(f"{BASE}/api/codes/lookup?code={code}")
            assert r.ok and r.json()["product"]["id"] == st["pid"], (code, r.status)
        scan_page(o, st["bc"])
        expect(o.get_by_role("dialog", name=f"Barcode {st['bc']}")).to_be_visible(timeout=60000)
    check("10. After restarting the database container both codes still scan to the product", survives_db_restart)

    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
