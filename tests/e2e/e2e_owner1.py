"""Browser test of Owner delivery phase 1 (Staff Management, Settings, Audit Logs) against the ISOLATED stack
(web :3001 -> API :8001 -> throwaway test DB seeded by seed_cashier.py). Never points at the live app."""
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from grozia_e2e import bill_panel, choose_payment, complete, complete_button, customer, search_box


def page_of(x):
    """the Page behind a locator (or the page itself)"""
    return x.page if hasattr(x, "page") and not hasattr(x, "goto") else x

BASE = "http://localhost:3001"
OUT = Path(__file__).with_name("shots_owner1")
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []
EXPECTED = {("POST", "/api/login", 403), ("POST", "/api/login", 401), ("PUT", "/api/settings/profile", 422), ("GET", "/api/me", 401)}


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        msg = " | ".join(str(e).splitlines()[:4])[:600] or repr(e)
        problems.append(f"{name}: {msg}")
        print("FAIL", name, msg, flush=True)


def watch(page, who):
    def on_response(r):
        if r.status >= 400 and "/api/" in r.url:
            path = r.url.split("3001")[-1].split("?")[0]
            if (r.request.method, path, r.status) not in EXPECTED:
                problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(401|403|422) \(", m.text)
            and problems.append(f"[{who}] console error: {m.text[:300]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", on_response)


def context(browser, who):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, accept_downloads=True)
    ctx.set_default_navigation_timeout(180000)
    page = ctx.new_page()
    watch(page, who)
    return ctx, page


def login(browser, email, password="password123"):
    ctx, page = context(browser, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", password)
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=120000)
    expect(page.get_by_role("link", name="Dashboard").first).to_be_visible(timeout=60000)
    return ctx, page


