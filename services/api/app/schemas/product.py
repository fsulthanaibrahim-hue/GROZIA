"""Product create/edit body, with the opening stock of a new product."""
import re
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class OpeningStockIn(BaseModel):
    """A new product's first delivery: its quantity and (optionally) batch number and dates. Leave expiry empty for
    products where expiry does not apply."""
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    quantity: int = Field(ge=1, le=1_000_000)
    batch_number: Optional[str] = Field(default=None, max_length=40)
    manufactured_on: Optional[date] = None
    expires_on: Optional[date] = None
    # where the delivery goes: the Godown (stored, not for sale until moved to the Store) or straight onto the Store floor
    location: Literal["store", "godown"] = "store"
    # what the shop paid per unit for this delivery; when left out, the purchase cost entered for the product is used
    unit_cost: Optional[Decimal] = Field(default=None, ge=0, max_digits=10, decimal_places=2)

    @model_validator(mode="after")
    def _dates(self):
        from app.services import batches
        batches.check_dates(self.manufactured_on, self.expires_on, allow_past_expiry=False)
        return self


# Categories that were removed from GROZIA: never assigned to a product again (existing rows are left untouched).
REMOVED_CATEGORIES = {"personal care", "household"}


IMAGE_URL_ERROR = "Image URL must be a web address starting with http:// or https://"


def check_image_url(v):
    """A product photo address: http(s) only, a real host, no login details, no spaces or control characters.
    The server never downloads it (the browser shows it), so this is about what may be stored and rendered."""
    from urllib.parse import urlsplit
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if not isinstance(v, str):
        raise ValueError(IMAGE_URL_ERROR)
    url = v.strip()
    if len(url) > 2048 or re.search(r"[\s\x00-\x1f\x7f<>\"\\]", url):
        raise ValueError(IMAGE_URL_ERROR)
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise ValueError(IMAGE_URL_ERROR)
    if parts.scheme.lower() not in ("http", "https") or not host or parts.username or parts.password:
        raise ValueError(IMAGE_URL_ERROR)
    return url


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
    # SKU / barcode on the pack, if recorded. Letters, digits, dashes; unique across products.
    barcode: Optional[str] = Field(default=None, max_length=32, pattern=r"^[A-Za-z0-9][A-Za-z0-9-]*$")
    # Product photo as a web address (http/https), or None for no photo.
    image_url: Optional[str] = None
    # Unit of measurement (units.UNITS). Optional on edit: left out = unchanged; on create the default is "piece".
    unit: Optional[Literal["piece", "pack", "box", "kg", "g", "litre", "ml", "bottle", "packet", "dozen"]] = None

    # Only when adding a product: its opening stock as a first batch. Ignored when editing (stock and batches change
    # only through stock entries and batch actions, never by saving product details).
    opening_stock: Optional[OpeningStockIn] = None
    # Codes: a new product always gets one barcode and one QR code. barcode / qr_code register the ones on the pack;
    # when left out, GROZIA generates unique ones. generate_barcode / generate_qr are accepted from older clients only
    # (generation is automatic now). More codes can be added on the product page.
    generate_barcode: bool = False
    qr_code: Optional[str] = Field(default=None, max_length=200)
    generate_qr: bool = False

    @field_validator("barcode", mode="before")
    @classmethod
    def _blank_barcode(cls, v):
        return None if v is None or (isinstance(v, str) and not v.strip()) else v

    @field_validator("category")
    @classmethod
    def _category(cls, v: str) -> str:
        if " ".join(v.split()).lower() in REMOVED_CATEGORIES:
            raise ValueError("Personal care and Household are no longer product categories. Choose another category.")
        return v

    @field_validator("image_url", mode="before")
    @classmethod
    def _image_url(cls, v):
        return check_image_url(v)
