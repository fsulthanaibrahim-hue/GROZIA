"""Shop details printed on bills, configured through environment variables (services/api/.env).

Empty values are simply left off the receipt; nothing is invented.
"""
import os
from datetime import timedelta, timezone

# India has no daylight saving, so a fixed offset is exact (and avoids needing tzdata on Windows).
IST = timezone(timedelta(hours=5, minutes=30), "IST")


def shop_profile() -> dict:
    return {
        "name": os.getenv("SHOP_NAME", "GROZIA").strip() or "GROZIA",
        "tagline": os.getenv("SHOP_TAGLINE", "Supermarket").strip(),
        "address": os.getenv("SHOP_ADDRESS", "").strip(),
        "phone": os.getenv("SHOP_PHONE", "").strip(),
        "gstin": os.getenv("SHOP_GSTIN", "").strip(),
        "footer": os.getenv("SHOP_RECEIPT_FOOTER", "Thank you for shopping with us!").strip(),
    }
