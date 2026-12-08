"""Browser test of phase V1 (vendors, purchase invoices, supplier payments, internal damage) on the ISOLATED stack only
(web :3001 -> API :8001 -> throwaway test DB seeded by seed_cashier.py)."""
import re
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_v1"
OUT.mkdir(exist_ok=True)
problems: list[str] = []
passed: list[str] = []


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
            ok = (r.status == 409 and "/payments" in r.url) or (r.status == 403 and who == "cashier")
            if not ok:
                problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(", m.text) and problems.append(f"[{who}] console error: {m.text[:300]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", on_response)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
    ctx.set_default_navigation_timeout(180000)
    page = ctx.new_page()
    watch(page, email.split("@")[0])
    page.goto(f"{BASE}/login")
    page.fill("#login-email", email)
    page.fill("#login-password", "password123")
    page.click("button[type=submit]")
    page.wait_for_url(re.compile(r"/dashboard"), timeout=120000)
    return ctx, page


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql],
                          check=True, capture_output=True, text=True).stdout.strip()


st = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    actx, a = login(browser, "accountant@e2e.local")
    octx, o = login(browser, "owner@e2e.local")

    def add_vendor():
        a.goto(f"{BASE}/vendors")
        a.get_by_role("button", name="Add vendor").click()
        d = a.get_by_role("dialog", name="Add vendor")
        d.get_by_label("Company name").fill("Aavin Dairy Distributors")
        d.get_by_label("GSTIN").fill("33ABCDE1234F1Z5")
        d.get_by_label("Company phone").fill("9876501234")
        d.get_by_label("Salesperson", exact=True).fill("Ravi")
        d.get_by_label("Payment terms (days)").fill("15")
        d.get_by_role("button", name="Add vendor").click()
        a.wait_for_url(re.compile(r"/vendors/\d+\?added=1"), timeout=60000)
        st["vid"] = int(re.search(r"/vendors/(\d+)", a.url).group(1))
        expect(a.get_by_text(re.compile(r"Vendor Aavin Dairy Distributors saved \(GRZ-VEN-\d{5}\)"))).to_be_visible(timeout=30000)
        assert psql(f"SELECT gstin FROM vendors WHERE id={st['vid']}") == "33ABCDE1234F1Z5"
    check("Accountant adds a vendor (saved, with its GRZ-VEN reference)", add_vendor)

    def goods_received_with_vendor():
        o.goto(f"{BASE}/products/1")
        o.get_by_role("button", name="Record stock").click()
        d = o.get_by_role("dialog", name=re.compile("Stock · Milk 1L"))
        d.get_by_role("radio", name="Godown").click()
        d.get_by_role("radio", name="Goods received").click()
        d.get_by_placeholder("Units").fill("10")
        d.get_by_label("Batch number").fill("AAV-0112")
        d.get_by_label("Purchase cost per unit").fill("50")
        d.get_by_label("Vendor").select_option(label="Aavin Dairy Distributors")
        d.get_by_role("button", name="Save").last.click()
        expect(o.get_by_text(re.compile(r"Milk 1L: 10 pieces in the Godown"))).to_be_visible(timeout=15000)
        assert psql(f"SELECT vendor_id FROM stock_batches WHERE batch_number='AAV-0112'") == str(st["vid"])
    check("Owner records goods received from the vendor (batch linked to the vendor)", goods_received_with_vendor)

    def invoice_and_payments():
        a.goto(f"{BASE}/vendors/{st['vid']}")
        a.get_by_role("tab", name=re.compile("Purchases")).click()
        a.get_by_role("button", name="Record invoice").click()
        d = a.get_by_role("dialog", name=re.compile("Record invoice"))
        d.get_by_label("Invoice number").fill("AAV/26/0112")
        d.get_by_label("Invoice Milk 1L batch AAV-0112").check()
        d.get_by_label("Cost per unit for Milk 1L").fill("52")
        d.get_by_label("GST % for Milk 1L").fill("5")
        expect(d.get_by_text("Total ₹546.00")).to_be_visible()
        # purchase type is required (Credit is preselected): pay later, so the whole ₹546 stays payable
        d.get_by_role("radio", name=re.compile("Credit purchase")).check()
        expect(d.get_by_text(re.compile(r"Outstanding after saving: ₹546\.00"))).to_be_visible()
        d.get_by_role("button", name=re.compile(r"Record invoice \(₹546\.00\)")).click()
        # a second, explicit confirmation before anything is saved
        expect(d.get_by_role("status").filter(has_text=re.compile(r"Record credit purchase invoice AAV/26/0112 for ₹546\.00"))).to_be_visible()
        assert psql("SELECT count(*) FROM purchase_invoices") == "0"
        d.get_by_role("button", name=re.compile(r"Confirm: record ₹546\.00")).click()
        a.screenshot(path=OUT / "00_after_invoice.png", full_page=True)
        expect(a.get_by_text(re.compile(r"Invoice AAV/26/0112 recorded: ₹546\.00 payable"))).to_be_visible(timeout=15000)
        a.get_by_role("tab", name="Payments").click()
        a.get_by_role("button", name="Record payment").click()
        d = a.get_by_role("dialog", name=re.compile("Record payment"))
        d.get_by_label(re.compile("Pay towards Invoice AAV/26/0112")).fill("1000")
        d.get_by_role("button", name=re.compile(r"Record ₹1,000\.00")).click()
        a.screenshot(path=OUT / "00_overpay.png", full_page=True)
        # an overpayment is stopped in the form (nothing sent) ...
        expect(d.get_by_text(re.compile(r"Invoice AAV/26/0112.*: only ₹546\.00 is outstanding"))).to_be_visible(timeout=15000)
        expect(d.get_by_role("button", name=re.compile(r"Confirm: pay"))).to_have_count(0)
        # ... and refused by the API too if sent directly
        inv_id = psql("SELECT id FROM purchase_invoices WHERE invoice_number='AAV/26/0112'")
        r = a.request.post(f"{BASE}/api/vendors/{st['vid']}/payments", data={
            "payment_date": psql("SELECT (now() AT TIME ZONE 'Asia/Kolkata')::date"), "amount": "1000.00", "method": "bank",
            "allocations": [{"invoice_id": int(inv_id), "amount": "1000.00"}]})
        assert r.status in (409, 422) and "overpay" in r.text(), (r.status, r.text())
        assert psql("SELECT count(*) FROM supplier_payments") == "0"
        d.get_by_label(re.compile("Pay towards Invoice AAV/26/0112")).fill("300")
        d.get_by_label("Reference").fill("UTR-55102")
        d.get_by_role("button", name=re.compile(r"Record ₹300\.00")).click()
        d.get_by_role("button", name=re.compile(r"Confirm: pay ₹300\.00")).click()
        expect(a.get_by_text(re.compile(r"✓ Payment SPAY-\d{5} of ₹300\.00 recorded"))).to_be_visible(timeout=15000)
        a.get_by_role("tab", name="Ledger").click()
        led = a.get_by_role("region", name="Supplier ledger")
        expect(led.locator("tr", has_text="Closing balance").get_by_text("₹246.00")).to_be_visible(timeout=15000)
        a.screenshot(path=OUT / "01_vendor_ledger.png", full_page=True)
        assert psql("SELECT count(*) FROM journal_entries WHERE source_type IN ('purchase_invoice','supplier_payment')") == "2"
    check("Invoice ₹546 (with GST) for the received batch, overpayment refused, ₹300 paid, ledger shows ₹246 payable", invoice_and_payments)

    def damage_reported_and_approved():
        mctx, m = login(browser, "manager@e2e.local")
        m.goto(f"{BASE}/damage")
        m.get_by_role("button", name="Report damage").click()
        d = m.get_by_role("dialog", name="Report damaged stock")
        d.get_by_placeholder("Search by name").fill("Milk")
        d.get_by_role("button", name=re.compile(r"^Milk 1L")).click()
        d.get_by_label(re.compile("^Batch")).select_option(index=1)          # MLK-2611 in the Store
        d.get_by_label(re.compile("Damaged quantity")).fill("2")
        d.get_by_label("Reason").select_option("leakage")
        d.get_by_role("button", name="Send to the Owner").click()
        expect(m.get_by_text(re.compile(r"✓ DMG-\d{5} reported"))).to_be_visible(timeout=15000)
        expect(m.get_by_role("button", name="Approve", exact=True)).to_have_count(0)    # the Manager cannot approve
        mctx.close()
        assert psql("SELECT stock_quantity FROM products WHERE id=1") == "20"
        o.goto(f"{BASE}/damage")
        # the seeded batch MLK-2611 has no purchase cost: the write-off cannot be approved (never valued at zero)
        o.get_by_role("button", name="Approve", exact=True).first.click()
        ad = o.get_by_role("dialog", name=re.compile("Approve DMG-"))
        expect(ad.get_by_text(re.compile("no purchase cost is recorded for batch MLK-2611"))).to_be_visible(timeout=15000)
        expect(ad.get_by_role("button", name="Approve write-off")).to_be_disabled()
        assert o.request.post(f"{BASE}/api/damage/{psql('SELECT max(id) FROM damage_reports')}/approve", data={}).status == 409
        assert psql("SELECT status FROM damage_reports") == "pending" and psql("SELECT stock_quantity FROM products WHERE id=1") == "20"
        ad.get_by_role("button", name="Back").click()
        # the verified cost is recorded through the batch cost correction (reason kept)
        bid = psql("SELECT id FROM stock_batches WHERE batch_number='MLK-2611'")      # seeded in the Store only
        assert bid.isdigit(), bid
        r = o.request.put(f"{BASE}/api/inventory/batches/{bid}/cost", data={"unit_cost": "50", "reason": "Verified from the supplier bill"})
        assert r.ok, r.text()
        st["dmg"] = psql("SELECT max(id) FROM damage_reports")
    check("Manager reports 2 leaking Milk; without a batch cost the Owner cannot approve (page and API); cost then recorded",
          damage_reported_and_approved)

    def owner_approves_in_page():
        o.goto(f"{BASE}/damage")
        o.get_by_role("button", name="Approve", exact=True).first.click()
        ad = o.get_by_role("dialog", name=re.compile("Approve DMG-"))
        # the batch now has a verified cost, so the page must allow the approval (audit finding E3 if it does not)
        expect(ad.get_by_text(re.compile("no purchase cost is recorded"))).to_have_count(0, timeout=15000)
        expect(ad.get_by_role("button", name="Approve write-off")).to_be_enabled(timeout=5000)
        ad.get_by_role("button", name="Approve write-off").click()
        expect(o.get_by_text(re.compile(r"✓ DMG-\d{5} approved: 2 pieces removed from the Store and ₹100\.00 written off"))).to_be_visible(timeout=15000)
        o.screenshot(path=OUT / "02_damage.png", full_page=True)
    check("After the batch cost is recorded the Owner approves in the Damage page (₹100 written off)", owner_approves_in_page)

    def write_off_values():
        if psql(f"SELECT status FROM damage_reports WHERE id={st['dmg']}") == "pending":
            # the page could not approve it (previous check failed): approve through the API to verify the server side
            o.keyboard.press("Escape")
            r = o.request.post(f"{BASE}/api/damage/{st['dmg']}/approve", data={})
            assert r.ok, (r.status, r.text())
        assert psql(f"SELECT status, unit_cost, cost_value FROM damage_reports WHERE id={st['dmg']}") == "approved|50.00|100.00"
        assert psql("SELECT stock_quantity FROM products WHERE id=1") == "18"
        assert psql("SELECT remaining_quantity FROM stock_batches WHERE batch_number='MLK-2611'") == "6"
        assert psql("SELECT count(*) FROM journal_entries WHERE source_type='damage'") == "1"
    check("Approved write-off: Store 20→18, batch 8→6, ₹100 at the batch cost, one journal entry", write_off_values)

    def cashier_blocked():
        cctx, c = login(browser, "cashier@e2e.local")
        expect(c.get_by_role("link", name="Vendors")).to_have_count(0)
        expect(c.get_by_role("link", name="Damage & Loss")).to_have_count(0)
        c.goto(f"{BASE}/vendors")
        c.wait_for_url(re.compile(r"/403"), timeout=60000)
        assert c.request.get(f"{BASE}/api/vendors").status == 403
        cctx.close()
    check("Cashier: no Vendors / Damage links, page blocked, API 403", cashier_blocked)

    def survives_restart():
        before = psql("SELECT (SELECT count(*) FROM vendors), (SELECT sum(total) FROM purchase_invoices), (SELECT sum(amount) FROM supplier_payments), (SELECT count(*) FROM damage_reports WHERE status='approved')")
        subprocess.run(["docker", "restart", "grozia-test-db"], check=True, capture_output=True)
        for _ in range(30):
            try:
                if a.request.get(f"{BASE}/api/vendors/{st['vid']}").ok:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(2)
        assert psql("SELECT (SELECT count(*) FROM vendors), (SELECT sum(total) FROM purchase_invoices), (SELECT sum(amount) FROM supplier_payments), (SELECT count(*) FROM damage_reports WHERE status='approved')") == before
        assert a.request.get(f"{BASE}/api/vendors/{st['vid']}").json()["summary"]["outstanding"] == 246.0
    check("After a database restart the vendor, invoice, payment and damage are unchanged", survives_restart)

    actx.close()
    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
