"""3D roaming robot companion, end to end on the ISOLATED stack.

Every role x Light/Dark x phone/tablet/desktop: WebGL canvas renders (three.js) in a transparent click-through strip
of the right size in the bottom-right corner, no container look, closed robot idles/roams, it animates and stops
drawing in a hidden tab, tooltip, pointing at it + clicking opens the chat, robot never overlaps the chat, the state
machine follows the chat (greet -> listen while typing -> think -> happy -> idle), clicking it closes the chat, the AI
still answers, no console errors. Then: roaming stays inside the strip and the hit target follows the robot, pointing
at it stops it, clicks beside it reach the page, and reduced motion keeps a still robot at home."""
import hashlib
import re
import sys

from playwright.sync_api import sync_playwright

from known_warnings import known_driver_warning   # only the exact Direct3D X4122 shader-precision notice (see file)

BASE = "http://localhost:3001"
OUT = sys.argv[1]
VIEWPORTS = {"phone": (390, 844, 150, 68), "tablet": (820, 1180, 220, 84), "desktop": (1366, 900, 220, 84)}
PAGES = ["/dashboard", "/billing", "/products", "/accounts", "/customers", "/settings", "/notifications", "/returns"]
STRIP = "div.pointer-events-none.fixed:has(canvas)"
TRIG = "button[aria-label='Open AI Assistant'], button[aria-label='Close AI Assistant']"
CLOSED = ["idle", "walk", "run", "wave"]
problems = []


def note(m):
    print("  PROBLEM", m, flush=True)
    problems.append(m)


def trig(p):
    return p.locator(TRIG).first


def strip(p):
    return p.locator(STRIP).first


def robot_state(p):
    return trig(p).get_attribute("data-robot")


def shot_hash(p):
    return hashlib.md5(strip(p).screenshot()).hexdigest()


