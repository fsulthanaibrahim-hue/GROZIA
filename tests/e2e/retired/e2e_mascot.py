"""Robot mascot in the real GROZIA AI chat (floating panel and /assistant page), Light and Dark, on the ISOLATED stack."""
import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3001"
OUT = sys.argv[1]
problems = []


def note(m):
    print("  PROBLEM", m, flush=True)
    problems.append(m)


def robots(scope):
    return scope.locator("img[src='/images/grozia-robot.svg']")


def check_imgs(p, where):
    info = p.evaluate("""() => [...document.querySelectorAll("img[src='/images/grozia-robot.svg']")].filter(i => i.offsetParent)
        .map(i => { const r = i.getBoundingClientRect(); return {w: r.width, h: r.height, nw: i.naturalWidth, ok: i.complete}; })""")
    if not info:
        note(f"{where}: no robot image shown")
    for i in info:
        if not i["ok"] or i["nw"] == 0:
            note(f"{where}: robot image did not load {i}")
        if abs(i["w"] - i["h"]) > 0.5:
            note(f"{where}: robot image distorted {i}")
    return info


with sync_playwright() as pw:
    b = pw.chromium.launch()
    ctx = b.new_context(viewport={"width": 1366, "height": 900}, device_scale_factor=2)
    p = ctx.new_page()
    p.on("console", lambda m: m.type == "error" and note(f"console: {m.text[:200]}"))
    p.on("pageerror", lambda e: note(f"page error: {e}"))
    p.goto(f"{BASE}/login")
    p.fill("#login-email", "cashier@e2e.local"); p.fill("#login-password", "password123"); p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard")); p.wait_for_load_state("networkidle")
    for theme in ("light", "dark"):
        p.request.put(f"{BASE}/api/me/theme", data={"theme": theme})
        p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
        fab = p.get_by_role("button", name="Chat with GROZIA AI")
        # closed: the existing round button, no robot picture instead of it
        if robots(p.locator(".group.fixed")).count():
            note("closed button was replaced by the robot image")
        fab.click()
        panel = p.locator("#floating-assistant")
        panel.get_by_text("Hello! 👋 I’m your GROZIA AI Assistant.").wait_for(timeout=20000)
        panel.get_by_text("How can I help you today?").wait_for()
        p.wait_for_timeout(500)
        info = check_imgs(p, f"panel/{theme}")
        print(f"{theme} panel robots (header + welcome):", [(round(i['w']), round(i['h'])) for i in info], flush=True)
        panel.screenshot(path=f"{OUT}/mascot_panel_welcome_{theme}.png")
        # ask something: the reply comes from the real endpoint and carries the small robot avatar
        box = panel.locator("textarea, input[type=text]").last
        box.fill("How many bills did I make today?")
        box.press("Enter")
        panel.locator("text=/./").last.wait_for()
        p.wait_for_function("""() => { const el = document.querySelector('#floating-assistant [aria-live]');
            return el && !el.innerText.includes('Thinking') && el.querySelectorAll("img[src='/images/grozia-robot.svg']").length >= 1 && el.innerText.length > 60; }""", timeout=60000)
        p.wait_for_timeout(1500)
        n_reply = panel.locator("[aria-live] img[src='/images/grozia-robot.svg']").count()
        if n_reply < 1:
            note(f"{theme}: AI reply has no robot avatar")
        check_imgs(p, f"reply/{theme}")
        panel.screenshot(path=f"{OUT}/mascot_panel_reply_{theme}.png")
        # history still works: the conversation is listed
        panel.get_by_role("button", name="Show conversations").click()
        if not panel.get_by_text("How many bills did I make today?").count():
            note(f"{theme}: conversation not in history")
        panel.get_by_role("button", name="Close conversations").click()
        panel.get_by_role("button", name="Close assistant").click()
        # full page assistant
        p.goto(f"{BASE}/assistant"); p.wait_for_load_state("networkidle")
        p.get_by_role("button", name="New chat").first.click() if p.get_by_role("button", name="New chat").count() else None
        p.wait_for_timeout(800)
        check_imgs(p, f"page/{theme}")
        p.screenshot(path=f"{OUT}/mascot_page_{theme}.png")
    ctx.close(); b.close()

print(f"\n{len(problems)} problem(s)")
for x in problems:
    print(" -", x)
