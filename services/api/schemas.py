from pydantic import BaseModel, ConfigDict, Field
from decimal import Decimal
from typing import Optional, Literal

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class ProductCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=80)
    price: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    reorder_level: int = Field(default=10, ge=0, le=100000)
    supplier_id: Optional[int] = None


class SupplierCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    contact_email: str = Field(max_length=254, pattern=EMAIL_PATTERN)

class CustomerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    credit_limit: float = Field(gt=0)
    phone: Optional[str] = None


class BillItemIn(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=9999)
    discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)  # rupees off this line


class CheckoutIn(BaseModel):
    customer_phone: str = Field(min_length=10, max_length=20)
    customer_name: str = Field(min_length=1, max_length=200)
    items: list[BillItemIn] = Field(min_length=1, max_length=300)
    bill_discount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=12, decimal_places=2)
    payment_method: Literal["cash", "card", "upi"] = "cash"
