"""Verify audit UI fixes D1, D2, D3, D5 on the ISOLATED stack (web :3001 -> API :8001 -> grozia-test-db).
Run right after e2e_godown_value.py (same seeded data: Toor Dal 1kg moved out of the Godown, its batch cost Rs120).

D1  no visible control lies under the AI Assistant robot's click area once a page is scrolled to its end; Billing's
    "Complete bill" is clear of it without scrolling (sticky panel); a real click on the last Godown row's menu works
D2  every Godown/Store row's "More actions" button is fully inside the table's visible area at every width
D3  a used-up Godown product shows its last batch cost ("last cost"), never "Purchase cost missing"
D5  Billing's Find customer / Add customer / Clear filters links use the theme's accent colour (Light and Dark);
    product-card stock text is not cut off
"""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
B = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_verify_d"
OUT.mkdir(exist_ok=True)
VIEWPORTS = {"desktop1440": (1440, 900), "desktop1280": (1280, 800), "tablet": (820, 1180), "phone": (390, 844)}
PAGES = {
    "owner": ["/dashboard", "/products/godown", "/products/store", "/billing/history", "/customers", "/accounts/ledger", "/staff", "/alerts"],
    "manager": ["/dashboard", "/products/godown", "/products/store", "/customers", "/alerts", "/damage"],
    "accountant": ["/dashboard", "/accounts/ledger", "/accounts/sales", "/products/godown", "/purchases"],
    "cashier": ["/billing", "/billing/history", "/customers", "/shift"],
}
problems, passed = [], []


def ok(name):
    passed.append(name)
    print("PASS", name, flush=True)


def bad(name, detail):
    problems.append(f"{name}: {detail}")
    print("FAIL", name, detail, flush=True)


UNDER_ROBOT = """() => {
  const main = document.querySelector('main'); main.scrollTop = main.scrollHeight;
  const robot = document.querySelector('button[aria-label="Open AI Assistant"], button[aria-label="Close AI Assistant"]');
  if (!robot) return { robot: null, hits: [] };
  const r = robot.getBoundingClientRect();
  const hits = [];
  for (const el of document.querySelectorAll('main a, main button, main input, main select, main textarea, main [role=button]')) {
    const b = el.getBoundingClientRect();
    if (!b.width || !b.height || getComputedStyle(el).visibility === 'hidden') continue;
    const overlap = Math.min(b.right, r.right) - Math.max(b.left, r.left) > 1 && Math.min(b.bottom, r.bottom) - Math.max(b.top, r.top) > 1;
    if (overlap) hits.push((el.getAttribute('aria-label') || el.textContent || el.tagName).trim().slice(0, 50));
  }
  return { robot: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)], hits };
}"""

ROW_MENUS_VISIBLE = """() => {
  const out = [];
  for (const btn of document.querySelectorAll('button[aria-label^="More actions for "]')) {
    const box = btn.closest('.overflow-x-auto') || document.querySelector('main');
    const b = btn.getBoundingClientRect(), c = box.getBoundingClientRect();
    const inside = b.left >= c.left - 0.5 && b.right <= c.right + 0.5 && b.right <= innerWidth + 0.5;
    const top = document.elementFromPoint(b.left + b.width / 2, Math.min(b.top + b.height / 2, innerHeight - 1));
    out.push({ name: btn.getAttribute('aria-label'), inside, right: Math.round(b.right), boxRight: Math.round(c.right),
               onTop: !!top && (top === btn || btn.contains(top)) });
  }
  return out;
}"""

ACCENT = """(sel) => {
  const probe = document.createElement('span'); probe.style.color = 'var(--color-accent)'; document.body.appendChild(probe);
  const accent = getComputedStyle(probe).color; probe.remove();
  return [...document.querySelectorAll(sel)].map(e => ({ text: e.textContent.trim(), color: getComputedStyle(e).color, accent }));
}"""

