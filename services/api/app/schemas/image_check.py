"""Request and response bodies for image check (validated by pydantic)."""

from pydantic import BaseModel, field_validator

from app.schemas import check_image_url


class ImageCheckIn(BaseModel):
    url: str

    @field_validator("url")
    @classmethod
    def _url(cls, v):
        checked = check_image_url(v)
        if not checked:
            raise ValueError("Enter a web address starting with http:// or https://")
        return checked
