"""The 2D AI Assistant robot (what browsers without hardware WebGL get, e.g. headless Chromium) and the robot mascot in
the chat, on the ISOLATED stack. Replaces the retired e2e_fab / e2e_mascot / e2e_robot_trigger / e2e_robot_anim, which
tested earlier versions of this button; the 3D robot itself is covered by e2e_robot3d.py (run with the GPU).

Every role x Light/Dark x phone/tablet/desktop, on several pages:
  the floating robot is the vector figure (no WebGL canvas), idle-animated, in the bottom-right strip, fully on screen;
  the button "Open AI Assistant" sits over the robot and opens the chat; the chat never overlaps the robot strip;
  the chat header shows the mascot avatar and the welcome screen the waving figure; "Close AI Assistant" closes it;
  a question gets an answer with the mascot beside it; reduced motion stops every robot animation;
  the /assistant page shows the mascot too; no page errors or console errors.
Usage: e2e_robot2d.py <output folder> [role ...]"""
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent / "out" / "e2e_robot2d")
OUT.mkdir(parents=True, exist_ok=True)
VIEWPORTS = {"phone": (390, 844), "tablet": (820, 1180), "desktop": (1366, 900)}
PAGES = {"owner": ["/dashboard", "/billing", "/products", "/accounts"], "manager": ["/dashboard", "/products"],
         "accountant": ["/dashboard", "/accounts"], "cashier": ["/dashboard", "/billing"]}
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


def login(p, role):
    p.goto(f"{BASE}/login")
    p.fill("#login-email", f"{role}@e2e.local")
    p.fill("#login-password", "password123")
    p.click("button[type=submit]")
    p.wait_for_url(re.compile("/(dashboard|billing)"), timeout=120000)


def strip(p):
    """the fixed bottom-right area that holds the robot and its button"""
    return p.locator("div.fixed", has=p.get_by_role("button", name=re.compile(r"^(Open|Close) AI Assistant$")))


def animated(locator) -> bool:
    """true if any part of the SVG robot has a running CSS animation"""
    return locator.evaluate("svg => [svg, ...svg.querySelectorAll('*')].some(n => getComputedStyle(n).animationName !== 'none')")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for role in (sys.argv[2:] or ["owner", "manager", "accountant", "cashier"]):
        for vp, (w, h) in VIEWPORTS.items():
            for theme in ("light", "dark"):
                tag = f"{role}/{vp}/{theme}"

                def run(role=role, vp=vp, w=w, h=h, theme=theme, tag=tag):
                    ctx = browser.new_context(viewport={"width": w, "height": h})
                    p = ctx.new_page()
                    errs: list[str] = []
                    p.on("pageerror", lambda e: errs.append(f"page error: {e}"))
                    p.on("console", lambda m: m.type == "error" and errs.append(f"console: {m.text[:200]}"))
                    login(p, role)
                    assert p.request.put(f"{BASE}/api/me/theme", data={"theme": theme}).ok
                    for path in PAGES[role] if vp == "desktop" else ["/dashboard"]:
                        p.goto(f"{BASE}{path}")
                        p.wait_for_load_state("networkidle")
                        assert p.evaluate("document.documentElement.dataset.theme") == theme, f"{path}: theme not {theme}"
                        s = strip(p)
                        expect(s).to_be_visible(timeout=20000)
                        bot = s.locator("svg.grozia-bot")
                        expect(bot).to_be_visible()
                        assert s.locator("canvas").count() == 0, f"{path}: a WebGL canvas without GPU"
                        assert "bot-idle" in (bot.get_attribute("class") or ""), f"{path}: robot not in idle mode"
                        assert animated(bot), f"{path}: idle robot does not move"
                        sb = s.bounding_box()
                        assert sb and sb["x"] >= 0 and sb["y"] >= 0 and sb["x"] + sb["width"] <= w + 0.5 and sb["y"] + sb["height"] <= h + 0.5, f"{path}: strip off screen {sb}"
                        assert sb["x"] + sb["width"] > w - 40 and sb["y"] + sb["height"] > h - 40, f"{path}: strip not bottom-right {sb}"
                        btn = s.get_by_role("button", name="Open AI Assistant")
                        bb, rb = btn.bounding_box(), bot.bounding_box()
                        assert bb and rb and bb["x"] < rb["x"] + rb["width"] and rb["x"] < bb["x"] + bb["width"], f"{path}: button not over the robot {bb} {rb}"
                    # open the chat from the robot
                    s = strip(p)
                    s.get_by_role("button", name="Open AI Assistant").click()
                    chat = p.get_by_role("dialog", name="GROZIA AI Assistant")
                    expect(chat).to_be_visible(timeout=20000)
                    expect(s.get_by_role("button", name="Close AI Assistant")).to_have_attribute("aria-expanded", "true")
                    expect(chat.locator("svg.grozia-bot").first).to_be_visible(timeout=20000)          # mascot avatar
                    expect(chat.locator("svg.grozia-bot.bot-welcome")).to_be_visible()                 # waving welcome figure
                    cb, sb = chat.bounding_box(), s.bounding_box()
                    assert cb and sb and (cb["y"] + cb["height"] <= sb["y"] + 0.5 or cb["x"] + cb["width"] <= sb["x"] + 0.5), \
                        f"chat {cb} overlaps the robot strip {sb}"
                    if role == "owner" and theme == "light":
                        p.screenshot(path=str(OUT / f"open_{vp}.png"))
                    if vp == "desktop":
                        box = chat.locator("textarea").last
                        box.fill("How many bills did I make today?")
                        box.press("Enter")
                        expect(chat.get_by_text("How many bills did I make today?").last).to_be_visible(timeout=20000)
                        expect(chat.locator("svg.grozia-bot.bot-welcome")).to_have_count(0)            # welcome gives way to the chat
                        # the answer row: the mascot avatar beside a finished answer (not the "Thinking…" placeholder)
                        answer = chat.locator("[aria-live] > div.flex", has=p.locator("svg.grozia-bot")).last
                        expect(answer).to_be_visible(timeout=60000)
                        expect(answer).not_to_contain_text(re.compile(r"Thinking…|Loading"), timeout=60000)
                        assert len(answer.inner_text().strip()) > 20, answer.inner_text()
                    s.get_by_role("button", name="Close AI Assistant").click()
                    expect(s.get_by_role("button", name="Open AI Assistant")).to_have_attribute("aria-expanded", "false", timeout=15000)
                    expect(chat).to_be_hidden(timeout=15000)
                    assert not errs, errs[:3]
                    ctx.close()

                check(f"[{tag}] 2D robot on every page, opens and closes the chat, mascot in the chat, no overlap", run)

    def reduced_motion():
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, reduced_motion="reduce")
        p = ctx.new_page()
        login(p, "owner")
        bot = strip(p).locator("svg.grozia-bot")
        expect(bot).to_be_visible(timeout=20000)
        assert not animated(bot), "the robot still moves with reduced motion"
        ctx.close()
    check("Reduced motion: the robot stands still", reduced_motion)

    def assistant_page():
        ctx = browser.new_context(viewport={"width": 1366, "height": 900})
        p = ctx.new_page()
        login(p, "owner")
        p.goto(f"{BASE}/assistant")
        expect(p.locator("main svg.grozia-bot").first).to_be_visible(timeout=30000)
        p.screenshot(path=str(OUT / "assistant_page.png"))
        ctx.close()
    check("/assistant page shows the robot mascot", assistant_page)
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for x in problems:
    print(" -", x)
sys.exit(1 if problems else 0)
