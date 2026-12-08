"""Browser test of the complete vendor workflow, recreating the user's situation: deliveries received before the vendor
existed (no vendor, no cost), a Kerala vendor (GSTIN 32...) and a Kerala shop GSTIN. ISOLATED stack only."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_vendor_full"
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
        if r.status >= 400 and "/api/" in r.url and not (r.status in (403, 409) and who in ("manager", "acc-expected")):
            problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}")
    page.on("console", lambda m: m.type == "error" and problems.append(f"[{who}] console error: {m.text[:300]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", on_response)


def login(browser, email):
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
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
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql], check=True, capture_output=True, text=True).stdout.strip()


st = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    actx, a = login(browser, "accountant@e2e.local")

    def setup():
        prof = o.request.get(f"{BASE}/api/settings").json()["profile"]
        r = o.request.put(f"{BASE}/api/settings/profile", data={**prof, "gstin": "32AAAAA0000A1Z5"})
        assert r.ok, r.text()
        for pid, q in ((1, 15), (3, 20)):   # deliveries recorded without a vendor and without a cost (like the live data)
            r = o.request.post(f"{BASE}/api/inventory/products/{pid}/stock", data={"kind": "received", "quantity": q, "unit_cost": 1})
            assert r.ok, r.text()
            psql(f"UPDATE stock_batches SET unit_cost = NULL WHERE id = {r.json()['batch']['id']}")   # saved while the cost was optional
        r = a.request.post(f"{BASE}/api/vendors", data={"company_name": "Malabar Food Distributors", "gstin": "32ABCDE1234F1Z5", "phone": "04972701234",
                                                       "email": "sales@malabarfood.example.com", "payment_terms_days": 15})
        assert r.status == 201, r.text()
        st["vid"] = r.json()["id"]
    check("Setup: 2 deliveries without vendor or cost; Malabar Food Distributors (Kerala) added", setup)

    def zero_until_invoiced():
        a.goto(f"{BASE}/vendors/{st['vid']}")
        expect(a.get_by_role("heading", name="Malabar Food Distributors")).to_be_visible(timeout=60000)
        for label in ("Purchases", "Paid", "Outstanding", "Overdue"):
            expect(a.locator("dl div", has_text=label).first.get_by_text("₹0.00")).to_be_visible()
        a.get_by_role("tab", name="Products").click()
        expect(a.get_by_text(re.compile("No deliveries from this vendor yet"))).to_be_visible(timeout=15000)
    check("Before any invoice: all four totals are ₹0 (received stock is not owed) and Products explains why", zero_until_invoiced)

    def record_invoice():
        a.get_by_role("button", name="Record invoice").click()
        d = a.get_by_role("dialog", name=re.compile("Record invoice"))
        d.get_by_label("Invoice Milk 1L batch").first.check()
        d.get_by_label("Quantity for Milk 1L").fill("10")                    # partial: 10 of 15
        d.get_by_label("Cost per unit for Milk 1L").fill("52")
        d.get_by_label("GST % for Milk 1L").fill("5")
        d.get_by_role("button", name=re.compile(r"Record invoice \(₹546\.00\)")).click()
        expect(d.get_by_text(re.compile(r"Invoice number: required"))).to_be_visible()   # shown under the field, nothing sent
        assert psql("SELECT count(*) FROM purchase_invoices") == "0"
        d.get_by_label(re.compile("Invoice number")).fill("MFD/2026/118")
        expect(d.get_by_text(re.compile(r"CGST ₹13\.00 \+ SGST ₹13\.00 · Total ₹546\.00"))).to_be_visible()
        d.get_by_role("button", name=re.compile(r"Record invoice \(₹546\.00\)")).click()
        d.get_by_role("button", name=re.compile(r"Confirm: record ₹546\.00")).click()
        expect(a.get_by_text(re.compile(r"✓ Invoice MFD/2026/118 recorded: ₹546\.00 payable"))).to_be_visible(timeout=15000)
        expect(a.get_by_role("tab", name="Purchases (1)")).to_have_attribute("aria-selected", "true")
        expect(a.locator("tr", has_text="MFD/2026/118").get_by_text("Unpaid")).to_be_visible()
        expect(a.locator("dl div", has_text="Outstanding").first.get_by_text("₹546.00")).to_be_visible()
        assert psql("SELECT cgst, sgst, igst, tax_treatment FROM purchase_invoices") == "13.00|13.00|0.00|intra_state"
        a.screenshot(path=OUT / "01_purchases.png", full_page=True)
    check("Invoice number required (inline, nothing sent); 10 of 15 Milk invoiced at ₹52 + 5% = ₹546 (CGST 13 + SGST 13); Purchases updates", record_invoice)

    def partial_rest_and_overinvoice():
        a.get_by_role("button", name="Record invoice").click()
        d = a.get_by_role("dialog", name=re.compile("Record invoice"))
        row = d.locator("tr", has_text="Milk 1L")
        expect(row.get_by_text(re.compile(r"already invoiced 10 · 5 to invoice"))).to_be_visible(timeout=15000)
        d.get_by_label("Invoice Milk 1L batch").first.check()
        d.get_by_label("Quantity for Milk 1L").fill("6")
        d.get_by_label("Cost per unit for Milk 1L").fill("52")
        d.get_by_label(re.compile("Invoice number")).fill("MFD/2026/119")
        d.get_by_role("button", name=re.compile("Record invoice")).click()
        expect(d.get_by_text("At most 5 (not invoiced yet).")).to_be_visible()
        d.get_by_role("button", name="Cancel").click()
    check("The remaining 5 are offered; invoicing 6 is refused before sending", partial_rest_and_overinvoice)

    def view_and_filters():
        a.locator("tr", has_text="MFD/2026/118").get_by_role("button", name=re.compile("View")).click()
        d = a.get_by_role("dialog", name="Invoice MFD/2026/118")
        expect(d.get_by_text(re.compile(r"GRN-\d{6} · batch"))).to_be_visible(timeout=15000)
        expect(d.get_by_text(re.compile(r"CGST ₹13\.00 · SGST ₹13\.00"))).to_be_visible()
        d.get_by_role("button", name="Close", exact=True).last.click()
        a.get_by_label("Payment status").select_option("paid")
        expect(a.get_by_text("No invoice matches these filters.")).to_be_visible(timeout=15000)
        a.get_by_label("Payment status").select_option("")
        a.get_by_placeholder("Invoice number").fill("119")
        expect(a.get_by_text("No invoice matches these filters.")).to_be_visible(timeout=15000)
        a.get_by_placeholder("Invoice number").fill("")
    check("View invoice (GRN, batch, CGST/SGST); status and number filters work", view_and_filters)

    def payments():
        a.get_by_role("button", name="Record payment").click()
        d = a.get_by_role("dialog", name=re.compile("Record payment"))
        d.get_by_label(re.compile("Pay towards Invoice MFD/2026/118")).fill("300")
        d.get_by_label("Reference").fill("UTR-55102")
        d.get_by_role("button", name=re.compile(r"Record ₹300\.00")).click()
        d.get_by_role("button", name=re.compile(r"Confirm: pay ₹300\.00")).click()
        expect(a.get_by_text(re.compile(r"✓ Payment SPAY-\d{5} of ₹300\.00 recorded"))).to_be_visible(timeout=15000)
        expect(a.locator("dl div", has_text="Outstanding").first.get_by_text("₹246.00")).to_be_visible()
        a.get_by_role("tab", name=re.compile("Purchases")).click()
        expect(a.locator("tr", has_text="MFD/2026/118").get_by_text("Partly paid")).to_be_visible(timeout=15000)
        a.get_by_role("button", name="Record payment").click()
        d = a.get_by_role("dialog", name=re.compile("Record payment"))
        d.get_by_role("button", name="Full").first.click()
        d.get_by_role("button", name=re.compile(r"Record ₹246\.00")).click()
        d.get_by_role("button", name=re.compile(r"Confirm: pay ₹246\.00")).click()
        expect(a.get_by_text(re.compile(r"of ₹246\.00 recorded"))).to_be_visible(timeout=15000)
        expect(a.locator("dl div", has_text="Outstanding").first.get_by_text("₹0.00")).to_be_visible()
        a.get_by_role("tab", name=re.compile("Purchases")).click()
        expect(a.locator("tr", has_text="MFD/2026/118").get_by_text("Paid", exact=True)).to_be_visible(timeout=15000)
    check("Partial payment ₹300 (Partly paid, ₹246 left), then the rest (Paid, ₹0 outstanding)", payments)

    def void_and_ledger():
        a.get_by_role("tab", name="Payments").click()
        a.get_by_role("button", name="Void").first.click()
        d = a.get_by_role("dialog", name=re.compile("Void SPAY-"))
        d.get_by_label("Reason").fill("Entered on the wrong vendor")
        d.get_by_role("button", name="Void payment").click()
        expect(a.get_by_text(re.compile(r"voided: ₹246\.00 is outstanding again"))).to_be_visible(timeout=15000)
        a.get_by_role("tab", name="Ledger").click()
        led = a.get_by_role("region", name="Supplier ledger")
        expect(led.locator("tr", has_text="Closing balance payable").get_by_text("₹246.00")).to_be_visible(timeout=15000)
        expect(led.get_by_text(re.compile(r"General ledger .*₹246\.00 — matches this ledger"))).to_be_visible()
        with a.expect_download() as dl:
            led.get_by_role("button", name="Export CSV").click()
        csv = Path(dl.value.path()).read_text(encoding="utf-8")
        assert "MFD/2026/118" in csv and "Payment voided" in csv and "246.00" in csv, csv
        a.screenshot(path=OUT / "02_ledger.png", full_page=True)
        assert psql("SELECT count(*) FROM journal_entries WHERE source_type IN ('purchase_invoice','supplier_payment')") == "4"   # invoice, 2 payments, 1 reversal
    check("Void a payment (kept, reversed); ledger ₹246 reconciles with the general ledger; CSV export", void_and_ledger)

    def products_and_overview():
        a.get_by_role("tab", name="Products").click()
        row = a.locator("tr", has_text="Milk 1L")
        expect(row).to_be_visible(timeout=15000)
        expect(row.get_by_text("₹52.00")).to_be_visible()
        a.get_by_role("tab", name="Overview").click()
        expect(a.get_by_role("region", name="Recent activity").get_by_text(re.compile("MFD/2026/118"))).to_be_visible(timeout=15000)
        expect(a.get_by_text(re.compile(r"CGST \+ SGST \(same state\)"))).to_be_visible()
    check("Products tab lists Milk (from its delivery, invoiced cost ₹52); Overview shows recent invoices and the GST treatment", products_and_overview)

    def manager_and_cashier():
        mctx, m = login(browser, "manager@e2e.local")
        m.goto(f"{BASE}/vendors/{st['vid']}")
        expect(m.get_by_role("heading", name="Malabar Food Distributors")).to_be_visible(timeout=60000)
        expect(m.get_by_role("button", name="Record invoice")).to_have_count(0)
        expect(m.get_by_role("button", name="Edit vendor")).to_have_count(0)
        r = m.request.post(f"{BASE}/api/vendors/{st['vid']}/invoices", data={"invoice_number": "X", "invoice_date": date.today().isoformat(),
                                                                             "lines": [{"batch_id": 1, "quantity": 1, "unit_cost": "1"}]})
        assert r.status == 403
        mctx.close()
        cctx, c = login(browser, "cashier@e2e.local")
        assert c.request.get(f"{BASE}/api/vendors/{st['vid']}").status == 403
        cctx.close()
    check("Manager views but cannot record (API 403); Cashier has no access", manager_and_cashier)

    actx.close()
    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
