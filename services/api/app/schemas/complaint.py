"""Complaint create and status bodies."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

COMPLAINT_CATEGORIES = ("availability", "quality", "price", "service", "other")


class ComplaintCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    customer_name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=1000)
    category: Literal["availability", "quality", "price", "service", "other"]
    product_id: Optional[int] = None


class ComplaintStatusUpdate(BaseModel):
    status: Literal["open", "replied", "resolved"]
