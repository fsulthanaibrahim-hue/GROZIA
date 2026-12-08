"""Inventory page views (logic: app.services.inventory_views). Read-only, except the one-time consolidation.

  GET /api/inventory/overview                  summary cards (active products, Store / Godown units per unit, low / out,
                                               expired / expiring batches, pending transfers)
  GET /api/inventory/locations/{store|godown}  products held at one location with their batches there
  GET /api/inventory/movements                 the stock ledger across all products (who, what, where, why)
  GET /api/inventory/expiry-plan               batches with units left in both locations, by expiry, with a suggested action
  GET /api/inventory/consolidation             preview: moving all eligible Store stock to the Godown (Owner / Manager)
  POST /api/inventory/consolidation            do it, once, as one recorded transfer (Owner only, confirmed)

Everything needs the Inventory (products) page. Cashiers may see the Store list (what can be sold, without purchase
costs) and nothing else here: no Godown, ledger, summary or expiry plan."""
import uuid
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import forbid_roles, get_current_user, require_page
from app.db.session import get_db
from app.services import consolidation, stock_audit, transfers
from app.services import inventory_views as views
from app.utils.pagination import PageParams, page_params

router = APIRouter(prefix="/api/inventory")
_no_cashier = forbid_roles(["Cashier"])


def _reader(user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """Read-only inventory reports: the Owner / Store Manager with the Inventory page, or an Accountant (valuation and
    stock movements; no stock changes anywhere)."""
    if user.get("role") == "Accountant":
        return user
    if user.get("role") not in ("Owner", "Store Manager"):
        raise HTTPException(status_code=403, detail=f"Forbidden: Role {user.get('role')} cannot view inventory reports")
    return require_page("products")(user, db)
_BUCKET = "^(expired|expiring_today|expiring_7|expiring_30|valid|no_expiry)$"


@router.get("/overview")
def inventory_overview(db: Session = Depends(get_db), user: dict = Depends(_reader)):
    return views.overview(db)


@router.get("/locations/{location}")
def location_items(location: Literal["store", "godown"], search: str = Query(default="", max_length=80),
                   category: Optional[str] = Query(default=None, max_length=80),
                   expiry: Optional[str] = Query(default=None, pattern=_BUCKET),
                   stock: Optional[str] = Query(default=None, pattern="^(ok|low|out|not_recorded|in_stock)$"),
                   p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                   user: dict = Depends(get_current_user)):
    # Owner / Manager / Cashier need the Inventory page; an Accountant reads (valuation) without it
    if user.get("role") != "Accountant":
        require_page("products")(user, db)
    cashier = user.get("role") == "Cashier"
    if cashier and location == "godown":
        raise HTTPException(status_code=403, detail="Cashiers see Store stock only: the Godown is managed by the Owner and Store Manager")
    return views.location_items(db, location, search=search, category=category, expiry=expiry, stock=stock, p=p, show_cost=not cashier)


@router.get("/movements")
def stock_movements(type: Optional[str] = Query(default=None, pattern="^(count|received|adjustment|sale|return|cancellation|transfer_out|transfer_in|transfer|writeoff)$"),
                    location: Optional[Literal["store", "godown"]] = None, search: str = Query(default="", max_length=80),
                    date_from: Optional[date] = Query(default=None, alias="from"), date_to: Optional[date] = Query(default=None, alias="to"),
                    product_id: Optional[int] = None, p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                    user: dict = Depends(_reader)):
    if date_from and date_to and date_to < date_from:
        raise HTTPException(status_code=422, detail="The end date is before the start date")
    return views.movements(db, kind=type, location=location, search=search, date_from=date_from, date_to=date_to,
                           product_id=product_id, p=p)


@router.get("/expiry-plan")
def expiry_plan(bucket: Optional[str] = Query(default=None, pattern=_BUCKET), location: Optional[Literal["store", "godown"]] = None,
                search: str = Query(default="", max_length=80), p: PageParams | None = Depends(page_params),
                db: Session = Depends(get_db), user: dict = Depends(require_page("products")), _c: dict = Depends(_no_cashier)):
    return views.expiry_plan(db, bucket_name=bucket, location=location, search=search, p=p)


# --- one-time consolidation: every eligible Store unit into the Godown, as one recorded transfer (Owner only) ---

class ConsolidateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool
    expected_units: int = Field(ge=1, le=100_000_000)   # the preview's total: refused if the stock changed since


@router.get("/consolidation")
def consolidation_preview(db: Session = Depends(get_db), user: dict = Depends(require_page("products")), _c: dict = Depends(_no_cashier)):
    """What moving all Store stock to the Godown would do, product by product and batch by batch. Read-only."""
    if user.get("role") not in ("Owner", "Store Manager"):
        raise HTTPException(status_code=403, detail="Only the Owner or Store Manager can view this")
    return consolidation.preview(db)


@router.post("/consolidation")
def consolidation_execute(body: ConsolidateIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                          _c: dict = Depends(_no_cashier)):
    if not body.confirm:
        raise HTTPException(status_code=422, detail="Confirm the move first")
    t = consolidation.execute(db, user, body.expected_units)
    try:
        db.commit()
    except IntegrityError:   # a second run raced in: the fixed request id is unique
        db.rollback()
        raise HTTPException(status_code=409, detail="The Store stock has already been moved to the Godown")
    db.refresh(t)
    return transfers.serialize(db, t, full=True)


# --- stock audit: a physical count of one location, applied in one transaction (Owner / Store Manager) ---

class AuditLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    product_id: int
    counted: int = Field(ge=0, le=1_000_000)
    reason: Optional[str] = Field(default=None, max_length=120)


class AuditIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    location: Literal["store", "godown"]
    lines: list[AuditLineIn] = Field(min_length=1, max_length=500)
    note: Optional[str] = Field(default=None, max_length=150)
    client_request_id: uuid.UUID


@router.post("/audits")
def record_audit(body: AuditIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                 _c: dict = Depends(_no_cashier)):
    out = stock_audit.run(db, user, body.location, [x.model_dump() for x in body.lines], body.note, body.client_request_id)
    try:
        db.commit()
    except IntegrityError:   # the same audit submitted twice at once
        db.rollback()
        raise HTTPException(status_code=409, detail="This stock audit was already saved")
    return out


@router.get("/audits")
def list_audits(db: Session = Depends(get_db), user: dict = Depends(_reader)):
    return stock_audit.history(db)