def try_login(browser, email, password):
    ctx, page = context(browser, "probe")
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", password)
    page.click("button[type=submit]")
    return ctx, page


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")

    def sidebar():
        labels = [t.strip() for t in o.locator("aside nav a:visible").all_inner_texts()]
        assert labels == ["Dashboard", "AI Assistant", "Billing", "Inventory", "Customers", "Alerts", "Accounts", "Shifts",
                          "Purchases", "Vendors", "Damage & Loss", "Complaints", "Staff Management", "Settings", "Audit Logs"], labels
    check("Owner sidebar (this phase's items, in the requested order)", sidebar)

    def add_staff():
        o.goto(f"{BASE}/staff")
        expect(o.get_by_role("heading", name="Staff Management")).to_be_visible(timeout=60000)
        o.get_by_role("button", name="Add staff member").click()
        d = o.get_by_role("dialog", name="Add staff member")
        d.get_by_label("Full name").fill("Divya Nair")
        d.get_by_label("Email (sign-in)").fill("divya@e2e.local")
        d.get_by_label("Starting password").fill("12345678")
        d.get_by_role("button", name="Add staff member").click()
        expect(d.get_by_text("Use letters and numbers.")).to_be_visible()
        d.get_by_label("Starting password").fill("Divya2026till")
        o.screenshot(path=OUT / "01_add_staff.png")
        d.get_by_role("button", name="Add staff member").click()
        expect(o.get_by_text(re.compile("divya@e2e.local added as Cashier"))).to_be_visible(timeout=15000)
        expect(o.get_by_role("button", name="Divya Nair")).to_be_visible()
        dctx, dpage = login(browser, "divya@e2e.local", "Divya2026till")
        dctx.close()
        o.screenshot(path=OUT / "02_staff_list.png", full_page=True)
    check("Add a cashier (password rule shown), who can then sign in", add_staff)

    def deactivate_and_activate():
        row = o.locator("tr", has_text="divya@e2e.local")
        row.get_by_role("button", name="Deactivate").click()
        d = o.get_by_role("dialog", name="Deactivate account?")
        d.get_by_label("Reason").fill("Moved to another branch")
        d.get_by_role("button", name="Deactivate").click()
        expect(o.get_by_text("Deactivated: Moved to another branch")).to_be_visible(timeout=15000)
        pctx, p = try_login(browser, "divya@e2e.local", "Divya2026till")
        expect(p.get_by_text(re.compile("deactivated"))).to_be_visible(timeout=30000)
        pctx.close()
        o.once("dialog", lambda dlg: dlg.accept())
        o.locator("tr", has_text="divya@e2e.local").get_by_role("button", name="Activate").click()
        expect(o.get_by_text("divya@e2e.local can sign in again.")).to_be_visible(timeout=15000)
        me = o.locator("tr", has_text="owner@e2e.local")
        expect(me.get_by_role("button", name="Deactivate")).to_be_disabled()
    check("Deactivate with a reason blocks sign-in; activate again; own account cannot be deactivated", deactivate_and_activate)

    def reset_and_role():
        o.locator("tr", has_text="divya@e2e.local").get_by_role("button", name="Password").click()
        d = o.get_by_role("dialog", name="Reset password")
        d.get_by_label("New password").fill("Fresh2026pass")
        d.get_by_role("button", name="Set new password").click()
        expect(o.get_by_text(re.compile("Password reset for divya@e2e.local"))).to_be_visible(timeout=15000)
        dctx, _ = login(browser, "divya@e2e.local", "Fresh2026pass")
        dctx.close()
        o.locator("tr", has_text="divya@e2e.local").get_by_role("button", name="Edit").click()
        d = o.get_by_role("dialog", name="Edit Divya Nair")
        d.get_by_label("Role").select_option("Accountant")
        expect(d.get_by_text(re.compile("signs them out"))).to_be_visible()
        d.get_by_role("button", name="Save changes").click()
        row = o.locator("tr", has_text="divya@e2e.local")
        expect(row.get_by_text("Accountant", exact=True)).to_be_visible(timeout=15000)
        expect(row.get_by_text("Customers, Accounts").or_(row.get_by_text("Accounts, Customers"))).to_be_visible()
    check("Reset password (new one works) and change role (pages follow the role)", reset_and_role)

    def activity():
        o.get_by_role("button", name="Divya Nair").click()
        d = o.get_by_role("dialog", name="Divya Nair")
        for t in ("Staff create", "Staff deactivate", "Staff activate", "Staff password reset", "Staff role change"):
            expect(d.get_by_text(t).first).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "03_staff_activity.png")
        d.get_by_role("button", name="Close").click()
    check("Staff member's account history", activity)

    def settings_profile():
        o.goto(f"{BASE}/settings")
        expect(o.get_by_role("heading", name="Business profile")).to_be_visible(timeout=60000)
        o.get_by_label("Business name").fill("Kochi Fresh Mart")
        o.get_by_label("Address (building, street)").fill("12 MG Road")
        o.get_by_label("Place / city").fill("Kochi")
        o.get_by_label("State").select_option("Kerala")
        o.get_by_label("PIN code").fill("682016")
        o.get_by_label("GSTIN").fill("12345")
        o.get_by_role("button", name="Save profile").click()
        expect(o.get_by_text(re.compile("GSTIN has 15 characters"))).to_be_visible(timeout=15000)
        o.get_by_label("GSTIN").fill("32ABCDE1234F1Z5")
        o.get_by_role("button", name="Save profile").click()
        expect(o.get_by_text("Saved.")).to_be_visible(timeout=15000)
        shop = o.request.get(f"{BASE}/api/shop-profile").json()
        assert shop["name"] == "Kochi Fresh Mart" and shop["address"] == "12 MG Road, Kochi, Kerala 682016", shop
        o.screenshot(path=OUT / "04_settings_profile.png", full_page=True)
    check("Settings: business profile validated (GSTIN) and printed on receipts", settings_profile)

    def settings_hours_tax():
        o.get_by_role("tab", name="Business hours").click()
        o.get_by_role("row", name=re.compile("Sunday")).get_by_label("Closed").check()
        o.get_by_label("Date").fill("2026-12-25")
        o.get_by_label("Label").fill("Christmas")
        o.get_by_role("button", name="Add", exact=True).click()
        o.get_by_role("button", name="Save hours").click()
        expect(o.get_by_text("Saved.")).to_be_visible(timeout=15000)
        o.get_by_role("tab", name="Tax & invoices").click()
        o.get_by_label("GST slab suggested for new products").select_option("5")
        o.get_by_role("button", name="Save tax settings").click()
        expect(o.get_by_text("Saved.").first).to_be_visible(timeout=15000)
        o.get_by_label("Terms and conditions").fill("Unopened items can be returned within 7 days with the bill.")
        o.get_by_role("button", name="Save invoice text").click()
        expect(o.get_by_text("Saved.").last).to_be_visible(timeout=15000)
        # an earlier "Saved." may still be on screen: wait for the saved terms themselves, not the message
        for _ in range(40):
            if o.request.get(f"{BASE}/api/shop-profile").json()["terms"].startswith("Unopened items"):
                break
            o.wait_for_timeout(250)
        assert o.request.get(f"{BASE}/api/shop-profile").json()["terms"].startswith("Unopened items")
        o.screenshot(path=OUT / "05_settings_tax.png", full_page=True)
    check("Settings: hours with a holiday, suggested GST slab, invoice terms", settings_hours_tax)

    def payments_at_till():
        o.get_by_role("tab", name="Payments").click()
        o.get_by_role("checkbox", name="UPI").uncheck()
        o.get_by_role("button", name="Save payment methods").click()
        expect(o.get_by_text("Saved.")).to_be_visible(timeout=15000)
        cctx, c = login(browser, "cashier@e2e.local")
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        c.goto(f"{BASE}/billing")
        c.get_by_role("button", name=re.compile(r"^Add Milk 1L")).click()
        c.locator("#cust-phone").fill("9876543210")
        c.locator("#cust-name").fill("Priya")
        d = bill_panel(c)
        expect(d.get_by_text("Cash", exact=True)).to_be_visible()
        expect(d.get_by_text("UPI", exact=True)).to_have_count(0)
        c.screenshot(path=OUT / "06_till_without_upi.png")
        cctx.close()
        o.get_by_role("checkbox", name="UPI").check()
        o.get_by_role("button", name="Save payment methods").click()
        expect(o.get_by_text("Saved.")).to_be_visible(timeout=15000)
    check("Settings: turning UPI off removes it from the till", payments_at_till)

    def permissions_tab():
        o.get_by_role("tab", name="Permissions").click()
        expect(o.get_by_text("Role permissions")).to_be_visible(timeout=15000)
        expect(o.get_by_text("✓ always")).to_be_visible()
    check("Settings: permissions overview", permissions_tab)

    def audit_logs():
        o.goto(f"{BASE}/audit")
        expect(o.get_by_role("heading", name="Audit Logs")).to_be_visible(timeout=60000)
        o.get_by_label("Module").select_option("staff")
        row = o.locator("tr", has_text="Staff role change").first
        expect(row).to_be_visible(timeout=15000)
        row.get_by_role("button", name="Show the change").click()
        expect(o.get_by_text("Before")).to_be_visible()
        expect(o.get_by_text(re.compile('"role": "Cashier"'))).to_be_visible()
        o.screenshot(path=OUT / "07_audit.png", full_page=True)
        with o.expect_download() as dl:
            o.get_by_role("button", name="Export CSV").click()
        text = Path(dl.value.path()).read_text(encoding="utf-8-sig")
        assert "STAFF_ROLE_CHANGE" in text and "Fresh2026pass" not in text and "Divya2026till" not in text
        o.get_by_label("Module").select_option("settings")
        expect(o.locator("tr", has_text="Settings profile").first).to_be_visible(timeout=15000)
    check("Audit Logs: filter, before/after values, CSV export without passwords", audit_logs)

    def manager_blocked():
        mctx, m = login(browser, "manager@e2e.local")
        labels = [t.strip() for t in m.locator("aside nav a:visible").all_inner_texts()]
        assert not {"Staff Management", "Audit Logs"} & set(labels), labels
        assert "Settings" in labels, labels                      # own preferences (Appearance) only, see below
        for path in ("/staff", "/audit"):
            m.goto(f"{BASE}{path}")
            m.wait_for_url(re.compile("/403"), timeout=60000)
        # Settings: the Manager's own Appearance; no business settings, staff, permissions or email setup
        m.goto(f"{BASE}/settings")
        expect(m.get_by_role("heading", name="Appearance")).to_be_visible(timeout=60000)
        expect(m.get_by_text("Business settings, staff and permissions are managed by the Owner.")).to_be_visible()
        for tab in ("Business profile", "Business hours", "Tax & invoices", "Payments", "Permissions", "Email"):
            expect(m.get_by_role("button", name=tab, exact=True)).to_have_count(0)
            expect(m.get_by_role("tab", name=tab, exact=True)).to_have_count(0)
        assert m.request.get(f"{BASE}/api/staff").status == 403
        assert m.request.get(f"{BASE}/api/audit-logs").status == 403
        for path in ("/api/settings", "/api/settings/email", "/api/settings/email/history"):
            assert m.request.get(f"{BASE}{path}").status == 403, path
        assert m.request.put(f"{BASE}/api/settings/profile", data={"name": "Changed by manager"}).status == 403
        mctx.close()
    check("Store Manager cannot open or call Staff, business Settings or Audit Logs (Settings shows only Appearance)", manager_blocked)

    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
