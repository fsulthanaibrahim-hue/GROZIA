"""Customer create/edit bodies. The rules live in app.services.customers so the API, the returns workflow and the
database (migration 0019) agree."""
from datetime import date
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import check_mobile
from app.services.customers import (
    check_birth_date,
    clean_country,
    clean_email,
    clean_name,
    clean_postal,
    clean_text,
)


def _mobile_or_none(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    return check_mobile(v.strip() if isinstance(v, str) else v)


class _Details(BaseModel):
    """Optional contact details. "" or whitespace means "no value"."""
    model_config = ConfigDict(extra="forbid")

    email: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    country: Optional[str] = None
    postal_code: Optional[str] = None
    date_of_birth: Optional[date] = None
    notes: Optional[str] = None

    @field_validator("email", mode="before")
    @classmethod
    def _email(cls, v):
        return clean_email(v)

    @field_validator("address", "city", "state", mode="before")
    @classmethod
    def _line(cls, v, info):
        return clean_text(v, info.field_name)

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, v):
        return clean_text(v, "notes", multiline=True)

    @field_validator("country", mode="before")
    @classmethod
    def _country(cls, v):
        return clean_country(v)

    @field_validator("postal_code", mode="before")
    @classmethod
    def _postal(cls, v):
        return clean_postal(v)

    @field_validator("date_of_birth", mode="before")
    @classmethod
    def _dob_blank(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    @field_validator("date_of_birth")
    @classmethod
    def _dob(cls, v):
        return check_birth_date(v)


class CustomerCreate(_Details):
    """New customer (Customers page). Full name and mobile number are required; a credit limit is optional."""
    name: str
    phone: str
    credit_limit: float = Field(default=0, ge=0, le=10_000_000)
    credit_days: int = Field(default=30, ge=0, le=365)  # days to pay a bill sold on account

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return clean_name(v)

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v):
        phone = _mobile_or_none(v)
        if phone is None:
            raise ValueError("Mobile number is required")
        return phone


class CustomerContactUpdate(_Details):
    """Partial update of contact details: only the fields sent change. Used by the returns workflow, where the
    credit limit cannot be changed (extra fields are rejected)."""
    name: Optional[str] = None
    phone: Optional[str] = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return clean_name(v)

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v):
        return _mobile_or_none(v)


class CustomerUpdate(CustomerContactUpdate):
    """Partial update from the Customers page (contact details and credit limit)."""
    credit_limit: Optional[float] = Field(default=None, ge=0, le=10_000_000)
    credit_days: Optional[int] = Field(default=None, ge=0, le=365)


class CreditCustomerIn(BaseModel):
    """Body of the older PUT /api/customers/{id} (name, credit limit and phone only; other details are kept)."""
    name: str = Field(min_length=1, max_length=200)
    credit_limit: float = Field(gt=0)
    phone: Optional[str] = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v):
        return clean_name(v)

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: Optional[str]) -> Optional[str]:
        return _mobile_or_none(v)
