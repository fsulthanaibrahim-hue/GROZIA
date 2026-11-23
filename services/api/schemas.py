from pydantic import BaseModel, Field
from decimal import Decimal
from typing import Optional, Literal

class ProductCreate(BaseModel):
    name: str
    category: str
    price: Decimal
    reorder_level: int = 10
    supplier_id: Optional[int] = None   

class SupplierCreate(BaseModel):
    name: str
    contact_email: str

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
