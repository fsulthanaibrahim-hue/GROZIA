"""Black & white theme, end to end on the ISOLATED stack (web :3001 -> API :8001 -> test DB :55439).

For each role: login page is Light; toggle to Dark from the header; Dark survives a reload and is in the server HTML
(no flash); every page is visited in both themes with console / hydration errors and a text-contrast check; the
Settings Appearance selector works. Then: one user's choice never changes another's, and switching accounts in the same
browser follows each account's own theme."""
import json
import pathlib
import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3001"
SHOTS = pathlib.Path(__file__).parent / "theme_shots"
SHOTS.mkdir(exist_ok=True)
PAGES = ["/dashboard", "/assistant", "/billing", "/billing/history", "/shift", "/notifications", "/returns", "/returns/new",
         "/alerts", "/alerts/rules", "/alerts/actions", "/products", "/products/store", "/products/godown", "/products/batches",
         "/products/movements", "/products/adjustments", "/products/scan", "/products/assistant", "/products/transfers",
         "/customers", "/complaints", "/accounts", "/accounts/insights", "/accounts/sales", "/accounts/profit-loss",
         "/accounts/cash", "/accounts/expenses", "/accounts/reports", "/accounts/ledger", "/accounts/statements",
         "/accounts/receivables", "/accounts/chat", "/vendors", "/damage", "/purchases", "/staff", "/settings", "/audit"]
ROLES = sys.argv[1:] or ["owner", "manager", "accountant", "cashier"]
SHOT_PAGES = {"/dashboard", "/billing", "/products", "/accounts/insights", "/settings", "/shift", "/assistant"}

# Text that is hard to read: contrast of each visible text element against the first opaque background behind it.
CONTRAST_JS = r"""
() => {
  const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return {r:p[0], g:p[1], b:p[2], a: p.length > 3 ? p[3] : 1}; };
  const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const bgOf = el => { const layers = [];
    for (let e = el; e; e = e.parentElement) { const s = getComputedStyle(e);
      if (s.backgroundImage && s.backgroundImage !== 'none' && !s.backgroundImage.startsWith('linear-gradient')) return null; // photo
      const c = parse(s.backgroundColor); if (c && c.a > 0) { layers.push(c); if (c.a >= 0.99) break; } }
    let out = {r:255, g:255, b:255};
    for (let i = layers.length - 1; i >= 0; i--) { const c = layers[i]; out = {r: c.r*c.a + out.r*(1-c.a), g: c.g*c.a + out.g*(1-c.a), b: c.b*c.a + out.b*(1-c.a)}; }
    return out; };
  const bad = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!el.offsetParent && getComputedStyle(el).position !== 'fixed') continue;
    if (el.closest('svg, [aria-hidden="true"], .sr-only, .grozia-doc, .theme-paper, [disabled], .skeleton')) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim().length > 1);
    if (!own) continue;
    const r = el.getBoundingClientRect(); if (r.width < 2 || r.height < 2) continue;
    let op = 1; for (let e = el; e; e = e.parentElement) op *= Number(getComputedStyle(e).opacity);
    if (op < 0.9) continue;  // disabled / fading
    const s = getComputedStyle(el); const fg = parse(s.color); const bg = bgOf(el); if (!fg || !bg) continue;
    const f = {r: fg.r*fg.a + bg.r*(1-fg.a), g: fg.g*fg.a + bg.g*(1-fg.a), b: fg.b*fg.a + bg.b*(1-fg.a)};
    const L1 = lum(f), L2 = lum(bg); const ratio = (Math.max(L1, L2) + 0.05) / (Math.min(L1, L2) + 0.05);
    if (ratio < 3) bad.push(`${ratio.toFixed(2)} "${el.textContent.trim().slice(0, 40)}" <${el.tagName.toLowerCase()} class="${(el.className.baseVal ?? el.className).toString().slice(0, 90)}">`);
  }
  return bad;
}
"""

problems: list[str] = []
report: dict[str, list[str]] = {}


def note(msg):
    print("  PROBLEM", msg, flush=True)
    problems.append(msg)


def html_theme(p):
    return p.evaluate("document.documentElement.dataset.theme")


def body_bg(p):
    return p.evaluate("getComputedStyle(document.body).backgroundColor")


def login(p, role):
    p.goto(f"{BASE}/login")
    p.fill("#login-email", f"{role}@e2e.local")
    p.fill("#login-password", "password123")
    p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard"), timeout=120000)
    p.wait_for_load_state("networkidle", timeout=60000)


