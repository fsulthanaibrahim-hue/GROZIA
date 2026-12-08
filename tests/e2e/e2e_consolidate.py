"""Godown page > Move all Store stock here (ISOLATED stack, seed_cashier.py: Milk 20 in the Store with batch MLK-2611
8 units, Basmati Rice 3, Brown Bread 10). Manager sees the preview only; Owner confirms; stock moves; second run refused."""
import re
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_consolidate"
OUT.mkdir(exist_ok=True)
problems, passed = [], []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:5])[:700]}")
        print("FAIL", name, problems[-1], flush=True)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    page = ctx.new_page()
    who = email.split("@")[0]
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(|ERR_NAME_NOT_RESOLVED", m.text) and problems.append(f"[{who}] console: {m.text[:200]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=120000)
    return ctx, page


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql], check=True, capture_output=True, text=True).stdout.strip()


def levels():
    return psql("SELECT string_agg(p.id||':'||coalesce(p.stock_quantity,-1)||'/'||coalesce(l.quantity,0), ' ' ORDER BY p.id) FROM products p "
                "LEFT JOIN location_stock l ON l.product_id=p.id AND l.location_id=2")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    before = levels()
    print("before", before)

    def manager_preview_only():
        ctx, m = login(browser, "manager@e2e.local")
        m.goto(f"{BASE}/products/godown")
        m.get_by_role("button", name="Move all Store stock here…").click()
        d = m.get_by_role("dialog", name="Move all Store stock to the Godown")
        expect(d.get_by_text("Only the Owner can run this move.")).to_be_visible(timeout=60000)
        expect(d.get_by_role("button", name=re.compile("units to the Godown"))).to_have_count(0)
        ctx.close()
        assert levels() == before
    check("Manager: preview only, cannot run it", manager_preview_only)

    ctx, o = login(browser, "owner@e2e.local")

    def owner_runs():
        o.goto(f"{BASE}/products/godown")
        o.get_by_role("button", name="Move all Store stock here…").click()
        d = o.get_by_role("dialog", name="Move all Store stock to the Godown")
        expect(d.get_by_text("MLK-2611")).to_be_visible(timeout=60000)
        btn = d.get_by_role("button", name=re.compile(r"Move \d+ units to the Godown"))
        expect(btn).to_be_disabled()
        o.screenshot(path=OUT / "01_preview.png", full_page=True)
        assert levels() == before                                  # preview changed nothing
        d.get_by_role("checkbox").check()
        btn.click()
        expect(d.get_by_text(re.compile(r"Done\. Transfer TR-\d{5}"))).to_be_visible(timeout=30000)
        after = levels()
        print("after ", after)
        tot = lambda s: {x.split(':')[0]: sum(max(int(v), 0) for v in x.split(':')[1].split('/')) for x in s.split()}  # noqa: E731
        assert tot(after) == tot(before), (before, after)
        d.get_by_role("button", name="Close").last.click()
        expect(o.locator("tbody > tr", has_text="Milk 1L").first).to_be_visible(timeout=30000)
        o.screenshot(path=OUT / "02_godown.png", full_page=True)
    check("Owner: preview, confirm, stock moved with totals unchanged; Godown list shows it", owner_runs)

    def once_only():
        o.reload()
        o.get_by_role("button", name="Move all Store stock here…").click()
        d = o.get_by_role("dialog", name="Move all Store stock to the Godown")
        expect(d.get_by_text(re.compile(r"Already done by transfer TR-\d{5}"))).to_be_visible(timeout=60000)
        expect(d.get_by_role("button", name=re.compile("units to the Godown"))).to_have_count(0)
        o.goto(f"{BASE}/products/transfers?status=received")
        expect(o.locator("main tbody tr", has_text="Store").first).to_be_visible(timeout=60000)
    check("Second time: 'Already done', no button; the transfer is listed as Received", once_only)
    ctx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
