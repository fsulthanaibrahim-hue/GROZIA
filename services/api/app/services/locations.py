"""Stock on hand per location (see models.location).

Store   products.stock_quantity (NULL = never counted, as before)
Godown  location_stock.quantity (no row = 0 units: the Godown started empty when locations were added)

Reads and writes for one location never touch another, so Store and Godown quantities are never mixed."""
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import models

STORE, GODOWN = models.STORE_ID, models.GODOWN_ID
CODE_TO_ID = {"store": STORE, "godown": GODOWN}
NAME = {STORE: "Store", GODOWN: "Godown"}


def name(location_id: int) -> str:
    return NAME.get(location_id, f"Location {location_id}")


def quantity(db: Session, product: models.Product, location_id: int, lock: bool = False) -> int | None:
    """Units on hand at a location. Store: None when never counted. Godown: 0 when nothing was ever put there."""
    if location_id == STORE:
        return product.stock_quantity
    q = db.query(models.LocationStock).filter_by(product_id=product.id, location_id=location_id)
    row = (q.with_for_update() if lock else q).first()
    return row.quantity if row is not None else 0


def set_quantity(db: Session, product: models.Product, location_id: int, value: int) -> None:
    """Set the on-hand quantity of a location (the caller holds the product's row lock and writes the ledger entry)."""
    if location_id == STORE:
        product.stock_quantity = value
        return
    db.execute(insert(models.LocationStock).values(product_id=product.id, location_id=location_id, quantity=value,
                                                   updated_at=datetime.now(timezone.utc))
               .on_conflict_do_update(index_elements=["product_id", "location_id"],
                                      set_={"quantity": value, "updated_at": datetime.now(timezone.utc)}))


def godown_quantities(db: Session, product_ids: list[int]) -> dict[int, int]:
    if not product_ids:
        return {}
    L = models.LocationStock
    return dict(db.query(L.product_id, L.quantity).filter(L.product_id.in_(product_ids), L.location_id == GODOWN).all())


def unbatched(db: Session, product: models.Product, location_id: int) -> int:
    """Units at a location that belong to no batch there."""
    B = models.StockBatch
    in_batches = (db.query(func.coalesce(func.sum(B.remaining_quantity), 0))
                  .filter(B.product_id == product.id, B.location_id == location_id).scalar())
    return max(0, (quantity(db, product, location_id) or 0) - int(in_batches))


def godown_stock_status(qty: int, reorder_level: int | None) -> str:
    if qty <= 0:
        return "out"
    if reorder_level and qty <= reorder_level:
        return "low"
    return "ok"
