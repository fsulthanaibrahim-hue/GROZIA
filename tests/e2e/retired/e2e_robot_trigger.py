"""Standalone robot trigger (no circle): every role, Light/Dark, phone/tablet/desktop; open/close; no overlap with the chat."""
import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3001"
OUT = sys.argv[1]
VIEWPORTS = {"phone": (390, 844, 56), "tablet": (820, 1180, 64), "desktop": (1366, 900, 64)}
PAGES = ["/dashboard", "/billing", "/products", "/accounts", "/customers", "/settings", "/notifications"]
problems = []
STYLE_JS = """() => { const b = document.querySelector('button[aria-controls="floating-assistant"], button[aria-label="Open AI Assistant"]');
  const i = b.querySelector('img'); const s = getComputedStyle(b); const r = b.getBoundingClientRect(); const ir = i.getBoundingClientRect();
  const anim = getComputedStyle(i.parentElement).animationName;
  return {bg: s.backgroundColor, border: s.borderTopWidth, shadow: s.boxShadow, w: r.width, h: r.height, right: innerWidth - r.right,
          bottom: innerHeight - r.bottom, iw: ir.width, ih: ir.height, fit: getComputedStyle(i).objectFit, nw: i.naturalWidth,
          svgInside: !!b.querySelector('svg'), anim}; }"""


def note(m):
    print("  PROBLEM", m, flush=True)
    problems.append(m)


with sync_playwright() as pw:
    b = pw.chromium.launch()
    for role in ["owner", "manager", "accountant", "cashier"]:
        for vp, (w, h, size) in VIEWPORTS.items():
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2)
            p = ctx.new_page()
            p.on("pageerror", lambda e: note(f"[{role}/{vp}] page error: {e}"))
            p.on("console", lambda m: m.type == "error" and note(f"[{role}/{vp}] console: {m.text[:200]}"))
            p.goto(f"{BASE}/login")
            p.fill("#login-email", f"{role}@e2e.local"); p.fill("#login-password", "password123"); p.click("button[type=submit]")
            p.wait_for_url(re.compile("/dashboard")); p.wait_for_load_state("networkidle")
            for theme in ("light", "dark"):
                p.request.put(f"{BASE}/api/me/theme", data={"theme": theme})
                for path in PAGES if vp == "desktop" else ["/dashboard"]:
                    p.goto(f"{BASE}{path}"); p.wait_for_load_state("networkidle")
                    if "/403" in p.url:
                        continue
                    st = p.evaluate(STYLE_JS)
                    tag = f"[{role}/{vp}/{theme}] {path}"
                    if st["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") or st["border"] != "0px" or st["shadow"] != "none" or st["svgInside"]:
                        note(f"{tag}: trigger has a container look {st}")
                    if round(st["w"]) != size or round(st["iw"]) != size or st["fit"] != "contain" or st["nw"] == 0:
                        note(f"{tag}: robot size/fit wrong {st}")
                    if st["right"] > 24 or st["bottom"] > 24:
                        note(f"{tag}: not in the bottom-right corner {st}")
                    if st["anim"] != "grozia-float":
                        note(f"{tag}: not floating ({st['anim']})")
                p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
                robot = p.get_by_role("button", name="Open AI Assistant")
                if vp == "desktop":
                    robot.hover(); p.wait_for_timeout(400)
                    if p.get_by_role("tooltip").inner_text().strip() != "Open AI Assistant":
                        note(f"[{role}/{vp}/{theme}] tooltip missing")
                if role in ("owner", "cashier"):
                    p.screenshot(path=f"{OUT}/robot_{role}_{vp}_{theme}_closed.png", clip={"x": w - 230, "y": h - 150, "width": 230, "height": 150})
                # click on the robot's lower body (not the centre) to prove the whole image is the trigger
                box = robot.bounding_box()
                p.mouse.click(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.88)
                panel = p.locator("#floating-assistant")
                panel.get_by_text("How can I help you today?").wait_for(timeout=20000)
                p.wait_for_timeout(400)
                pr = panel.bounding_box(); rb = p.get_by_role("button", name="Close AI Assistant").bounding_box()
                if not (rb["y"] >= pr["y"] + pr["height"] - 0.5 or rb["x"] >= pr["x"] + pr["width"] - 0.5):
                    note(f"[{role}/{vp}/{theme}] robot overlaps the open chat: panel {pr} robot {rb}")
                if p.evaluate("getComputedStyle(document.querySelector('button[aria-label=\"Close AI Assistant\"] span')).animationName") != "none":
                    note(f"[{role}/{vp}/{theme}] robot still bobbing while chat is open")
                if role in ("owner", "cashier"):
                    p.screenshot(path=f"{OUT}/robot_{role}_{vp}_{theme}_open.png")
                # the chat still answers
                box_in = panel.locator("textarea, input[type=text]").last
                box_in.fill("How many bills today?"); box_in.press("Enter")
                p.wait_for_function("""() => { const el = document.querySelector('#floating-assistant [aria-live]');
                    return el && !el.innerText.includes('Thinking') && el.innerText.includes('bill'); }""", timeout=60000)
                p.get_by_role("button", name="Close AI Assistant").click(); p.wait_for_timeout(400)
                if panel.is_visible():
                    note(f"[{role}/{vp}/{theme}] clicking the robot did not close the chat")
                if not p.get_by_role("button", name="Open AI Assistant").is_visible():
                    note(f"[{role}/{vp}/{theme}] robot not back after closing")
            print(f"{role}/{vp}: ok", flush=True)
            ctx.close()
    # reduced motion: no bobbing
    ctx = b.new_context(reduced_motion="reduce"); p = ctx.new_page()
    p.goto(f"{BASE}/login"); p.fill("#login-email", "owner@e2e.local"); p.fill("#login-password", "password123"); p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard")); p.wait_for_load_state("networkidle")
    if p.evaluate("getComputedStyle(document.querySelector('button[aria-label=\"Open AI Assistant\"] span')).animationName") != "none":
        note("reduced motion: robot still animates")
    ctx.close(); b.close()
print(f"\n{len(problems)} problem(s)")
for x in problems:
    print(" -", x)
