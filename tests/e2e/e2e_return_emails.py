"""Customer return emails in the browser, ISOLATED stack (web :3001 -> API :8001 -> throwaway DB, seed_cashier.py).
The API's SMTP_* point at 127.0.0.1:2525, where THIS script runs a real SMTP server (services/api/tests/smtp_server.py)
and keeps every message it accepts (also saved as .eml in tests/e2e/mailbox). Cashier submits with the required
email field (blank and invalid refused) -> Manager approves in the alert -> cashier pays the refund -> a second return is
rejected; then the mail server is stopped: the return still saves, the email shows Failed with the reason; the server
comes back and Retry email sends it. One email per step; history shown on the return."""
from e2e_paths import API_DIR  # repo-relative paths (tests/e2e/e2e_paths.py)
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, API_DIR)
from tests.smtp_server import SmtpServer  # noqa: E402

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_return_emails"
OUT.mkdir(exist_ok=True)
BOX = HERE / "mailbox"
for f in BOX.glob("*.eml"):
    f.unlink()
problems: list[str] = []
passed: list[str] = []
st: dict = {}


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {str(e).splitlines()[0][:400]}")
        print("FAIL", name, str(e).splitlines()[0][:400], flush=True)


def start_smtp(keep=None):
    s = SmtpServer(save_dir=str(BOX))
    if keep is not None:
        s.messages = keep.messages
    s.bind(2525)
    s.thread.start()
    return s


def stop_smtp(s):
    s.server.shutdown()
    s.server.server_close()


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: problems.append(f"[{email}] page error: {e}"))
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(409|422) \(", m.text) and problems.append(f"[{email}] console: {m.text[:200]}"))
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=120000)
    return ctx, page


def wait_mail(smtp, n, timeout=20):
    end = time.time() + timeout
    while time.time() < end and len(smtp.messages) < n:
        time.sleep(0.25)
    assert len(smtp.messages) == n, f"expected {n} emails, got {len(smtp.messages)}: {[m['Subject'] for m in smtp.messages]}"


def html(m):
    return m.get_body(preferencelist=("html",)).get_content()


# seed_cashier.py truncates users with CASCADE, which also empties alert_rules: put back the system rule that migration
# 0006 creates (the Manager / Owner alert for a return request), exactly as the backend test suite does
import subprocess  # noqa: E402
subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "t", "-tAc",
                "INSERT INTO alert_rules (name, description, trigger_event, alert_type, conditions, priority, recipient_roles, is_active, is_system,"
                " created_at) SELECT 'Cashier Product Return Request', 'Raised automatically when a cashier submits a product return request that"
                " passes validation.', 'return_request.created', 'return_request', '{}'::jsonb, 'normal', '[\"Store Manager\", \"Owner\"]'::jsonb,"
                " true, true, now() WHERE NOT EXISTS (SELECT 1 FROM alert_rules WHERE trigger_event = 'return_request.created')"], check=True)