CARD_TEXT = """() => [...document.querySelectorAll('ul[aria-label="Product results"] > li')].map(li => {
  const btn = li.querySelector('button'); const c = btn.getBoundingClientRect();
  const spans = [...li.querySelectorAll('span')].filter(s => /available|Store|Godown|counted/.test(s.textContent) && s.children.length === 0);
  return spans.map(s => { const b = s.getBoundingClientRect();
    return { text: s.textContent.trim(), clipped: s.scrollWidth > s.clientWidth + 1 || b.right > c.right + 0.5,
             ellipsis: getComputedStyle(s).textOverflow === 'ellipsis' && getComputedStyle(s).overflow === 'hidden' }; });
}).flat()"""


def login(browser, role, vp, theme):
    w, h = VIEWPORTS[vp]
    ctx = browser.new_context(viewport={"width": w, "height": h}, is_mobile=vp == "phone", has_touch=vp != "desktop1440" and vp != "desktop1280")
    ctx.set_default_navigation_timeout(120000)
    p = ctx.new_page()
    errs = []
    p.on("pageerror", lambda e: errs.append(str(e)[:200]))
    p.goto(f"{B}/login")
    p.fill("#login-email", f"{role}@e2e.local")
    p.fill("#login-password", "password123")
    p.click("button[type=submit]")
    p.wait_for_url(re.compile("/(dashboard|billing)"), timeout=120000)
    r = p.request.put(f"{B}/api/me/theme", data={"theme": theme})
    assert r.ok, r.status
    return ctx, p, errs


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # ---------------- D1 across roles x viewports (Light) + Dark for one size ----------------
    for role, pages in PAGES.items():
        for vp in VIEWPORTS:
            for theme in (["light", "dark"] if vp == "desktop1440" else ["light"]):
                ctx, p, errs = login(browser, role, vp, theme)
                for path in pages:
                    p.goto(B + path, wait_until="domcontentloaded")
                    try:
                        p.wait_for_selector("main h1, main h2", timeout=60000)
                        p.wait_for_load_state("networkidle", timeout=20000)
                    except Exception:  # noqa: BLE001
                        pass
                    if "/403" in p.url:
                        continue
                    res = p.evaluate(UNDER_ROBOT)
                    name = f"D1 {role}/{vp}/{theme} {path}"
                    if res["robot"] is None:
                        bad(name, "robot button not found")
                    elif res["hits"]:
                        bad(name, f"under the robot at page end: {res['hits']}")
                        p.screenshot(path=str(OUT / f"D1_{role}_{vp}_{theme}_{path.strip('/').replace('/', '_')}.png"))
                    else:
                        ok(name)
                if errs:
                    bad(f"page errors {role}/{vp}/{theme}", errs[:3])
                ctx.close()

    # ---------------- D1 Billing: Complete bill clear of the robot (sticky panel, no scrolling) ----------------
    for vp in ("desktop1440", "desktop1280"):
        ctx, p, _ = login(browser, "cashier", vp, "light")
        p.request.post(f"{B}/api/shifts/open", data={"opening_cash": 0})
        p.goto(f"{B}/billing")
        box = p.get_by_placeholder(re.compile("Name, barcode or product code"))
        box.fill("8901234567890")
        box.press("Enter")
        btn = p.get_by_role("button", name=re.compile(r"Complete bill"))
        expect(btn).to_be_visible(timeout=30000)
        geo = btn.evaluate("""(b) => { const r = b.getBoundingClientRect(); const robot = document.querySelector('button[aria-label="Open AI Assistant"]').getBoundingClientRect();
            const overlap = Math.min(r.right, robot.right) > Math.max(r.left, robot.left) && Math.min(r.bottom, robot.bottom) > Math.max(r.top, robot.top);
            const hit = document.elementFromPoint(r.right - 6, r.top + r.height / 2);
            return { btn: [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)],
                     robot: [Math.round(robot.left), Math.round(robot.top), Math.round(robot.right), Math.round(robot.bottom)], overlap,
                     rightEndIsButton: !!hit && (hit === b || b.contains(hit)), main: document.querySelector('main').scrollTop }; }""")
        p.screenshot(path=str(OUT / f"D1_billing_{vp}.png"))
        (ok if not geo["overlap"] and geo["rightEndIsButton"] else lambda n: bad(n, geo))(f"D1 Billing 'Complete bill' clear of the robot at {vp} {geo}")
        ctx.close()

    # ---------------- D2 + D3 + real click on the last row's menu ----------------
    for vp in VIEWPORTS:
        for theme in (["light", "dark"] if vp == "desktop1440" else ["light"]):
            ctx, p, _ = login(browser, "owner", vp, theme)
            for loc in ("godown", "store"):
                p.goto(f"{B}/products/{loc}")
                expect(p.get_by_role("heading", name=re.compile(f"{loc} inventory", re.I))).to_be_visible(timeout=60000)
                p.wait_for_load_state("networkidle", timeout=20000)
                rows = p.evaluate(ROW_MENUS_VISIBLE)
                badrows = [r for r in rows if not r["inside"]]
                name = f"D2 {loc} {vp}/{theme}: {len(rows)} row menus inside the visible table"
                (ok(name) if rows and not badrows else bad(name, badrows or "no rows"))
                if rows:
                    last = p.get_by_role("button", name=rows[-1]["name"])
                    last.click(timeout=15000)                                          # a real click, no force
                    menu_ok = p.get_by_role("menu").count() == 1
                    (ok if menu_ok else lambda n: bad(n, "menu did not open"))(f"D1/D2 {loc} {vp}/{theme}: last row's menu opens with a real click")
                    p.keyboard.press("Escape")
                    if p.get_by_role("menu").count():
                        p.mouse.click(5, 5)
                if loc == "godown":
                    row = p.locator("tbody > tr", has_text="Toor Dal 1kg").first
                    if row.count():
                        txt = row.inner_text()
                        cost_col_shown = p.evaluate("""() => { const th = [...document.querySelectorAll('thead th')].find(t => /purchase cost/i.test(t.textContent));
                                                          return !!th && getComputedStyle(th).display !== 'none'; }""")
                        if cost_col_shown:
                            good = "last cost" in txt and "120.00" in txt and "Purchase cost missing" not in txt
                        else:   # phones hide the Purchase cost column by design (m-hide-8): no misleading warning anywhere
                            good = vp == "phone" and "Purchase cost missing" not in txt
                        (ok if good else lambda n: bad(n, txt.replace(chr(10), " | ")[:300]))(f"D3 Godown {vp}/{theme}: used-up Toor Dal shows ₹120.00 last cost")
                    else:
                        bad(f"D3 Godown {vp}/{theme}", "Toor Dal row not listed")
                p.screenshot(path=str(OUT / f"D2_{loc}_{vp}_{theme}.png"))
            ctx.close()

    # ---------------- D5 ----------------
    for vp in VIEWPORTS:
        for theme in ("light", "dark"):
            ctx, p, _ = login(browser, "cashier", vp, theme)
            p.goto(f"{B}/billing")
            expect(p.get_by_role("button", name=re.compile("Find customer"))).to_be_visible(timeout=60000)
            p.wait_for_selector('ul[aria-label="Product results"] > li', timeout=60000)
            links = p.evaluate(ACCENT, "#current-bill button")
            wanted = [l for l in links if re.search(r"Find customer|Add customer", l["text"])]
            off = [l for l in wanted if l["color"] != l["accent"]]
            (ok if len(wanted) == 2 and not off else lambda n: bad(n, wanted))(f"D5 links accent {vp}/{theme}: {[(l['text'], l['color']) for l in wanted]}")
            cards = p.evaluate(CARD_TEXT)
            clipped = [c for c in cards if c["clipped"] or c["ellipsis"]]
            (ok if cards and not clipped else lambda n: bad(n, clipped or "no card text"))(f"D5 product cards {vp}/{theme}: {len(cards)} stock lines, none cut off")
            p.screenshot(path=str(OUT / f"D5_billing_{vp}_{theme}.png"))
            # Clear filters (only shown when a search matches nothing)
            p.get_by_placeholder(re.compile("Name, barcode or product code")).fill("zzzz-no-such-product")
            p.wait_for_timeout(900)
            cf = p.evaluate(ACCENT, "main button")
            cf = [l for l in cf if l["text"] == "Clear filters"]
            if cf:
                (ok if cf[0]["color"] == cf[0]["accent"] else lambda n: bad(n, cf))(f"D5 'Clear filters' accent {vp}/{theme}")
            ctx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for x in problems:
    print("PROBLEM:", x)
sys.exit(1 if problems else 0)
