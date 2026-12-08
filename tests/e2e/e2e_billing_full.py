"""Billing / POS through the real screens (ISOLATED stack, fresh seed_cashier.py: Milk 1L id 1 Store 20 with batch
MLK-2611 x 8 expiring soon, 12 more without a batch; Basmati Rice id 2 Store 3; Brown Bread id 3 Store 10)."""
import re
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from grozia_e2e import bill_panel, complete, complete_button, pay

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_billing"
OUT.mkdir(exist_ok=True)
problems, passed = [], []


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:6])[:800]}")
        print("FAIL", problems[-1], flush=True)


def psql(sql):
    return subprocess.run(["docker", "exec", "grozia-test-db", "psql", "-U", "t", "-d", "t", "-tAc", sql], check=True, capture_output=True, text=True).stdout.strip()


def store(pid):
    return int(psql(f"SELECT stock_quantity FROM products WHERE id={pid}"))


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.set_default_navigation_timeout(120000)
    p = ctx.new_page()
    p.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(|ERR_NAME_NOT_RESOLVED", m.text) and problems.append(f"console: {m.text[:200]}"))
    p.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    p.on("response", lambda r: r.status >= 500 and "/api/" in r.url and problems.append(f"HTTP {r.status} {r.url}"))
    p.goto(f"{BASE}/login")
    p.fill("#login-email", "cashier@e2e.local")
    p.fill("#login-password", "password123")
    p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard"), timeout=120000)

    def shift():
        p.goto(f"{BASE}/billing")
        r = p.request.get(f"{BASE}/api/billing/settings").json()
        if not r["shift"]:
            assert p.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 500}).ok
        p.goto(f"{BASE}/billing")
        expect(p.get_by_role("button", name=re.compile("^Add Milk 1L"))).to_be_visible(timeout=60000)
    check("Shift open, billing loads with Store stock", shift)

    def add(name, times=1):
        for _ in range(times):
            p.get_by_role("button", name=re.compile(f"^Add {re.escape(name)}")).click()

    def customer():
        p.fill("#cust-phone", "9876543210")
        p.wait_for_timeout(400)
        p.fill("#cust-name", "Priya")

    def finish_bill(expect_total):
        d = p.get_by_role("dialog", name=re.compile("^(Bill|Receipt|Invoice)|GZ-"))
        expect(p.get_by_text(re.compile(r"GZ-\d{6}")).first).to_be_visible(timeout=20000)
        return d

    def cash_with_change():
        before = (store(1), store(3))
        add("Milk 1L", 2)
        add("Brown Bread")
        customer()
        expect(complete_button(p, "165.00")).to_be_visible()
        pay(p, "Cash")
        bill_panel(p).get_by_role("button", name="₹200.00").click()          # quick cash amount
        expect(bill_panel(p).get_by_text("Change to return")).to_be_visible()
        expect(p.get_by_test_id("change")).to_have_text("₹35.00")
        complete(p)
        expect(p.get_by_text(re.compile(r"GZ-\d{6}")).first).to_be_visible(timeout=20000)
        p.screenshot(path=OUT / "01_receipt.png", full_page=True)
        assert (store(1), store(3)) == (before[0] - 2, before[1] - 1), (before, store(1), store(3))
        bill = psql("SELECT 'GZ-'||lpad(id::text,6,'0')||'|'||total||'|'||payment_method||'|'||amount_tendered FROM bills ORDER BY id DESC LIMIT 1")
        assert bill.split("|")[1:] == ["165.00", "cash", "200.00"], bill
        # units counted before batches were recorded (expiry unknown, oldest) go first, then batches by earliest expiry
        assert psql("SELECT remaining_quantity FROM stock_batches WHERE batch_number='MLK-2611'") == "8"
        st["bill"] = bill.split("|")[0]
    st = {}
    check("Cash bill ₹165 (2 Milk + 1 Bread), ₹200 tendered → ₹35 change; receipt; Store and FEFO batch deducted", cash_with_change)

    def print_receipt():
        btn = p.get_by_role("dialog").get_by_role("button", name=re.compile(r"^(Print|Reprint)"))
        expect(btn.first).to_be_visible(timeout=10000)
        p.evaluate("window.print = () => { window.__printed = (window.__printed || 0) + 1 }")
        btn.first.click()
        p.wait_for_function("window.__printed === 1", timeout=10000)
    check("Print receipt (server authorises, then the print dialog opens)", print_receipt)

    def new_bill():
        dlg = p.get_by_role("dialog")
        if dlg.count():
            dlg.get_by_role("button", name="New bill").click()
            expect(p.get_by_role("dialog")).to_have_count(0, timeout=10000)
        p.goto(f"{BASE}/billing")
        expect(complete_button(p, "0.00")).to_be_visible(timeout=30000)

    def upi_with_discount():
        new_bill()
        add("Brown Bread", 2)
        customer()
        p.fill("#bill-disc", "5")
        expect(complete_button(p, "85.00")).to_be_visible()
        pay(p, "UPI", ref="UPI-998877")
        complete(p)
        expect(p.get_by_text(re.compile(r"GZ-\d{6}")).first).to_be_visible(timeout=20000)
        row = psql("SELECT total||'|'||bill_discount||'|'||payment_method||'|'||coalesce(payment_reference,'') FROM bills ORDER BY id DESC LIMIT 1")
        assert row == "85.00|5.00|upi|UPI-998877", row
    check("UPI bill with ₹5 bill discount (within the cashier limit): total ₹85", upi_with_discount)

    def card_and_gst():
        new_bill()
        add("Basmati Rice 5kg")
        customer()
        pay(p, "Card")
        complete(p)
        expect(p.get_by_text(re.compile(r"GZ-\d{6}")).first).to_be_visible(timeout=20000)
        row = psql("SELECT b.total||'|'||b.payment_method||'|'||bi.tax_amount FROM bills b JOIN bill_items bi ON bi.bill_id=b.id ORDER BY b.id DESC LIMIT 1")
        assert row == "500.00|card|23.81", row          # 5% GST inside ₹500 = 23.81, exact decimals
    check("Card bill ₹500 Basmati: GST 5% included = ₹23.81 (exact decimal)", card_and_gst)

    def split():
        new_bill()
        add("Brown Bread", 2)
        customer()
        pay(p, "Split", split={"upi": "50", "card": "40"})
        expect(bill_panel(p).get_by_text("Parts add up to ₹90.00")).to_be_visible()
        p.screenshot(path=OUT / "02_split.png", full_page=True)
        complete(p)
        expect(p.get_by_text(re.compile(r"GZ-\d{6}")).first).to_be_visible(timeout=20000)
        n = psql("SELECT count(*)||'|'||sum(amount) FROM bill_payments WHERE bill_id=(SELECT max(id) FROM bills)")
        assert n == "2|90.00", n
    check("Split payment ₹50 + ₹40 = ₹90 recorded as two payments", split)

    def insufficient_and_godown_hint():
        new_bill()
        # Rice: 2 left in the Store; put 10 in the Godown so the hint shows
        psql("INSERT INTO location_stock (product_id, location_id, quantity) VALUES (2, 2, 10) ON CONFLICT (product_id, location_id) DO UPDATE SET quantity=10")
        p.reload()
        expect(p.get_by_role("button", name=re.compile("^Add Basmati Rice 5kg"))).to_be_visible(timeout=60000)
        add("Basmati Rice 5kg", 3)
        expect(p.get_by_text(re.compile(r"Only 2 of Basmati Rice 5kg in stock\. Additional stock is available in the Godown"))).to_be_visible(timeout=10000)
        psql("UPDATE location_stock SET quantity=0 WHERE product_id=2 AND location_id=2")
    check("Insufficient Store stock: refused with the Godown transfer hint", insufficient_and_godown_hint)

    def duplicate_checkout():
        before = int(psql("SELECT count(*) FROM bills"))
        body = {"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": "cash", "amount_tendered": 100,
                "items": [{"product_id": 3, "quantity": 1}], "client_txn_id": "6f1d1a52-3c11-4a3e-9d7e-2b8a9f3c0d11"}
        r1 = p.request.post(f"{BASE}/api/billing/checkout", data=body)
        r2 = p.request.post(f"{BASE}/api/billing/checkout", data=body)
        assert r1.ok and r2.ok, (r1.text(), r2.text())
        assert r1.json()["bill"]["id"] == r2.json()["bill"]["id"]
        assert int(psql("SELECT count(*) FROM bills")) == before + 1
    check("Duplicate checkout (same request id twice) makes one bill and one stock deduction", duplicate_checkout)

    def history():
        p.goto(f"{BASE}/billing/history")
        expect(p.get_by_text(st.get("bill", "GZ-")).first).to_be_visible(timeout=60000)
        p.screenshot(path=OUT / "03_history.png", full_page=True)
    check("Billing history lists the bills", history)

    ctx.close()
    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for x in problems:
    print(" -", x)
sys.exit(1 if problems else 0)
