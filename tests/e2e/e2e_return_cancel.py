"""Return cancellation in the browser, ISOLATED stack (web :3001 -> API :8001 -> throwaway DB, seed_cashier.py), with a real
SMTP server on 127.0.0.1:2525 (services/api/tests/smtp_server.py). Cashier cancels a pending return from its page
(confirmation, required reason, one request on a double click) -> status Cancelled, list refreshed, customer emailed once;
cancelling again refused; another cashier / the Accountant cannot; an approved return is Manager/Owner-only; a completed
one cannot be cancelled; stock and the ledger do not move; no 503 anywhere."""
from e2e_paths import API_DIR  # repo-relative paths (tests/e2e/e2e_paths.py)
import re
import subprocess
import sys
import time

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, API_DIR)
from tests.smtp_server import SmtpServer  # noqa: E402

BASE = "http://localhost:3001"
problems: list[str] = []
passed: list[str] = []
statuses: list[tuple[int, str]] = []
st: dict = {}


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {str(e).splitlines()[0][:400]}")
        print("FAIL", name, str(e).splitlines()[0][:400], flush=True)


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "t", "-tAc", sql], capture_output=True, text=True, check=True).stdout.strip()


# seed_cashier.py empties alert_rules (users CASCADE): restore the system return rule, as the backend tests do
psql("INSERT INTO alert_rules (name, description, trigger_event, alert_type, conditions, priority, recipient_roles, is_active, is_system, created_at)"
     " SELECT 'Cashier Product Return Request', 'Raised automatically when a cashier submits a product return request that passes validation.',"
     " 'return_request.created', 'return_request', '{}'::jsonb, 'normal', '[\"Store Manager\", \"Owner\"]'::jsonb, true, true, now()"
     " WHERE NOT EXISTS (SELECT 1 FROM alert_rules WHERE trigger_event = 'return_request.created')")

smtp = SmtpServer()
smtp.bind(2525)
smtp.thread.start()


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.on("pageerror", lambda e: problems.append(f"[{email}] page error: {e}"))
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(409|422) \(", m.text) and problems.append(f"[{email}] console: {m.text[:200]}"))
    page.on("response", lambda r: "/api/returns" in r.url and r.request.method == "POST" and statuses.append((r.status, r.url.split("3001")[-1])))
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=120000)
    return ctx, page


def wait_mail(n, timeout=20):
    end = time.time() + timeout
    while time.time() < end and len(smtp.messages) < n:
        time.sleep(0.25)
    assert len(smtp.messages) == n, [m["Subject"] for m in smtp.messages]


