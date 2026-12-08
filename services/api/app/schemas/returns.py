"""Return request and decision bodies."""
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.customers import clean_email


class _CustomerEmail(BaseModel):
    """The customer's email for return updates: optional here (a missing address is recorded as "not sent" and can be
    added later); when given it must be a valid address. Saved on the return and on the customer's own record."""
    customer_email: Optional[str] = Field(default=None, max_length=254)

    @field_validator("customer_email", mode="before")
    @classmethod
    def _email(cls, v):
        return clean_email(v)

# ----------------------------------------------------------------------------- returns & alerts

class ReturnRequestIn(_CustomerEmail):
    model_config = ConfigDict(str_strip_whitespace=True)

    bill_id: int
    bill_item_id: int
    quantity: int = Field(ge=1, le=9999)
    reason: Literal["damaged", "defective", "expired", "wrong_item", "quality", "not_needed", "other"]
    description: Optional[str] = Field(default=None, max_length=500)
    # unopened is restocked when the refund is paid; opened / damaged / defective are not. resellable = unopened (older clients).
    item_condition: Literal["unopened", "opened", "damaged", "defective", "resellable"] = "unopened"
    refund_method: Optional[Literal["cash", "card", "upi"]] = None  # proposed; the Manager/Owner approves it
    client_request_id: Optional[UUID] = None


class ReturnLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bill_item_id: int
    quantity: int = Field(ge=1, le=9999)
    item_condition: Literal["unopened", "opened", "damaged", "defective"] = "unopened"
    client_request_id: Optional[UUID] = None


class ReturnBatchIn(_CustomerEmail):
    """Several products of one bill returned together: one request per product, created in one transaction."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    bill_id: int
    lines: list[ReturnLineIn] = Field(min_length=1, max_length=50)
    reason: Literal["damaged", "defective", "expired", "wrong_item", "quality", "not_needed", "other"]
    description: Optional[str] = Field(default=None, max_length=500)
    refund_method: Optional[Literal["cash", "card", "upi"]] = None


class RemarksIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    remarks: Optional[str] = Field(default=None, max_length=500)


class RequiredTextIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(min_length=3, max_length=1000)


class CancelReturnIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    reason: str = Field(min_length=3, max_length=500)  # required: why the return is cancelled


class CompleteReturnIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    refund_method: Literal["cash", "card", "upi"]
    refund_reference: Optional[str] = Field(default=None, max_length=60)


class EmailRetryIn(BaseModel):
    """Retry a failed / unsent customer email, optionally to a new or corrected address."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: Optional[str] = Field(default=None, max_length=254)

    @field_validator("email", mode="before")
    @classmethod
    def _email(cls, v):
        return clean_email(v)