def wait_state(p, want, timeout=8000):
    want = want if isinstance(want, (list, tuple)) else [want]
    try:
        p.wait_for_function(f"""() => {{ const b = document.querySelector("{TRIG}"); return b && {want!r}.includes(b.getAttribute('data-robot')); }}""", timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return False


def point_at_robot(p):
    """Move the pointer onto the robot (it stops and faces you); returns the click point where it now stands."""
    bx = trig(p).bounding_box(); p.mouse.move(bx["x"] + bx["width"] / 2, bx["y"] + bx["height"] * 0.6)
    p.wait_for_timeout(900)
    bx = trig(p).bounding_box(); x, y = bx["x"] + bx["width"] / 2, bx["y"] + bx["height"] * 0.6
    p.mouse.move(x, y)
    return x, y


def login(p, role):
    p.goto(f"{BASE}/login")
    p.fill("#login-email", f"{role}@e2e.local"); p.fill("#login-password", "password123"); p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard")); p.wait_for_load_state("networkidle")


with sync_playwright() as pw:
    b = pw.chromium.launch()
    for role in (sys.argv[2:] or ["owner", "manager", "accountant", "cashier"]):
        for vp, (w, h, sw, sh) in VIEWPORTS.items():
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2)
            ctx.set_default_navigation_timeout(120000)
            p = ctx.new_page()
            p.on("pageerror", lambda e: note(f"[{role}/{vp}] page error: {e}"))
            p.on("console", lambda m: m.type in ("error", "warning") and "GPU stall" not in m.text
                 and not known_driver_warning(m.type, m.text) and note(f"[{role}/{vp}] console {m.type}: {m.text[:200]}"))
            login(p, role)
            for theme in ("light", "dark"):
                p.request.put(f"{BASE}/api/me/theme", data={"theme": theme})
                for path in PAGES if vp == "desktop" else ["/dashboard"]:
                    p.goto(f"{BASE}{path}"); p.wait_for_load_state("networkidle")
                    if "/403" in p.url:
                        continue
                    tag = f"[{role}/{vp}/{theme}] {path}"
                    try:
                        p.wait_for_selector(f"{STRIP} canvas", timeout=30000)
                    except Exception:  # noqa: BLE001
                        note(f"{tag}: 3D canvas never appeared"); continue
                    info = p.evaluate(f"""() => {{ const st = document.querySelector("{STRIP}"); const c = st.querySelector('canvas');
                        const b = document.querySelector("{TRIG}"); const s = getComputedStyle(b); const ss = getComputedStyle(st);
                        const r = st.getBoundingClientRect();
                        return {{ engine: c.getAttribute('data-engine'), cw: c.width, ch: c.height, bg: s.backgroundColor, sbg: ss.backgroundColor,
                                 border: s.borderTopWidth, shadow: s.boxShadow, pe: ss.pointerEvents, w: r.width, h: r.height,
                                 right: innerWidth - r.right, bottom: innerHeight - r.bottom, img: !!st.querySelector('img'),
                                 docW: document.documentElement.scrollWidth, vw: innerWidth }}; }}""")
                    if not (info["engine"] or "").startswith("three.js r182") or info["cw"] == 0:
                        note(f"{tag}: not a three.js WebGL canvas {info}")
                    if info["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") or info["sbg"] not in ("rgba(0, 0, 0, 0)", "transparent") \
                            or info["border"] != "0px" or info["shadow"] != "none" or info["img"] or info["pe"] != "none":
                        note(f"{tag}: container look / strip catches clicks {info}")
                    if round(info["w"]) != sw or round(info["h"]) != sh or info["right"] > 20 or info["bottom"] > 20:
                        note(f"{tag}: size/position {info}")
                    if info["docW"] > info["vw"]:
                        note(f"{tag}: horizontal scroll {info}")
                    if not wait_state(p, CLOSED):
                        note(f"{tag}: closed robot not idle/roaming ({robot_state(p)})")
                p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
                p.wait_for_selector(f"{STRIP} canvas", timeout=30000); p.wait_for_timeout(600)
                # it is animating, and stops drawing in a hidden tab
                h1 = shot_hash(p); p.wait_for_timeout(450); h2 = shot_hash(p)
                if h1 == h2:
                    note(f"[{role}/{vp}/{theme}] robot not moving while idle")
                p.evaluate("""() => { Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'hidden'});
                               document.dispatchEvent(new Event('visibilitychange')); }""")
                p.wait_for_timeout(300); h3 = shot_hash(p); p.wait_for_timeout(500); h4 = shot_hash(p)
                if h3 != h4:
                    note(f"[{role}/{vp}/{theme}] still rendering in a hidden tab")
                p.evaluate("""() => { Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => 'visible'});
                               document.dispatchEvent(new Event('visibilitychange')); }""")
                x, y = point_at_robot(p)
                if vp == "desktop" and p.get_by_role("tooltip").inner_text().strip() != "Open AI Assistant":
                    note(f"[{role}/{vp}/{theme}] tooltip missing")
                p.mouse.click(x, y)
                panel = p.locator("#floating-assistant")
                panel.get_by_text("How can I help you today?").wait_for(timeout=20000)
                if not wait_state(p, "greet", 3000):
                    note(f"[{role}/{vp}/{theme}] no greeting wave on open ({robot_state(p)})")
                p.mouse.move(5, 5)
                if role == "owner" and theme == "light":
                    p.wait_for_timeout(500); strip(p).screenshot(path=f"{OUT}/greet_{vp}.png")
                pr = panel.bounding_box(); rb = strip(p).bounding_box()
                if not rb["y"] >= pr["y"] + pr["height"] - 0.5:
                    note(f"[{role}/{vp}/{theme}] robot strip overlaps the chat: panel {pr} strip {rb}")
                if role in ("owner", "cashier"):
                    p.screenshot(path=f"{OUT}/open_{role}_{vp}_{theme}.png")
                if not wait_state(p, "idle", 5000):
                    note(f"[{role}/{vp}/{theme}] not back to idle after greeting ({robot_state(p)})")
                x0 = trig(p).bounding_box()["x"]
                inp = panel.locator("textarea").last
                inp.fill("How many bills today?")
                if not wait_state(p, "listen", 3000):
                    note(f"[{role}/{vp}/{theme}] not listening while typing ({robot_state(p)})")
                p.evaluate(f"""() => {{ window.__robotSeen = []; const b = document.querySelector("{TRIG}");
                    new MutationObserver(() => window.__robotSeen.push(b.getAttribute('data-robot'))).observe(b, {{attributes: true, attributeFilter: ['data-robot']}}); }}""")
                inp.press("Enter")
                p.wait_for_function("""() => { const el = document.querySelector('#floating-assistant [aria-live]');
                    return el && !el.innerText.includes('Thinking') && el.innerText.includes('bill'); }""", timeout=60000)
                wait_state(p, "idle", 6000)
                seen = p.evaluate("window.__robotSeen")
                if "think" not in seen or "happy" not in seen or seen[-1] != "idle":
                    note(f"[{role}/{vp}/{theme}] chat states not followed: {seen}")
                if abs(trig(p).bounding_box()["x"] - x0) > 0.5:
                    note(f"[{role}/{vp}/{theme}] robot roamed while the chat was open")
                trig(p).click(); p.wait_for_timeout(400)
                if panel.is_visible() or trig(p).get_attribute("aria-label") != "Open AI Assistant":
                    note(f"[{role}/{vp}/{theme}] robot click did not close the chat")
                p.mouse.move(5, 5)
            print(f"{role}/{vp}: done", flush=True)
            ctx.close()

    # roaming: inside the strip, hit target follows, pointing stops it, clicks beside it reach the page
    ctx = b.new_context(viewport={"width": 1366, "height": 900}, device_scale_factor=2); p = ctx.new_page()
    ctx.set_default_navigation_timeout(120000)
    login(p, "manager"); p.wait_for_selector(f"{STRIP} canvas", timeout=30000)
    sb = strip(p).bounding_box(); xs = set(); states = set()
    for i in range(70):
        tb = trig(p).bounding_box(); xs.add(round(tb["x"])); states.add(robot_state(p))
        if tb["x"] < sb["x"] - 0.5 or tb["x"] + tb["width"] > sb["x"] + sb["width"] + 0.5:
            note(f"hit target left the strip: {tb} strip {sb}")
        if i < 12:
            strip(p).screenshot(path=f"{OUT}/roam_{i:02d}.png")
        p.wait_for_timeout(400)
    print("roam states", sorted(s for s in states if s), "distinct x", len(xs), flush=True)
    if "walk" not in states or len(xs) < 5:
        note(f"the robot did not roam: states {states}, x positions {sorted(xs)}")
    wait_state(p, ["walk", "run"], 25000)
    point_at_robot(p); p.wait_for_timeout(1200)
    x1 = trig(p).bounding_box()["x"]; p.wait_for_timeout(1500); x2 = trig(p).bounding_box()["x"]
    if abs(x1 - x2) > 0.5 or robot_state(p) != "idle":
        note(f"pointing at it did not stop it ({x1} -> {x2}, {robot_state(p)})")
    p.mouse.move(5, 5)
    tb = trig(p).bounding_box(); sb = strip(p).bounding_box()
    px = sb["x"] + 4 if tb["x"] - sb["x"] > 30 else sb["x"] + sb["width"] - 4
    hit = p.evaluate(f"""() => {{ const e = document.elementFromPoint({px}, {sb['y'] + sb['height'] / 2});
        return e.tagName + ' ' + (e.closest("{STRIP}") ? 'strip' : 'page'); }}""")
    if hit.endswith("strip"):
        note(f"strip catches clicks beside the robot: {hit}")
    ctx.close()
    # reduced motion: a still robot at home (renders once, then nothing changes)
    ctx = b.new_context(viewport={"width": 1366, "height": 900}, reduced_motion="reduce"); p = ctx.new_page()
    ctx.set_default_navigation_timeout(120000)
    login(p, "cashier"); p.wait_for_selector(f"{STRIP} canvas", timeout=30000); p.wait_for_timeout(1200)
    h1 = shot_hash(p); p.wait_for_timeout(1500); h2 = shot_hash(p)
    if h1 != h2:
        note("reduced motion: robot still animates")
    tr = p.evaluate(f"""() => document.querySelector("{TRIG}").parentElement.style.transform""")
    if tr not in ("", "translateX(0px)", "translateX(0.0px)", "translateX(-0.0px)"):
        note(f"reduced motion: robot not at home ({tr})")
    strip(p).screenshot(path=f"{OUT}/reduced.png")
    ctx.close(); b.close()
print(f"\n{len(problems)} problem(s)")
for x in problems:
    print(" -", x)
