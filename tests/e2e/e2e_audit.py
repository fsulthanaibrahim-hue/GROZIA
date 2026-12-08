"""Application-wide audit in the browser (ISOLATED stack: API 8001 on the test DB, web 3001). Seeds staff (seed_testdb.py),
runs the 12-step business day through the API as the right role for each step, then opens the pages of every role and
checks that the figures on screen are the API's figures (and that the books reconcile)."""
from e2e_paths import API_DIR, API_PYTHON  # repo-relative paths (tests/e2e/e2e_paths.py)
import re
import subprocess
import uuid
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:3001"
HERE = Path(__file__).parent
OUT = HERE / "shots_audit"
OUT.mkdir(exist_ok=True)
subprocess.run([API_PYTHON, str(HERE / "seed_testdb.py")], check=True,
               cwd=API_DIR, capture_output=True)
problems, passed = [], []


def inr(n):
    s = f"{abs(n):,.2f}"
    whole, frac = s.split(".")
    whole = whole.replace(",", "")
    if len(whole) > 3:   # Indian grouping: 1,23,456.00
        head, tail = whole[:-3], whole[-3:]
        head = ",".join(re.findall(r"\d{1,2}", head[::-1]))[::-1] if head else ""
        whole = f"{head},{tail}"
    return ("−" if n < 0 else "") + f"₹{whole}.{frac}"


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:6])[:900]}")
        print("FAIL", problems[-1], flush=True)


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    pages = {}

    def login(role):
        ctx = browser.new_context(viewport={"width": 1440, "height": 950})
        ctx.set_default_navigation_timeout(180000)
        p = ctx.new_page()
        p.on("pageerror", lambda e, role=role: problems.append(f"[{role}] page error: {e}"))
        p.on("response", lambda r, role=role: r.status >= 500 and "/api/" in r.url and problems.append(f"[{role}] HTTP {r.status} {r.url}"))
        p.goto(f"{BASE}/login")
        p.fill("#login-email", f"{role}@e2e.local")
        p.fill("#login-password", "password123")
        p.click("button[type=submit]")
        p.wait_for_url(re.compile(r"/(dashboard|billing)"), timeout=180000)
        pages[role] = p
        return p

    o, m, a, c = login("owner"), login("manager"), login("accountant"), login("cashier")

    def api(p, method, url, body=None, ok=(200, 201)):
        r = getattr(p.request, method)(f"{BASE}{url}", **({"data": body} if body is not None else {}))
        assert r.status in ok, f"{method.upper()} {url} -> {r.status} {r.text()[:300]}"
        return r.json()

    # ------------------------------------------------------------------ the business day (12 steps)
    state = {}

    def business_day():
        assert c.request.post(f"{BASE}/api/shifts/open", data={"opening_cash": 0}).status in (201, 409)
        prod = api(o, "post", "/api/products", {"name": "Audit Oil 1L", "category": "Grocery", "price": 180, "gst_rate": 5, "cost_price": 140})  # 1
        pid = prod["id"]
        st = f"/api/inventory/products/{pid}/stock"
        api(o, "post", st, {"kind": "count", "quantity": 0})
        api(o, "post", st, {"kind": "count", "quantity": 0, "location": "godown"})
        v = api(a, "post", "/api/vendors", {"company_name": "Audit Oils Pvt Ltd"})
        g = api(o, "post", st, {"kind": "received", "quantity": 10, "unit_cost": "100", "batch_number": "G-1", "location": "godown",
                                 "vendor_id": v["id"]})["batch"]["id"]                                                                 # 2
        api(o, "post", st, {"kind": "received", "quantity": 10, "unit_cost": "120", "batch_number": "A-1", "expires_on": "2030-01-01"})
        b = api(o, "post", st, {"kind": "received", "quantity": 10, "unit_cost": "150", "batch_number": "B-1", "expires_on": "2030-06-01"})["batch"]["id"]
        api(o, "post", "/api/transfers", {"from_location": "godown", "to_location": "store", "move_now": True, "reason": "Shelf refill",
                                           "items": [{"product_id": pid, "quantity": 3}]})                                              # 3
        bills = []
        for qty, method in ((5, "cash"), (2, "upi")):                                                                                   # 4
            bills.append(api(c, "post", "/api/billing/checkout", {"customer_phone": "9876543210", "customer_name": "Priya", "payment_method": method,
                                                                  "client_txn_id": str(uuid.uuid4()), "items": [{"product_id": pid, "quantity": qty}]})["bill"])
        inv = api(a, "post", f"/api/vendors/{v['id']}/invoices", {"invoice_number": "AO/1", "invoice_date": TODAY,
                                                                  "lines": [{"batch_id": g, "quantity": 10, "unit_cost": "100", "gst_rate": "5"}]})  # 5
        api(a, "post", f"/api/vendors/{v['id']}/payments", {"payment_date": TODAY, "method": "bank", "amount": "300", "client_request_id": str(uuid.uuid4()),
                                                            "allocations": [{"invoice_id": inv["id"], "amount": "300"}]})                      # 6
        lines = api(c, "get", f"/api/returns/bills/{bills[0]['id']}")["lines"]
        rid = api(c, "post", "/api/returns", {"bill_id": bills[0]["id"], "bill_item_id": lines[0]["bill_item_id"], "quantity": 1,
                                              "reason": "not_needed", "item_condition": "resellable"})["id"]                                     # 7
        api(o, "post", f"/api/returns/{rid}/approve", {})
        api(c, "post", f"/api/returns/{rid}/complete", {"refund_method": "cash"})                                                       # 8
        d = api(m, "post", "/api/damage/batch", {"client_request_id": str(uuid.uuid4()), "items": [
            {"product_id": pid, "batch_id": b, "location": "store", "quantity": 2, "reason": "leakage", "recovery_type": "vendor_compensation",
             "vendor_id": v["id"], "expected_amount": "300"}]})["items"][0]                                                                     # 9
        api(o, "post", f"/api/damage/{d['id']}/approve", {})
        api(a, "post", f"/api/damage/{d['id']}/recoveries", {"kind": "compensation", "amount": "100", "method": "bank", "received_on": TODAY,
                                                             "client_request_id": str(uuid.uuid4())})                                              # 10
        api(a, "post", "/api/accounts/expenses", {"expense_date": TODAY, "category": "utilities", "description": "Electricity", "amount": "500",
                                                  "payment_mode": "bank"})                                                                       # 11
        state.update(pid=pid, vid=v["id"], rid=rid, did=d["id"])

    TODAY = None
    TODAY = api(o, "get", "/api/accounts/overview")["date"]
    check("12-step business day through the API (each step by its own role)", business_day)

    # ------------------------------------------------------------------ figures: API vs screen, role by role
    def text(p, path, wait=None):
        p.goto(f"{BASE}{path}")
        p.wait_for_load_state("networkidle", timeout=60000)
        if wait:
            p.locator(f"text={wait}").first.wait_for(timeout=60000)
        p.wait_for_timeout(700)
        return p.locator("main").inner_text()

    def dashboards():
        s = api(o, "get", "/api/dashboard/stats")
        assert s == api(m, "get", "/api/dashboard/stats") or s["sales_today"] == api(m, "get", "/api/dashboard/stats")["sales_today"]
        assert s["sales_today"] == 1260.0, s["sales_today"]
        for role in ("owner", "manager"):
            t = text(pages[role], "/dashboard", "Today's sales")
            assert inr(1260.0) in t, (role, t[:500])
        ct = api(c, "get", "/api/cashier/today")
        assert (ct["sales"], ct["refunds_paid"]) == (1260.0, 180.0), ct
        t = text(c, "/dashboard")
        assert inr(1260.0) in t, t[:500]
        sh = api(c, "get", "/api/shifts/current")["shift"]["live"]
        assert sh["sales"] == 1260.0, sh
    check("today's sales: Owner, Manager and Cashier dashboards, cashier summary and shift all show ₹1,260.00", dashboards)

    def pnl():
        q = f"/api/accounts/pnl?date_from={TODAY}&date_to={TODAY}"
        po, pa = api(o, "get", q)["totals"], api(a, "get", q)["totals"]
        assert po == pa, "Owner and Accountant P&L differ"
        # COGS: 7 units FEFO from A-1 @120 (840) - 1 returned (120) = 720
        assert (pa["gross_sales"], pa["refunds"], pa["cogs"], pa["operating_expenses"]) == (1260.0, 180.0, 720.0, 500.0), pa
        rep = api(a, "get", f"/api/accounts/reports?period=daily&report_date={TODAY}")["summary"]
        assert rep["net_profit"] == pa["net_profit"]
        for role in ("owner", "accountant"):
            t = text(pages[role], "/accounts/profit-loss", "Gross")
            for v in (pa["gross_sales"], pa["cogs"], pa["net_profit"]):
                assert inr(v) in t, (role, inr(v), t[:900])
        pages["accountant"].screenshot(path=str(OUT / "pnl_accountant.png"), full_page=True)
    check("P&L: Owner = Accountant = daily report; cost of goods from the batches sold (₹720), shown on both screens", pnl)

    def damage_page():
        t0 = api(o, "get", "/api/damage")["totals"]
        assert (t0["damage_cost_total"], t0["confirmed_recovery_total"], t0["net_loss_total"], t0["pending_recovery_total"], t0["ledger_matches"]) == \
            (300.0, 100.0, 200.0, 200.0, True), t0
        for role in ("owner", "manager", "accountant"):
            assert api(pages[role], "get", "/api/damage")["totals"]["net_loss_total"] == 200.0
            t = text(pages[role], "/damage", "Net loss")
            assert inr(300.0) in t and inr(200.0) in t, (role, t[:600])
        assert c.request.get(f"{BASE}/api/damage").status == 403
    check("Damage: ₹300 cost (2 x batch B @150), ₹100 recovered, ₹200 net, ₹200 pending - same for Owner/Manager/Accountant", damage_page)

    def vendor_page():
        for role in ("owner", "accountant", "manager"):
            s = api(pages[role], "get", f"/api/vendors/{state['vid']}")["summary"]
            assert (s["total_purchases"], s["total_paid"], s["outstanding"]) == (1050.0, 300.0, 750.0), (role, s)
            t = text(pages[role], f"/vendors/{state['vid']}", "Audit Oils")
            assert inr(750.0) in t, (role, t[:600])
    check("Vendor: ₹1,050 invoiced, ₹300 paid, ₹750 outstanding on every role's vendor page", vendor_page)

    def inventory_pages():
        ov = api(o, "get", "/api/inventory/overview")["valuation"]
        # Store: A-1 3 left @120 + B-1 8 left @150 (+1 returned to A) ; Godown: G-1 7 @100 ; transferred 3 of G-1 to the Store @100
        assert ov == api(m, "get", "/api/inventory/overview")["valuation"] == api(a, "get", "/api/inventory/overview")["valuation"]
        for role in ("owner", "manager", "accountant"):
            for loc in ("store", "godown"):
                t = text(pages[role], f"/products/{loc}" if role != "accountant" else f"/products/{loc}", None)
                if "403" in pages[role].url:
                    continue
                assert inr(ov[loc]["value"]) in t, (role, loc, inr(ov[loc]["value"]), t[:700])
        rec = {s["key"]: s for s in api(a, "get", "/api/ledger/reconciliation")["sections"]}
        assert rec["inventory"]["records"] == ov["total"] and rec["inventory"]["matches"], rec["inventory"]
        st = api(c, "get", "/api/inventory/locations/store")
        rows = st["items"] if isinstance(st, dict) and "items" in st else st
        assert all(r.get("stock_value") is None and r.get("purchase_cost") is None for r in rows)
        assert c.request.get(f"{BASE}/api/inventory/locations/godown").status == 403
    check("Inventory: Store and Godown values identical for Owner/Manager/Accountant and on screen = ledger; Cashier sees no cost", inventory_pages)

    def books():
        r = api(a, "get", "/api/ledger/reconciliation")
        bad = [s for s in r["sections"] if not s["matches"]]
        assert not bad and r["all_match"], bad
        for role in ("owner", "accountant"):
            p = pages[role]
            p.goto(f"{BASE}/accounts/ledger")
            p.get_by_role("tab", name="Books vs records").click()
            p.locator("[data-testid=rec-sales]").wait_for(timeout=60000)
            assert p.locator("text=Matches").count() == 7, p.locator("main").inner_text()[:900]
            p.screenshot(path=str(OUT / f"books_{role}.png"), full_page=True)
        assert m.request.get(f"{BASE}/api/ledger/reconciliation").status == 403
    check("Books vs records: all 7 figures match the ledger, on the Owner's and the Accountant's screens", books)

    def reflected():
        # a change by one user appears for another: the Manager reports more damage, the Owner sees it pending
        before = api(o, "get", "/api/damage?status=pending")
        n0 = before.get("total", len(before.get("items", [])))
        b = api(o, "get", f"/api/damage/product/{state['pid']}")["locations"]["store"]["batches"][0]
        api(m, "post", "/api/damage/batch", {"client_request_id": str(uuid.uuid4()), "items": [
            {"product_id": state["pid"], "batch_id": b.get("batch_id", b.get("id")), "location": "store", "quantity": 1, "reason": "expired"}]})
        after = api(o, "get", "/api/damage?status=pending")
        assert after.get("total", len(after.get("items", []))) == n0 + 1
        t = text(o, "/damage?status=pending", "Pending")
        assert "Audit Oil 1L" in t
    check("a Manager's new damage report appears on the Owner's page at once", reflected)

    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for p in problems:
    print(" -", p)
raise SystemExit(1 if problems else 0)
