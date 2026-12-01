"""Validation rules shared by several request bodies (mobile numbers, rupee amounts, roles)."""
import re
from decimal import Decimal
from typing import Literal

MOBILE_ERROR = "Enter a valid 10-digit mobile number (digits only, starting with 6, 7, 8 or 9)"


MOBILE_RE = re.compile(r"[6-9][0-9]{9}")


def check_mobile(value: str) -> str:
    """Mobile number fields accept exactly 10 digits and nothing else (same rule as the UI)."""
    if not isinstance(value, str) or not MOBILE_RE.fullmatch(value):
        raise ValueError(MOBILE_ERROR)
    return value


def check_discount(value, label: str):
    """Discounts are rupee amounts of 0 or more with at most 2 decimals (same rule as the billing UI).

    Runs before pydantic's own checks so a bad value gets a message that names the field, not a generic one."""
    if value is None or value == "":
        return Decimal("0")
    if isinstance(value, bool):
        raise ValueError(f"{label} must be an amount in rupees")
    try:
        amount = Decimal(str(value).strip())
    except Exception:
        raise ValueError(f"{label} must be an amount in rupees, like 10 or 12.50")
    if not amount.is_finite():
        raise ValueError(f"{label} must be an amount in rupees, like 10 or 12.50")
    if amount < 0:
        raise ValueError(f"{label} cannot be negative")
    if amount.as_tuple().exponent < -2 and amount != amount.quantize(Decimal("0.01")):
        raise ValueError(f"{label} can have at most 2 decimal places (paise)")
    return amount


# ----------------------------------------------------------------------------- accounts

MONEY = dict(max_digits=12, decimal_places=2)


ROLE_NAMES = Literal["Owner", "Store Manager", "Accountant", "Cashier"]
