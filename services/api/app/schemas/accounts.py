"""Expenses, cash movements and cash verification bodies."""
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import MONEY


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
