"""Business settings (Settings page, Owner only): one row, five sections, each validated by app.schemas.staff.

What each section changes:
  profile   shop details printed on receipts, invoices and reports (empty: the SHOP_* variables, as before)
  hours     working days and holidays (shown on Settings; informational, nothing is blocked outside hours)
  tax       GST registration, the GST slab suggested for new products, and whether receipts print the GST breakup.
            Prices in GROZIA include GST and each bill line stores its own rate and tax when it is sold, so saving
            these never changes an existing bill.
  invoice   receipt footer and terms. Bill numbers are GZ-000123, made from the bill's database id: unique, never
            reused and not editable, so changing settings cannot create duplicate or renumbered invoices.
  payments  which methods the till offers (checkout refuses a disabled one). Card and UPI are confirmed by the
            cashier on the machine/app: no payment gateway is connected.
"""
import os

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app import models
from app.schemas.staff import SECTION_MODELS
from app.services.audit import record

SECTIONS = tuple(SECTION_MODELS)


def _env_profile() -> dict:
    return {"name": os.getenv("SHOP_NAME", "GROZIA").strip() or "GROZIA", "tagline": os.getenv("SHOP_TAGLINE", "Supermarket").strip(),
            "logo_url": "", "address": os.getenv("SHOP_ADDRESS", "").strip(), "city": "", "state": "", "country": "India",
            "postal_code": "", "phone": os.getenv("SHOP_PHONE", "").strip(), "email": "", "gstin": os.getenv("SHOP_GSTIN", "").strip(),
            "registration": ""}


def defaults() -> dict:
    return {
        "profile": _env_profile(),
        "hours": {},  # not set yet
        "tax": {"gst_registered": True, "default_gst_rate": None, "show_tax_breakup": True, "prices_include_gst": True},
        "invoice": {"footer": os.getenv("SHOP_RECEIPT_FOOTER", "Thank you for shopping with us!").strip(), "terms": "",
                    "number_format": "GZ-000123 (from the bill's id; unique, never reused)"},
        "payments": {"cash": True, "upi": True, "card": True, "split": True, "gateway": None},
    }


def load(db: Session) -> dict:
    row = db.get(models.BusinessSettings, 1)
    out = defaults()
    if row is not None:
        for section in SECTIONS:
            saved = getattr(row, section) or {}
            out[section] = saved if section == "hours" else {**out[section], **saved}
    out["tax"]["prices_include_gst"] = True       # fixed: billing is GST-inclusive
    out["payments"]["gateway"] = None             # fixed: nothing is connected
    out["updated_at"] = row.updated_at.isoformat() if row is not None and row.updated_at else None
    return out


def save(db: Session, section: str, body: dict, actor_email: str, actor_id: int | None) -> dict:
    if section not in SECTIONS:
        raise HTTPException(status_code=404, detail="Unknown settings section")
    try:
        clean = SECTION_MODELS[section].model_validate(body).model_dump(mode="json")
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(x) for x in first["loc"] if x not in ("__root__",))
        msg = str(first["msg"]).removeprefix("Value error, ")
        raise HTTPException(status_code=422, detail=f"{where}: {msg}" if where else msg)
    row = db.query(models.BusinessSettings).filter(models.BusinessSettings.id == 1).with_for_update().first()
    if row is None:
        row = models.BusinessSettings(id=1)
        db.add(row)
        db.flush()
    before = load(db)[section]
    setattr(row, section, clean)
    row.updated_at, row.updated_by = models.utcnow(), actor_id
    changed = {k: v for k, v in clean.items() if before.get(k) != v}
    if changed:
        record(db, actor_email, f"SETTINGS_{section.upper()}", details=", ".join(sorted(changed))[:500], entity_type="settings",
               entity_id=section, old={k: before.get(k) for k in changed}, new=changed)
    db.commit()
    return load(db)


def shop_profile(db: Session | None = None) -> dict:
    """What receipts, invoices and reports print. Falls back to the SHOP_* variables if the settings cannot be read."""
    try:
        if db is None:
            from app.db.session import SessionLocal
            with SessionLocal() as s:
                st = load(s)
        else:
            st = load(db)
    except Exception:  # database not reachable or not migrated yet: print what the environment says
        st = defaults()
    p, inv, tax = st["profile"], st["invoice"], st["tax"]
    region = " ".join(x for x in (p.get("state", ""), p.get("postal_code", "")) if x)
    address = ", ".join(x for x in (p.get("address", ""), p.get("city", ""), region) if x)
    return {"name": p["name"], "tagline": p.get("tagline", ""), "address": address, "phone": p.get("phone", ""),
            "gstin": p.get("gstin", ""), "footer": inv.get("footer", ""), "email": p.get("email", ""),
            "terms": inv.get("terms", ""), "logo_url": p.get("logo_url", ""), "registration": p.get("registration", ""),
            "show_tax_breakup": bool(tax.get("show_tax_breakup", True))}


def payment_methods(db: Session) -> dict:
    pay = load(db)["payments"]
    return {k: bool(pay.get(k, True)) for k in ("cash", "upi", "card", "split")}