smtp = start_smtp()
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    cctx, c = login(browser, "cashier@e2e.local")
    mctx, m = login(browser, "manager@e2e.local")
    c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 500})
    bills = []
    for phone, name in (("9876543210", "Priya"), ("9876500011", "Ravi")):
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": phone, "customer_name": name, "payment_method": "cash",
                                                                 "amount_tendered": 1000, "items": [{"product_id": 1, "quantity": 2}]})
        assert r.ok, r.text()
        bills.append(r.json()["bill"])

    def fill_return(bill):
        c.goto(f"{BASE}/returns/new")
        c.get_by_placeholder("Bill number").fill(f"GZ-{bill['id']:06d}")
        c.get_by_role("button", name=re.compile(f"GZ-{bill['id']:06d}")).click()
        expect(c.get_by_role("heading", name="Customer")).to_be_visible(timeout=60000)
        c.select_option("#reason", "damaged")
        c.fill("#desc", "Packet torn")

    def submit_with_required_email():
        fill_return(bills[0])
        field = c.get_by_label(re.compile(r"^Customer email"))
        expect(field).to_have_value("")                                          # this customer has no saved email
        c.get_by_role("button", name="Submit for approval").click()
        expect(c.get_by_text("Enter the customer’s email address")).to_be_visible()
        field.fill("priya@")
        c.get_by_role("button", name="Submit for approval").click()
        expect(c.get_by_text("Enter a valid customer email address")).to_be_visible()
        field.fill("Priya.Test@Example.com")
        c.get_by_role("button", name="Submit for approval").click()
        d = c.get_by_role("dialog")
        expect(d.get_by_text("priya.test@example.com")).to_be_visible()
        c.screenshot(path=OUT / "01_confirm.png")
        d.get_by_role("button", name="Submit", exact=True).click()
        c.wait_for_url(re.compile(r"/returns/\d+\?submitted=1"), timeout=60000)
        st["rid"] = int(re.search(r"/returns/(\d+)", c.url).group(1))
        wait_mail(smtp, 1)
        msg = smtp.messages[0]
        assert msg["To"] == "priya.test@example.com", msg["To"]
        assert msg["Subject"] == f"GROZIA – Your Return Request Has Been Submitted (Return #RR-{st['rid']:06d})", msg["Subject"]
        assert "Pending approval" in html(msg) and f"GZ-{bills[0]['id']:06d}" in html(msg)
        panel = c.get_by_role("region", name="Customer emails")
        expect(panel.locator("li", has_text="Return request submitted")).to_contain_text("Sent", timeout=20000)
        expect(panel).to_contain_text("priya.test@example.com")
        c.screenshot(path=OUT / "02_submitted.png", full_page=True)
        # the email is now on the customer's record: the next return is pre-filled
        fill_return(bills[0])
        expect(c.get_by_label(re.compile(r"^Customer email"))).to_have_value("priya.test@example.com")
    check("1-2 required email field (blank / invalid refused); submitted email delivered over SMTP; history shows Sent", submit_with_required_email)

    def manager_approves():
        alert_id = m.request.get(f"{BASE}/api/returns/{st['rid']}").json()["alert"]["id"]
        m.goto(f"{BASE}/alerts/{alert_id}")
        m.get_by_role("button", name=re.compile(r"^Approve · refund")).click()
        d = m.get_by_role("dialog", name="Approve this return?")
        d.locator("#decision-text").fill("Checked, pack torn")
        d.get_by_role("button", name="Approve", exact=True).click()
        wait_mail(smtp, 2)
        h = html(smtp.messages[1])
        assert smtp.messages[1]["Subject"].startswith("GROZIA – Your Return Request Has Been Approved"), smtp.messages[1]["Subject"]
        for s in ("Refund amount", "Refund status", "Pending", "Checked, pack torn", "Cash"):
            assert s in h, s
        expect(m.get_by_role("region", name="Customer emails").locator("li", has_text="Return approved")).to_contain_text("Sent", timeout=20000)
        m.reload()                                                                    # refresh: nothing more is sent
        expect(m.get_by_role("region", name="Customer emails")).to_be_visible(timeout=60000)
        time.sleep(2)
        assert len(smtp.messages) == 2
        m.screenshot(path=OUT / "03_manager_approved.png", full_page=True)
    check("3-4 Manager approves in the alert: approval email with refund amount, method, status Pending; refresh sends nothing", manager_approves)

    def refund_paid():
        c.goto(f"{BASE}/returns/{st['rid']}")
        c.get_by_label("Refunded by").select_option("upi")            # a UPI refund carries its transaction reference
        c.get_by_label("Reference").fill("UPI-445566")
        c.get_by_role("button", name=re.compile(r"^Refund paid")).click()
        wait_mail(smtp, 3)
        msg = smtp.messages[2]
        assert msg["Subject"] == f"GROZIA – Your Refund Has Been Completed (Return #RR-{st['rid']:06d})", msg["Subject"]
        assert "UPI-445566" in html(msg) and "UPI" in html(msg) and "Completed on" in html(msg)
        panel = c.get_by_role("region", name="Customer emails")
        expect(panel.locator("li", has_text="Refund completed")).to_contain_text("Sent", timeout=20000)
        expect(panel.locator("li")).to_have_count(3)
        c.screenshot(path=OUT / "04_refund_history.png", full_page=True)
    check("6 refund paid: refund-completed email with reference; history lists all three as Sent", refund_paid)

    def rejected():
        n0 = len(smtp.messages)
        fill_return(bills[1])
        c.get_by_label(re.compile(r"^Customer email")).fill("ravi.test@example.com")
        c.get_by_role("button", name="Submit for approval").click()
        c.get_by_role("dialog").get_by_role("button", name="Submit", exact=True).click()
        c.wait_for_url(re.compile(r"/returns/\d+\?submitted=1"), timeout=60000)
        st["rid2"] = int(re.search(r"/returns/(\d+)", c.url).group(1))
        wait_mail(smtp, n0 + 1)
        alert_id = m.request.get(f"{BASE}/api/returns/{st['rid2']}").json()["alert"]["id"]
        m.goto(f"{BASE}/alerts/{alert_id}")
        m.get_by_role("button", name="Reject").click()
        d = m.get_by_role("dialog", name="Reject this return?")
        d.locator("#decision-text").fill("Item was used, not a defect")
        d.get_by_role("button", name="Reject", exact=True).click()
        wait_mail(smtp, n0 + 2)
        msg = smtp.messages[-1]
        assert msg["Subject"] == f"GROZIA – Update on Your Return Request (Return #RR-{st['rid2']:06d})" and msg["To"] == "ravi.test@example.com"
        assert "Item was used, not a defect" in html(msg)
        assert not any("Approved" in x["Subject"] and f"RR-{st['rid2']:06d}" in x["Subject"] for x in smtp.messages)
    check("5 rejection: rejection email with the reason; no approval email for it", rejected)

    def smtp_down_then_retry():
        global smtp
        stop_smtp(smtp)
        before = len(smtp.messages)
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876500022", "customer_name": "Anu", "payment_method": "cash",
                                                                 "amount_tendered": 1000, "items": [{"product_id": 1, "quantity": 1}]})
        fill_return(r.json()["bill"])
        c.get_by_label(re.compile(r"^Customer email")).fill("anu.test@example.com")
        c.get_by_role("button", name="Submit for approval").click()
        c.get_by_role("dialog").get_by_role("button", name="Submit", exact=True).click()
        c.wait_for_url(re.compile(r"/returns/\d+\?submitted=1"), timeout=60000)   # the return is saved regardless
        item = c.get_by_role("region", name="Customer emails").locator("li", has_text="Return request submitted")
        expect(item).to_contain_text("Failed", timeout=30000)
        expect(item).to_contain_text("Could not connect to the mail server 127.0.0.1:2525")
        c.screenshot(path=OUT / "05_failed.png", full_page=True)
        smtp = start_smtp(keep=smtp)
        item.get_by_role("button", name="Retry email").click()
        expect(item).to_contain_text("Sent", timeout=30000)
        expect(item).to_contain_text("1 retry")
        wait_mail(smtp, before + 1)
        assert smtp.messages[-1]["To"] == "anu.test@example.com"
        expect(item.get_by_role("button", name="Retry email")).to_have_count(0)       # sent: never resent
        c.screenshot(path=OUT / "06_retried.png", full_page=True)
    check("8-9 mail server down: return still saved, email Failed with the reason; server back, Retry email sends it once", smtp_down_then_retry)

    def accounts_intact():
        r = c.request.get(f"{BASE}/api/returns/{st['rid']}").json()
        assert r["status"] == "completed" and r["refund"]["reference"] == "UPI-445566" and r["refund"]["method"] == "upi"
        assert [e["status"] for e in r["emails"]] == ["sent", "sent", "sent"]
        r2 = c.request.get(f"{BASE}/api/returns/{st['rid2']}").json()
        assert r2["status"] == "rejected" and r2["refund"] is None
        assert [e["kind"] for e in r2["emails"]] == ["submitted", "rejected"]
    check("10-12 no duplicates; return, refund and rejection records as expected", accounts_intact)

    browser.close()
stop_smtp(smtp)
print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
