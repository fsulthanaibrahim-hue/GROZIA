"""Products: list (search, category, expiry), create with opening stock, edit, remove from sale and restore."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import forbid_roles, require_page
from app.db.session import get_db
from app.schemas import ProductCreate
from app.schemas.inventory import StockEntryIn
from app.services import batches, codes, damage, finance, locations
from app.services.audit import write_audit
from app.services.products import (
    OPTIONAL_ON_EDIT,
    PRODUCT_FIELDS,
    get_product_or_404,
    serialize_product,
)
from app.services.stock import apply_entry
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()


def store_stock_filter(level: str):
    """Store stock level, the same reading as stock.stock_status (on the Store floor only, never adding the Godown)."""
    P = models.Product
    counted = P.stock_quantity.isnot(None)
    return {"not_recorded": P.stock_quantity.is_(None), "out": counted & (P.stock_quantity <= 0),
            "low": counted & (P.stock_quantity > 0) & (P.reorder_level > 0) & (P.stock_quantity <= P.reorder_level),
            "ok": counted & (P.stock_quantity > 0) & ((P.reorder_level.is_(None)) | (P.reorder_level == 0) | (P.stock_quantity > P.reorder_level))}[level]


@router.get("/api/products")
def list_products(
    search: str = "",
    include_inactive: bool = False,
    expiry: str | None = Query(default=None, pattern="^(expired|expiring_today|expiring_soon|valid|no_expiry)$"),
    category: str | None = Query(default=None, max_length=80),
    # Store stock level (products.stock_quantity, the shop floor): low = 1..reorder level, out = 0 or less
    stock: str | None = Query(default=None, pattern="^(low|out|ok|not_recorded)$"),
    in_godown: bool = False,  # only products with units in the Godown
    limit: int = Query(default=500, ge=1, le=2000),
    p: PageParams | None = Depends(page_params),
    db: Session = Depends(get_db),
    user: dict = Depends(require_page("products")),
):
    """Products, newest first, each with its expiry summary. expiry filters like the Next expiry column: expired =
    expired units left; expiring_today / expiring_soon / valid = by the nearest upcoming expiry; no_expiry = no batch
    with units left has an expiry date."""
    query = db.query(models.Product)
    if expiry:  # the same reading as the Next expiry column (batches.product_expiry_filter)
        query = batches.product_expiry_filter(db, query, expiry, finance.today_ist())
    if not include_inactive:
        query = query.filter(models.Product.is_active.is_(True))
    if stock:
        query = query.filter(store_stock_filter(stock))
    if in_godown:
        L = models.LocationStock
        query = query.filter(models.Product.id.in_(db.query(L.product_id).filter(L.location_id == models.GODOWN_ID, L.quantity > 0)))
    if category and category.strip():  # the category dropdown: exact name, any capitalisation
        query = query.filter(func.lower(models.Product.category) == category.strip().lower())
    term = search.strip()
    if term:
        C = models.ProductCode
        conds = [models.Product.name.ilike(f"%{term}%"), models.Product.category.ilike(f"%{term}%"),
                 models.Product.barcode.ilike(f"%{term}%"),
                 models.Product.id.in_(db.query(C.product_id).filter(C.is_active.is_(True), C.code.ilike(f"%{term}%")))]
        ref = codes.PRODUCT_REF.match(term)
        if ref:
            conds.append(models.Product.id == int(ref.group(1)))
        if term.lstrip("#").isdigit():
            conds.append(models.Product.id == int(term.lstrip("#")))
        query = query.filter(or_(*conds))
    query = query.order_by(models.Product.id.desc())
    hide_cost = user.get("role") == "Cashier"  # purchase cost (margin) is not shown to cashiers: read-only Store view

    def with_expiry(rows):
        sums = batches.product_summaries(db, [x.id for x in rows])
        godown = locations.godown_quantities(db, [x.id for x in rows])
        out = [{**serialize_product(x), "expiry": sums[x.id], "godown_quantity": godown.get(x.id, 0)} for x in rows]
        if hide_cost:
            for o in out:
                o["cost_price"] = None
        return out

    if p is None:
        return with_expiry(query.limit(limit).all())
    rows, total, p = paginate(query, p)
    on_sale = db.query(func.count(models.Product.id)).filter(models.Product.is_active.is_(True)).scalar()
    # Categories of the products on sale (for the dropdown): taken from the data, so a category nobody uses never shows.
    cats = (db.query(models.Product.category, func.count(models.Product.id)).filter(models.Product.is_active.is_(True))
            .group_by(models.Product.category).order_by(models.Product.category).all())
    return envelope(with_expiry(rows), total, p, active_count=on_sale,
                    categories=[{"name": c, "count": n} for c, n in cats])


@router.post("/api/products")
def create_product(product: ProductCreate, db: Session = Depends(get_db), user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    # The opening stock is a delivery like any other: its batch keeps what the shop paid (the delivery's cost, else the
    # purchase cost entered for the product on the same form). Without one the stock could never be valued.
    opening_cost = None
    if product.opening_stock is not None:
        opening_cost = product.opening_stock.unit_cost if product.opening_stock.unit_cost is not None else product.cost_price
        if opening_cost is None:
            raise HTTPException(status_code=422, detail="Enter the purchase cost per unit for the opening stock")
    if product.barcode:
        codes.ensure_free(db, product.barcode)
    p = models.Product(name=product.name, category=product.category, price=product.price,
                       reorder_level=product.reorder_level, gst_rate=product.gst_rate,
                       cost_price=product.cost_price, lead_time_days=product.lead_time_days,
                       image_url=product.image_url, unit=product.unit or "piece")
    db.add(p)
    db.flush()
    write_audit(db, user["sub"], "CREATE_PRODUCT", f"Product: {product.name} ({codes.product_ref(p.id)})")
    uid = user.get("uid")
    # Every new product gets one barcode and one QR code, saved in this same transaction as the product (all or
    # nothing): the code scanned / typed from the pack when one is given, otherwise a unique one GROZIA generates.
    codes.set_primary_barcode(db, p, product.barcode, user["sub"], uid, generate_code=not product.barcode)
    codes.register(db, p, user["sub"], uid, kind="qr", code=product.qr_code, generate_code=not product.qr_code)
    batch = None
    if product.opening_stock is not None:
        # Through the stock ledger like any delivery: opening count 0, then the goods received into their batch.
        db.flush()
        o = product.opening_stock
        apply_entry(db, p, StockEntryIn(kind="count", quantity=0, reason="New product"), user["sub"])
        _after, batch = apply_entry(db, p, StockEntryIn(kind="received", quantity=o.quantity, batch_number=o.batch_number,
                                                        manufactured_on=o.manufactured_on, expires_on=o.expires_on, location=o.location,
                                                        unit_cost=opening_cost, reason="Opening stock of a new product"), user["sub"])
    db.commit()
    db.refresh(p)
    return {"id": p.id, "product_ref": codes.product_ref(p.id), "message": "Product created", "stock_quantity": p.stock_quantity,
            "codes": codes.product_codes(db, p.id),
            "batch": {"id": batch.id, "batch_number": batch.batch_number} if batch is not None else None}


@router.put("/api/products/{product_id}")
def update_product(product_id: int, body: ProductCreate, db: Session = Depends(get_db),
                   user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    p = get_product_or_404(db, product_id)
    # image_url changes only when the request includes it (an older client that omits it keeps the photo)
    fields = [f for f in PRODUCT_FIELDS if f not in OPTIONAL_ON_EDIT or (f in body.model_fields_set and (f != "unit" or body.unit))]
    fields = [f for f in fields if f != "barcode"]  # the barcode is a product code: changed through the codes service
    changes = [f"{field}: {getattr(p, field)!s} -> {getattr(body, field)!s}"
               for field in fields
               if str(getattr(p, field)) != str(getattr(body, field))]
    old_cost = p.cost_price
    for field in fields:
        setattr(p, field, getattr(body, field))
    if "cost_price" in fields and p.cost_price != old_cost:
        db.flush()
        # pending damage reports of units in no batch are valued at the product's purchase cost: they now see the new one
        refreshed = damage.refresh_pending_costs(db, product_id=p.id)
        if refreshed:
            changes.append("pending damage " + ", ".join(f"DMG-{d:05d}" for d in refreshed) + " now valued at this purchase cost")
    if (body.barcode or None) != (p.barcode or None) or body.generate_barcode:
        changes.append(f"barcode: {p.barcode} -> {body.barcode or ('generated' if body.generate_barcode else None)}")
        codes.set_primary_barcode(db, p, body.barcode, user["sub"], user.get("uid"), generate_code=body.generate_barcode and not body.barcode)
    write_audit(db, user["sub"], "UPDATE_PRODUCT", f"#{p.id} " + ("; ".join(changes) or "no changes"))
    db.commit()
    db.refresh(p)
    return serialize_product(p)


@router.delete("/api/products/{product_id}")
def deactivate_product(product_id: int, db: Session = Depends(get_db),
                       user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    """Soft delete (archive): the product disappears from listings and billing; past bills, invoices, batches and
    the stock ledger keep it. Refused while units are still on hand in the Store or the Godown: those are written off
    (Damage & Loss) or counted to zero first, so archiving never hides stock."""
    p = get_product_or_404(db, product_id)
    if p.is_active:
        store, godown = p.stock_quantity or 0, locations.quantity(db, p, locations.GODOWN) or 0
        open_moves = (db.query(models.StockTransferItem.id).join(models.StockTransfer)
                      .filter(models.StockTransferItem.product_id == p.id,
                              models.StockTransfer.status.in_(("pending_approval", "approved", "in_transit"))).first())
        if store > 0 or godown > 0:
            where = " and ".join(x for x in (f"{store} in the Store" if store > 0 else "", f"{godown} in the Godown" if godown > 0 else "") if x)
            raise HTTPException(status_code=409, detail=f"{p.name} still has {where}. Write the units off in Damage & Loss "
                                                        "(or count them to 0) before archiving it.")
        if open_moves:
            raise HTTPException(status_code=409, detail=f"{p.name} is on an open stock transfer: finish or cancel it before archiving.")
    if p.is_active:
        p.is_active = False
        write_audit(db, user["sub"], "DEACTIVATE_PRODUCT", f"#{p.id} {p.name}")
        db.commit()
    return {"id": p.id, "message": "Product removed from sale"}


@router.post("/api/products/{product_id}/restore")
def restore_product(product_id: int, db: Session = Depends(get_db),
                    user: dict = Depends(require_page("products")), _ro: dict = Depends(forbid_roles(["Cashier"]))):
    p = get_product_or_404(db, product_id)
    if not p.is_active:
        p.is_active = True
        write_audit(db, user["sub"], "RESTORE_PRODUCT", f"#{p.id} {p.name}")
        db.commit()
    return serialize_product(p)
