"""Edit product: the primary barcode field and the 'More Barcodes' link, which opens the product page at its codes
section (QR codes heading in view, Barcodes listed). Isolated stack only. No page errors or console errors."""
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_morebtn"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        msg = " | ".join(str(e).splitlines()[:4])[:500] or repr(e)
        problems.append(f"{name}: {msg}")
        print("FAIL", name, msg, flush=True)


with sync_playwright() as pw:
    b = pw.chromium.launch()
    ctx = b.new_context(viewport={"width": 1366, "height": 900})
    ctx.set_default_navigation_timeout(180000)
    o = ctx.new_page()
    errs: list[str] = []
    o.on("pageerror", lambda e: errs.append(f"page error: {e}"))
    o.on("console", lambda m: m.type == "error" and errs.append(f"console: {m.text[:200]}"))

    def more_barcodes_link():
        o.goto(f"{BASE}/login")
        o.fill("#login-email", "owner@e2e.local")
        o.fill("#login-password", "password123")
        o.click("button[type=submit]")
        o.wait_for_url(re.compile("/dashboard"), timeout=120000)
        o.goto(f"{BASE}/products")
        o.get_by_role("button", name=re.compile("Edit Milk 1L", re.I)).first.click()
        d = o.get_by_role("dialog", name=re.compile("Edit product"))
        expect(d.get_by_label(re.compile("Primary barcode / SKU"))).to_be_visible(timeout=30000)
        expect(d.get_by_text("More barcodes and QR codes")).to_have_count(0)
        btn = d.get_by_role("link", name="More Barcodes")
        expect(btn).to_be_visible()
        d.locator("#p-barcode").scroll_into_view_if_needed()
        d.screenshot(path=OUT / "01_edit_form.png")
        btn.click()
        o.wait_for_url(re.compile(r"/products/1\?section=codes"), timeout=60000)
        expect(o.get_by_role("heading", name=re.compile(r"^QR codes \(\d+\)"))).to_be_in_viewport(timeout=30000)
        expect(o.get_by_role("heading", name=re.compile(r"^Barcodes \(\d+\)"))).to_be_visible()
        o.screenshot(path=OUT / "02_codes_section.png")
    check("Edit product: 'More Barcodes' opens the product's codes section (QR codes in view, Barcodes listed)", more_barcodes_link)

    def no_errors():
        assert not errs, errs[:3]
    check("No page errors or console errors", no_errors)
    b.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for x in problems:
    print(" -", x)
sys.exit(1 if problems else 0)
