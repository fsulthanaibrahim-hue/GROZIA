"""Alert rule body."""
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ROLE_NAMES


class AlertRuleIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=3, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    trigger_event: str = Field(max_length=60)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    recipient_roles: list[ROLE_NAMES] = Field(min_length=1)
    conditions: dict = Field(default_factory=dict)
    is_active: bool = True
