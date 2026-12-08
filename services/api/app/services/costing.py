"""Purchase cost of stock that leaves the shelf: ONE rule for sales, returns, damage and the stock valuation.

  a unit taken from a batch     costs that batch's unit_cost   (NULL = unknown)
  a unit that is in no batch    costs the product's cost_price (NULL = unknown)

The stock valuation (inventory_views.valuation) values what is left by the same rule, so the cost removed from the
ledger's Inventory account by a sale or a write-off is exactly the value the valuation loses. A cost is never guessed,
never replaced by the selling price and never treated as zero: if any unit's cost is unknown the result is None and
the caller shows "Missing cost" (sales: an uncosted line, P&L cost incomplete; damage: approval refused).

Sale lines: bill_items.cost_total is the exact cost of the line's units (a line can take units from batches with
different costs); unit_cost is the per-unit average for display. Lines sold before 0036 have only unit_cost (a snapshot
of products.cost_price) and are read as unit_cost x quantity, exactly as they were posted.
"""
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models

CENT = Decimal("0.01")
ZERO = Decimal("0")


def money(v) -> Decimal:
    return Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------------------------------------ reading a line

I = models.BillItem
# SQL: the cost of a sale line (NULL = unknown). New lines: cost_total; lines from before 0036: unit_cost x quantity.
LINE_COST = func.coalesce(I.cost_total, I.unit_cost * I.quantity)


def line_cost(item: models.BillItem) -> Decimal | None:
    if item.cost_total is not None:
        return money(item.cost_total)
    if item.unit_cost is not None:
        return money(item.unit_cost * item.quantity)
    return None


def returned_cost(item: models.BillItem, qty: int) -> Decimal | None:
    """Cost of `qty` returned units of a sale line: its share of the line's cost (exact when the line had one cost)."""
    c = line_cost(item)
    if c is None or not item.quantity:
        return None
    return money(c * qty / item.quantity)


def returned_cost_sql(qty_col):
    """SQL twin of returned_cost (Postgres round() on numeric rounds half away from zero, like ROUND_HALF_UP here)."""
    return func.round(LINE_COST * qty_col / I.quantity, 2)


# ------------------------------------------------------------------------------------------- units of a movement

def pieces(db: Session, movement: models.StockMovement, units: int, product: models.Product) -> list[tuple[Decimal | None, int, int | None]]:
    """The units a movement removed, as (unit cost or None, units, batch_id or None): units in no batch first (stock.take
    uses them first), then each batch it took from. Call after the movement's allocations were added (flushes)."""
    db.flush()   # the session does not autoflush: allocations just added must be visible
    A, B = models.BatchAllocation, models.StockBatch
    rows = (db.query(A.batch_id, func.sum(A.quantity), B.unit_cost).join(B, B.id == A.batch_id)
            .filter(A.movement_id == movement.id).group_by(A.batch_id, B.unit_cost, B.expires_on).order_by(B.expires_on.asc().nullslast(), A.batch_id).all())
    out, in_batches = [], 0
    for bid, qty, cost in rows:
        n = -int(qty)
        if n > 0:
            out.append((money(cost) if cost is not None else None, n, bid))
            in_batches += n
    loose = units - in_batches
    if loose > 0:
        out.insert(0, (money(product.cost_price) if product.cost_price is not None else None, loose, None))
    return out


def total(parts) -> Decimal | None:
    if any(c is None for c, _, _ in parts):
        return None
    return money(sum((c * n for c, n, _ in parts), ZERO))


def assign_sale_costs(db: Session, movement: models.StockMovement, items: list[models.BillItem], product: models.Product) -> None:
    """Give each line of one product on a bill the cost of the units it took (one sale movement per product per bill).
    A line with a scanned batch takes that batch's units; the other lines share the rest in shelf order."""
    qty = sum(i.quantity for i in items)
    pool = [[c, n, bid] for c, n, bid in pieces(db, movement, qty, product)]

    def take(n: int, batch_id: int | None) -> list[tuple[Decimal | None, int, int | None]]:
        got = []
        for piece in pool:
            if n <= 0:
                break
            if piece[1] <= 0 or (batch_id is not None and piece[2] != batch_id):
                continue
            k = min(n, piece[1])
            piece[1] -= k
            n -= k
            got.append((piece[0], k, piece[2]))
        if n > 0:   # not found in the allocations (should not happen): unknown rather than guessed
            got.append((None, n, None))
        return got

    for item in sorted(items, key=lambda i: (i.batch_id is None, i.id or 0)):   # scanned batches first
        cost = total(take(item.quantity, item.batch_id))
        item.cost_total = cost
        item.unit_cost = money(cost / item.quantity) if cost is not None and item.quantity else None


def sold_from(db: Session, batch_ids: list[int]) -> list[models.BillItem]:
    """Paid sale lines whose sale movement took units from any of these batches (for catching up costs)."""
    A, M, B = models.BatchAllocation, models.StockMovement, models.Bill
    bill_products = (db.query(M.bill_id, M.product_id).join(A, A.movement_id == M.id)
                     .filter(A.batch_id.in_(batch_ids or [-1]), M.movement_type == "sale").distinct().all())
    out = []
    for bid, pid in bill_products:
        out += (db.query(I).join(B, B.id == I.bill_id)
                .filter(I.bill_id == bid, I.product_id == pid, B.payment_status == "paid").order_by(I.id).all())
    return out


