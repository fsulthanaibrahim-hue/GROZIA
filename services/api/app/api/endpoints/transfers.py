"""Stock transfers between the Store and the Godown (logic: app.services.transfers).

  GET  /api/locations                         the locations and their totals
  GET  /api/locations/stock?search=&from=     products with their Store and Godown quantities (transfer form)
  GET  /api/transfers?status=&search=         transfers, newest first, with per-status counts
  POST /api/transfers                         request a transfer (Store Manager / Owner)         -> pending_approval
  GET  /api/transfers/{id}                    one transfer with its lines, batches and history
  POST /api/transfers/{id}/approve            Owner only                                         -> approved
  POST /api/transfers/{id}/reject             Owner only, with a reason                          -> rejected
  POST /api/transfers/{id}/dispatch           Store Manager / Owner, after approval              -> in_transit
  POST /api/transfers/{id}/receive            Store Manager / Owner                              -> received / partially_received
  POST /api/transfers/{id}/cancel             requester (pending) or Owner (pending / approved)  -> cancelled
Changing a transfer needs the Inventory (products) page and the Owner or Store Manager role. Accountants may READ the
list and a transfer's details (stock valuation and audit), nothing else; Cashiers get 403 everywhere. The Owner-only
steps are checked again in the service, so no route or client can skip them."""
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import forbid_roles, get_current_user, require_page
from app.db.session import get_db
from app.services import transfers
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()
_staff = forbid_roles(["Cashier", "Accountant"])


