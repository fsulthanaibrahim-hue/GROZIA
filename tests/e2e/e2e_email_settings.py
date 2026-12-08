"""Settings > Email in the browser, ISOLATED stack (web :3001 -> API :8001, whose SMTP_* point at 127.0.0.1:2525 where
this script runs a real SMTP server). 1 the Owner sees the setup (no password); 2 Test connection passes, nothing sent;
3 Send test email: accepted and received; 4 mail server down: test connection and test email fail with the reason and
nothing says Sent; 5 a Cashier has no Email tab and the API refuses; 6 no 5xx."""
from e2e_paths import API_DIR  # repo-relative paths (tests/e2e/e2e_paths.py)
import re
import sys

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, API_DIR)
from tests.smtp_server import SmtpServer  # noqa: E402

BASE = "http://localhost:3001"
problems: list[str] = []
passed: list[str] = []
statuses: list[tuple[int, str]] = []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {(str(e) or repr(e)).splitlines()[0][:400]}")
        print("FAIL", name, (str(e) or repr(e)).splitlines()[0][:400], flush=True)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: problems.append(f"[{email}] page error: {e}"))
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409|422|502) \(", m.text) and problems.append(f"[{email}] console: {m.text[:200]}"))
    page.on("response", lambda r: "/api/" in r.url and statuses.append((r.status, r.request.method + " " + r.url.split("3001")[-1])))
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=120000)
    return ctx, page


smtp = SmtpServer()
smtp.bind(2525)
smtp.thread.start()

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    box = o.get_by_label("Email settings")

    def owner_sees_setup():
        o.goto(f"{BASE}/settings?tab=email")
        expect(box).to_be_visible(timeout=30000)
        expect(o.get_by_label("Configuration status")).to_contain_text("Configuration Complete")
        for t in ("127.0.0.1", "2525", "grozia@e2e.local", "GROZIA Supermarket", "none (plain connection)"):
            expect(box).to_contain_text(t)
        expect(box).to_contain_text("Not set")  # no password in this local setup: shown as Not set, never a value
    check("1 Owner sees the SMTP setup from the API environment (no password shown)", owner_sees_setup)

    def connection_ok():
        box.get_by_role("button", name="Test connection").click()
        steps = box.get_by_label("Connection check")
        expect(steps).to_contain_text("Connection Verified", timeout=30000)
        for s in ("Settings:", "Connect:", "Encryption:", "Login:", "Sender:"):
            expect(steps).to_contain_text(s)
        assert smtp.messages == []
    check("2 Test connection passes step by step and sends nothing", connection_ok)

    def test_send():
        box.get_by_label("Send a test email to").fill("owner.inbox@example.com")
        box.get_by_role("button", name="Send test email").click()
        expect(box.get_by_label("Test email result")).to_contain_text("Test Email Sent", timeout=30000)
        expect(box.get_by_label("Test email result")).to_contain_text("accepted the test email for owner.inbox@example.com")
        assert len(smtp.messages) == 1 and smtp.messages[0]["To"] == "owner.inbox@example.com", [m["To"] for m in smtp.messages]
    check("3 Send test email: accepted by the server and received", test_send)

    def server_down():
        smtp.server.shutdown()
        smtp.server.server_close()
        box.get_by_role("button", name="Test connection").click()
        steps = box.get_by_label("Connection check")
        expect(steps).to_contain_text("Connection Failed", timeout=30000)
        expect(steps).to_contain_text("Could not connect to the mail server 127.0.0.1:2525")
        box.get_by_role("button", name="Send test email").click()
        expect(box.get_by_label("Test email result")).to_contain_text("Connection Failed", timeout=30000)
        expect(box.get_by_label("Test email result")).to_contain_text("Could not connect")
        # nothing says sent: the result is an alert without the "Test Email Sent" badge, and no badge with that text is on
        # screen (the help text under the address field quotes the phrase to explain it, so match the badge exactly)
        result = box.get_by_label("Test email result")
        expect(result).to_have_attribute("role", "alert")
        expect(result).not_to_contain_text("Test Email Sent")
        expect(box.get_by_text("Test Email Sent", exact=True)).to_have_count(0)
    check("4 mail server down: both fail with the reason; nothing says sent", server_down)

    def cashier_cannot():
        cctx, c = login(browser, "cashier@e2e.local")
        c.goto(f"{BASE}/settings")
        expect(c.get_by_role("tab", name="Email")).to_have_count(0)
        assert c.request.get(f"{BASE}/api/settings/email").status == 403
        assert c.request.post(f"{BASE}/api/settings/email/test", data={"to": "x@example.com"}).status == 403
        cctx.close()
    check("5 a Cashier has no Email settings and the API refuses", cashier_cannot)

    def no_5xx():
        bad = [s for s in statuses if s[0] >= 500 and s[0] != 502]
        assert not bad, bad
    check("6 no 5xx (502 is the expected test-send failure)", no_5xx)
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
