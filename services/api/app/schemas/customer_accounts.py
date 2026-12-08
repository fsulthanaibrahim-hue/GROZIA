"""Customer receipts (payments towards bills sold on account) and credit terms."""
from datetime import date
from decimal import Decimal
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AllocationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    bill_id: int
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class CustomerReceiptIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: Literal["cash", "card", "upi", "bank"]
    reference: Optional[str] = Field(default=None, max_length=60)
    receipt_date: Optional[date] = None     # default today (IST); never in the future
    notes: Optional[str] = Field(default=None, max_length=300)
    allocations: Optional[list[AllocationIn]] = Field(default=None, max_length=200)  # default: oldest due bills first
    client_txn_id: Optional[UUID] = None    # a double-clicked save records one receipt


class VoidReceiptIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=3, max_length=500)