def logout_via_api(ctx):
    ctx.request.post(f"{BASE}/api/logout")


def visit_all(p, role, theme, cur):
    for path in PAGES:
        cur["url"] = path
        try:
            resp = p.goto(f"{BASE}{path}")
            # read the server HTML now: a later client-side navigation discards the response body
            html = resp.text() if resp is not None else None
            p.wait_for_load_state("networkidle", timeout=30000)
            p.wait_for_timeout(500)
        except Exception as e:  # noqa: BLE001
            note(f"[{role}/{theme}] {path} navigation: {str(e).splitlines()[0][:160]}")
            continue
        if "/403" in p.url:
            continue  # this role may not open it (redirect is the expected behaviour)
        if html is not None and f'data-theme="{theme}"' not in html:
            note(f"[{role}/{theme}] {path}: server HTML lacks data-theme=\"{theme}\" (would flash)")
        if html_theme(p) != theme:
            note(f"[{role}/{theme}] {path}: <html data-theme> is {html_theme(p)}")
        if theme == "dark":
            whites = p.evaluate("""() => [...document.querySelectorAll('main *, aside *, header *, [role=dialog] *')].filter(e => {
                if (!e.offsetParent || e.closest('.grozia-doc, .theme-paper, [data-theme=light], canvas, svg, button[aria-controls=floating-assistant]')) return false;
                const r = e.getBoundingClientRect(); if (r.width * r.height < 4000) return false;
                const c = getComputedStyle(e).backgroundColor; return c === 'rgb(255, 255, 255)' || c === 'rgb(245, 248, 253)';
              }).slice(0, 3).map(e => e.tagName + '.' + String(e.className).slice(0, 80))""")
            if whites:
                note(f"[{role}/{theme}] {path}: light background left in Dark: {whites}")
        bad = p.evaluate(CONTRAST_JS)
        if bad:
            report.setdefault(f"{role}/{theme} {path}", []).extend(bad[:8])
        if path in SHOT_PAGES:
            p.screenshot(path=str(SHOTS / f"{role}_{theme}_{path.strip('/').replace('/', '_')}.png"), full_page=False)


