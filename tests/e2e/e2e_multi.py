"""Browser test: several QR codes on one product (Lays), duplicates, another product's code, scanning, case-sensitive QR
links, and persistence across a database restart. ISOLATED stack only (web :3001 -> API :8001 -> throwaway test DB)."""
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
OUT = Path(__file__).parent / "shots_multi"
OUT.mkdir(exist_ok=True)
QR1, QR2, QR3 = "https://q.me-qr.com/s4l451w2", "https://q.me-qr.com/k9TzQ1", "https://q.me-qr.com/p0Lx77"
QR_UPPER = "https://q.me-qr.com/S4L451W2"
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
        if r.status >= 400 and "/api/" in r.url:
            path = r.url.split("3001")[-1].split("?")[0]
            expected = (r.status == 409 and re.fullmatch(r"/api/products(/\d+/codes)?", path)) or \
                       (r.status == 404 and path == "/api/codes/lookup")
            if not expected:
                problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(404|409) \(", m.text) and problems.append(f"[{who}] console error: {m.text[:300]}"))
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


def new_product(page, name, qr=None):
    page.goto(f"{BASE}/products")
    page.get_by_role("button", name="Add product").click()
    d = page.get_by_role("dialog", name="Add product")
    d.get_by_label("Product name").fill(name)
    d.get_by_label("Category").select_option(index=1)
    d.locator("#p-price").fill("20")
    if qr:
        d.get_by_label("Use the QR code printed on the pack instead").check()
        d.get_by_label("QR code text").fill(qr)
        d.locator("#p-price").click()
    return d


def qr_section(page):
    return page.locator("section", has=page.get_by_role("heading", name=re.compile(r"^QR codes \(\d+\)")))


def open_add_qr(page, value):
    qr_section(page).get_by_role("button", name="Add QR code").click()
    d = page.get_by_role("dialog", name=re.compile("Add QR code"))
    d.get_by_text("Register an existing one").click()
    d.get_by_label("QR code text").fill(value)
    d.get_by_label("Label").click()                                  # leave the field: the code is checked with the server
    return d


def add_qr_ok(page, value):
    d = open_add_qr(page, value)
    d.get_by_role("button", name="Save QR code").click()
    ok = page.get_by_role("dialog", name="QR code added")
    expect(ok.get_by_text("QR code Added Successfully!")).to_be_visible(timeout=15000)
    expect(ok.get_by_text(value)).to_be_visible()
    ok.get_by_role("button", name="Done").click()


def lays_qrs():
    return sorted(psql(f"SELECT code FROM product_codes WHERE product_id={st['lays']} AND kind='qr' AND is_active").splitlines())


st = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")

    def case1():
        d = new_product(o, "Lays", QR1)
        d.get_by_role("button", name="Save product").click()
        o.wait_for_url(re.compile(r"/products/\d+\?added=1"), timeout=60000)
        st["lays"] = int(re.search(r"/products/(\d+)", o.url).group(1))
        expect(o.get_by_role("heading", name="QR codes (1)")).to_be_visible(timeout=30000)
        assert lays_qrs() == [QR1]
    check("1. First QR code on Lays: success", case1)

    def case2_3():
        add_qr_ok(o, QR2)
        expect(o.get_by_role("heading", name="QR codes (2)")).to_be_visible(timeout=15000)
        add_qr_ok(o, QR3)
        expect(o.get_by_role("heading", name="QR codes (3)")).to_be_visible(timeout=15000)
        assert lays_qrs() == sorted([QR1, QR2, QR3]) and psql("SELECT count(*) FROM products WHERE name='Lays'") == "1"
        o.screenshot(path=OUT / "01_three_qr_codes.png", full_page=True)
    check("2-3. Second and third QR codes on Lays: success, same product", case2_3)

    def case4():
        d = open_add_qr(o, QR1)
        expect(d.get_by_text(re.compile(r"Duplicate:.*already one of Lays.s QR codes"))).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "02_duplicate_warning.png")
        d.get_by_role("button", name="Save QR code").click()
        expect(d.get_by_text(re.compile("already on this product.*Nothing was saved"))).to_be_visible(timeout=15000)
        expect(o.get_by_role("dialog", name="QR code added")).to_have_count(0)
        o.keyboard.press("Escape")
        assert lays_qrs() == sorted([QR1, QR2, QR3])
        # and straight to the API (no frontend check): the server refuses it too, with the duplicate message
        r = o.request.post(f"{BASE}/api/products/{st['lays']}/codes", data={"kind": "qr", "code": QR1})
        assert r.status == 409 and r.json()["detail"].startswith("Duplicate:"), r.text()
    check("4. Same QR code again on Lays: duplicate warning, nothing saved", case4)

    def case5():
        d = new_product(o, "Kurkure")
        d.get_by_role("button", name="Save product").click()
        o.wait_for_url(re.compile(r"/products/\d+\?added=1"), timeout=60000)
        st["kurkure"] = int(re.search(r"/products/(\d+)", o.url).group(1))
        d = open_add_qr(o, QR2)
        expect(d.get_by_text(re.compile(r"already registered to\s*Lays"))).to_be_visible(timeout=15000)
        d.get_by_role("button", name="Save QR code").click()
        expect(d.get_by_text(re.compile("belongs to Lays.*Nothing was saved"))).to_be_visible(timeout=15000)
        o.keyboard.press("Escape")
        r = o.request.post(f"{BASE}/api/products/{st['kurkure']}/codes", data={"kind": "qr", "code": QR2})
        assert r.status == 409 and "already registered to Lays" in r.json()["detail"], r.text()
        # the Add product form: explains it is a NEW product and links to adding the QR code to Lays
        d = new_product(o, "Lays again", QR1)
        expect(d.get_by_text(re.compile("You are adding a new product here"))).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "03_add_product_form_clash.png")
        d.get_by_role("link", name="Add a QR code to Lays").click()
        o.wait_for_url(re.compile(rf"/products/{st['lays']}\?add=qr"), timeout=60000)
        expect(o.get_by_role("dialog", name=re.compile("Add QR code"))).to_be_visible(timeout=30000)
        o.keyboard.press("Escape")
        assert psql("SELECT count(*) FROM products") == "5"               # 3 seeded + Lays + Kurkure, nothing else
    check("5. Lays' QR code on another product: refused, naming Lays (and the Add product form links to Lays)", case5)

    def case_sensitive():
        o.goto(f"{BASE}/products/{st['lays']}")
        add_qr_ok(o, QR_UPPER)                                           # a different short link
        expect(o.get_by_role("heading", name="QR codes (4)")).to_be_visible(timeout=15000)
    check("A short link differing only in capitals is a different QR code: added", case_sensitive)

    def case6():
        for code in (QR1, QR2, QR3, QR_UPPER):
            o.goto(f"{BASE}/products/scan")
            o.get_by_label("Barcode, QR code or product ID").fill(code)
            o.get_by_label("Barcode, QR code or product ID").press("Enter")
            v = o.get_by_role("dialog", name=f"QR code {code}")
            expect(v).to_be_visible(timeout=60000)
            assert f"/products/{st['lays']}" in o.url, (code, o.url)
            expect(v.get_by_text("Lays").first).to_be_visible()
        o.request.post(f"{BASE}/api/inventory/products/{st['lays']}/stock", data={"kind": "count", "quantity": 10})
        cctx, c = login(browser, "cashier@e2e.local")
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        c.goto(f"{BASE}/billing")
        box = search_box(c)
        for code in (QR1, QR2, QR3):
            box.fill(code)
            box.press("Enter")
            expect(c.get_by_role("button", name="Increase Lays")).to_be_visible(timeout=15000)
            c.wait_for_timeout(600)
        c.screenshot(path=OUT / "04_till.png")
        cctx.close()
    check("6. Every QR code scans to Lays (Scan page and POS)", case6)

    def case7():
        before = lays_qrs()
        subprocess.run(["docker", "restart", "grozia-test-db"], check=True, capture_output=True)
        for _ in range(30):
            try:
                if o.request.get(f"{BASE}/api/codes/lookup?code={QR1}").ok:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2)
        assert lays_qrs() == before and len(before) == 4, before
        for code in before:
            r = o.request.get(f"{BASE}/api/codes/lookup", params={"code": code})
            assert r.ok and r.json()["product"]["id"] == st["lays"], (code, r.status)
        o.goto(f"{BASE}/products/{st['lays']}")
        expect(o.get_by_role("heading", name="QR codes (4)")).to_be_visible(timeout=60000)
    check("7. After restarting the database container all 4 QR codes are still saved and scan to Lays", case7)

    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