def _viewer(user: dict = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """Who may read transfers: the Owner / Store Manager with the Inventory page, or an Accountant (read-only)."""
    role = user.get("role")
    if role == "Accountant":
        return user
    if role not in transfers.MANAGERS:
        raise HTTPException(status_code=403, detail=f"Forbidden: Role {role} cannot view stock transfers")
    return require_page("products")(user, db)
LOC = {"store": models.STORE_ID, "godown": models.GODOWN_ID}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LineIn(_In):
    product_id: int
    quantity: int = Field(ge=1, le=1_000_000)
    note: Optional[str] = Field(default=None, max_length=300)
    batch_id: Optional[int] = None   # move exactly this source batch (left out: first expiry first out at dispatch)


class TransferIn(_In):
    from_location: Literal["store", "godown"]
    to_location: Literal["store", "godown"]
    items: list[LineIn] = Field(min_length=1, max_length=200)
    reason: str = Field(min_length=3, max_length=300)
    notes: Optional[str] = Field(default=None, max_length=500)
    client_request_id: Optional[uuid.UUID] = None
    # Owner only: approve, dispatch and receive it now, in one transaction (a Store Manager's request waits for approval)
    move_now: bool = False


class QtyIn(_In):
    product_id: int
    quantity: int = Field(ge=0, le=1_000_000)


class ApproveIn(_In):
    items: list[QtyIn] = Field(default_factory=list, max_length=200)  # left out: everything as requested
    note: Optional[str] = Field(default=None, max_length=500)


class ReasonIn(_In):
    reason: str = Field(min_length=3, max_length=500)


class DispatchIn(_In):
    items: list[QtyIn] = Field(default_factory=list, max_length=200)  # left out: everything as approved
    note: Optional[str] = Field(default=None, max_length=500)


class ReceiveLineIn(_In):
    product_id: int
    received: int = Field(ge=0, le=1_000_000)
    damaged: int = Field(default=0, ge=0, le=1_000_000)
    missing: int = Field(default=0, ge=0, le=1_000_000)
    note: Optional[str] = Field(default=None, max_length=300)


class ReceiveIn(_In):
    items: list[ReceiveLineIn] = Field(min_length=1, max_length=200)
    note: Optional[str] = Field(default=None, max_length=500)


def _done(db: Session, t: models.StockTransfer) -> dict:
    db.commit()
    db.refresh(t)
    return transfers.serialize(db, t, full=True)


@router.get("/api/locations")
def list_locations(db: Session = Depends(get_db), user: dict = Depends(require_page("products")), _s: dict = Depends(_staff)):
    P, L = models.Product, models.LocationStock
    store_units = db.query(func.coalesce(func.sum(P.stock_quantity), 0)).filter(P.is_active.is_(True), P.stock_quantity > 0).scalar()
    store_products = db.query(func.count(P.id)).filter(P.is_active.is_(True), P.stock_quantity > 0).scalar()
    g_units, g_products = db.query(func.coalesce(func.sum(L.quantity), 0), func.count(L.product_id)).join(P, P.id == L.product_id).filter(
        L.location_id == models.GODOWN_ID, L.quantity > 0, P.is_active.is_(True)).one()
    return [{"id": models.STORE_ID, "code": "store", "name": "Store", "units": int(store_units), "products": int(store_products)},
            {"id": models.GODOWN_ID, "code": "godown", "name": "Godown", "units": int(g_units), "products": int(g_products)}]


@router.get("/api/locations/stock")
def location_stock(search: str = Query(default="", max_length=80), source: Literal["store", "godown"] = Query(default="godown", alias="from"),
                   only_available: bool = True, p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
                   user: dict = Depends(require_page("products")), _s: dict = Depends(_staff)):
    """Products with their Store and Godown quantities, for choosing what to transfer. only_available: units at `from`."""
    P, L = models.Product, models.LocationStock
    gq = (db.query(L.product_id, L.quantity).filter(L.location_id == models.GODOWN_ID).subquery())
    q = db.query(P, func.coalesce(gq.c.quantity, 0)).outerjoin(gq, gq.c.product_id == P.id).filter(P.is_active.is_(True))
    if search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(or_(P.name.ilike(term), P.category.ilike(term), P.barcode.ilike(term)))
    if only_available:
        q = q.filter(gq.c.quantity > 0) if source == "godown" else q.filter(P.stock_quantity > 0)
    rows, total, p = paginate(q.order_by(P.name), p or PageParams(1, 20))
    return envelope([{"id": prod.id, "name": prod.name, "category": prod.category, "unit": prod.unit, "image_url": prod.image_url,
                      "reorder_level": prod.reorder_level, "store": prod.stock_quantity, "godown": int(g)} for prod, g in rows], total, p)


@router.get("/api/transfers")
def list_transfers(status: Optional[str] = Query(default=None, pattern="^(open|pending_approval|approved|rejected|in_transit|received|partially_received|cancelled)$"),
                   search: str = Query(default="", max_length=80), p: PageParams | None = Depends(page_params),
                   db: Session = Depends(get_db), user: dict = Depends(_viewer)):
    T = models.StockTransfer
    q = db.query(T)
    if status == "open":
        q = q.filter(T.status.in_(transfers.OPEN))
    elif status:
        q = q.filter(T.status == status)
    term = search.strip()
    if term:
        num = term.upper().removeprefix("TR-").lstrip("0")
        I, P = models.StockTransferItem, models.Product
        conds = [T.id.in_(db.query(I.transfer_id).join(P, P.id == I.product_id).filter(P.name.ilike(f"%{term}%")))]
        if num.isdigit():
            conds.append(T.id == int(num))
        q = q.filter(or_(*conds))
    rows, total, p = paginate(q.order_by(T.id.desc()), p or PageParams(1, 20))
    return envelope([transfers.serialize(db, t) for t in rows], total, p, counts=transfers.counts(db),
                    can_approve=user.get("role") == "Owner", can_request=user.get("role") in transfers.MANAGERS)


@router.post("/api/transfers", status_code=201)
def create_transfer(body: TransferIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                    _s: dict = Depends(_staff)):
    if body.move_now and user.get("role") != "Owner":
        raise HTTPException(status_code=403, detail="Only the Owner can move stock without approval. Send it as a transfer request.")
    if body.client_request_id is not None:
        done = db.query(models.StockTransfer).filter(models.StockTransfer.client_request_id == body.client_request_id).first()
        if done is not None:   # a repeated click: the first submission already did the work
            return transfers.serialize(db, done, full=True)
    t = transfers.create(db, user, from_location=LOC[body.from_location], to_location=LOC[body.to_location],
                         items=[i.model_dump() for i in body.items], reason=body.reason, notes=body.notes,
                         client_request_id=body.client_request_id)
    if body.move_now:
        db.flush()
        t = transfers.move_now(db, user, t, body.notes)
    return _done(db, t)


@router.get("/api/transfers/{tid}")
def get_transfer(tid: int, db: Session = Depends(get_db), user: dict = Depends(_viewer)):
    t = db.get(models.StockTransfer, tid)
    if t is None:
        raise HTTPException(status_code=404, detail="Transfer not found")
    out = transfers.serialize(db, t, full=True)
    me = db.query(models.User.id).filter(models.User.email == user["sub"]).scalar()
    role = user.get("role")
    # what THIS user may do now (the service checks the same rules again)
    manager = role in transfers.MANAGERS   # an Accountant reads only
    out["can"] = {"approve": role == "Owner" and t.status == "pending_approval",
                  "dispatch": manager and t.status == "approved", "receive": manager and t.status == "in_transit",
                  "cancel": (t.status == "pending_approval" and (role == "Owner" or t.requested_by == me))
                            or (t.status == "approved" and role == "Owner")}
    return out


@router.post("/api/transfers/{tid}/approve")
def approve_transfer(tid: int, body: ApproveIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                     _s: dict = Depends(_staff)):
    return _done(db, transfers.approve(db, user, tid, {i.product_id: i.quantity for i in body.items}, body.note))


@router.post("/api/transfers/{tid}/reject")
def reject_transfer(tid: int, body: ReasonIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                    _s: dict = Depends(_staff)):
    return _done(db, transfers.reject(db, user, tid, body.reason))


@router.post("/api/transfers/{tid}/dispatch")
def dispatch_transfer(tid: int, body: DispatchIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                      _s: dict = Depends(_staff)):
    return _done(db, transfers.dispatch(db, user, tid, {i.product_id: i.quantity for i in body.items}, body.note))


@router.post("/api/transfers/{tid}/receive")
def receive_transfer(tid: int, body: ReceiveIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                     _s: dict = Depends(_staff)):
    lines = {i.product_id: {"received": i.received, "damaged": i.damaged, "missing": i.missing, "note": i.note} for i in body.items}
    return _done(db, transfers.receive(db, user, tid, lines, body.note))


@router.post("/api/transfers/{tid}/cancel")
def cancel_transfer(tid: int, body: ReasonIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                    _s: dict = Depends(_staff)):
    return _done(db, transfers.cancel(db, user, tid, body.reason))

