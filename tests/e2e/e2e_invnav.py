"""Inventory navigation (ISOLATED stack, seed_cashier.py): the sidebar has ONE plain Inventory link (no sub-menu, no
separate Stock Transfers / Adjustments / Audit entries); every Inventory page shows the same tab row in the required
order, the current tab highlighted; each tab opens its page, also on a fresh load / reload; roles see only their tabs and
direct URLs stay protected; the row scrolls sideways on a phone without a scrolling page box."""
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = "http://localhost:3001"
OUT = Path(__file__).parent / "shots_invnav"
OUT.mkdir(exist_ok=True)
problems, passed = [], []
ORDER = [("Overview", "/products"), ("Godown Inventory", "/products/godown"), ("Store Inventory", "/products/store"),
         ("Batches & Expiry", "/products/batches"), ("Transfer History", "/products/transfers")]
ROLE_TABS = {
    "owner": [t for t, _ in ORDER], "manager": [t for t, _ in ORDER],
    "accountant": ["Godown Inventory", "Store Inventory", "Transfer History"],
    "cashier": ["Overview", "Store Inventory", "Batches & Expiry"],
}
SIDE = {"owner": [], "manager": [], "accountant": [], "cashier": []}
HREF = dict(ORDER)


def check(name, fn):
    try:
        fn()
        passed.append(name)
        print("PASS", name, flush=True)
    except Exception as e:  # noqa: BLE001
        problems.append(f"{name}: {' | '.join(str(e).splitlines()[:6])[:800]}")
        print("FAIL", problems[-1], flush=True)


def login(browser, who, w=1440):
    ctx = browser.new_context(viewport={"width": w, "height": 950})
    ctx.set_default_navigation_timeout(120000)
    p = ctx.new_page()
    p.on("console", lambda m: m.type == "error" and not re.search(r"\b(403|409) \(|ERR_NAME_NOT_RESOLVED", m.text) and problems.append(f"[{who}] console: {m.text[:200]}"))
    p.on("pageerror", lambda e: problems.append(f"[{who}] page error: {e}"))
    p.goto(f"{BASE}/login")
    p.fill("#login-email", f"{who}@e2e.local")
    p.fill("#login-password", "password123")
    p.click("button[type=submit]")
    p.wait_for_url(re.compile("/dashboard"), timeout=120000)
    return ctx, p


