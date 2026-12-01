"""Login and page assignment bodies."""
from pydantic import BaseModel


class LoginRequest(BaseModel):
    email: str
    password: str


class PageAssignment(BaseModel):
    pages: list[str]
