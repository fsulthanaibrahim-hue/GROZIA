"""Checkout and bill printing bodies."""
from datetime import date
from decimal import Decimal
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import check_discount, check_mobile


class BillItemIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=9999)
    discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)  # rupees off this line
    batch_id: Optional[int] = None  # set when a batch code was scanned: sell from exactly this batch

    @field_validator("discount", mode="before")
    @classmethod
    def _discount(cls, v):
        return check_discount(v, "Item discount")


class QuoteIn(BaseModel):
    """A cart to price (POST /api/billing/quote): the same lines and bill discount as a checkout, nothing saved."""
    items: list[BillItemIn] = Field(min_length=1, max_length=300)
    bill_discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)

    @field_validator("bill_discount", mode="before")
    @classmethod
    def _bill_discount(cls, v):
        return check_discount(v, "Bill discount")


class PrintBillIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    # sent as "copy"; named copy_kind here because BaseModel already has a .copy() method
    copy_kind: Literal["original", "duplicate"] = Field(default="original", alias="copy")
    paper: Literal["80mm", "58mm", "a4"] = "80mm"


class PaymentIn(BaseModel):
    """One part of the payment. A split bill sends several (each method at most once); they must add up to the total."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    method: Literal["cash", "card", "upi"]
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    tendered: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)  # cash handed over (cash only)
    reference: Optional[str] = Field(default=None, max_length=60)                              # card / UPI reference


class DiscountApprovalIn(BaseModel):
    """An Owner or Store Manager at the till allows a discount above the cashier's limit by entering their sign-in."""
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class CheckoutIn(BaseModel):
    customer_phone: str

    @field_validator("customer_phone")
    @classmethod
    def _customer_phone(cls, v: str) -> str:
        return check_mobile(v)

    customer_name: str = Field(min_length=1, max_length=200)
    # The customer selected at the till; must be the customer with customer_phone. Without it the customer is found
    # by mobile number or created (the quick path for a walk-in).
    customer_id: Optional[int] = Field(default=None, ge=1)
    items: list[BillItemIn] = Field(min_length=1, max_length=300)
    bill_discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)

    @field_validator("bill_discount", mode="before")
    @classmethod
    def _bill_discount(cls, v):
        return check_discount(v, "Bill discount")

    # "credit": the whole bill goes on the customer's account (nothing collected now).
    payment_method: Literal["cash", "card", "upi", "credit"] = "cash"
    # Part of the bill put on the customer's account; the rest is paid now by payment_method / payments.
    credit_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    due_date: Optional[date] = None  # for the part on account; default: today + the customer's credit days
    # Idempotency key from the till: resubmitting the same id returns the original bill.
    client_txn_id: Optional[UUID] = None
    # Cash only: amount handed over by the customer (must cover the total).
    amount_tendered: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
    # Card/UPI only: transaction or approval reference.
    payment_reference: Optional[str] = Field(default=None, max_length=60)
    # Split payment (or any payment, itemised). When sent, payment_method / amount_tendered / payment_reference are ignored.
    payments: Optional[list[PaymentIn]] = Field(default=None, min_length=1, max_length=3)
    discount_approval: Optional[DiscountApprovalIn] = None
    held_bill_id: Optional[int] = None  # the held bill this checkout completes


class HeldBillIn(BaseModel):
    """Park the current cart. Prices are not stored: the bill is priced again when it is completed."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    customer_phone: Optional[str] = None
    customer_name: Optional[str] = Field(default=None, max_length=200)
    items: list[BillItemIn] = Field(min_length=1, max_length=300)
    bill_discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    note: Optional[str] = Field(default=None, max_length=200)
    held_bill_id: Optional[int] = None  # update this held bill instead of holding a new one

    @field_validator("customer_phone")
    @classmethod
    def _phone(cls, v):
        return check_mobile(v) if v else None

    @field_validator("bill_discount", mode="before")
    @classmethod
    def _bill_discount(cls, v):
        return check_discount(v, "Bill discount")


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=3, max_length=500)


class OptionalReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: Optional[str] = Field(default=None, max_length=300)


class ShiftOpenIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    opening_cash: Decimal = Field(ge=0, le=Decimal("1000000"), max_digits=12, decimal_places=2)
    note: Optional[str] = Field(default=None, max_length=300)


class ShiftCloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    closing_cash: Decimal = Field(ge=0, le=Decimal("10000000"), max_digits=12, decimal_places=2)
    note: Optional[str] = Field(default=None, max_length=500)
    # the expected cash shown while counting; if the figures moved since, the close is refused (409) so it can be re-checked
    expected_cash: Optional[Decimal] = Field(default=None, ge=0, max_digits=12, decimal_places=2)