with sync_playwright() as pw:
    b = pw.chromium.launch()
    for role in ROLES:
        print(f"== {role}", flush=True)
        ctx = b.new_context(viewport={"width": 1366, "height": 900})
        ctx.set_default_navigation_timeout(180000)
        p = ctx.new_page()
        cur = {"url": "login"}
        p.on("console", lambda m, role=role: m.type in ("error", "warning") and ("ydrat" in m.text or m.type == "error") and note(f"[{role}] {cur['url']} console {m.type}: {m.text[:220]}"))
        p.on("pageerror", lambda e, role=role: note(f"[{role}] {cur['url']} page error: {e}"))
        p.on("response", lambda r, role=role: r.status >= 400 and "/api/" in r.url and r.status != 403 and note(f"[{role}] {cur['url']} HTTP {r.status} {r.url.split('3001')[-1]}"))

        p.goto(f"{BASE}/login")
        if body_bg(p) != "rgb(245, 248, 253)" or p.evaluate("getComputedStyle(document.querySelector('body [data-theme=light]')).backgroundColor") != "rgb(234, 242, 255)":
            note(f"[{role}] login page is not Light")
        if role == ROLES[0]:
            p.screenshot(path=str(SHOTS / "login.png"))
        login(p, role)
        # earlier runs may have left this test user on Dark; start every run from Light (the default itself is covered
        # by the API tests: a new users row gets ui_theme='light')
        p.request.put(f"{BASE}/api/me/theme", data={"theme": "light"}); p.reload(); p.wait_for_load_state("networkidle")
        if html_theme(p) != "light":
            note(f"[{role}] new account did not start Light: {html_theme(p)}")

        visit_all(p, role, "light", cur)

        # header toggle -> Dark, saved
        cur["url"] = "/dashboard"
        p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
        p.get_by_role("button", name="Switch to dark theme").click()
        p.wait_for_function("document.documentElement.dataset.theme === 'dark'")
        p.wait_for_timeout(600)
        if body_bg(p) != "rgb(15, 24, 40)":
            note(f"[{role}] dark body background is {body_bg(p)}")
        cookie = {c["name"]: c["value"] for c in ctx.cookies()}.get("grozia_theme")
        if cookie != "dark":
            note(f"[{role}] grozia_theme cookie after toggle = {cookie}")
        me = ctx.request.get(f"{BASE}/api/me").json()
        if me.get("theme") != "dark":
            note(f"[{role}] /api/me theme after toggle = {me.get('theme')}")
        if any(k in json.dumps(me) for k in ("token", "password", "hashed")):
            note(f"[{role}] /api/me exposes a secret field")
        # persistence across a refresh, and in the very first HTML (no flash)
        r = p.reload(); reload_html = r.text() if r is not None else ""; p.wait_for_load_state("networkidle")
        if 'data-theme="dark"' not in reload_html or html_theme(p) != "dark":
            note(f"[{role}] Dark not kept after reload")

        visit_all(p, role, "dark", cur)

        # Settings > Appearance (every role reaches /settings)
        cur["url"] = "/settings"
        p.goto(f"{BASE}/settings"); p.wait_for_load_state("networkidle")
        if "/403" in p.url:
            note(f"[{role}] cannot open /settings")
        else:
            if role == "owner":
                p.get_by_role("tab", name="Appearance").click()
            radio = p.get_by_role("radio", name=re.compile("^Light"))
            radio.click()
            p.wait_for_function("document.documentElement.dataset.theme === 'light'")
            p.get_by_text("Light theme saved for your account.").wait_for(timeout=10000)
            if p.get_by_role("radio", name=re.compile("^Light")).get_attribute("aria-checked") != "true":
                note(f"[{role}] Light radio not checked after choosing it")
            p.screenshot(path=str(SHOTS / f"{role}_settings_appearance.png"))
            p.get_by_role("radio", name=re.compile("^Dark")).click()
            p.wait_for_function("document.documentElement.dataset.theme === 'dark'")
            p.get_by_text("Dark theme saved for your account.").wait_for(timeout=10000)
        ctx.close()

    # Independence and account switching (same browser): owner Dark, cashier Light
    print("== independence / switching", flush=True)
    ctx = b.new_context(viewport={"width": 1366, "height": 900})
    p = ctx.new_page()
    p.on("pageerror", lambda e: note(f"[switch] page error: {e}"))
    login(p, "owner")
    if html_theme(p) != "dark":
        note(f"[switch] owner's saved Dark not restored at login: {html_theme(p)}")
    # the cashier switches to Light; the owner's Dark must not change
    ctx2 = b.new_context(); p2 = ctx2.new_page(); login(p2, "cashier")
    p2.get_by_role("button", name="Switch to light theme").click()
    p2.wait_for_function("document.documentElement.dataset.theme === 'light'")
    p2.wait_for_timeout(500); ctx2.close()
    p.reload(); p.wait_for_load_state("networkidle")
    if html_theme(p) != "dark":
        note("[switch] cashier's change altered the owner's open session")
    # sign out from the sidebar: cookie gone, login page Light
    p.get_by_role("button", name=re.compile("Sign out|Log out|Logout", re.I)).first.click()
    p.wait_for_url(re.compile("/login"), timeout=60000)
    if "grozia_theme" in {c["name"] for c in ctx.cookies()}:
        note("[switch] theme cookie survived logout")
    if html_theme(p) != "light":
        note(f"[switch] login page after logout is {html_theme(p)}")
    login(p, "cashier")
    if html_theme(p) != "light":
        note(f"[switch] cashier got {html_theme(p)} after the owner's Dark session")
    # switching straight to another account without logging out
    login(p, "owner")
    if html_theme(p) != "dark":
        note(f"[switch] direct account switch to owner gave {html_theme(p)}")
    login(p, "manager")
    if html_theme(p) != "dark":   # the manager chose Dark last in the role loop
        note(f"[switch] manager's own Dark not restored: {html_theme(p)}")
    # print stays black on white even in Dark
    p.goto(f"{BASE}/dashboard"); p.wait_for_load_state("networkidle")
    p.emulate_media(media="print")
    if p.evaluate("getComputedStyle(document.body).backgroundColor") != "rgb(255, 255, 255)":
        note("[print] page background is not white when printing in Dark")
    ctx.close()
    b.close()

print("\nContrast below 3:1 (first 8 per page):")
for k, v in report.items():
    print(" ", k)
    for x in v:
        print("     ", x)
print(f"\n{len(problems)} problem(s)")
for x in problems:
    print(" -", x)
