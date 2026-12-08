"""Animated robot trigger: every role, Light/Dark, phone/tablet/desktop. Checks the container-free look, the idle /
welcome / still modes, that the whole robot is clickable, no overlap with the chat, pausing in a hidden tab, reduced
motion, and that the chat still answers. Saves a filmstrip of the idle loop and the welcome."""
import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3001"
OUT = sys.argv[1]
VIEWPORTS = {"phone": (390, 844, 56, 70), "tablet": (820, 1180, 64, 80), "desktop": (1366, 900, 64, 80)}
PAGES = ["/dashboard", "/billing", "/products", "/accounts", "/customers", "/settings", "/notifications"]
problems = []
TRIGGER = "#floating-trigger, button[aria-controls='floating-assistant'], button[aria-label='Open AI Assistant'], button[aria-label='Close AI Assistant']"
STATE_JS = """() => { const b = [...document.querySelectorAll('button')].find(x => /AI Assistant$/.test(x.getAttribute('aria-label') || '') && x.querySelector('svg.grozia-bot'));
  if (!b) return null; const s = getComputedStyle(b); const r = b.getBoundingClientRect(); const svg = b.querySelector('svg.grozia-bot');
  const an = sel => getComputedStyle(svg.querySelector(sel)).animationName;
  const ps = sel => getComputedStyle(svg.querySelector(sel)).animationPlayState;
  return {cls: svg.getAttribute('class'), bg: s.backgroundColor, border: s.borderTopWidth, shadow: s.boxShadow, img: !!b.querySelector('img'),
          w: r.width, h: r.height, right: innerWidth - r.right, bottom: innerHeight - r.bottom,
          all: an('.bot-all'), head: an('.bot-head'), eye: an('.bot-eye'), armR: an('.bot-arm-r'), armL: an('.bot-arm-l'),
          legL: an('.bot-leg-l'), legR: an('.bot-leg-r'), play: ps('.bot-all')}; }"""


def note(m):
    print("  PROBLEM", m, flush=True)
    problems.append(m)


def state(p):
    return p.evaluate(STATE_JS)


def login(p, role):
    p.goto(f"{BASE}/login")
    p.fill("#login-email", f"{role}@e2e.local"); p.fill("#login-password", "password123"); p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard")); p.wait_for_load_state("networkidle")


