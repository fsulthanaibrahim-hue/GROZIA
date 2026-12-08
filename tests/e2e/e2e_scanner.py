"""Billing > Scan with a simulated camera (Chromium's fake device: moving test pattern, no barcode). The scanner must run
for several seconds without console errors, keep billing usable, and release the camera when closed."""
import re
import sys

from playwright.sync_api import expect, sync_playwright

from grozia_e2e import complete_button

BASE = "http://localhost:3001"
errors = []
with sync_playwright() as pw:
    b = pw.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    ctx = b.new_context(viewport={"width": 1440, "height": 950}, permissions=["camera"])
    p = ctx.new_page()
    p.on("console", lambda m: m.type in ("error", "warning") and not re.search(r"ERR_NAME_NOT_RESOLVED", m.text) and errors.append(f"{m.type}: {m.text[:200]}"))
    p.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    p.goto(f"{BASE}/login")
    p.fill("#login-email", "cashier@e2e.local")
    p.fill("#login-password", "password123")
    p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard"), timeout=120000)
    if not p.request.get(f"{BASE}/api/billing/settings").json()["shift"]:
        p.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
    p.goto(f"{BASE}/billing")
    expect(p.get_by_role("button", name=re.compile("^Add Milk 1L"))).to_be_visible(timeout=60000)
    errors.clear()
    p.get_by_role("button", name="Scan", exact=True).click()
    p.wait_for_function("() => { const v = document.querySelector('video'); return v && v.srcObject && v.readyState >= 2 }", timeout=20000)
    p.wait_for_timeout(6000)                                   # ~40 decode attempts on frames with no barcode
    engine = p.evaluate("'BarcodeDetector' in window ? 'BarcodeDetector' : 'ZXing'")
    live = p.evaluate("() => document.querySelector('video').srcObject.getTracks().filter(t => t.readyState === 'live').length")
    p.evaluate("window.__tracks = document.querySelector('video').srcObject.getTracks()")
    p.keyboard.press("Escape")
    p.wait_for_timeout(800)
    ended = p.evaluate("window.__tracks.every(t => t.readyState === 'ended')")
    # billing still works after closing the scanner
    p.get_by_role("button", name=re.compile("^Add Milk 1L")).click()
    expect(complete_button(p, "60.00")).to_be_visible(timeout=10000)
    b.close()

print(f"decoder: {engine}; camera tracks while scanning: {live}; all tracks stopped after closing: {ended}")
print("console problems while scanning:", errors or "none")
ok = live >= 1 and ended and not errors
print("PASS" if ok else "FAIL")
sys.exit(0 if ok else 1)
