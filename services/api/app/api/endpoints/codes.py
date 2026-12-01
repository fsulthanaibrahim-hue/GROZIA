"""Product codes (barcodes / QR codes), the scan lookup and the product details page.

  GET  /api/codes/lookup?code=...           what a scanned / typed code identifies (Inventory or Billing page)
  GET  /api/products/{id}/detail             product, codes, batches with their codes, expiry, stock (Inventory page)
  GET  /api/products/{id}/codes              the product's codes, disabled ones included
  GET  /api/product-codes/check?code=&kind=&product_id=   can this code be added? (duplicate / another product's)
  POST /api/products/{id}/codes              register a code (typed, scanned or generated; optionally for one batch)
  POST /api/product-codes/{id}/disable       disable a code (kept in the history)
Changing codes is for staff with the Inventory page, except Cashiers (as for every other inventory change).
Cashiers can scan: they see the selling details and stock, never purchase costs.
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import forbid_roles, require_any_page, require_page
from app.db.session import get_db
from app.services import batches, codes, finance, locations
from app.services.notifications import user_pages
from app.services.products import serialize_product

router = APIRouter()


class CodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: Literal["barcode", "qr"]
    code: Optional[str] = Field(default=None, max_length=200)
    symbology: Optional[Literal["ean13", "ean8", "upca", "code128"]] = None  # barcodes; detected when left out
    generate: bool = False
    batch_id: Optional[int] = None  # a code for exactly this batch (optional: without it the code identifies the product)
    primary: bool = False
    label: Optional[str] = Field(default=None, max_length=80)


class DisableIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=3, max_length=200)


def _stock_by_location(db: Session, p: models.Product) -> dict:
    """Units on hand per location, kept apart (the Store's are what billing sells)."""
    return {"store": p.stock_quantity, "godown": locations.quantity(db, p, models.GODOWN_ID),
            "store_unbatched": locations.unbatched(db, p, models.STORE_ID) if p.stock_quantity is not None else 0,
            "godown_unbatched": locations.unbatched(db, p, models.GODOWN_ID)}


def _product_view(db: Session, p: models.Product, user: dict) -> dict:
    out = serialize_product(p)
    if user.get("role") == "Cashier":
        out["cost_price"] = None
    return out


def _batch_view(db: Session, b: models.StockBatch, p: models.Product, user: dict) -> dict:
    out = batches.serialize(b, p)
    if user.get("role") == "Cashier":
        out["unit_cost"] = None
    out["sellable"] = out["status"] not in ("expired", "depleted")
    return out


@router.get("/api/product-codes/check")
def check_code(code: str = Query(min_length=1, max_length=200), kind: Literal["barcode", "qr"] = Query(...),
               product_id: Optional[int] = Query(default=None), db: Session = Depends(get_db),
               user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Before saving: can this code be added (to product_id, or to a new product)? The same rule the save applies:
    {free, same_product, owner, existing}. A duplicate on the same product and a code of another product are told apart."""
    return codes.check(db, code, kind, product_id)


@router.get("/api/codes/lookup")
def lookup(code: str = Query(min_length=1, max_length=2000), db: Session = Depends(get_db),
           user: dict = Depends(require_any_page(["products", "billing"]))):
    """The product (and batch, for a batch code) behind a code. 404 when the code is not registered."""
    product, batch, row = codes.resolve(db, code)
    if product is None:
        raise HTTPException(status_code=404, detail=f"No product has the code “{code.strip()[:60]}”")
    t = finance.today_ist()
    can_manage = "products" in user_pages(db, user["uid"]) and user.get("role") != "Cashier"
    return {"match": "batch" if batch else "product", "code": codes.serialize(row) if row else None,
            "product": _product_view(db, product, user), "batch": _batch_view(db, batch, product, user) if batch else None,
            "expiry": batches.product_summaries(db, [product.id], t)[product.id],
            "unbatched_units": batches.unbatched_units(db, product), "can_manage": can_manage,
            "stock": _stock_by_location(db, product)}


@router.get("/api/products/{product_id}/detail")
def product_detail(product_id: int, db: Session = Depends(get_db), user: dict = Depends(require_page("products"))):
    p = db.get(models.Product, product_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    t = finance.today_ist()
    B = models.StockBatch
    rows = db.query(B).filter(B.product_id == p.id).order_by((B.remaining_quantity == 0).asc(), B.expires_on.asc().nullslast(), B.id).all()
    all_codes = codes.product_codes(db, p.id)
    by_batch: dict[int, list] = {}
    for c in all_codes:
        if c["batch_id"]:
            by_batch.setdefault(c["batch_id"], []).append(c)
    return {"product": _product_view(db, p, user), "codes": [c for c in all_codes if not c["batch_id"]],
            "batches": [{**_batch_view(db, b, p, user), "codes": by_batch.get(b.id, [])} for b in rows],
            "unbatched_units": batches.unbatched_units(db, p), "expiry": batches.product_summaries(db, [p.id], t)[p.id],
            "stock": _stock_by_location(db, p),
            "can_manage": user.get("role") != "Cashier", "as_of": t.isoformat()}


@router.get("/api/products/{product_id}/codes")
def list_codes(product_id: int, db: Session = Depends(get_db), user: dict = Depends(require_page("products"))):
    if db.get(models.Product, product_id) is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return codes.product_codes(db, product_id)


@router.post("/api/products/{product_id}/codes", status_code=201)
def add_code(product_id: int, body: CodeIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
             _ro: dict = Depends(forbid_roles(["Cashier"]))):
    p = db.query(models.Product).filter(models.Product.id == product_id).with_for_update().first()
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    if not body.generate and not body.code:
        raise HTTPException(status_code=422, detail="Scan or type the code, or let GROZIA generate one")
    row = codes.register(db, p, user["sub"], user.get("uid"), kind=body.kind, code=body.code, symbology=body.symbology,
                         generate_code=body.generate, batch_id=body.batch_id, primary=body.primary, label=body.label)
    db.commit()
    return codes.serialize(row)


@router.post("/api/product-codes/{code_id}/disable")
def disable_code(code_id: int, body: DisableIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                 _ro: dict = Depends(forbid_roles(["Cashier"]))):
    row = db.query(models.ProductCode).filter(models.ProductCode.id == code_id).with_for_update().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Code not found")
    db.query(models.Product).filter(models.Product.id == row.product_id).with_for_update().first()
    codes.disable(db, row, user["sub"], user.get("uid"), body.reason)
    db.commit()
    return codes.serialize(row)


class CodeEditIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    label: Optional[str] = Field(default=None, max_length=80)
    batch_id: Optional[int] = None        # send null to link the code to the product only
    product_id: Optional[int] = None      # Owner only


class ReplaceIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: Optional[str] = Field(default=None, max_length=200)
    symbology: Optional[Literal["ean13", "ean8", "upca", "code128"]] = None
    generate: bool = False
    reason: str = Field(min_length=3, max_length=200)


def _locked_code(db: Session, code_id: int) -> models.ProductCode:
    row = db.query(models.ProductCode).filter(models.ProductCode.id == code_id).with_for_update().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Code not found")
    db.query(models.Product).filter(models.Product.id == row.product_id).with_for_update().first()
    return row


@router.get("/api/product-codes/{code_id}")
def code_detail(code_id: int, db: Session = Depends(get_db), user: dict = Depends(require_page("products"))):
    """One code: what it identifies (product, batch, stock, expiry) and its full history."""
    row = db.get(models.ProductCode, code_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Code not found")
    p = db.get(models.Product, row.product_id)
    b = db.get(models.StockBatch, row.batch_id) if row.batch_id else None
    emails = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_(
        {x for x in (row.created_by, row.disabled_by, row.updated_by) if x} or {-1})).all())
    return {"code": codes.serialize(row, emails), "product": _product_view(db, p, user),
            "batch": _batch_view(db, b, p, user) if b else None, "history": codes.history(db, row.id),
            "can_manage": user.get("role") != "Cashier", "can_move": user.get("role") == "Owner"}


@router.patch("/api/product-codes/{code_id}")
def edit_code(code_id: int, body: CodeEditIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
              _ro: dict = Depends(forbid_roles(["Cashier"]))):
    row = _locked_code(db, code_id)
    changed = codes.update(db, row, body.model_dump(exclude_unset=True), user["sub"], user.get("uid"), user.get("role"))
    db.commit()
    return {"code": codes.serialize(row), "changed": changed}


@router.post("/api/product-codes/{code_id}/replace", status_code=201)
def replace_code(code_id: int, body: ReplaceIn, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                 _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """A new value for the code: the old record is disabled (with the reason) and a new one takes its place."""
    if not body.generate and not body.code:
        raise HTTPException(status_code=422, detail="Scan or type the new code, or let GROZIA generate one")
    row = _locked_code(db, code_id)
    new_row = codes.replace(db, row, user["sub"], user.get("uid"), code=body.code, symbology=body.symbology,
                            generate_code=body.generate, reason=body.reason)
    db.commit()
    return {"replaced": codes.serialize(row), "code": codes.serialize(new_row)}


@router.post("/api/product-codes/{code_id}/activate")
def activate_code(code_id: int, db: Session = Depends(get_db), user: dict = Depends(require_page("products")),
                  _ro: dict = Depends(forbid_roles(["Cashier"]))):
    row = _locked_code(db, code_id)
    codes.activate(db, row, user["sub"], user.get("uid"))
    db.commit()
    return codes.serialize(row)