with sync_playwright() as pw:
    b = pw.chromium.launch()
    for role in ["owner", "manager", "accountant", "cashier"]:
        for vp, (w, h, bw, bh) in VIEWPORTS.items():
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2)
            p = ctx.new_page()
            p.on("pageerror", lambda e: note(f"[{role}/{vp}] page error: {e}"))
            p.on("console", lambda m: m.type == "error" and note(f"[{role}/{vp}] console: {m.text[:200]}"))
            login(p, role)
            for theme in ("light", "dark"):
                p.request.put(f"{BASE}/api/me/theme", data={"theme": theme})
                for path in PAGES if vp == "desktop" else ["/dashboard"]:
                    p.goto(f"{BASE}{path}"); p.wait_for_load_state("networkidle")
                    if "/403" in p.url:
                        continue
                    st = state(p); tag = f"[{role}/{vp}/{theme}] {path}"
                    if not st:
                        note(f"{tag}: animated robot missing"); continue
                    if st["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") or st["border"] != "0px" or st["shadow"] != "none" or st["img"]:
                        note(f"{tag}: container look {st}")
                    if round(st["w"]) != bw or round(st["h"]) != bh or st["right"] > 24 or st["bottom"] > 24:
                        note(f"{tag}: size/position {st}")
                    want = {"all": "bot-bob", "head": "bot-look", "eye": "bot-blink", "armR": "bot-arm-r-idle", "armL": "bot-swing-l", "legL": "bot-step-l", "legR": "bot-step-r"}
                    bad = {k: st[k] for k, v in want.items() if st[k] != v}
                    if bad or "bot-idle" not in st["cls"]:
                        note(f"{tag}: idle animation wrong {bad} {st['cls']}")
                p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
                robot = p.get_by_role("button", name="Open AI Assistant")
                if vp == "desktop":
                    robot.hover(); p.wait_for_timeout(400)
                    if p.get_by_role("tooltip").inner_text().strip() != "Open AI Assistant":
                        note(f"[{role}/{vp}/{theme}] tooltip missing")
                    p.mouse.move(10, 10)
                # hidden tab pauses the animation
                p.evaluate("""() => { Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'});
                               document.dispatchEvent(new Event('visibilitychange')); }""")
                p.wait_for_timeout(150)
                if state(p)["play"] != "paused":
                    note(f"[{role}/{vp}/{theme}] animation not paused in a hidden tab")
                p.evaluate("""() => { Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'visible'});
                               document.dispatchEvent(new Event('visibilitychange')); }""")
                p.wait_for_timeout(150)
                if state(p)["play"] != "running":
                    note(f"[{role}/{vp}/{theme}] animation did not resume")
                # click near the robot's feet: the whole figure is the trigger
                box = robot.bounding_box()
                p.mouse.click(box["x"] + box["width"] * 0.62, box["y"] + box["height"] * 0.9)
                p.wait_for_timeout(150)
                st = state(p)
                if "bot-welcome" not in st["cls"] or st["all"] != "bot-hop" or st["armR"] != "bot-wave":
                    note(f"[{role}/{vp}/{theme}] no welcome animation on open {st['cls']} {st['all']} {st['armR']}")
                if role == "owner" and vp == "desktop":
                    for i in range(6):
                        p.screenshot(path=f"{OUT}/welcome_{theme}_{i}.png", clip={"x": w - 120, "y": h - 110, "width": 120, "height": 110})
                        p.wait_for_timeout(280)
                panel = p.locator("#floating-assistant")
                panel.get_by_text("How can I help you today?").wait_for(timeout=20000)
                p.wait_for_timeout(2100)
                st = state(p)
                if "bot-still" not in st["cls"] or st["all"] != "none" or st["eye"] != "bot-blink":
                    note(f"[{role}/{vp}/{theme}] not still (blink only) after the welcome {st}")
                pr = panel.bounding_box(); rb = p.get_by_role("button", name="Close AI Assistant").bounding_box()
                if not (rb["y"] >= pr["y"] + pr["height"] - 0.5 or rb["x"] >= pr["x"] + pr["width"] - 0.5):
                    note(f"[{role}/{vp}/{theme}] robot overlaps the chat: panel {pr} robot {rb}")
                if role in ("owner", "cashier"):
                    p.screenshot(path=f"{OUT}/anim_{role}_{vp}_{theme}_open.png")
                inp = panel.locator("textarea, input[type=text]").last
                inp.fill("How many bills today?"); inp.press("Enter")
                p.wait_for_function("""() => { const el = document.querySelector('#floating-assistant [aria-live]');
                    return el && !el.innerText.includes('Thinking') && el.innerText.includes('bill'); }""", timeout=60000)
                p.get_by_role("button", name="Close AI Assistant").click(); p.wait_for_timeout(400)
                if panel.is_visible() or "bot-idle" not in (state(p) or {}).get("cls", ""):
                    note(f"[{role}/{vp}/{theme}] did not close / return to idle")
            print(f"{role}/{vp}: done", flush=True)
            ctx.close()

    # idle filmstrip (Light and Dark) to look at the motion
    for theme in ("light", "dark"):
        ctx = b.new_context(viewport={"width": 1366, "height": 900}, device_scale_factor=3); p = ctx.new_page()
        login(p, "owner"); p.request.put(f"{BASE}/api/me/theme", data={"theme": theme})
        p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
        for i in range(24):
            p.screenshot(path=f"{OUT}/idle_{theme}_{i:02d}.png", clip={"x": 1366 - 100, "y": 900 - 100, "width": 100, "height": 100})
            p.wait_for_timeout(750)
        ctx.close()
    # reduced motion
    ctx = b.new_context(reduced_motion="reduce"); p = ctx.new_page(); login(p, "cashier")
    st = state(p)
    if st["all"] != "none" or st["eye"] != "none" or st["armR"] != "none":
        note(f"reduced motion: robot still animates {st}")
    ctx.close(); b.close()
print(f"\n{len(problems)} problem(s)")
for x in problems:
    print(" -", x)
