"""Request and response bodies for stock (validated by pydantic)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.services import batches

MAX_UNITS = 1_000_000


# ------------------------------------------------------------------ manual entries

class StockEntryIn(BaseModel):
    kind: Literal["count", "received", "adjustment"]
    # where: the Store floor (default, products.stock_quantity) or the Godown. Each location has its own count and batches.
    location: Literal["store", "godown"] = "store"
    vendor_id: int | None = None   # goods received: the vendor who delivered them (links the batch to its purchase invoice)
    quantity: int = Field(ge=-MAX_UNITS, le=MAX_UNITS)
    reason: str | None = Field(default=None, max_length=300)
    reference: str | None = Field(default=None, max_length=60)
    client_request_id: uuid.UUID | None = None
    # Goods received: the delivery's batch (every delivery becomes a batch; the number is generated when left out).
    batch_number: str | None = Field(default=None, max_length=40)
    manufactured_on: date | None = None
    expires_on: date | None = None
    # Adjustment: the batch the units are removed from / added to (for example writing off an expired batch).
    batch_id: int | None = None
    # Goods received: the delivery's purchase price per unit and supplier reference (kept on the batch), and an optional
    # code for this exact batch (a barcode or QR code scanned from the delivery, or one GROZIA generates).
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    supplier_reference: str | None = Field(default=None, max_length=80)
    batch_code_kind: Literal["barcode", "qr"] | None = None
    batch_code: str | None = Field(default=None, max_length=200)
    generate_batch_code: bool = False

    @field_validator("reason", "reference", "batch_number", "supplier_reference")
    @classmethod
    def _clean(cls, v: str | None) -> str | None:
        v = " ".join(v.split()) if v else ""
        return v or None

    @model_validator(mode="after")
    def _rules(self):
        if self.kind == "count" and self.quantity < 0:
            raise ValueError("A stock count cannot be negative")
        if self.kind == "received" and self.quantity < 1:
            raise ValueError("Goods received must be at least 1 unit")
        if self.kind == "received" and self.unit_cost is None:
            # every batch carries what the shop paid for it: stock is valued batch by batch at this cost
            raise ValueError("Enter the purchase cost per unit (what the shop paid for these goods)")
        if self.kind == "adjustment":
            if self.quantity == 0:
                raise ValueError("An adjustment must add or remove at least 1 unit")
            if not self.reason or len(self.reason) < 3:
                raise ValueError("Give a reason for the adjustment (for example: damaged, expired, correction)")
        if self.kind != "received" and (self.batch_number or self.manufactured_on or self.expires_on):
            raise ValueError("Batch number and dates are recorded with goods received")
        if self.kind != "received" and (self.unit_cost is not None or self.supplier_reference or self.batch_code_kind):
            raise ValueError("Purchase cost, supplier reference and a batch code are recorded with goods received")
        if self.batch_code_kind and not self.generate_batch_code and not (self.batch_code or "").strip():
            raise ValueError("Scan or type the batch code, or let GROZIA generate one")
        if self.kind != "adjustment" and self.batch_id is not None:
            raise ValueError("Only an adjustment can name a batch")
        if self.kind == "received":
            batches.check_dates(self.manufactured_on, self.expires_on, allow_past_expiry=False)
        return self