def tabs(p):
    return p.get_by_role("navigation", name="Inventory sections")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for who, mine in ROLE_TABS.items():
        def role(who=who, mine=mine):
            ctx, p = login(browser, who)
            side = p.locator("aside nav:visible")
            expect(side.get_by_role("link", name="Inventory", exact=True)).to_have_count(1, timeout=60000)
            entries = [t.strip() for t in side.locator("li > :is(a, button):visible").all_inner_texts()]
            for gone in ("Stock Adjustments", "Godown", "Store", "Stock History", "Batches & Expiry"):
                assert gone not in entries, (who, gone, entries)
            assert ("Stock Transfers" in entries) == ("Stock Transfers" in SIDE[who]), (who, entries)
            assert "Stock Audit" not in entries and "Stock Audit" not in p.content(), (who, entries)
            assert side.locator("button[aria-expanded]").count() == 0, "an expandable menu is still there"
            side.get_by_role("link", name="Inventory", exact=True).click()
            p.wait_for_url(re.compile(r"/products(/godown)?$"), timeout=60000)
            expect(tabs(p)).to_be_visible(timeout=60000)
            got = [t.strip() for t in tabs(p).get_by_role("link").all_inner_texts()]
            assert got == mine, (who, got)
            for label in mine:
                tabs(p).get_by_role("link", name=label, exact=True).click()
                p.wait_for_url(re.compile(re.escape(BASE + HREF[label].split("?")[0]) + r"(\?.*)?$"), timeout=60000)
                expect(tabs(p).locator("a[aria-current='page']")).to_have_text(label, timeout=30000)
                # every tab, Transfer History included, is part of Inventory in the sidebar
                expect(side.get_by_role("link", name="Inventory", exact=True)).to_have_attribute("aria-current", "page")
                # the same tab row and highlight after a reload of the page's own URL
                p.reload()
                expect(tabs(p).locator("a[aria-current='page']")).to_have_text(label, timeout=60000)
                assert [t.strip() for t in tabs(p).get_by_role("link").all_inner_texts()] == mine
            for t in ("Stock Transfers", "Stock Audit", "Stock Adjustments", "Stock History", "AI Inventory Assistant"):
                assert t not in got, (who, t)
            # no standalone Stock Transfers page: its old address opens Transfer History (or 403 for a Cashier)
            assert "Stock Transfers" not in entries, (who, entries)
            p.goto(f"{BASE}/transfers")
            if "Transfer History" in mine:
                p.wait_for_url(re.compile(re.escape(BASE + "/products/transfers") + "$"), timeout=60000)
                expect(p.get_by_role("heading", name="Transfer History")).to_be_visible(timeout=60000)
                expect(p.get_by_role("heading", name="Stock Transfers")).to_have_count(0)
                expect(tabs(p).locator("a[aria-current='page']")).to_have_text("Transfer History")
            else:
                p.wait_for_url(re.compile("/403"), timeout=60000)
            # Stock Audit is gone: its old address is a not-found page, never a blank one
            p.goto(f"{BASE}/products/audit")
            if who == "accountant":    # no Inventory page at all: refused before anything else
                p.wait_for_url(re.compile("/403"), timeout=60000)
            else:
                expect(p.get_by_text("Page not found")).to_be_visible(timeout=60000)
                expect(p.get_by_role("link", name="Back to Inventory")).to_be_visible()
            assert p.get_by_text("Stock audit", exact=False).count() == 0
            # routes outside the role's tabs stay protected when typed in
            for label in set(HREF) - set(mine):
                p.goto(BASE + HREF[label].split("?")[0])
                p.wait_for_timeout(1500)
                body = p.content()
                assert "/403" in p.url or any(x in body for x in ("by the Owner and the Store Manager", "available to the Owner and Store Manager",
                                                                  "kept by the Owner", "managed by the Owner")), (who, label, p.url)
            if who == "owner":
                p.goto(f"{BASE}/products")
                expect(tabs(p).locator("a[aria-current='page']")).to_have_text("Overview", timeout=60000)
                p.screenshot(path=OUT / "01_owner_overview.png")
                p.get_by_role("link", name="Stock adjustments").click()                  # still reachable, not a tab
                p.wait_for_url(re.compile("/products/adjustments"), timeout=60000)
                expect(p.get_by_role("heading", name="Stock adjustments")).to_be_visible(timeout=60000)
                # Stock History and the AI Inventory Assistant stay reachable from the Overview
                p.goto(f"{BASE}/products")
                p.get_by_role("link", name="Stock history").click()
                p.wait_for_url(re.compile("/products/movements"), timeout=60000)
                p.goto(f"{BASE}/products")
                p.get_by_role("link", name="AI Inventory Assistant").click()
                p.wait_for_url(re.compile("/products/assistant"), timeout=60000)
            ctx.close()
        check(f"{who}: one Inventory sidebar link; tabs {mine}; each opens, highlighted, survives reload; other URLs blocked", role)

    def transfer_detail_and_ops():
        ctx, p = login(browser, "owner")
        p.goto(f"{BASE}/products/godown")
        # an inventory operation from the page still works: Add stock -> Move to Store -> the transfer's own page
        p.get_by_role("button", name="Add stock", exact=True).first.click()
        panel = p.get_by_role("region", name="Add stock to the Godown")
        panel.get_by_label("Search products").fill("Brown Bread")
        panel.get_by_role("button", name=re.compile("Brown Bread")).first.click()
        panel.get_by_label(re.compile("Quantity to add")).fill("5")
        panel.get_by_label(re.compile("Purchase cost")).fill("30")          # required on receipts since 4 Dec (test value)
        panel.get_by_role("button", name="Add stock", exact=True).click()
        expect(p.get_by_text(re.compile(r"Added 5 pieces of Brown Bread"))).to_be_visible(timeout=20000)
        p.locator("tbody > tr", has_text="Brown Bread").first.get_by_role("button", name="Move to Store").click()
        d = p.get_by_role("dialog", name="Move to Store")
        d.get_by_label("Move all available stock of this batch").check()
        d.get_by_role("button", name=re.compile("Move 5 pieces now")).click()
        msg = p.get_by_text(re.compile(r"Moved 5 pieces of Brown Bread .* Transfer (TR-\d{5})"))
        expect(msg).to_be_visible(timeout=20000)
        ref = re.search(r"TR-(\d{5})", msg.inner_text()).group(1)
        p.goto(f"{BASE}/transfers/{int(ref)}")   # an old link (e.g. a notification) redirects
        p.wait_for_url(re.compile(rf"/products/transfers/{int(ref)}$"), timeout=60000)
        expect(p.get_by_text("Received").first).to_be_visible(timeout=60000)
        expect(tabs(p).locator("a[aria-current='page']")).to_have_text("Transfer History")
        expect(p.locator("aside nav:visible").get_by_role("link", name="Inventory", exact=True)).to_have_attribute("aria-current", "page")
        p.get_by_role("link", name="Transfer History").last.click()                                     # back link
        p.wait_for_url(re.compile(r"/products/transfers$"), timeout=60000)
        expect(p.locator("main tbody tr", has_text=f"TR-{ref}")).to_be_visible(timeout=60000)
        ctx.close()
    check("Inventory work still runs (add stock, move to Store); an old /transfers/{id} link opens its details under Inventory > Transfer History", transfer_detail_and_ops)

    def phone_scroll():
        ctx, p = login(browser, "owner", w=390)
        p.goto(f"{BASE}/products/transfers")
        nav = tabs(p)
        expect(nav).to_be_visible(timeout=60000)
        box = nav.evaluate("n => ({sw: n.scrollWidth, cw: n.clientWidth, sl: n.scrollLeft, ox: getComputedStyle(n).overflowX, h: n.scrollHeight - n.clientHeight})")
        assert box["sw"] > box["cw"] and box["ox"] in ("auto", "scroll") and box["h"] <= 1, box      # sideways only, no vertical box
        assert box["sl"] > 0, box                                                                       # current tab brought into view
        expect(nav.locator("a[aria-current='page']")).to_be_in_viewport()
        page_w = p.evaluate("document.documentElement.scrollWidth")
        assert page_w <= 391, page_w                                                                   # the page itself does not scroll sideways
        p.screenshot(path=OUT / "02_phone.png")
        ctx.close()
    check("Phone: the tab row scrolls sideways (current tab brought into view), the page itself does not", phone_scroll)

    browser.close()

print(f"\n{len(passed)} passed, {len(problems)} problem(s)")
for x in problems:
    print(" -", x)
sys.exit(1 if problems else 0)
