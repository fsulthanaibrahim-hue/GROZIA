"""Shared helpers for the GROZIA browser tests: the current Billing screen (search box, payment panel, Complete bill).

The payment flow (since the Navy redesign): the bill panel has a "Payment method" radio group (Cash / UPI / Card / Split /
On account), the fields for that method (#tendered + "Exact" for cash, #pay-ref for UPI/card, #split-* for split,
#split-account for the account part), and a "Complete bill · ₹X" button at the foot of the panel. Completing opens the
"Bill generated" dialog ("Bill generated successfully"), which ends with "New bill" (and "Print" for cashiers).
"""
import re

from playwright.sync_api import Locator, Page, expect

SEARCH_PLACEHOLDER = re.compile(r"Name, barcode or product code")


def search_box(page: Page) -> Locator:
    """The Billing search box (product name, barcode, QR code text or GRZ-PROD id; Enter adds the match)."""
    return page.get_by_placeholder(SEARCH_PLACEHOLDER)


def bill_panel(page: Page) -> Locator:
    return page.get_by_role("complementary", name="Current bill")


def complete_button(page: Page, total: str | None = None) -> Locator:
    """'Complete bill · ₹X'. With total (e.g. '165.00') the amount must match exactly."""
    name = re.compile(rf"Complete bill · ₹{re.escape(total)}$") if total else re.compile(r"Complete bill")
    return page.get_by_role("button", name=name)


PAYMENT_VALUE = {"Cash": "cash", "UPI": "upi", "Card": "card", "Split": "split", "On account": "credit"}


def choose_payment(page: Page, method: str) -> None:
    """method: 'Cash' | 'UPI' | 'Card' | 'Split' | 'On account'. The radio itself is visually hidden (sr-only) inside
    its tile, so click the tile as a person does, then confirm the radio is selected."""
    value = PAYMENT_VALUE[method]
    panel = bill_panel(page)
    panel.locator(f'label:has(input[name="payment"][value="{value}"])').click()
    expect(panel.locator(f'input[name="payment"][value="{value}"]')).to_be_checked()


def pay(page: Page, method: str = "Cash", *, tendered: str | None = None, exact: bool = False, ref: str | None = None,
        split: dict | None = None) -> None:
    """Fill the payment panel (does not complete the bill).
    Cash: tendered='200' or exact=True. UPI / Card: optional ref. Split: split={'cash': '50', 'upi': '40', 'card': ..,
    'account': .., 'tendered': .., 'upi_ref': .., 'card_ref': ..}."""
    choose_payment(page, method)
    panel = bill_panel(page)
    if method == "Cash":
        if exact:
            panel.get_by_role("button", name="Exact").click()
        elif tendered is not None:
            panel.locator("#tendered").fill(tendered)
    elif method in ("UPI", "Card"):
        if ref is not None:
            panel.locator("#pay-ref").fill(ref)
    elif method == "Split":
        for part in ("cash", "upi", "card", "account"):
            if split and split.get(part) is not None:
                panel.locator(f"#split-{part}").fill(split[part])
        if split and split.get("tendered") is not None:
            panel.locator("#split-tendered").fill(split["tendered"])
        if split and split.get("upi_ref") is not None:
            panel.locator("#split-upi-ref").fill(split["upi_ref"])
        if split and split.get("card_ref") is not None:
            panel.locator("#split-card-ref").fill(split["card_ref"])


def complete(page: Page, *, timeout: int = 30000) -> Locator:
    """Click 'Complete bill' and wait for the 'Bill generated' dialog; returns that dialog."""
    complete_button(page).click()
    dialog = page.get_by_role("dialog", name="Bill generated")
    expect(dialog.get_by_text("Bill generated successfully")).to_be_visible(timeout=timeout)
    return dialog


def new_bill(page: Page) -> None:
    """Close the 'Bill generated' dialog and start a fresh bill."""
    page.get_by_role("dialog", name="Bill generated").get_by_role("button", name="New bill").click()
    expect(page.get_by_role("dialog", name="Bill generated")).to_have_count(0, timeout=15000)


def customer(page: Page, phone: str, name: str | None = None) -> None:
    """Type the customer's mobile number, wait until the lookup has answered (the 'New' or 'Returning' badge), then the
    name. Waiting matters: when the lookup says 'new' the page moves focus to the name field, and anything typed
    elsewhere before that lands in the name (audit finding E1, reported; not fixed without approval)."""
    page.locator("#cust-phone").fill(phone)
    expect(page.get_by_role("region", name="Customer").locator("h2")).to_contain_text(re.compile(r"(New|Returning)"), timeout=15000)
    if name is not None:
        page.locator("#cust-name").fill(name)
