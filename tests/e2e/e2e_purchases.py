"""Browser test of cash and credit purchases on the ISOLATED stack (web :3001 -> API :8001 -> throwaway DB).
Cash purchase 50 x 100 = 5,000 paid now; credit purchase 50 x 100 = 5,000 payable; 20 credit units sold (stays payable);
paid 2,000 then 3,000; receipts, vouchers, overview figures; Cashier / Manager have no access."""
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_purchases"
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
    page.on("console", lambda m: m.type == "error" and not re.search(r"\b403 \(", m.text) and problems.append(f"[{who}] console: {m.text[:250]}"))
    page.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    page.on("response", lambda r: r.status >= 400 and "/api/" in r.url and r.status != 403 and problems.append(f"[{who}] HTTP {r.status} {r.request.method} {r.url}"))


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


def record_invoice(a, number, ptype):
    a.get_by_role("button", name="Record invoice").click()
    d = a.get_by_role("dialog", name=re.compile("Record invoice"))
    d.get_by_label(re.compile(rf"Invoice Basmati Rice 5kg batch {ptype.upper()}-1")).check()
    d.get_by_label("Cost per unit for Basmati Rice 5kg").fill("100")
    d.get_by_label("GST % for Basmati Rice 5kg").fill("")
    d.get_by_label(re.compile("Invoice number")).fill(number)
    d.get_by_label("Cash purchase" if ptype == "cash" else "Credit purchase").check()
    if ptype == "cash":
        d.get_by_label("Paid by").select_option("cash")
    d.get_by_role("button", name=re.compile(r"Record invoice \(₹5,000\.00\)")).click()
    d.get_by_role("button", name=re.compile(r"Confirm: record ₹5,000\.00")).click()
    expect(a.get_by_text(re.compile(rf"✓ Invoice {re.escape(number)} recorded: ₹5,000\.00"))).to_be_visible(timeout=15000)


