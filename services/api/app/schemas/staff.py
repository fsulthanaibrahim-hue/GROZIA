"""Staff accounts (Owner only), business settings and audit-log bodies."""
import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import ROLE_NAMES

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _email(v: str) -> str:
    v = v.strip().lower()
    if not EMAIL_RE.fullmatch(v) or len(v) > 254:
        raise ValueError("Enter a valid email address, like name@shop.com")
    return v


def _password(v: str) -> str:
    if len(v) < 8:
        raise ValueError("The password must be at least 8 characters")
    if len(v) > 128:
        raise ValueError("The password can be at most 128 characters")
    if not v.strip() or v.isdigit() or v.isalpha():
        raise ValueError("Use letters and numbers in the password")
    return v


def _name(v: Optional[str]) -> Optional[str]:
    if v is None:
        return None
    v = " ".join(v.split())
    if not v:
        raise ValueError("Enter the staff member's name")
    return v


class StaffCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str
    full_name: str = Field(min_length=1, max_length=120)
    role: ROLE_NAMES
    password: str
    pages: Optional[list[str]] = None  # default: the usual pages of the role

    @field_validator("email")
    @classmethod
    def _check_email(cls, v):
        return _email(v)

    @field_validator("password")
    @classmethod
    def _check_password(cls, v):
        return _password(v)

    @field_validator("full_name")
    @classmethod
    def _check_name(cls, v):
        return _name(v)

    @model_validator(mode="after")
    def _not_email(self):
        if self.password.lower() == self.email:
            raise ValueError("The password cannot be the email address")
        return self


class StaffUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Optional[str] = None
    full_name: Optional[str] = Field(default=None, max_length=120)
    role: Optional[ROLE_NAMES] = None

    @field_validator("email")
    @classmethod
    def _check_email(cls, v):
        return _email(v) if v is not None else None

    @field_validator("full_name")
    @classmethod
    def _check_name(cls, v):
        return _name(v)


class PasswordReset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    new_password: str

    @field_validator("new_password")
    @classmethod
    def _check_password(cls, v):
        return _password(v)


class StaffReason(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=3, max_length=300)


# ----------------------------------------------------------------------------- business settings

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
URL_RE = re.compile(r"^https?://\S+$")
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProfileIn(_Section):
    name: str = Field(min_length=1, max_length=80)
    tagline: str = Field(default="", max_length=80)
    logo_url: str = Field(default="", max_length=2048)
    address: str = Field(default="", max_length=200)
    city: str = Field(default="", max_length=80)
    state: str = Field(default="", max_length=80)
    country: str = Field(default="India", max_length=80)
    postal_code: str = Field(default="", max_length=10)
    phone: str = Field(default="", max_length=20)
    email: str = Field(default="", max_length=254)
    gstin: str = Field(default="", max_length=15)
    registration: str = Field(default="", max_length=120)  # e.g. FSSAI licence number

    @field_validator("logo_url")
    @classmethod
    def _logo(cls, v):
        if v and not URL_RE.fullmatch(v):
            raise ValueError("The logo must be an image address starting with http:// or https://")
        return v

    @field_validator("email")
    @classmethod
    def _mail(cls, v):
        return _email(v) if v else ""

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v):
        v = v.upper()
        if v and not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", v):
            raise ValueError("A GSTIN has 15 characters, like 32ABCDE1234F1Z5")
        return v

    @field_validator("postal_code")
    @classmethod
    def _pin(cls, v):
        if v and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 -]{1,9}", v):
            raise ValueError("Enter a valid postal code")
        return v

    @model_validator(mode="after")
    def _india_pin(self):
        if self.postal_code and self.country.lower() == "india" and not re.fullmatch(r"[1-9]\d{5}", self.postal_code):
            raise ValueError("An Indian PIN code is 6 digits and does not start with 0")
        return self


class DayHours(_Section):
    closed: bool = False
    open: Optional[str] = Field(default=None, pattern=HHMM)
    close: Optional[str] = Field(default=None, pattern=HHMM)

    @model_validator(mode="after")
    def _times(self):
        if not self.closed:
            if not self.open or not self.close:
                raise ValueError("Give the opening and closing time, or mark the day closed")
            if self.close <= self.open:
                raise ValueError("The closing time must be after the opening time")
        return self


class Holiday(_Section):
    date: date
    label: str = Field(min_length=1, max_length=80)


class HoursIn(_Section):
    days: dict[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"], DayHours]
    holidays: list[Holiday] = Field(default_factory=list, max_length=60)

    @model_validator(mode="after")
    def _all_days(self):
        missing = [d for d in WEEKDAYS if d not in self.days]
        if missing:
            raise ValueError(f"Missing days: {', '.join(missing)}")
        if len({h.date for h in self.holidays}) != len(self.holidays):
            raise ValueError("Each holiday date can be listed once")
        return self


class TaxIn(_Section):
    gst_registered: bool = True
    default_gst_rate: Optional[float] = Field(default=None, ge=0, le=28)  # suggested for new products
    show_tax_breakup: bool = True                                          # CGST/SGST table on receipts

    @field_validator("default_gst_rate")
    @classmethod
    def _slab(cls, v):
        if v is not None and v not in (0, 0.25, 3, 5, 12, 18, 28):
            raise ValueError("Use a GST slab: 0, 0.25, 3, 5, 12, 18 or 28")
        return v


class InvoiceIn(_Section):
    footer: str = Field(default="Thank you for shopping with us!", max_length=160)
    terms: str = Field(default="", max_length=600)


class PaymentsIn(_Section):
    cash: bool = True
    upi: bool = True
    card: bool = True
    split: bool = True

    @model_validator(mode="after")
    def _one(self):
        if not (self.cash or self.upi or self.card):
            raise ValueError("Keep at least one of cash, UPI or card enabled")
        if self.split and sum((self.cash, self.upi, self.card)) < 2:
            raise ValueError("Split payment needs at least two enabled methods")
        return self


SECTION_MODELS = {"profile": ProfileIn, "hours": HoursIn, "tax": TaxIn, "invoice": InvoiceIn, "payments": PaymentsIn}
