"""Customer profiles: validation of contact details, partial updates, and the one serialisation every screen uses.

A customer is identified by their mobile number (unique; see models.Customer). Contact details are optional. The same
rules apply everywhere a customer is created or edited (Customers page and the returns workflow), and the database
CHECK constraints in migration 0019 repeat them.

Updates are partial: only the fields present in the request change, so saving one field never blanks the others.
An optional detail sent as "" or null is removed on purpose; the name and mobile number can never be removed.
Bills store only customer_id, so a changed name or address shows on screens straight away and no bill is rewritten.
"""
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models

INDIA = "India"

# States and union territories of India (the State field is a choice from this list when the country is India).
INDIAN_STATES = (
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
    "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
    "Uttar Pradesh", "Uttarakhand", "West Bengal",
    "Andaman and Nicobar Islands", "Chandigarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi",
    "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
)
_STATE_BY_KEY = {s.lower(): s for s in INDIAN_STATES}

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
INDIA_PIN_RE = re.compile(r"[1-9][0-9]{5}")
POSTAL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 -]{1,9}")

LIMITS = {"name": 200, "email": 254, "address": 300, "city": 100, "state": 100, "country": 100, "notes": 1000}
CONTACT_FIELDS = ("name", "phone", "email", "address", "city", "state", "country", "postal_code", "date_of_birth", "notes")
LABELS = {"name": "Full name", "phone": "Mobile number", "email": "Email address", "address": "Address",
          "city": "Place / city", "state": "State", "country": "Country", "postal_code": "PIN / postal code",
          "date_of_birth": "Date of birth", "notes": "Customer notes", "credit_limit": "Credit limit", "credit_days": "Credit days"}


# ----------------------------------------------------------------------------- field rules (used by the schemas)