st = {}
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    octx, o = login(browser, "owner@e2e.local")
    actx, a = login(browser, "accountant@e2e.local")

    def setup():
        r = a.request.post(f"{BASE}/api/vendors", data={"company_name": "Malabar Food Distributors", "phone": "04972701234", "payment_terms_days": 15})
        assert r.status == 201, r.text()
        st["vid"] = r.json()["id"]
        soon = (date.today() + timedelta(days=30)).isoformat()
        for number, extra in (("CASH-1", {}), ("CREDIT-1", {"expires_on": soon})):   # the credit delivery expires first: sold first
            r = o.request.post(f"{BASE}/api/inventory/products/2/stock", data={"kind": "received", "quantity": 50, "unit_cost": "100",
                                                                              "batch_number": number, "vendor_id": st["vid"], **extra})
            assert r.ok, r.text()
    check("Setup: Malabar Food Distributors; two deliveries of 50 Basmati Rice received (GRN)", setup)

    def cash_purchase():
        a.goto(f"{BASE}/vendors/{st['vid']}")
        expect(a.get_by_role("heading", name="Malabar Food Distributors")).to_be_visible(timeout=60000)
        record_invoice(a, "MFD/C/001", "cash")
        row = a.locator("tr", has_text="MFD/C/001")
        expect(row.get_by_text("cash", exact=True)).to_be_visible()
        expect(row.get_by_text("Paid", exact=True)).to_be_visible()
        expect(a.locator("dl div", has_text="Outstanding").first.get_by_text("₹0.00")).to_be_visible()
        a.get_by_role("tab", name="Payments").click()
        a.get_by_role("button", name="Receipt").first.click()
        rd = a.get_by_role("dialog", name=re.compile(r"Receipt SPAY-\d{5}"))
        for t in ("₹5,000.00", "Cash in Hand", "MFD/C/001", "PAY-"):
            expect(rd.get_by_text(re.compile(re.escape(t))).first).to_be_visible(timeout=15000)
        a.screenshot(path=OUT / "01_cash_receipt.png")
        rd.get_by_role("button", name="Close", exact=True).last.click()
        assert psql("SELECT purchase_type FROM purchase_invoices WHERE invoice_number='MFD/C/001'") == "cash"
    check("Cash purchase ₹5,000: invoice + payment saved together, Paid, receipt (Cash in Hand) with payment voucher", cash_purchase)

    def credit_purchase():
        a.get_by_role("tab", name=re.compile("Purchases")).click()
        record_invoice(a, "MFD/K/001", "credit")
        expect(a.locator("tr", has_text="MFD/K/001").get_by_text("Unpaid")).to_be_visible(timeout=15000)
        expect(a.locator("dl div", has_text="Outstanding").first.get_by_text("₹5,000.00")).to_be_visible()
    check("Credit purchase ₹5,000: Unpaid, ₹5,000 payable", credit_purchase)

    def sell_credit_stock():
        cctx, c = login(browser, "cashier@e2e.local")
        c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0})
        r = c.request.post(f"{BASE}/api/billing/checkout", data={"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash",
                                                                "amount_tendered": 20000, "items": [{"product_id": 2, "quantity": 20}]})
        assert r.ok, r.text()
        expect(c.get_by_role("link", name="Purchases")).to_have_count(0)
        assert c.request.get(f"{BASE}/api/purchases").status == 403
        cctx.close()
        a.goto(f"{BASE}/purchases")
        ov = a.get_by_role("region", name="Purchase overview")
        for label, value in (("Cash purchases", "₹5,000.00"), ("Credit purchases", "₹5,000.00"), ("Outstanding payables", "₹5,000.00"),
                             ("Credit stock sold", "17 units"), ("Credit stock remaining", "33 units")):   # 3 older unbatched units sold first
            expect(ov.locator("div", has_text=label).last.get_by_text(value)).to_be_visible(timeout=30000)
        a.get_by_role("tab", name="Purchases & credit stock").click()
        a.get_by_label("Purchase type").select_option("credit")
        row = a.get_by_role("region", name="Purchase register").locator("tr", has_text="MFD/K/001")
        expect(row.get_by_text("Partly sold")).to_be_visible(timeout=15000)
        expect(row.get_by_text("Unpaid")).to_be_visible()
        a.screenshot(path=OUT / "02_register.png", full_page=True)
    check("Sell 20 rice (3 older units + 17 from the credit delivery): tracked 17 sold / 33 left, Partly sold, invoice stays Unpaid", sell_credit_stock)

    def pay_later():
        for amount, status in (("2000", "Partly paid"), ("3000", "Paid")):
            a.goto(f"{BASE}/vendors/{st['vid']}")
            a.get_by_role("button", name="Record payment").click()
            d = a.get_by_role("dialog", name=re.compile("Record payment"))
            d.get_by_label(re.compile("Pay towards Invoice MFD/K/001")).fill(amount)
            d.get_by_label("Method").select_option("upi")
            d.get_by_label("Reference").fill(f"UTR-{amount}")
            d.get_by_role("button", name=re.compile(r"^Record ₹")).click()
            d.get_by_role("button", name=re.compile(r"Confirm: pay")).click()
            expect(a.get_by_text(re.compile(r"✓ Payment SPAY-\d{5} of"))).to_be_visible(timeout=15000)
            a.get_by_role("tab", name=re.compile("Purchases")).click()
            expect(a.locator("tr", has_text="MFD/K/001").get_by_text(status, exact=True)).to_be_visible(timeout=15000)
        expect(a.locator("dl div", has_text="Outstanding").first.get_by_text("₹0.00")).to_be_visible()
        a.get_by_role("tab", name="Ledger").click()
        led = a.get_by_role("region", name="Supplier ledger")
        expect(led.get_by_text(re.compile(r"₹0\.00 — matches this ledger"))).to_be_visible(timeout=15000)
    check("Pay ₹2,000 (Partly paid) then ₹3,000 (Paid); outstanding ₹0; supplier ledger reconciles with the general ledger", pay_later)

    def receipts_and_vouchers():
        a.goto(f"{BASE}/purchases")
        a.get_by_role("tab", name="Payment receipts").click()
        rec = a.get_by_role("region", name="Payment receipts")
        expect(rec.get_by_text(re.compile(r"SPAY-\d{5}"))).to_have_count(3, timeout=15000)
        a.get_by_role("tab", name="Vouchers").click()
        vou = a.get_by_role("region", name="Vouchers")
        expect(vou.get_by_text("Purchase voucher (cash)")).to_be_visible(timeout=15000)
        expect(vou.get_by_text("Purchase voucher (credit)")).to_be_visible()
        expect(vou.locator("tbody").get_by_text(re.compile(r"^Payment voucher"))).to_have_count(3)
        a.screenshot(path=OUT / "03_vouchers.png", full_page=True)
        assert psql("SELECT count(*) FROM journal_entries WHERE source_type IN ('purchase_invoice','supplier_payment')") == "5"
    check("Receipts: 3 (cash purchase + 2 later payments); vouchers: 2 purchase + 3 payment, each with its journal entry", receipts_and_vouchers)

    def manager_blocked():
        mctx, m = login(browser, "manager@e2e.local")
        expect(m.get_by_role("link", name="Purchases")).to_have_count(0)
        m.goto(f"{BASE}/purchases")
        m.wait_for_url(re.compile(r"/403"), timeout=60000)
        mctx.close()
    check("Manager: no Purchases page (frontend and API)", manager_blocked)

    actx.close()
    octx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
sys.exit(1 if problems else 0)
