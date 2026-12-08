"""Floating AI button with the robot mascot: every role, several pages, Light and Dark; open/close still works."""
import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3001"
OUT = sys.argv[1]
PAGES = ["/dashboard", "/billing", "/products", "/accounts", "/customers", "/settings", "/shift", "/notifications"]
problems = []


def note(m):
    print("  PROBLEM", m, flush=True)
    problems.append(m)


with sync_playwright() as pw:
    b = pw.chromium.launch()
    for role in ["owner", "manager", "accountant", "cashier"]:
        ctx = b.new_context(viewport={"width": 1366, "height": 900}, device_scale_factor=2)
        p = ctx.new_page()
        p.on("pageerror", lambda e: note(f"[{role}] page error: {e}"))
        p.on("console", lambda m: m.type == "error" and note(f"[{role}] console: {m.text[:200]}"))
        p.goto(f"{BASE}/login")
        p.fill("#login-email", f"{role}@e2e.local"); p.fill("#login-password", "password123"); p.click("button[type=submit]")
        p.wait_for_url(re.compile("/dashboard")); p.wait_for_load_state("networkidle")
        for theme in ("light", "dark"):
            p.request.put(f"{BASE}/api/me/theme", data={"theme": theme})
            seen = 0
            for path in PAGES:
                p.goto(f"{BASE}{path}"); p.wait_for_load_state("networkidle")
                if "/403" in p.url:
                    continue
                seen += 1
                btn = p.get_by_role("button", name="Open AI Assistant")
                if btn.count() != 1:
                    note(f"[{role}/{theme}] {path}: floating button count {btn.count()}"); continue
                box = btn.bounding_box()
                if round(box["width"]) != 56 or round(box["height"]) != 56 or box["x"] + 56 < 1366 - 30 or box["y"] + 56 < 900 - 30:
                    note(f"[{role}/{theme}] {path}: button moved/resized {box}")
                img = p.evaluate("""() => { const b = document.querySelector('button[aria-label="Open AI Assistant"]');
                    const i = b && b.querySelector('img'); if (!i) return null; const r = i.getBoundingClientRect();
                    const s = getComputedStyle(b);
                    return {src: i.getAttribute('src'), w: r.width, h: r.height, nw: i.naturalWidth, fit: getComputedStyle(i).objectFit,
                            radius: s.borderRadius, bg: s.backgroundColor, icon: !!b.querySelector('svg')}; }""")
                if not img or img["src"] != "/images/grozia-robot.svg" or img["nw"] == 0 or img["fit"] != "contain" or img["w"] != img["h"] or img["icon"]:
                    note(f"[{role}/{theme}] {path}: robot image wrong {img}")
                if path == "/dashboard":
                    print(role, theme, img, flush=True)
            # hover tooltip, open, close
            p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
            btn = p.get_by_role("button", name="Open AI Assistant")
            btn.hover(); p.wait_for_timeout(350)
            tip = p.get_by_role("tooltip")
            if tip.inner_text().strip() != "Open AI Assistant" or float(tip.evaluate("e => getComputedStyle(e).opacity")) < 0.9:
                note(f"[{role}/{theme}] tooltip not shown on hover")
            if role in ("owner", "cashier"):
                p.locator(".group.fixed").screenshot(path=f"{OUT}/fab_{role}_{theme}_hover.png")
                p.screenshot(path=f"{OUT}/fab_{role}_{theme}_page.png", clip={"x": 1166, "y": 760, "width": 200, "height": 140})
            btn.click()
            p.locator("#floating-assistant").get_by_text("How can I help you today?").wait_for(timeout=20000)
            close = p.get_by_role("button", name="Close AI Assistant")
            if close.get_attribute("aria-expanded") != "true":
                note(f"[{role}/{theme}] aria-expanded not true when open")
            close.click(); p.wait_for_timeout(400)
            if not p.get_by_role("button", name="Open AI Assistant").is_visible():
                note(f"[{role}/{theme}] button did not return after closing")
            print(f"{role}/{theme}: button on {seen} pages, open/close ok", flush=True)
        ctx.close()
    b.close()
print(f"\n{len(problems)} problem(s)")
for x in problems:
    print(" -", x)