def new_return(c, phone, name, email):
    bill = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": phone, "customer_name": name, "payment_method": "cash",
                                                                "amount_tendered": 1000, "items": [{"product_id": 1, "quantity": 2}]}).json()["bill"]
    lines = c.request.get(f"{BASE}/api/returns/bills/{bill['id']}").json()["lines"]
    r = c.request.post(f"{BASE}/api/returns", data={"bill_id": bill["id"], "bill_item_id": lines[0]["bill_item_id"], "quantity": 1,
                                                    "reason": "not_needed", "customer_email": email})
    assert r.status == 201, r.text()
    return r.json()["id"]


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    cctx, c = login(browser, "cashier@e2e.local")
    c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 500})
    st["rid"] = new_return(c, "9876543210", "Priya", "priya.cancel@example.com")
    wait_mail(1)
    stock0 = psql("SELECT stock_quantity FROM products WHERE id = 1")
    ledger0 = psql("SELECT count(*) FROM journal_entries")

    def cashier_cancels():
        c.goto(f"{BASE}/returns/{st['rid']}")
        c.get_by_role("button", name="Cancel return").click()
        d = c.get_by_role("dialog", name="Cancel this return?")
        expect(d.get_by_text("The customer is emailed that the return was cancelled (priya.cancel@example.com)")).to_be_visible()
        d.get_by_role("button", name="Cancel return").click()                          # no reason yet
        expect(d.get_by_text("Enter the reason for cancelling (at least 3 characters).")).to_be_visible()
        d.get_by_label(re.compile("Reason for cancelling")).fill("Customer decided to keep the item")
        d.get_by_role("button", name="Cancel return").dblclick()                        # a double click: one request
        expect(c.get_by_text("Return cancelled. No refund was paid and stock did not change.")).to_be_visible(timeout=30000)
        expect(c.get_by_text(re.compile(r"Cancelled by cashier@e2e\.local"))).to_be_visible()
        expect(c.get_by_role("button", name="Cancel return")).to_have_count(0)
        cancels = [s for s in statuses if s[1] == f"/api/returns/{st['rid']}/cancel"]
        assert cancels == [(200, f"/api/returns/{st['rid']}/cancel")], cancels
        row = psql(f"SELECT status, cancel_reason, cancelled_by IS NOT NULL, cancelled_at IS NOT NULL, decided_by IS NULL, refunded_at IS NULL"
                   f" FROM return_requests WHERE id = {st['rid']}")
        assert row == "cancelled|Customer decided to keep the item|t|t|t|t", row
        assert psql("SELECT stock_quantity FROM products WHERE id = 1") == stock0 and psql("SELECT count(*) FROM journal_entries") == ledger0
        wait_mail(2)
        m = smtp.messages[1]
        assert m["Subject"] == f"GROZIA – Your Return Request Has Been Cancelled (Return #RR-{st['rid']:06d})" and m["To"] == "priya.cancel@example.com"
        html = m.get_body(preferencelist=("html",)).get_content()
        assert "Customer decided to keep the item" in html and "Cancelled on" in html
        expect(c.get_by_role("region", name="Customer emails").locator("li", has_text="Return cancelled")).to_contain_text("Sent", timeout=20000)
        # the list shows it as cancelled
        c.goto(f"{BASE}/returns")
        expect(c.locator("main").get_by_text(f"RR-{st['rid']:06d}").first).to_be_visible(timeout=60000)
        expect(c.locator("main").locator("tr, li, a", has_text=f"RR-{st['rid']:06d}").first).to_contain_text("Cancelled")
    check("1-4 cashier cancels a pending return (confirm, reason, one request on double click): cancelled in DB and list, stock/ledger unchanged, email sent", cashier_cancels)

    def repeat_and_others_refused():
        r = c.request.post(f"{BASE}/api/returns/{st['rid']}/cancel", data={"reason": "again"})
        assert r.status == 409 and "already cancelled" in r.json()["detail"], r.text()
        actx, a = login(browser, "accountant@e2e.local")
        assert a.request.post(f"{BASE}/api/returns/{st['rid']}/cancel", data={"reason": "accountant"}).status in (403, 404)
        actx.close()
        rid = new_return(c, "9876500011", "Ravi", "ravi.cancel@example.com")
        c2ctx, c2 = login(browser, "cashier2@e2e.local")
        assert c2.request.post(f"{BASE}/api/returns/{rid}/cancel", data={"reason": "not my request"}).status == 404
        c2ctx.close()
        st["rid2"] = rid
        time.sleep(1)
        assert sum("Cancelled" in m["Subject"] for m in smtp.messages) == 1
    check("5-6 cancelling again -> 409 'already cancelled'; the Accountant and another cashier cannot cancel", repeat_and_others_refused)

    def approved_and_completed():
        mctx, m = login(browser, "manager@e2e.local")
        assert m.request.post(f"{BASE}/api/returns/{st['rid2']}/approve", data={}).ok
        c.goto(f"{BASE}/returns/{st['rid2']}")
        expect(c.get_by_text(re.compile("Approved by"))).to_be_visible(timeout=60000)
        expect(c.get_by_role("button", name="Cancel return")).to_have_count(0)        # cashier: only before a decision
        r = c.request.post(f"{BASE}/api/returns/{st['rid2']}/cancel", data={"reason": "too late"})
        assert r.status == 409 and "Only the Manager or Owner" in r.json()["detail"]
        assert c.request.post(f"{BASE}/api/returns/{st['rid2']}/complete", data={"refund_method": "cash"}).ok
        ledger1 = psql("SELECT count(*) FROM journal_entries")
        for client in (c, m):
            r = client.request.post(f"{BASE}/api/returns/{st['rid2']}/cancel", data={"reason": "undo it"})
            assert r.status == 409 and "refund was already paid" in r.json()["detail"], r.text()
        assert psql("SELECT count(*) FROM journal_entries") == ledger1
        assert psql(f"SELECT status FROM return_requests WHERE id = {st['rid2']}") == "completed"
        mctx.close()
    check("7-8 approved: cashier refused (Manager/Owner only); completed: nobody can cancel; ledger unchanged", approved_and_completed)

    def no_503():
        bad = [s for s in statuses if s[0] >= 500]
        assert not bad, bad
    check("10 no 5xx from any return action", no_503)
    browser.close()

smtp.server.shutdown()
smtp.server.server_close()
print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
