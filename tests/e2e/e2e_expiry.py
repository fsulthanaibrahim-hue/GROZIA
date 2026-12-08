"""Expiry alerts in the Alerts page (ISOLATED stack, seed_expiry.py data; seed_testdb is run by it)."""
from e2e_paths import API_DIR, API_PYTHON  # repo-relative paths (tests/e2e/e2e_paths.py)
import re
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_expiry"
OUT.mkdir(exist_ok=True)
problems, passed = [], []
subprocess.run([API_PYTHON, str(HERE / "seed_expiry.py")], check=True, cwd=API_DIR, capture_output=True)


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:6])[:800]}")
        print("FAIL", problems[-1], flush=True)


def login(ctx, email):
    p = ctx.new_page()
    p.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    p.on("response", lambda r: r.status >= 500 and "/api/" in r.url and problems.append(f"HTTP {r.status} {r.url}"))
    p.goto(f"{BASE}/login")
    p.fill("#login-email", email)
    p.fill("#login-password", "password123")
    p.keyboard.press("Enter")
    p.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=120000)
    return p


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.set_default_navigation_timeout(120000)
    m = login(ctx, "manager@e2e.local")

    def scan_and_filter():
        m.goto(f"{BASE}/alerts")
        expect(m.locator("text=Checked automatically every day at 07:00 (Asia/Kolkata)")).to_be_visible()
        m.get_by_role("button", name="Check expiry now").click()
        expect(m.get_by_role("status").filter(has_text="5 new alert(s)")).to_be_visible()
        m.get_by_role("button", name=re.compile(r"^Godown")).click()
        rows = m.locator("table tbody tr")
        expect(rows).to_have_count(2)
        text = m.locator("table").inner_text()
        assert "MILK-001" in text and "CHS-009" in text and "Missing cost" in text and "20 piece(s)" in text and "₹1,000.00" in text, text
        m.get_by_role("button", name=re.compile(r"^Already expired")).click()
        expect(rows).to_have_count(1)
        assert "CHS-007" in m.locator("table").inner_text()
        m.get_by_role("button", name=re.compile(r"^Store")).click()
        expect(rows).to_have_count(3)
        m.screenshot(path=str(OUT / "store.png"), full_page=True)
        rows.filter(has_text="BUT-005").click()
        expect(m.locator("text=Open the batch")).to_be_visible()
        expect(m.locator("text=Expires in 2 days").first).to_be_visible()
        m.screenshot(path=str(OUT / "detail.png"), full_page=True)
        m.get_by_role("link", name="Open the batch").click()
        m.wait_for_url(re.compile(r"/products/\d+\?batch=\d+"))
    check("manager: scan now, location and level filters, detail, batch link", scan_and_filter)

    def preference():
        m.goto(f"{BASE}/notifications")
        box = m.get_by_label("Also email me product expiry alerts")
        expect(box).not_to_be_checked()
        box.check()
        expect(box).to_be_checked()
        assert subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc",
                               "select email_expiry_alerts from users where email='manager@e2e.local'"], capture_output=True, text=True).stdout.strip() == "t"
        acc = login(ctx, "accountant@e2e.local")
        acc.goto(f"{BASE}/notifications")
        acc.wait_for_timeout(1500)
        expect(acc.get_by_label("Also email me product expiry alerts")).to_have_count(0)
    check("email opt-in for Owner/Manager only", preference)
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
raise SystemExit(1 if problems else 0)
