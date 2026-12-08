"""Damage & Loss page (ISOLATED stack, fresh seed_testdb.py): form previews, multi-line submit, approval, recovery;
screen totals compared with the API and with the database."""
import re
import subprocess
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_damage"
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


def card(page, label):
    box = page.locator("div", has=page.locator(f"p:text-is('{label}')")).last
    return float(re.search(r"₹([\d,]+\.\d\d)", box.inner_text()).group(1).replace(",", ""))


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 1440, "height": 950})
    ctx.set_default_navigation_timeout(120000)
    o = ctx.new_page()
    o.on("pageerror", lambda e: problems.append(f"page error: {e}"))
    o.on("response", lambda r: r.status >= 500 and "/api/" in r.url and problems.append(f"HTTP {r.status} {r.url}"))
    o.goto(f"{BASE}/login")
    o.fill("#login-email", "owner@e2e.local")
    o.fill("#login-password", "password123")
    o.keyboard.press("Enter")
    o.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=120000)
    api = ctx.request
    pid = int(psql("select id from products where name='Milk 1L'"))
    st = f"{BASE}/api/inventory/products/{pid}/stock"
    for body in ({"kind": "count", "quantity": 0}, {"kind": "received", "quantity": 10, "unit_cost": "50", "batch_number": "M-1"},
                 {"kind": "received", "quantity": 5, "unit_cost": "55", "batch_number": "M-2"},
                 {"kind": "count", "quantity": 0, "location": "godown"},
                 {"kind": "received", "quantity": 6, "unit_cost": "48", "batch_number": "G-1", "location": "godown"}):
        r = api.post(st, data=body)
        assert r.ok, r.text()
    v = api.post(f"{BASE}/api/vendors", data={"company_name": "Dairy Fresh Co"}).json()

    o.goto(f"{BASE}/damage")
    o.get_by_role("button", name="Report damage").click()
    dlg = o.get_by_role("dialog")

    def pick(n, location, batch_prefix):
        fs = dlg.locator("fieldset").nth(n)
        fs.get_by_placeholder("Search by name or barcode").fill("Milk")
        fs.get_by_role("button", name=re.compile("Milk 1L")).click()
        fs.get_by_label("Location").select_option(location)
        sel = fs.get_by_label("Batch")
        val = sel.locator("option", has_text=batch_prefix).get_attribute("value")
        sel.select_option(val)
        return fs

    def form_preview():
        f1 = pick(0, "store", "M-2 ")
        expect(f1).to_contain_text("selling price ₹60.00")
        expect(f1).to_contain_text("purchase cost ₹50.00")
        f1.get_by_label("Damaged quantity").fill("99")
        dlg.get_by_role("button", name=re.compile("Send")).click()
        expect(dlg).to_contain_text("Insufficient stock: only 5 unit(s)")
        f1.get_by_label("Damaged quantity").fill("3")
        expect(f1).to_contain_text("₹165.00")          # 3 x ₹55 (batch M-2's cost, not the ₹50 product cost)
        expect(f1).to_contain_text("₹180.00")          # potential sales 3 x ₹60
        dlg.get_by_role("button", name="Add another product").click()
        f2 = pick(1, "godown", "G-1 ")
        f2.get_by_label("Damaged quantity").fill("2")
        f2.get_by_label("Reason").select_option("spoiled")
        f2.get_by_label("Recovery").select_option("vendor_compensation")
        f2.get_by_label("Vendor responsible").select_option(str(v["id"]))
        f2.get_by_label(re.compile("Expected compensation")).fill("96")
        expect(f2).to_contain_text("₹96.00 (pending)")
        expect(dlg).to_contain_text("Total damage cost₹261.00")
        o.screenshot(path=str(OUT / "form.png"), full_page=True)
        dlg.get_by_role("button", name=re.compile("Send 2 lines")).click()
        expect(o.locator("text=reported: the Owner has been asked to approve")).to_be_visible()
    check("form shows real costs, previews, validation, two-line submit", form_preview)

    def approve_all():
        for i in range(2):
            o.get_by_role("button", name="Approve", exact=True).first.click()
            o.wait_for_timeout(800)
            o.screenshot(path=str(OUT / f"approve_{i}.png"), full_page=True)
            o.get_by_role("dialog").get_by_role("button", name="Approve write-off").click()
            expect(o.get_by_role("dialog")).to_have_count(0)
        o.reload()
        expect(o.locator("text=Damage cost (approved)")).to_be_visible()
        assert card(o, "Damage cost (approved)") == 261.0 and card(o, "Net loss") == 261.0, o.inner_text("main")[:600]
        assert card(o, "Pending recovery") == 96.0 and card(o, "Confirmed recovery") == 0.0
        assert float(psql("select sum(cost_value) from damage_reports where status='approved'")) == 261.0
        t = api.get(f"{BASE}/api/damage").json()["totals"]
        assert (t["damage_cost_total"], t["ledger_net_loss"], t["ledger_matches"]) == (261.0, 261.0, True), t
        assert psql(f"select remaining_quantity from stock_batches where batch_number='M-2'") == "2"
        assert psql(f"select remaining_quantity from stock_batches where batch_number='G-1'") == "4"
        expect(o.locator("text=Matches the Inventory Write-offs ledger")).to_be_visible()
    check("approval: screen = API = DB, stock removed from the right batches", approve_all)

    def recovery():
        o.get_by_role("button", name="Record recovery").click()
        d = o.get_by_role("dialog")
        d.get_by_label(re.compile("Amount received")).fill("50")
        d.get_by_label("Received as").select_option("bank")
        expect(d).to_contain_text("net loss after this ₹46.00")
        d.get_by_role("button", name="Record what was received").click()
        expect(o.get_by_role("dialog")).to_have_count(0)
        o.reload()
        expect(o.locator("text=Damage cost (approved)")).to_be_visible()
        assert (card(o, "Confirmed recovery"), card(o, "Net loss"), card(o, "Pending recovery")) == (50.0, 211.0, 46.0), o.inner_text("main")[:600]
        acc = {r.split("|")[0]: float(r.split("|")[1]) for r in psql("""select a.system_key, sum(l.debit-l.credit) from journal_lines l
              join journal_entries e on e.id=l.entry_id join ledger_accounts a on a.id=l.account_id
              where e.source_type in ('damage','damage_recovery') group by a.system_key""").splitlines()}
        assert acc == {"write_off": 211.0, "inventory": -261.0, "bank": 50.0}, acc
        o.screenshot(path=str(OUT / "after_recovery.png"), full_page=True)
    check("compensation received: totals and ledger", recovery)

    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
raise SystemExit(1 if problems else 0)