def clean_text(value, field: str, *, multiline: bool = False) -> str | None:
    """Trim; whitespace-only becomes None. Single-line fields also collapse inner runs of spaces."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{LABELS[field]} must be text")
    value = value.strip() if multiline else " ".join(value.split())
    if not value:
        return None
    if len(value) > LIMITS[field]:
        raise ValueError(f"{LABELS[field]} can be at most {LIMITS[field]} characters")
    return value


def clean_name(value) -> str:
    name = clean_text(value, "name")
    if not name:
        raise ValueError("Full name is required")
    return name


def clean_email(value) -> str | None:
    email = clean_text(value, "email")
    if email is None:
        return None
    email = email.lower()
    if " " in email or not EMAIL_RE.fullmatch(email):
        raise ValueError("Enter a valid email address, like name@example.com")
    return email


def clean_postal(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        value = str(value)
    code = " ".join(value.split()).upper()
    if not code:
        return None
    if not POSTAL_RE.fullmatch(code):
        raise ValueError("Enter a valid PIN / postal code (letters, digits, spaces or dashes; 2-10 characters)")
    return code


def check_birth_date(value: date | None) -> date | None:
    if value is None:
        return None
    if value > datetime.now(ZoneInfo("Asia/Kolkata")).date():
        raise ValueError("Date of birth cannot be in the future")
    if value < date(1900, 1, 1):
        raise ValueError("Enter a date of birth after 1900")
    return value


def clean_country(value) -> str | None:
    country = clean_text(value, "country")
    if country and country.lower() == INDIA.lower():
        return INDIA
    return country


# ----------------------------------------------------------------------------- whole-record rules

def _check_location(country: str | None, state: str | None, postal_code: str | None) -> str | None:
    """Rules that depend on the country. Returns the state in its canonical spelling."""
    if country == INDIA:
        if state:
            canonical = _STATE_BY_KEY.get(state.lower())
            if canonical is None:
                raise HTTPException(status_code=422, detail="Choose a state or union territory of India")
            state = canonical
        if postal_code and not INDIA_PIN_RE.fullmatch(postal_code):
            raise HTTPException(status_code=422, detail="An Indian PIN code is 6 digits and does not start with 0")
    return state


def apply_changes(db: Session, c: models.Customer, changes: dict, *, creating: bool = False) -> list[str]:
    """Apply validated fields to c (only the keys present in `changes`) and check the result as a whole.
    Returns the names of the fields that changed."""
    if "name" in changes and not changes["name"]:
        raise HTTPException(status_code=422, detail="Full name is required")
    if "phone" in changes:
        phone = changes["phone"]
        if not phone and (creating or c.phone):
            raise HTTPException(status_code=422, detail="Mobile number is required")
        if phone:
            other = db.query(models.Customer.id).filter(models.Customer.phone == phone)
            if c.id is not None:
                other = other.filter(models.Customer.id != c.id)
            if other.first():
                raise HTTPException(status_code=409, detail="A customer with this mobile number already exists")
    final = {f: changes.get(f, getattr(c, f)) for f in ("country", "state", "postal_code")}
    state = _check_location(final["country"], final["state"], final["postal_code"])
    if final["state"] != state:
        changes = {**changes, "state": state}
    changed = []
    for field, value in changes.items():
        if getattr(c, field) != value:
            setattr(c, field, value)
            changed.append(field)
    return changed


def contact(c: models.Customer | None) -> dict | None:
    """The customer's details as every screen shows them."""
    if c is None:
        return None
    return {
        "id": c.id, "name": c.name, "phone": c.phone, "email": c.email,
        "address": c.address, "city": c.city, "state": c.state, "country": c.country, "postal_code": c.postal_code,
        "date_of_birth": c.date_of_birth.isoformat() if c.date_of_birth else None, "notes": c.notes,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def address_line(c: models.Customer | None) -> str | None:
    """Street, city, state PIN, country on one line (bills and receipts); None when no address is recorded."""
    if c is None or not (c.address or c.city or c.state or c.postal_code):  # a country alone is not an address
        return None
    region = " ".join(x for x in (c.state, c.postal_code) if x)
    parts = [x for x in (c.address, c.city, region, c.country) if x]
    return ", ".join(parts) or None


def search_filter(term: str):
    """The customer search every screen uses (Customers directory, Billing): digits match the mobile number (a +91 / 0
    prefix is ignored); anything else matches the name or the email. None when there is nothing to search for."""
    term = (term or "").strip()
    if not term:
        return None
    digits = re.sub(r"\D", "", term)
    if digits and not re.search(r"[A-Za-z@]", term):
        if len(digits) > 10 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        return models.Customer.phone.like(f"%{digits}%")
    like = f"%{term}%"
    return models.Customer.name.ilike(like) | models.Customer.email.ilike(like.lower())


def describe_changes(changed: list[str]) -> str:
    return ", ".join(LABELS.get(f, f) for f in changed) or "no changes"


# ----------------------------------------------------------------------------- profile figures

def return_history(db: Session, customer_id: int, limit: int = 100) -> list[dict]:
    from app.services.billing import bill_number
    from app.services.returns import REASON_LABEL, return_number

    R, B = models.ReturnRequest, models.Bill
    rows = (db.query(R).join(B, B.id == R.bill_id).filter(B.customer_id == customer_id)
            .order_by(R.created_at.desc(), R.id.desc()).limit(limit).all())
    return [{"id": r.id, "number": return_number(r.id), "created_at": r.created_at.isoformat(), "status": r.status,
             "bill_id": r.bill_id, "bill_number": bill_number(r.bill_id), "product_name": r.product_name,
             "quantity": r.quantity, "refund_amount": float(r.refund_amount), "reason": REASON_LABEL.get(r.reason, r.reason),
             "refund_method": r.refund_method if r.refunded_at else None,
             "refunded_at": r.refunded_at.isoformat() if r.refunded_at else None} for r in rows]


def account_summary(db: Session, customer_id: int) -> dict:
    """Paid, outstanding and refunded totals, by the rules in app.services.customer_credit."""
    from app.services.customer_credit import BALANCE, PAID

    B, R = models.Bill, models.ReturnRequest
    paid, outstanding = (db.query(func.coalesce(func.sum(PAID), 0), func.coalesce(func.sum(BALANCE), 0))
                         .filter(B.customer_id == customer_id).one())
    refunded = (db.query(func.coalesce(func.sum(R.refund_amount), 0)).join(B, B.id == R.bill_id)
                .filter(B.customer_id == customer_id, R.status == "completed").scalar())
    return {"total_paid": float(paid), "outstanding": float(max(outstanding, 0)), "refunded": float(refunded)}