def sale_movement(db: Session, item: models.BillItem) -> models.StockMovement | None:
    M = models.StockMovement
    return db.query(M).filter(M.bill_id == item.bill_id, M.product_id == item.product_id, M.movement_type == "sale").first()


# ------------------------------------------------------------------------------- a batch cost recorded later

def catch_up_sales(db: Session, batch_ids: list[int], actor_id: int | None) -> list[str]:
    """A batch's purchase cost was recorded or corrected (batches.set_cost, which posts the delivery's value to Inventory).
    Sale lines that took units from these batches are re-costed by the same rule, and the ledger is brought into line
    with a new, labelled entry dated today; posted entries are never changed:
      line cost was unknown        -> its full cost of goods sold (and the restock of its refunded resellable units);
      line cost known but different -> the difference.
    Lines whose bill is not in the ledger yet (older records) only get their cost: posting history uses it later.
    A line that still has another batch without a cost stays unknown. Returns the journal references posted."""
    from app.services import finance, ledger, postings
    E, R = models.JournalEntry, models.ReturnRequest
    today, posted = finance.today_ist(), []
    by_movement: dict[int, tuple[models.StockMovement, list[models.BillItem]]] = {}
    for item in sold_from(db, batch_ids):
        mv = sale_movement(db, item)
        if mv is not None:
            by_movement.setdefault(mv.id, (mv, []))[1].append(item)
    for mv, items in by_movement.values():
        before = {i.id: line_cost(i) for i in items}
        trial = [(i, i.cost_total, i.unit_cost) for i in items]
        assign_sale_costs(db, mv, items, db.get(models.Product, mv.product_id))
        in_ledger = db.query(E.id).filter(E.source_type == "bill", E.source_id == mv.bill_id).first() is not None
        num = postings.bill_number(mv.bill_id)
        for item, cost_total, unit_cost in trial:
            new, old = line_cost(item), before[item.id]
            if new is None:   # still unknown (another batch has no cost): keep what was recorded
                item.cost_total, item.unit_cost = cost_total, unit_cost
                continue
            if not in_ledger or new == old:
                continue
            diff = new - (old or ZERO)
            n = db.query(E.id).filter(E.source_key.like(f"bill_item:{item.id}:cost:%")).count() + 1
            label = "purchase cost recorded after the sale" if old is None else f"purchase cost corrected, was ₹{old}"
            e = ledger.post(db, entry_date=today, source_type="bill", source_id=mv.bill_id,
                            description=f"Cost of goods sold, {num}: {item.product_name} × {item.quantity} ({label})",
                            lines=[("cogs", max(diff, ZERO), max(-diff, ZERO)), ("inventory", max(-diff, ZERO), max(diff, ZERO))],
                            source_key=f"bill_item:{item.id}:cost:{n}", actor_id=actor_id)
            if e is not None:
                posted.append(f"JE-{e.id:06d}")
            # refunded resellable units of this line went back into stock at the line's cost: same catch-up
            for r in db.query(R).filter(R.bill_item_id == item.id, R.status == "completed", R.refunded_at.isnot(None),
                                        R.item_condition.in_(models.RESTOCKABLE_CONDITIONS)):
                if db.query(E.id).filter(E.source_key == f"refund:{r.id}:paid").first() is None:
                    continue
                was = returned_cost_from(old, item, r.quantity)
                back = returned_cost(item, r.quantity) - (was or ZERO)
                if back == 0:
                    continue
                k = db.query(E.id).filter(E.source_key.like(f"refund:{r.id}:restock%")).count() + 1
                e = ledger.post(db, entry_date=today, source_type="refund", source_id=r.id,
                                description=f"RR-{r.id:06d}: returned units back in stock ({label})",
                                lines=[("inventory", max(back, ZERO), max(-back, ZERO)), ("cogs", max(-back, ZERO), max(back, ZERO))],
                                source_key=f"refund:{r.id}:restock:{k}", actor_id=actor_id)
                if e is not None:
                    posted.append(f"JE-{e.id:06d}")
    return posted


def returned_cost_from(cost: Decimal | None, item: models.BillItem, qty: int) -> Decimal | None:
    return None if cost is None or not item.quantity else money(cost * qty / item.quantity)


def products_without_cost(db: Session, start=None, end=None) -> list[tuple[int, str]]:
    """Products that make profit figures incomplete:
      * active products holding stock (Store or Godown) of which some units have no purchase cost - by the same rule as
        the valuation (a batch without a cost, or units in no batch while the product has no cost);
      * products sold in [start, end] (IST dates, when given) on a line whose cost is unknown."""
    from app.services import finance, inventory_views
    ids = set()
    for loc in (models.STORE_ID, models.GODOWN_ID):
        ids |= {pid for pid, v in inventory_views.valuation(db, loc).items() if v["units_without_cost"]}
    P, B = models.Product, models.Bill
    if start is not None and end is not None:
        lo, hi = finance.bounds(start, end)
        ids |= {pid for (pid,) in db.query(I.product_id).join(B, B.id == I.bill_id)
                .filter(B.created_at >= lo, B.created_at < hi, finance.PAID, LINE_COST.is_(None), I.product_id.isnot(None)).distinct()}
    active = db.query(P.id, P.name).filter(P.id.in_(ids or {-1}), P.is_active.is_(True)).order_by(P.name).all()
    return active
