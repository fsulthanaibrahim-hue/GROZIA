"""Request and response bodies for batches (validated by pydantic)."""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.batches import check_dates


class BatchEditIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    batch_number: str = Field(min_length=1, max_length=40)
    manufactured_on: date | None = None
    expires_on: date | None = None

    @field_validator("batch_number")
    @classmethod
    def _number(cls, v: str) -> str:
        return " ".join(v.split())

    @model_validator(mode="after")
    def _dates(self):
        check_dates(self.manufactured_on, self.expires_on, allow_past_expiry=True)
        return self


class ShelfBatchIn(BaseModel):
    """Units already on the shelf (counted before batches were recorded) given a batch and expiry date. Stock on hand
    does not change; only units that belong to no batch yet can be assigned."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    quantity: int = Field(ge=1, le=1_000_000)
    batch_number: str | None = Field(default=None, max_length=40)
    manufactured_on: date | None = None
    expires_on: date | None = None

    @field_validator("batch_number")
    @classmethod
    def _number(cls, v: str | None) -> str | None:
        v = " ".join(v.split()) if v else ""
        return v or None

    @model_validator(mode="after")
    def _dates(self):
        check_dates(self.manufactured_on, self.expires_on, allow_past_expiry=True)  # stock on the shelf may already be expired
        return self
