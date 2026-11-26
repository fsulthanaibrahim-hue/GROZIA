import re

from pydantic import BaseModel, ConfigDict, Field, field_validator
from datetime import date
from decimal import Decimal
from typing import Optional, Literal
from uuid import UUID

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


class ProductCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=80)
    price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    reorder_level: int = Field(default=10, ge=0, le=100000)
    gst_rate: Optional[Decimal] = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    # Purchase cost per unit, used for cost of goods sold. Optional: unknown costs are reported, not guessed.
    cost_price: Optional[Decimal] = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    # Order-to-delivery days, if known. Optional: reorder suggestions say when they had to assume one.
    lead_time_days: Optional[int] = Field(default=None, ge=0, le=365)


class CustomerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    credit_limit: float = Field(gt=0)
    phone: Optional[str] = None

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        return check_mobile(v)


class BillItemIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=9999)
    discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)  # rupees off this line

    @field_validator("discount", mode="before")
    @classmethod
    def _discount(cls, v):
        return check_discount(v, "Item discount")


class PrintBillIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    # sent as "copy"; named copy_kind here because BaseModel already has a .copy() method
    copy_kind: Literal["original", "duplicate"] = Field(default="original", alias="copy")
    paper: Literal["80mm", "58mm", "a4"] = "80mm"


class CheckoutIn(BaseModel):
    customer_phone: str

    @field_validator("customer_phone")
    @classmethod
    def _customer_phone(cls, v: str) -> str:
        return check_mobile(v)

    customer_name: str = Field(min_length=1, max_length=200)
    items: list[BillItemIn] = Field(min_length=1, max_length=300)
    bill_discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)

    @field_validator("bill_discount", mode="before")
    @classmethod
    def _bill_discount(cls, v):
        return check_discount(v, "Bill discount")

    payment_method: Literal["cash", "card", "upi"] = "cash"
    # Idempotency key from the till: resubmitting the same id returns the original bill.
    client_txn_id: Optional[UUID] = None
    # Cash only: amount handed over by the customer (must cover the total).
    amount_tendered: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # Card/UPI only: transaction or approval reference.
    payment_reference: Optional[str] = Field(default=None, max_length=60)


COMPLAINT_CATEGORIES = ("availability", "quality", "price", "service", "other")


class ComplaintCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    customer_name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=1000)
    category: Literal["availability", "quality", "price", "service", "other"]
    product_id: Optional[int] = None


class ComplaintStatusUpdate(BaseModel):
    status: Literal["open", "replied", "resolved"]


# ----------------------------------------------------------------------------- accounts

MONEY = dict(max_digits=12, decimal_places=2)


class ExpenseIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    expense_date: date
    category: Literal["rent", "salaries", "utilities", "transport", "maintenance", "marketing",
                      "supplies", "bank_charges", "taxes_fees", "other"]
    description: str = Field(min_length=1, max_length=300)
    amount: Decimal = Field(gt=0, **MONEY)
    payment_mode: Literal["cash", "bank", "upi", "card"]


class VoidIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=3, max_length=300)


class CashMovementIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    movement_date: date
    direction: Literal["in", "out"]
    amount: Decimal = Field(gt=0, **MONEY)
    reason: str = Field(min_length=3, max_length=300)


DENOMINATIONS = ("2000", "500", "200", "100", "50", "20", "10", "5", "2", "1")


class CashVerificationIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    business_date: date
    opening_cash: Decimal = Field(ge=0, **MONEY)
    actual_cash: Decimal = Field(ge=0, **MONEY)
    # Optional note-by-note count; when given it must add up to actual_cash.
    denominations: Optional[dict[str, int]] = None
    notes: Optional[str] = Field(default=None, max_length=500)

    @field_validator("denominations")
    @classmethod
    def _denoms(cls, v: Optional[dict[str, int]]) -> Optional[dict[str, int]]:
        if v is None:
            return None
        bad = [k for k in v if k not in DENOMINATIONS]
        if bad:
            raise ValueError(f"Unknown denominations: {', '.join(bad)}")
        if any(n < 0 or n > 100000 for n in v.values()):
            raise ValueError("Note counts must be between 0 and 100000")
        return {k: n for k, n in v.items() if n}


class CashCorrectionIn(CashVerificationIn):
    reason: str = Field(min_length=5, max_length=300)


# ----------------------------------------------------------------------------- returns & alerts

class ReturnRequestIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    bill_id: int
    bill_item_id: int
    quantity: int = Field(ge=1, le=9999)
    reason: Literal["damaged", "defective", "expired", "wrong_item", "quality", "not_needed", "other"]
    description: Optional[str] = Field(default=None, max_length=500)
    item_condition: Literal["resellable", "damaged"] = "resellable"
    client_request_id: Optional[UUID] = None


class RemarksIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    remarks: Optional[str] = Field(default=None, max_length=500)


class RequiredTextIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=3, max_length=1000)


class CompleteReturnIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    refund_method: Literal["cash", "card", "upi"]
    refund_reference: Optional[str] = Field(default=None, max_length=60)


ROLE_NAMES = Literal["Owner", "Store Manager", "Accountant", "Cashier"]


class AlertRuleIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=3, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    trigger_event: str = Field(max_length=60)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    recipient_roles: list[ROLE_NAMES] = Field(min_length=1)
    conditions: dict = Field(default_factory=dict)
    is_active: bool = True
