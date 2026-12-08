"""Browser test of product QR codes and barcodes against the ISOLATED stack (web :3001 -> API :8001 -> throwaway test DB
grozia-test-db seeded by seed_cashier.py). Never points at the live app.

Rewritten 2026-12-07 for the current UI (the old version, e2e_codes_old.py, used the removed #p-code field and the
"Add barcode / QR" button):
  - Add product: the "QR code & barcode" section (one QR + one barcode generated; "Use the barcode printed on the pack")
  - Product page: separate "Add QR code" and "Add barcode" actions; several codes of each kind on one product
  - Edit product: #p-barcode shows the primary barcode
  - Deactivation through View -> Deactivate -> "Deactivate this code?"
  - Scan page and Billing resolve every active code to the right product; a deactivated code no longer resolves
Each step is checked in the UI, in API responses and in PostgreSQL (product_codes)."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from fake_camera import qr_video

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_codes"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []
# expected 404s: looking up the deactivated / unknown codes on purpose
EXPECTED_404 = {"/api/codes/lookup", "/api/billing/products/scan"}


def check_digit(body):
    return (10 - sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body))) % 10) % 10


def ean(body):
    return body + str(check_digit(body))


EAN_PACK = ean("890555000001")        # the barcode printed on the pack, entered in Add product
EAN_SECOND = ean("890555000002")      # a second pack barcode, registered on the product page with a new batch
BAD_EAN = EAN_PACK[:-1] + str((int(EAN_PACK[-1]) + 1) % 10)   # wrong check digit
MILK_EAN = "8901234567890"            # seed: already Milk 1L's barcode
NAME = "Codes Test Biscuits"
EXPIRY = (date.today() + timedelta(days=200)).isoformat()


def psql(sql):
    r = subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAF", "|", "-c", sql],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip())
    return [line.split("|") for line in r.stdout.strip().splitlines() if line]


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
            path = r.url.split("3001")[-1].split("?")[0]
            if not (r.status == 404 and path in EXPECTED_404):
                problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", lambda m: m.type == "error" and "404 (" not in m.text and problems.append(f"[{who}] console error: {m.text[:300]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", on_response)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, permissions=["camera"])
    ctx.set_default_navigation_timeout(180000)
    page = ctx.new_page()
    watch(page, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=120000)
    return ctx, page


def codes_in_db(pid):
    """product_codes rows of the product: (id, kind, code, is_active, is_primary, generated, batch_id, disable_reason)"""
    return psql(f"select id, kind, code, is_active, is_primary, generated, coalesce(batch_id::text,''), coalesce(disable_reason,'') "
                f"from product_codes where product_id = {pid} order by id")


with sync_playwright() as pw:
    browser = pw.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                       f"--use-file-for-fake-video-capture={qr_video()}"])
    octx, o = login(browser, "owner@e2e.local")
    state: dict = {}

    # 1 -------------------------------------------------------------------------------------------------------------------
    def add_product_with_pack_barcode():
        # the seed writes Milk 1L's barcode only into products.barcode (no product_codes row): the till still sells Milk
        # when it is scanned, so the form must report it as taken (audit fix D4)
        assert psql(f"select count(*) from product_codes where code = '{MILK_EAN}'") == [["0"]]
        o.goto(f"{BASE}/products")
        o.get_by_role("button", name="Add product").click()
        d = o.get_by_role("dialog", name="Add product")
        d.locator("#p-name").fill(NAME)
        d.locator("#p-cat").select_option(index=1)
        sec = d.locator("section", has=o.locator("#pf-code"))
        expect(sec.get_by_role("heading", name="QR code & barcode")).to_be_visible()
        expect(sec).to_contain_text("one QR code and one barcode")
        expect(d.locator("#p-code")).to_have_count(0)          # the old single code field is gone
        expect(d.locator("#p-barcode")).to_have_count(0)       # #p-barcode is on the Edit form only
        sec.get_by_label("Use the barcode printed on the pack instead").check()
        box = d.locator("#p-barcode-code")
        # wrong check digit -> hint
        box.fill(BAD_EAN)
        expect(sec.get_by_role("alert")).to_be_visible(timeout=10000)
        # a barcode another product already has -> clash notice on blur, and saving is refused
        box.fill(MILK_EAN)
        box.blur()
        expect(sec.get_by_text(re.compile(rf"{MILK_EAN} is already registered to"))).to_be_visible(timeout=15000)
        d.locator("#p-price").fill("40")
        d.get_by_role("button", name="Save product").click()
        expect(d.get_by_role("alert").last).to_contain_text("already registered", timeout=15000)
        assert psql(f"select count(*) from products where name = '{NAME}'") == [["0"]], "a product was saved despite the clash"
        # a valid, free pack barcode
        box.fill(EAN_PACK)
        box.blur()
        o.wait_for_timeout(800)
        expect(sec.get_by_role("alert")).to_have_count(0)
        d.get_by_role("button", name="Save product").click()
        o.wait_for_url(re.compile(r"/products/(\d+)\?added=1"), timeout=60000)
        state["pid"] = int(re.search(r"/products/(\d+)", o.url).group(1))
        expect(o.get_by_text(re.compile("Product added successfully"))).to_be_visible(timeout=30000)
        rows = codes_in_db(state["pid"])
        bc = [r for r in rows if r[1] == "barcode"]
        qr = [r for r in rows if r[1] == "qr"]
        assert len(bc) == 1 and bc[0][2] == EAN_PACK and bc[0][3] == "t" and bc[0][4] == "t" and bc[0][5] == "f", rows
        assert len(qr) == 1 and qr[0][2].startswith("GRZ-QR-") and qr[0][3] == "t" and qr[0][5] == "t", rows
        state["qr1"] = qr[0][2]
        api = o.request.get(f"{BASE}/api/products/{state['pid']}/codes")
        assert api.ok, api.status
        expect(o.get_by_role("heading", name="QR codes (1)")).to_be_visible()
        expect(o.get_by_role("heading", name="Barcodes (1)")).to_be_visible()
        o.screenshot(path=OUT / "01_added_product.png", full_page=True)
        print("   DB:", rows, flush=True)
    check("Add product: QR code & barcode section; check-digit hint; clash refused (nothing saved); pack EAN + generated QR saved", add_product_with_pack_barcode)

    # 2 -------------------------------------------------------------------------------------------------------------------
    def add_qr_code_on_product_page():
        pid = state["pid"]
        o.goto(f"{BASE}/products/{pid}")
        o.get_by_role("button", name="Add QR code").first.click()
        d = o.get_by_role("dialog", name=re.compile(rf"Add QR code · {NAME}"))
        d.get_by_text("Generate a new one").click()
        d.locator("#code-label").fill("Shelf QR")
        d.get_by_text("No batch", exact=True).click()
        d.get_by_role("button", name="Save QR code").click()
        done = o.get_by_role("dialog", name="QR code added")
        expect(done).to_be_visible(timeout=30000)
        done.get_by_role("button", name="Done").click()
        expect(o.get_by_role("heading", name="QR codes (2)")).to_be_visible(timeout=30000)
        qr = [r for r in codes_in_db(pid) if r[1] == "qr" and r[3] == "t"]
        assert len(qr) == 2 and all(r[2].startswith("GRZ-QR-") for r in qr) and qr[0][2] != qr[1][2], qr
        state["qr2"] = qr[1][2]
        state["qr2_id"] = int(qr[1][0])
    check("Product page: 'Add QR code' -> Generate a new one -> second unique QR code (UI, DB)", add_qr_code_on_product_page)

    # 3 -------------------------------------------------------------------------------------------------------------------
    def add_barcode_with_new_batch():
        pid = state["pid"]
        o.get_by_role("button", name="Add barcode").first.click()
        d = o.get_by_role("dialog", name=re.compile(rf"Add barcode · {NAME}"))
        d.get_by_text("Register an existing one").click()
        d.locator("#code-value").fill(EAN_SECOND)
        d.get_by_text("New batch", exact=True).click()
        d.locator("#b-quantity").fill("12")
        d.locator("#b-batch_number").fill("CODES-B1")
        d.locator("#b-unit_cost").fill("25")
        d.locator("#b-exp").fill(EXPIRY)
        zero = d.get_by_label(re.compile("Nothing of this product was on hand"))
        if zero.count():
            zero.check()
        d.get_by_role("button", name="Save barcode").click()
        done = o.get_by_role("dialog", name="Barcode added")
        expect(done).to_be_visible(timeout=30000)
        done.get_by_role("button", name="Done").click()
        expect(o.get_by_role("heading", name="Barcodes (2)")).to_be_visible(timeout=30000)
        rows = codes_in_db(pid)
        second = [r for r in rows if r[2] == EAN_SECOND]
        assert len(second) == 1 and second[0][1] == "barcode" and second[0][3] == "t" and second[0][4] == "f" and second[0][6], rows
        b = psql(f"select batch_number, remaining_quantity, unit_cost from stock_batches where id = {second[0][6]}")
        assert b and b[0][0] == "CODES-B1" and b[0][1] == "12" and float(b[0][2]) == 25.0, b
        assert psql(f"select stock_quantity from products where id = {pid}") == [["12"]]
        active = [r for r in rows if r[3] == "t"]
        assert len(active) == 4, rows   # 2 QR + 2 barcodes, all on one product
        o.screenshot(path=OUT / "02_four_codes.png", full_page=True)
        print("   DB:", rows, "| batch:", b, flush=True)
    check("Product page: 'Add barcode' -> Register an existing one + New batch (12 @ ₹25); 4 active codes on one product", add_barcode_with_new_batch)

    # 4 -------------------------------------------------------------------------------------------------------------------
    def edit_form_shows_primary_barcode():
        o.goto(f"{BASE}/products")
        o.get_by_placeholder("Search by name, category, barcode or ID").fill(EAN_PACK)
        o.get_by_role("button", name=f"Edit {NAME}").first.click(timeout=60000)
        d = o.get_by_role("dialog", name=re.compile(rf"Edit product · {NAME}"))
        expect(d.locator("#p-barcode")).to_have_value(EAN_PACK, timeout=15000)
        expect(d.get_by_role("link", name=re.compile("More Barcodes"))).to_be_visible()
        d.get_by_role("button", name=re.compile("Close|Cancel")).first.click()
    check("Edit product: #p-barcode holds the primary barcode, with a 'More Barcodes' link", edit_form_shows_primary_barcode)

    # 5 -------------------------------------------------------------------------------------------------------------------
    def every_code_resolves():
        pid = state["pid"]
        for code in (EAN_PACK, EAN_SECOND, state["qr1"], state["qr2"]):
            r = o.request.get(f"{BASE}/api/codes/lookup", params={"code": code})
            assert r.status == 200, (code, r.status, r.text()[:200])
            body = r.json()
            got = (body.get("product") or {}).get("id")
            assert got == pid, (code, body)
            o.goto(f"{BASE}/products/scan")
            box = o.get_by_label("Barcode, QR code or product ID")
            box.fill(code)
            box.press("Enter")
            o.wait_for_url(re.compile(rf"/products/{pid}(\?|$)"), timeout=60000)
            expect(o.get_by_role("heading", name=NAME).first).to_be_visible(timeout=30000)
        # camera: the fake camera shows grozia:product:3 (Brown Bread)
        o.goto(f"{BASE}/products/scan")
        o.get_by_role("button", name="Use the camera").click()
        o.wait_for_url(re.compile(r"/products/3$"), timeout=60000)
        expect(o.get_by_role("heading", name="Brown Bread").first).to_be_visible(timeout=30000)
    check("Scan: both barcodes and both QR codes open this product (API lookup + Scan page); camera QR opens Brown Bread", every_code_resolves)

    # 6 -------------------------------------------------------------------------------------------------------------------
    def deactivate_qr():
        pid = state["pid"]
        o.goto(f"{BASE}/products/{pid}")
        row = o.locator("li", has_text=state["qr2"]).first
        row.get_by_role("button", name="View").click()
        view = o.get_by_role("dialog", name=re.compile(re.escape(state["qr2"])))
        view.get_by_role("button", name="Deactivate").click()
        dis = o.get_by_role("dialog", name="Deactivate this code?")
        expect(dis).to_be_visible(timeout=15000)
        btn = dis.get_by_role("button", name="Deactivate")
        dis.locator("#dis-reason").fill("ab")
        expect(btn).to_be_disabled()                           # reason needs 3+ characters
        dis.locator("#dis-reason").fill("Printed by mistake")
        btn.click()
        expect(dis).to_be_hidden(timeout=30000)
        if o.get_by_role("dialog").count():
            o.keyboard.press("Escape")
        expect(o.get_by_role("heading", name="QR codes (1)")).to_be_visible(timeout=30000)
        o.get_by_role("button", name="Show inactive QR codes (1)").click()
        expect(o.get_by_text(re.compile(r"Deactivated .*: Printed by mistake"))).to_be_visible(timeout=15000)
        r = psql(f"select is_active, disable_reason, disabled_at is not null, disabled_by is not null from product_codes where id = {state['qr2_id']}")
        assert r == [["f", "Printed by mistake", "t", "t"]], r
        lk = o.request.get(f"{BASE}/api/codes/lookup", params={"code": state["qr2"]})
        assert lk.status == 404, lk.status
        o.goto(f"{BASE}/products/scan")
        o.get_by_label("Barcode, QR code or product ID").fill(state["qr2"])
        o.get_by_label("Barcode, QR code or product ID").press("Enter")
        expect(o.locator("#scan-err")).to_contain_text("No product has the code", timeout=15000)
        # the other three still resolve
        for code in (EAN_PACK, EAN_SECOND, state["qr1"]):
            assert o.request.get(f"{BASE}/api/codes/lookup", params={"code": code}).status == 200, code
        o.screenshot(path=OUT / "03_deactivated.png", full_page=True)
        print("   DB:", codes_in_db(pid), flush=True)
    check("Deactivate: View -> Deactivate -> 'Deactivate this code?' (reason >= 3 chars); DB inactive + reason; lookup 404; others still work", deactivate_qr)

    # 7 -------------------------------------------------------------------------------------------------------------------
    def till_sells_by_qr_and_barcode():
        pid = state["pid"]
        cctx, c = login(browser, "cashier@e2e.local")
        shift = c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        assert shift.status in (200, 201, 409), shift.status
        before = int(psql(f"select stock_quantity from products where id = {pid}")[0][0])
        c.goto(f"{BASE}/billing")
        box = c.get_by_placeholder(re.compile("Name, barcode or product code"))
        bill = c.get_by_role("complementary", name="Current bill")
        for code in (state["qr1"], EAN_PACK, EAN_SECOND):
            box.fill(code)
            box.press("Enter")
            c.wait_for_timeout(700)
            expect(box).to_have_value("", timeout=15000)
        expect(bill).to_contain_text(NAME, timeout=15000)
        # the deactivated QR code adds nothing
        box.fill(state["qr2"])
        box.press("Enter")
        expect(c.get_by_text(re.compile("No product matches|No product has the code|not found", re.I)).first).to_be_visible(timeout=15000)
        box.fill("")
        c.locator("#cust-phone").fill("9876501234")
        c.locator("#cust-name").fill("Codes Test Customer")
        if c.locator("#tendered").count() and not c.locator("#tendered").input_value():
            c.get_by_role("button", name="Exact").click()
        c.screenshot(path=OUT / "04_till.png")
        c.get_by_role("button", name=re.compile("Complete bill")).click()
        expect(c.get_by_role("dialog").get_by_text("Bill generated successfully")).to_be_visible(timeout=30000)
        bid = psql("select max(id) from bills")[0][0]
        items = psql(f"select product_id, quantity from bill_items where bill_id = {bid}")
        assert items and all(int(p) == pid for p, _ in items) and sum(int(q) for _, q in items) == 3, items
        after = int(psql(f"select stock_quantity from products where id = {pid}")[0][0])
        assert after == before - 3, (before, after)
        print(f"   bill {bid} items {items}; stock {before} -> {after}", flush=True)
        # the cashier cannot add or deactivate codes
        assert c.request.post(f"{BASE}/api/products/{pid}/codes", data={"kind": "qr", "generate": True}).status == 403
        qr1_id = psql(f"select id from product_codes where code = '{state['qr1']}'")[0][0]
        assert c.request.post(f"{BASE}/api/product-codes/{qr1_id}/disable", data={"reason": "cashier try"}).status == 403
        cctx.close()
    check("Till: QR + both barcodes add this product (3 units, one bill, stock -3); deactivated QR adds nothing; cashier 403 on add/disable", till_sells_by_qr_and_barcode)

    octx.close()
    browser.close()

for p in problems:
    print("PROBLEM:", p)
print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
sys.exit(1 if problems else 0)
