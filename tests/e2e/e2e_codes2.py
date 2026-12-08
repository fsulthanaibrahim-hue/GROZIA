"""Browser test of QR code / barcode management (separate sections, add with confirmation, edit, replace, deactivate,
view + history, download, print, scan, permissions, persistence across a database restart) against the ISOLATED stack
(web :3001 -> API :8001 -> throwaway test DB seeded by seed_cashier.py). Never points at the live app."""
import re
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_codes2"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []
EXPECTED = {("GET", "/api/codes/lookup", 404), ("POST", "/api/products/{id}/codes", 409)}


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        msg = " | ".join(str(e).splitlines()[:8])[:1200] or repr(e)
        problems.append(f"{name}: {msg}")
        print("FAIL", name, msg, flush=True)


def watch(page, who):
    def on_response(r):
        if r.status >= 400 and "/api/" in r.url:
            path = re.sub(r"/\d+/", "/{id}/", r.url.split("3001")[-1].split("?")[0])
            if (r.request.method, path, r.status) not in EXPECTED:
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


def section(page, kind):
    return page.locator("section", has=page.get_by_role("heading", name=re.compile(rf"^{kind} \(\d+\)")))


def add_qr(page, *, value=None, label=None, expect_ok=True):
    section(page, "QR codes").get_by_role("button", name="Add QR code").click()
    d = page.get_by_role("dialog", name=re.compile(r"^Add QR code"))
    if value:
        d.get_by_text("Register an existing one").click()
        d.get_by_label("QR code text").fill(value)
    if label:
        d.get_by_label("Label").fill(label)
    d.get_by_role("button", name="Save qr code").click()
    if expect_ok:
        ok = page.get_by_role("dialog", name="QR code added")
        expect(ok.get_by_text("QR code Added Successfully!")).to_be_visible(timeout=15000)
        expect(ok.locator("[role=img] svg")).to_be_visible(timeout=15000)       # the saved code, drawn
        code = ok.locator("b").first.inner_text()
        ok.get_by_role("button", name="Done").click()
        return code
    return d


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    st = {}

    def create_with_both():
        o.goto(f"{BASE}/products")
        o.get_by_role("button", name="Add product").click()
        d = o.get_by_role("dialog", name="Add product")
        d.get_by_label("Product name").fill("Dairy Milk")
        d.get_by_label("Category").select_option(index=1)
        d.locator("#p-price").fill("40")
        expect(d.get_by_text("one QR code and one barcode", exact=False)).to_be_visible()   # generated automatically
        d.get_by_role("button", name="Save product").click()
        o.wait_for_url(re.compile(r"/products/\d+\?added=1"), timeout=60000)
        st["pid"] = int(re.search(r"/products/(\d+)", o.url).group(1))
        banner = o.get_by_text(re.compile(r"✓ Product added successfully\. Saved: "))
        expect(banner).to_be_visible(timeout=30000)
        codes = o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json()
        assert sorted(c["kind"] for c in codes) == ["barcode", "qr"], codes
        assert all(c["code"] in banner.inner_text() for c in codes), banner.inner_text()   # genuine: names the saved codes
        expect(o.get_by_role("heading", name="QR codes (1)")).to_be_visible()
        expect(o.get_by_role("heading", name="Barcodes (1)")).to_be_visible()
        assert o.request.get(f"{BASE}/api/products/{st['pid']}/detail").json()["batches"] == []   # no batch needed
    check("Workflow A: new product with a QR code and a barcode, no batch; genuine confirmation", create_with_both)

    def many_qr():
        for i in range(3):
            add_qr(o, label=f"Shelf {i + 1}")
        add_qr(o, value="https://brand.example/dairy-milk/80g", label="Pack QR")
        expect(o.get_by_role("heading", name="QR codes (5)")).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "01_qr_section.png", full_page=True)
        # the same QR again: the real error, no success, nothing added; retry works
        d = add_qr(o, value="https://brand.example/dairy-milk/80g", expect_ok=False)
        # refused with the real reason (the save is refused by the server: Duplicate ... Nothing was saved); nothing added
        expect(d.get_by_role("alert").filter(has_text=re.compile(r"Duplicate: https://brand\.example/dairy-milk/80g is already one of Dairy Milk.s QR codes.*Nothing was saved"))).to_be_visible(timeout=15000)
        assert len([c for c in o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json() if c["kind"] == "qr"]) == 5
        expect(o.get_by_role("dialog", name="QR code added")).to_have_count(0)
        d.get_by_label("QR code text").fill("https://brand.example/dairy-milk/160g")
        d.get_by_role("button", name="Save qr code").click()
        ok = o.get_by_role("dialog", name="QR code added")
        expect(ok.get_by_text("QR code Added Successfully!")).to_be_visible(timeout=15000)
        ok.get_by_role("button", name="Done").click()
        expect(o.get_by_role("heading", name="QR codes (6)")).to_be_visible(timeout=15000)
        assert len([c for c in o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json() if c["kind"] == "qr"]) == 6
    check("Workflow B: more QR codes on the same product, duplicate refused with a real error, retry", many_qr)

    def qr_with_new_batch():
        section(o, "QR codes").get_by_role("button", name="Add QR code").click()
        d = o.get_by_role("dialog", name=re.compile(r"^Add QR code"))
        d.get_by_text("New batch", exact=True).click()
        d.get_by_label("Quantity received").fill("30")
        d.get_by_label("Batch number (optional)").fill("DM-NOV")
        # the cost is required with every received batch: a blank or malformed one is refused before anything is sent
        cost = d.get_by_label("Purchase cost per unit ₹ (required)")
        expect(cost).to_have_attribute("aria-required", "true")
        sent: list[str] = []
        o.on("request", lambda rq: rq.method == "POST" and "/api/" in rq.url and sent.append(rq.url))
        codes_before = len(o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json())
        d.get_by_role("button", name="Save qr code").click()
        expect(d.get_by_text("Enter the purchase cost per unit: what the shop paid for these goods.")).to_be_visible(timeout=15000)
        for bad in ("12.345", "abc"):
            cost.fill(bad)
            d.get_by_role("button", name="Save qr code").click()
            expect(d.get_by_text("Purchase cost: an amount like 42 or 42.50.")).to_be_visible(timeout=15000)
        assert not sent, f"an invalid new batch was sent: {sent}"
        assert len(o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json()) == codes_before
        cost.fill("38")                                               # test value
        d.get_by_label("Supplier reference (optional)").fill("INV-DM-11")
        d.get_by_label("Expires").fill("2027-03-31")
        d.get_by_role("button", name="Save qr code").click()
        ok = o.get_by_role("dialog", name="QR code added")
        expect(ok.get_by_text(re.compile("batch DM-NOV"))).to_be_visible(timeout=15000)
        ok.get_by_role("button", name="Done").click()
        expect(o.locator("tr", has_text="DM-NOV")).to_be_visible(timeout=15000)
    check("Workflow C: a QR code created with a new batch (dates, quantity)", qr_with_new_batch)

    def edit_and_history():
        row = section(o, "QR codes").locator("li", has_text="Shelf 1")
        row.get_by_role("button", name="Edit").click()
        d = o.get_by_role("dialog", name=re.compile(r"^Edit QR code"))
        d.get_by_label("Label").fill("Fridge door")
        opt = d.get_by_label("Batch").locator("option", has_text="DM-NOV").get_attribute("value")
        d.get_by_label("Batch").select_option(value=opt)
        expect(d.get_by_text("Move to another product")).to_be_visible()                 # Owner
        d.get_by_role("button", name="Save changes").click()
        row = section(o, "QR codes").locator("li", has_text="Fridge door")
        expect(row.get_by_text(re.compile("batch DM-NOV"))).to_be_visible(timeout=15000)
        row.get_by_role("button", name="View").click()
        v = o.get_by_role("dialog", name=re.compile(r"QR code GRZ-QR-"))
        expect(v.get_by_text("Code edit")).to_be_visible(timeout=15000)
        expect(v.get_by_text(re.compile('"label":"Fridge door"'))).to_be_visible()
        expect(v.get_by_text(re.compile("DM-NOV · 30 left"))).to_be_visible()
        o.screenshot(path=OUT / "02_view_history.png")
        with o.expect_download() as dl:
            v.get_by_role("button", name="PNG").click()
        assert dl.value.suggested_filename.endswith(".png")
        png = Path(dl.value.path()).read_bytes()
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 500
        with o.expect_download() as dl:
            v.get_by_role("button", name="SVG").click()
        assert "<svg" in Path(dl.value.path()).read_text(encoding="utf-8")
        with o.expect_popup() as pop:
            v.get_by_role("button", name="Print").click()
            o.get_by_role("dialog", name="Print labels").get_by_role("button", name=re.compile("Print 1 label")).click()
        assert pop.value.locator(".l svg").count() == 1
        pop.value.close()
        o.keyboard.press("Escape")                                                         # close the code's details
        expect(o.get_by_role("dialog")).to_have_count(0)
    check("Edit a QR code (label, batch link), view it with history, download PNG/SVG, print", edit_and_history)

    def replace_and_deactivate():
        row = section(o, "Barcodes").locator("li").first
        old = row.locator("p").first.inner_text().split()[0]
        row.get_by_role("button", name="Edit").click()
        d = o.get_by_role("dialog", name=re.compile("Edit barcode"))
        d.get_by_label(re.compile("Replace the code value")).check()
        d.get_by_label("Reason for replacing").fill("Label damaged")
        d.get_by_role("button", name="Replace barcode").click()
        expect(o.get_by_text(re.compile(rf"✓ Barcode (replaced|regenerated): \S+ is saved\. The old {re.escape(old)} is kept, inactive, in the history"))).to_be_visible(timeout=15000)
        section(o, "Barcodes").get_by_role("button", name=re.compile("Show inactive barcodes")).click()
        expect(section(o, "Barcodes").get_by_text(re.compile("Label damaged"))).to_be_visible()
        assert o.request.get(f"{BASE}/api/codes/lookup", params={"code": old}).status == 404
        n = int(re.search(r"\((\d+)\)", o.get_by_role("heading", name=re.compile(r"^QR codes \(")).inner_text()).group(1))
        row = section(o, "QR codes").locator("li", has_text="Shelf 2")
        row.get_by_role("button", name="View").click()
        v = o.get_by_role("dialog", name=re.compile(r"QR code GRZ-QR-"))
        v.get_by_role("button", name="Deactivate").click()
        dd = o.get_by_role("dialog", name="Deactivate this code?")
        dd.get_by_label("Reason").fill("Sticker removed")
        dd.get_by_role("button", name="Deactivate").click()
        expect(o.get_by_role("heading", name=f"QR codes ({n - 1})")).to_be_visible(timeout=15000)
        section(o, "QR codes").get_by_role("button", name=re.compile("Show inactive")).click()
        section(o, "QR codes").locator("li", has_text="Shelf 2").get_by_role("button", name="View").click()
        o.get_by_role("dialog", name=re.compile(r"QR code GRZ-QR-")).get_by_role("button", name="Activate").click()
        expect(o.get_by_role("heading", name=f"QR codes ({n})")).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "03_after_replace.png", full_page=True)
    check("Replace a barcode (old kept inactive), deactivate and re-activate a QR code", replace_and_deactivate)

    def scan_opens_details():
        code = next(c["code"] for c in o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json() if c.get("label") == "Fridge door")
        o.goto(f"{BASE}/products/scan")
        o.get_by_label("Barcode, QR code or product ID").fill(code)
        o.get_by_label("Barcode, QR code or product ID").press("Enter")
        v = o.get_by_role("dialog", name=f"QR code {code}")
        expect(v).to_be_visible(timeout=60000)
        for t in ("Dairy Milk", "DM-NOV · 30 left", "Active"):
            expect(v.get_by_text(t, exact=False).first).to_be_visible()
        o.screenshot(path=OUT / "04_scanned.png")
        o.goto(f"{BASE}/products/scan")
        o.get_by_label("Barcode, QR code or product ID").fill("GRZ-QR-99999")
        o.get_by_label("Barcode, QR code or product ID").press("Enter")
        expect(o.get_by_text(re.compile("No product has the code"))).to_be_visible(timeout=15000)
    check("Scanning a QR code opens its product, batch, stock and status; unknown code explained", scan_opens_details)

    def manager_permissions():
        mctx, m = login(browser, "manager@e2e.local")
        m.goto(f"{BASE}/products/{st['pid']}")
        expect(m.get_by_role("heading", name=re.compile(r"QR codes \(\d+\)"))).to_be_visible(timeout=60000)
        add_qr(m, label="Manager added")
        section(m, "QR codes").locator("li", has_text="Manager added").get_by_role("button", name="Edit").click()
        d = m.get_by_role("dialog", name=re.compile(r"^Edit QR code"))
        expect(d.get_by_text("Move to another product")).to_have_count(0)                  # Owner only
        d.get_by_role("button", name="Cancel").click()
        cid = next(c["id"] for c in m.request.get(f"{BASE}/api/products/{st['pid']}/codes").json() if c.get("label") == "Manager added")
        assert m.request.patch(f"{BASE}/api/product-codes/{cid}", data={"product_id": 1}).status == 403
        mctx.close()
    check("Manager adds and edits QR codes; moving a code to another product stays Owner-only", manager_permissions)

    def survives_db_restart():
        before = sorted(c["code"] for c in o.request.get(f"{BASE}/api/products/{st['pid']}/codes").json())
        subprocess.run(["docker", "restart", "grozia-test-db"], check=True, capture_output=True)
        for _ in range(30):
            r = o.request.get(f"{BASE}/api/products/{st['pid']}/codes")
            if r.ok:
                break
            time.sleep(2)
        after = sorted(c["code"] for c in r.json())
        assert after == before and len(after) >= 9, (before, after)
        o.goto(f"{BASE}/products/{st['pid']}")
        expect(o.get_by_role("heading", name=re.compile(r"QR codes \(\d+\)"))).to_be_visible(timeout=60000)
    check("After restarting the database container every saved code is still there", survives_db_restart)

    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
