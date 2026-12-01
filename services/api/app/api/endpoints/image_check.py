"""HTTP routes for image check; the logic they call lives in app.services.image_check."""

from fastapi import APIRouter, Depends

from app.api.dependencies import forbid_roles, require_page
from app.schemas.image_check import ImageCheckIn
from app.services.image_check import diagnose

router = APIRouter()


@router.post("/api/products/image-url/check")
def check(body: ImageCheckIn, _u: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Explain why an image address does not display (used by the product form after the browser fails to load it)."""
    return diagnose(body.url)
