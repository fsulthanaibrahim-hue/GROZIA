"""Damage & Loss: stock damaged after it was accepted into the shop, its cost, and what is recovered from vendors.

One place computes every damage figure (the Damage & Loss page, its totals, the vendor account and the ledger all use
these functions), with these rules:

  damage cost value     = damaged quantity x the purchase cost per unit of the units actually removed
                          (the batch's own cost; units that are in no batch use the product's purchase cost)
  potential sales value = damaged quantity x the selling price when reported (shown for information, never a cost)
  confirmed recovery    = replacement units received x the damaged units' cost  +  compensation actually received
  net loss              = damage cost value - confirmed recovery
Pending (expected) recovery is shown separately and is never counted as received. Money is rounded to 2 places (INR).

Workflow (unchanged roles): a Store Manager or the Owner reports (stock is not touched); only the Owner approves.
Approval removes the units from the chosen location and batch once (one stock movement, keyed by the report) and posts
  Dr Inventory Write-offs / Cr Inventory   at the cost of the units removed.
A report whose cost is missing cannot be approved until an authorised user records the verified cost (batch: Record cost;
units in no batch: the product's purchase cost). Nothing is ever valued at the selling price or at zero.
Recovery (vendor replacement / compensation) is recorded only when it is actually received:
  replacement goods  -> a new batch at the damaged units' cost:  Dr Inventory / Cr Inventory Write-offs
  money received     -> Dr Cash / Bank / Cr Inventory Write-offs;  a supplier credit note -> Dr Supplier Payables
so the Inventory Write-offs account (Profit & Loss, cost of sales) always equals the net loss.
If a batch's cost is recorded or corrected after its damaged units were approved, the difference is posted then
(catch_up_cost), as a new, labelled entry: posted entries are never edited."""
import uuid
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.schemas.inventory import StockEntryIn
from app.services import finance, ledger, locations
from app.services.audit import record
from app.services.notifications import notify, staff_with

DR, REC, B, A = models.DamageReport, models.DamageRecovery, models.StockBatch, models.BatchAllocation
ZERO = Decimal("0.00")
REASON_LABEL = {"accidental_breakage": "Broken (accidental breakage)", "spoiled": "Spoiled", "storage_damage": "Storage damage",
                "handling_damage": "Handling damage", "leakage": "Leakage", "expired": "Expired", "other": "Other internal loss"}
RECOVERY_LABEL = {"own_loss": "Own business loss", "vendor_replacement": "Vendor replacement", "vendor_compensation": "Vendor compensation"}
RECOVERY_STATUS_LABEL = {"own_loss": "Own business loss", "awaiting_approval": "Awaiting approval", "pending": "Recovery pending",
                         "partly_recovered": "Partly recovered", "recovered": "Recovered", "not_applicable": "—"}
METHOD_LABEL = {"cash": "Cash", "bank": "Bank transfer", "upi": "UPI", "credit_note": "Supplier credit note"}
METHOD_ACCOUNT = {"cash": "cash", "bank": "bank", "upi": "bank", "credit_note": "payables"}  # UPI from a vendor lands in the bank


def money(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ref(did: int) -> str:
    return f"DMG-{did:05d}"


def uid_of(db: Session, user: dict) -> int:
    return db.query(models.User.id).filter(models.User.email == user["sub"]).scalar()


# ------------------------------------------------------------------------------------------------ stock and cost

def _open_batches(db: Session, product_id: int, loc: int) -> list[models.StockBatch]:
    return (db.query(B).filter(B.product_id == product_id, B.location_id == loc, B.remaining_quantity > 0)
            .order_by(B.expires_on.asc().nullslast(), B.received_on, B.id).all())


def _pending(db: Session, product_id: int, loc: int, batch_id=...) -> int:
    """Units already reported and waiting for the Owner (they are reserved: a second report cannot claim them).
    batch_id=... : the whole location; None: units reported without a batch; an id: that batch."""
    q = db.query(func.coalesce(func.sum(DR.quantity), 0)).filter(DR.product_id == product_id, DR.location_id == loc, DR.status == "pending")
    if batch_id is not ...:
        q = q.filter(DR.batch_id.is_(None) if batch_id is None else DR.batch_id == batch_id)
    return int(q.scalar())


def line_cost(p: models.Product, b: models.StockBatch | None) -> tuple[Decimal | None, str]:
    """The purchase cost per unit for damaged units, and where it comes from. Never the selling price, never zero
    for want of a cost: None means the cost is missing and must be recorded from a verified source first."""
    if b is not None:
        return (money(b.unit_cost) if b.unit_cost is not None else None), "batch"
    return (money(p.cost_price) if p.cost_price is not None else None), "product"


def product_info(db: Session, pid: int) -> dict:
    """Everything the damage form shows for a product, from the database: identity, unit, selling price, purchase cost,
    GST, quantity and reserved (pending) units per location, units in no batch, and each open batch with its cost."""
    p = db.get(models.Product, pid)
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    today = finance.today_ist()
    out = {"id": p.id, "name": p.name, "barcode": p.barcode, "category": p.category, "unit": p.unit, "image_url": p.image_url,
           "selling_price": float(money(p.price)), "purchase_cost": float(money(p.cost_price)) if p.cost_price is not None else None,
           "gst_rate": float(p.gst_rate) if p.gst_rate is not None else None, "is_active": p.is_active, "locations": {}}
    for code, loc in locations.CODE_TO_ID.items():
        have = locations.quantity(db, p, loc)
        bl = _open_batches(db, p.id, loc)
        pend_batch = dict(db.query(DR.batch_id, func.sum(DR.quantity)).filter(DR.product_id == p.id, DR.location_id == loc,
                                                                            DR.status == "pending", DR.batch_id.isnot(None))
                          .group_by(DR.batch_id).all())
        unbatched = max(0, (have or 0) - sum(b.remaining_quantity for b in bl))
        pend_loose = _pending(db, p.id, loc, None)
        cost, _ = line_cost(p, None)
        out["locations"][code] = {
            "counted": have is not None, "quantity": have, "pending_damage": _pending(db, p.id, loc),
            "unbatched": {"quantity": unbatched, "pending": pend_loose, "available": max(0, unbatched - pend_loose),
                          "unit_cost": float(cost) if cost is not None else None, "cost_source": "product purchase cost"},
            "batches": [{"id": b.id, "batch_number": b.batch_number, "remaining_quantity": b.remaining_quantity,
                         "pending": int(pend_batch.get(b.id, 0)), "available": max(0, b.remaining_quantity - int(pend_batch.get(b.id, 0))),
                         "expires_on": b.expires_on.isoformat() if b.expires_on else None, "expired": bool(b.expires_on and b.expires_on < today),
                         "received_on": b.received_on.isoformat(), "vendor_id": b.vendor_id,
                         "unit_cost": float(b.unit_cost) if b.unit_cost is not None else None} for b in bl]}
    return out


# ------------------------------------------------------------------------------------------------------- report

def _check_line(db: Session, p: models.Product, line, taken: dict) -> tuple[int, models.StockBatch | None]:
    """Validate one damaged line against the stock that is not already reserved by pending reports or by earlier lines
    of the same submission (taken). Returns the location id and the batch."""
    loc = locations.CODE_TO_ID[line.location]
    where = locations.name(loc)
    have = locations.quantity(db, p, loc)
    if have is None:
        raise HTTPException(status_code=409, detail=f"{p.name}'s {where} stock was never counted: count it before reporting damage")
    bl = _open_batches(db, p.id, loc)
    b = None
    if line.batch_id is not None:
        b = db.query(B).filter(B.id == line.batch_id).with_for_update().first()
        if b is None or b.product_id != p.id:
            raise HTTPException(status_code=422, detail=f"That batch does not belong to {p.name}")
        if b.location_id != loc:
            raise HTTPException(status_code=422, detail=f"Batch {b.batch_number} is in the {locations.name(b.location_id)}, not the {where}")
        free = b.remaining_quantity - _pending(db, p.id, loc, b.id) - taken[("batch", b.id)]
        if line.quantity > free:
            raise HTTPException(status_code=409, detail=f"{p.name} batch {b.batch_number} has only {max(free, 0)} unit(s) available to report"
                                                        + (" (others are already reported and waiting)" if free < b.remaining_quantity else ""))
        taken[("batch", b.id)] += line.quantity
    else:
        loose = max(0, have - sum(x.remaining_quantity for x in bl))
        free = loose - _pending(db, p.id, loc, None) - taken[("loose", p.id, loc)]
        if line.quantity > free:
            if bl:
                raise HTTPException(status_code=422, detail=f"Choose the batch the damaged {p.name} came from: the {where} holds it in "
                                                            f"batch(es) {', '.join(x.batch_number for x in bl)}, each with its own cost")
            raise HTTPException(status_code=409, detail=f"Only {max(free, 0)} unit(s) of {p.name} are available in the {where}")
        taken[("loose", p.id, loc)] += line.quantity
    free = have - _pending(db, p.id, loc) - taken[("loc", p.id, loc)]
    if line.quantity > free:
        raise HTTPException(status_code=409, detail=f"Only {max(free, 0)} unit(s) of {p.name} are available in the {where}")
    taken[("loc", p.id, loc)] += line.quantity
    return loc, b


def _check_recovery(db: Session, line) -> None:
    if line.recovery_type == "own_loss":
        if line.vendor_id is not None or line.expected_quantity is not None or line.expected_amount is not None:
            raise HTTPException(status_code=422, detail="An own business loss has no vendor or expected recovery")
        return
    v = db.get(models.Vendor, line.vendor_id) if line.vendor_id is not None else None
    if v is None:
        raise HTTPException(status_code=422, detail="Choose the vendor responsible for the replacement or compensation")
    if not v.is_active:
        raise HTTPException(status_code=422, detail=f"{v.company_name} is inactive")
    if line.recovery_type == "vendor_replacement":
        if line.expected_amount is not None:
            raise HTTPException(status_code=422, detail="A replacement is expected in units, not money")
        if line.expected_quantity is not None and line.expected_quantity > line.quantity:
            raise HTTPException(status_code=422, detail="The vendor cannot be expected to replace more units than were damaged")
    elif line.expected_quantity is not None:
        raise HTTPException(status_code=422, detail="Compensation is expected as an amount, not units")


def report(db: Session, user: dict, lines: list, request_id: uuid.UUID | None) -> tuple[list[models.DamageReport], bool]:
    """Save one submission (one or more damaged products), all or nothing. The same client_request_id is saved once:
    a repeated submission returns the reports already saved (created=False) and changes nothing."""
    if user.get("role") not in ("Owner", "Store Manager"):
        raise HTTPException(status_code=403, detail="Only a Store Manager or the Owner can report damaged stock")
    if request_id is not None:
        done = db.query(DR).filter(DR.client_request_id == request_id).order_by(DR.line_no).all()
        if done:
            return done, False
    # lock the products in a fixed order (two submissions for the same products cannot deadlock or both pass the check)
    ids = sorted({ln.product_id for ln in lines})
    products = {p.id: p for p in db.query(models.Product).filter(models.Product.id.in_(ids)).order_by(models.Product.id).with_for_update()}
    taken: dict = defaultdict(int)
    uid, now, out = uid_of(db, user), models.utcnow(), []
    for i, ln in enumerate(lines):
        p = products.get(ln.product_id)
        if p is None:
            raise HTTPException(status_code=404, detail=f"Product {ln.product_id} not found")
        loc, b = _check_line(db, p, ln, taken)
        _check_recovery(db, ln)
        cost, _ = line_cost(p, b)
        expected_qty = ln.expected_quantity or (ln.quantity if ln.recovery_type == "vendor_replacement" else None)
        r = DR(product_id=p.id, batch_id=b.id if b else None, location_id=loc, quantity=ln.quantity, unit_cost=cost,
               unit_price=money(p.price), reason=ln.reason, description=ln.description, status="pending", reported_by=uid,
               reported_at=now, recovery_type=ln.recovery_type, vendor_id=ln.vendor_id if ln.recovery_type != "own_loss" else None,
               expected_quantity=expected_qty, expected_amount=money(ln.expected_amount) if ln.expected_amount is not None else None,
               client_request_id=request_id, line_no=i if request_id is not None else None)
        db.add(r)
        db.flush()
        record(db, user["sub"], "DAMAGE_REPORT", module="inventory", entity_type="damage_report", entity_id=r.id,
               details=f"{ref(r.id)} {p.name} × {r.quantity} ({locations.name(loc)}{f', batch {b.batch_number}' if b else ''}): "
                       f"{REASON_LABEL[r.reason]}; {RECOVERY_LABEL[r.recovery_type]}",
               new={"quantity": r.quantity, "reason": r.reason, "batch_id": r.batch_id, "location_id": loc,
                    "unit_cost": None if cost is None else str(cost), "unit_price": str(r.unit_price), "recovery_type": r.recovery_type,
                    "vendor_id": r.vendor_id})
        out.append((r, p, loc))
    owners = [u for (u,) in db.query(models.User.id).filter(models.User.role == "Owner", models.User.is_active.is_(True))]
    refs = ", ".join(ref(r.id) for r, _, _ in out)
    what = "; ".join(f"{p.name} × {r.quantity} ({locations.name(loc)})" for r, p, loc in out)
    missing = sum(1 for r, _, _ in out if r.unit_cost is None)
    notify(db, [u for u in owners if u != uid], kind="damage_report", link="/damage", priority="high",
           title=f"Damaged stock {refs} needs your approval",
           body=(what + (f". {missing} line(s) have no purchase cost recorded yet." if missing else ""))[:500])
    return [r for r, _, _ in out], True


# ------------------------------------------------------------------------------------------------------ approve

def _removed_value(db: Session, r: models.DamageReport, p: models.Product) -> tuple[Decimal | None, list[str]]:
    """The cost of the units the approval actually removed: each batch taken at its own cost, units from no batch at the
    product's purchase cost. Returns (None, what is missing) if any part has no recorded cost."""
    db.flush()   # the session does not autoflush: the allocations the approval just added must be visible to this query
    rows = db.query(A.quantity, B).join(B, B.id == A.batch_id).filter(A.movement_id == r.movement_id).all()
    total, missing, in_batches = ZERO, [], 0
    for qty, b in rows:
        n = -int(qty)
        in_batches += n
        if b.unit_cost is None:
            missing.append(f"batch {b.batch_number}")
        else:
            total += money(b.unit_cost) * n
    loose = r.quantity - in_batches
    if loose > 0:
        if p.cost_price is None:
            missing.append(f"{loose} unit(s) in no batch (the product's purchase cost)")
        else:
            total += money(p.cost_price) * loose
    return (None, missing) if missing else (money(total), [])


def _write_off(db: Session, r: models.DamageReport, p: models.Product, value: Decimal, actor_id: int | None, *, key: str,
               when: date | None = None, label: str = "") -> models.JournalEntry | None:
    """Dr Inventory Write-offs / Cr Inventory (or the reverse for a negative difference). Once per key."""
    if value == 0:
        return None
    up = value > 0
    v = abs(value)
    return ledger.post(db, entry_date=when or finance.today_ist(), source_type="damage", source_id=r.id, source_key=key, actor_id=actor_id,
                       description=f"Damaged stock {ref(r.id)}: {p.name} × {r.quantity}{label}",
                       lines=[("write_off", v if up else ZERO, ZERO if up else v, REASON_LABEL[r.reason]),
                              ("inventory", ZERO if up else v, v if up else ZERO, locations.name(r.location_id))])


def decide(db: Session, user: dict, rid: int, approve: bool, note: str | None) -> models.DamageReport:
    if user.get("role") != "Owner":
        raise HTTPException(status_code=403, detail="Only the Owner can approve or reject damaged-stock write-offs")
    r = db.query(DR).filter(DR.id == rid).with_for_update().first()
    if r is None:
        raise HTTPException(status_code=404, detail="Damage report not found")
    if r.status != "pending":
        raise HTTPException(status_code=409, detail=f"{ref(r.id)} was already {r.status}")
    uid = uid_of(db, user)
    p = db.query(models.Product).filter(models.Product.id == r.product_id).with_for_update().first()
    if approve:
        if r.batch_id is not None:   # fail early with a clear message (the full check is on the units actually removed)
            b = db.get(B, r.batch_id)
            if b.unit_cost is None:
                raise HTTPException(status_code=409, detail=f"Missing cost: batch {b.batch_number} of {p.name} has no purchase cost recorded. "
                                                            "Record its verified cost (Inventory → batch → Record cost), then approve.")
        # one stock-ledger entry, keyed by the report: it can never be applied twice
        key = uuid.uuid5(uuid.NAMESPACE_URL, f"grozia:damage:{r.id}")
        from app.services.stock import apply_entry
        apply_entry(db, p, StockEntryIn(kind="adjustment", quantity=-r.quantity, reason=f"Damaged ({ref(r.id)}): {REASON_LABEL[r.reason]}",
                                        location="store" if r.location_id == models.STORE_ID else "godown", batch_id=r.batch_id,
                                        client_request_id=key), user["sub"])
        mv = db.query(models.StockMovement).filter(models.StockMovement.client_request_id == key).one()
        r.movement_id = mv.id
        value, missing = _removed_value(db, r, p)
        if value is None:   # the whole approval is rolled back: no stock leaves without its cost
            raise HTTPException(status_code=409, detail=f"Missing cost: {', '.join(missing)} of {p.name} has no purchase cost recorded. "
                                                        "Record the verified cost first, then approve. Nothing was changed.")
        r.cost_value, r.unit_cost = value, money(value / r.quantity)
        _write_off(db, r, p, value, uid, key=f"damage:{r.id}:write_off")
    r.status, r.decided_by, r.decided_at, r.decision_note = ("approved" if approve else "rejected"), uid, models.utcnow(), note
    record(db, user["sub"], "DAMAGE_APPROVE" if approve else "DAMAGE_REJECT", module="inventory", entity_type="damage_report", entity_id=r.id,
           details=f"{ref(r.id)} {p.name} × {r.quantity}" + (f": ₹{r.cost_value} written off" if approve else ""),
           old={"status": "pending"}, new={"status": r.status, "cost_value": None if r.cost_value is None else str(r.cost_value)}, reason=note)
    notify(db, [r.reported_by] if r.reported_by != uid else [], kind="damage_report", link="/damage",
           title=f"Damaged stock {ref(r.id)} {'approved' if approve else 'rejected'}",
           body=f"{p.name} × {r.quantity}" + (f" removed from stock; ₹{r.cost_value} written off." if approve else f". Reason: {note}"))
    return r


def refresh_pending_costs(db: Session, *, batch_ids: list[int] | None = None, product_id: int | None = None) -> list[int]:
    """A purchase cost was recorded or corrected: pending (not yet decided) reports re-read their cost per unit from the
    same source used when they were reported (line_cost: the batch's cost, or the product's for units in no batch), so
    the Damage page no longer shows "Missing cost" and blocks the approval once a verified cost exists.
    batch_ids: reports of these batches (batches.set_cost). product_id: that product's reports with no batch (its purchase
    cost changed). Approved and rejected reports are never touched (approved ones are brought into line by catch_up_cost
    with a separate, labelled journal entry). Nothing is posted here: a pending report has no ledger entry yet; the
    write-off is valued again from the batches actually removed when it is approved. Returns the ids refreshed."""
    q = db.query(DR).filter(DR.status == "pending")
    if batch_ids is not None:
        q = q.filter(DR.batch_id.in_(batch_ids))
    elif product_id is not None:
        q = q.filter(DR.product_id == product_id, DR.batch_id.is_(None))
    else:
        return []
    done = []
    for r in q.with_for_update().all():
        p = db.get(models.Product, r.product_id)
        b = db.get(B, r.batch_id) if r.batch_id is not None else None
        cost, _ = line_cost(p, b)
        if cost != r.unit_cost:
            r.unit_cost = cost
            done.append(r.id)
    return done


def catch_up_cost(db: Session, batch_ids: list[int], old: Decimal | None, new: Decimal, actor_id: int | None) -> list[str]:
    """A batch's purchase cost was recorded or corrected (batches.set_cost). Approved damage that removed units of these
    batches is brought into line with a new, labelled entry today (the original entries are kept):
      no write-off yet (cost was missing when approved) -> the full write-off, now that every part has a cost;
      written off at the old cost                        -> the difference for the damaged units of these batches.
    Returns the journal references posted."""
    rows = (db.query(DR, func.sum(A.quantity)).join(A, A.movement_id == DR.movement_id)
            .filter(DR.status == "approved", A.batch_id.in_(batch_ids)).group_by(DR.id).all())
    posted = []
    for r, qty in rows:
        p = db.get(models.Product, r.product_id)
        n = db.query(models.JournalEntry.id).filter(models.JournalEntry.source_key.like(f"damage:{r.id}:cost:%")).count() + 1
        if r.cost_value is None:
            value, _ = _removed_value(db, r, p)
            if value is None:
                continue   # another batch of this report still has no cost: written off once all are known
            e = _write_off(db, r, p, value, actor_id, key=f"damage:{r.id}:write_off", label=" (purchase cost recorded after approval)")
            r.cost_value, r.unit_cost = value, money(value / r.quantity)
        else:
            if old is None:
                continue
            diff = money((money(new) - money(old)) * -int(qty))
            if diff == 0:
                continue
            e = _write_off(db, r, p, diff, actor_id, key=f"damage:{r.id}:cost:{n}", label=f" (batch cost corrected ₹{old} → ₹{new})")
            r.cost_value = money(r.cost_value + diff)
            r.unit_cost = money(r.cost_value / r.quantity)
        if e is not None:
            posted.append(f"JE-{e.id:06d}")
    return posted


# ----------------------------------------------------------------------------------------------------- recovery

def recovered(db: Session, ids: list[int]) -> dict[int, dict]:
    """Per report: replacement units and value received, compensation received (only what was actually recorded)."""
    out = defaultdict(lambda: {"replaced_quantity": 0, "replacement_value": ZERO, "compensation": ZERO})
    for did, kind, n, amt in (db.query(REC.damage_id, REC.kind, func.coalesce(func.sum(REC.quantity), 0), func.sum(REC.amount))
                              .filter(REC.damage_id.in_(ids or [-1])).group_by(REC.damage_id, REC.kind)):
        if kind == "replacement":
            out[did]["replaced_quantity"] += int(n)
            out[did]["replacement_value"] += money(amt)
        else:
            out[did]["compensation"] += money(amt)
    return out


def figures(r: models.DamageReport, got: dict) -> dict:
    """The money figures of one report (the same formulas everywhere)."""
    cost = money(r.cost_value) if r.cost_value is not None else (money(r.unit_cost * r.quantity) if r.unit_cost is not None else None)
    potential = money(r.unit_price * r.quantity) if r.unit_price is not None else None
    rec = money(got["replacement_value"] + got["compensation"])
    pending = None
    if r.status == "approved" and r.recovery_type == "vendor_replacement" and r.unit_cost is not None:
        pending = money(max((r.expected_quantity or r.quantity) - got["replaced_quantity"], 0) * money(r.unit_cost))
    elif r.status == "approved" and r.recovery_type == "vendor_compensation":
        pending = money(max(money(r.expected_amount) - got["compensation"], ZERO)) if r.expected_amount is not None else None
    if r.recovery_type == "own_loss":
        status = "own_loss"
    elif r.status == "pending":
        status = "awaiting_approval"
    elif r.status == "rejected":
        status = "not_applicable"
    elif rec == 0:
        status = "pending"
    elif (r.recovery_type == "vendor_replacement" and got["replaced_quantity"] >= (r.expected_quantity or r.quantity)) or \
         (r.recovery_type == "vendor_compensation" and r.expected_amount is not None and got["compensation"] >= money(r.expected_amount)) or \
         (cost is not None and rec >= cost):
        status = "recovered"
    else:
        status = "partly_recovered"
    written = r.status == "approved" and r.cost_value is not None
    return {"cost_value": float(cost) if cost is not None else None, "cost_missing": r.status != "rejected" and cost is None,
            "written_off": written, "potential_sales_value": float(potential) if potential is not None else None,
            "recovered": float(rec), "replaced_quantity": got["replaced_quantity"], "replacement_value": float(got["replacement_value"]),
            "compensation_received": float(got["compensation"]),
            "net_loss": float(money(r.cost_value) - rec) if written else None,
            "pending_recovery": float(pending) if pending is not None else None,
            "recovery_status": status, "recovery_status_label": RECOVERY_STATUS_LABEL[status]}


def record_recovery(db: Session, user: dict, rid: int, body) -> tuple[models.DamageRecovery, bool]:
    """Record a recovery that was actually received. Replacement goods (Owner / Store Manager) come into stock as a new
    batch at the damaged units' cost; money or a credit note (Owner / Accountant) is posted to the account it went to.
    The total recovered can never exceed the cost written off. A repeated client_request_id changes nothing."""
    if body.client_request_id is not None:
        done = db.query(REC).filter(REC.client_request_id == body.client_request_id).first()
        if done is not None:
            return done, False
    allowed = ("Owner", "Store Manager") if body.kind == "replacement" else ("Owner", "Accountant")
    if user.get("role") not in allowed:
        raise HTTPException(status_code=403, detail="Replacement goods are received by a Store Manager or the Owner"
                                                    if body.kind == "replacement" else "Compensation is recorded by the Accountant or the Owner")
    r = db.query(DR).filter(DR.id == rid).with_for_update().first()
    if r is None:
        raise HTTPException(status_code=404, detail="Damage report not found")
    if r.recovery_type == "own_loss":
        raise HTTPException(status_code=409, detail=f"{ref(r.id)} is recorded as an own business loss: there is no vendor recovery")
    if r.status != "approved":
        raise HTTPException(status_code=409, detail=f"{ref(r.id)} is {r.status}: recovery is recorded after the Owner approves the write-off")
    if r.cost_value is None:
        raise HTTPException(status_code=409, detail=f"Missing cost: {ref(r.id)} has no purchase cost written off yet, so a recovery cannot be valued")
    on = body.received_on or finance.today_ist()
    if on > finance.today_ist():
        raise HTTPException(status_code=422, detail="The date received cannot be in the future")
    if on < r.decided_at.astimezone(finance.IST).date():
        raise HTTPException(status_code=422, detail="The date received cannot be before the write-off was approved")
    got = recovered(db, [r.id])[r.id]
    so_far = money(got["replacement_value"] + got["compensation"])
    p = db.query(models.Product).filter(models.Product.id == r.product_id).with_for_update().first()
    v = db.get(models.Vendor, r.vendor_id)
    uid = uid_of(db, user)
    unit = money(r.unit_cost)
    if body.kind == "replacement":
        if body.quantity is None:
            raise HTTPException(status_code=422, detail="Enter the number of replacement units received")
        if body.amount is not None or body.method is not None:
            raise HTTPException(status_code=422, detail="Replacement goods are recorded in units; their value is the damaged units' cost")
        left = r.quantity - got["replaced_quantity"]
        if body.quantity > left:
            raise HTTPException(status_code=409, detail=f"Only {left} damaged unit(s) of {ref(r.id)} are left to replace")
        amount = money(unit * body.quantity)
    else:
        if body.amount is None or body.method is None:
            raise HTTPException(status_code=422, detail="Enter the amount received and how it was received")
        if body.quantity is not None or body.batch_number or body.expires_on:
            raise HTTPException(status_code=422, detail="Compensation is money: units and batch details are for replacement goods")
        amount = money(body.amount)
    if so_far + amount > money(r.cost_value):
        raise HTTPException(status_code=409, detail=f"Recovery cannot exceed the loss: ₹{r.cost_value} was written off and "
                                                    f"₹{so_far} is already recovered (at most ₹{money(r.cost_value) - so_far} more)")
    rec = REC(damage_id=r.id, kind=body.kind, quantity=body.quantity if body.kind == "replacement" else None, amount=amount,
              method=body.method if body.kind == "compensation" else None, reference=body.reference, note=body.note, received_on=on,
              recorded_by=uid, recorded_at=models.utcnow(), client_request_id=body.client_request_id)
    if body.kind == "replacement":
        from app.services.stock import apply_entry
        _, batch = apply_entry(db, p, StockEntryIn(kind="received", quantity=body.quantity, location=body.location, vendor_id=v.id,
                                                   unit_cost=unit, batch_number=body.batch_number, expires_on=body.expires_on,
                                                   manufactured_on=body.manufactured_on, reference=ref(r.id),
                                                   supplier_reference=(body.reference or f"Replacement for {ref(r.id)}")[:80],
                                                   reason=f"Vendor replacement for {ref(r.id)}"), user["sub"], post_receipt=False)
        rec.batch_id, rec.movement_id = batch.id, batch.movement_id
        lines = [("inventory", amount, ZERO, f"Batch {batch.batch_number}"), ("write_off", ZERO, amount, f"Replaced by {v.company_name}")]
        what = f"{body.quantity} replacement unit(s) of {p.name} into the {locations.name(batch.location_id)} (batch {batch.batch_number})"
    else:
        lines = [(METHOD_ACCOUNT[body.method], amount, ZERO, METHOD_LABEL[body.method] + (f" {body.reference}" if body.reference else "")),
                 ("write_off", ZERO, amount, f"Compensation from {v.company_name}")]
        what = f"₹{amount} compensation by {METHOD_LABEL[body.method].lower()}"
    db.add(rec)
    db.flush()
    e = ledger.post(db, entry_date=on, source_type="damage_recovery", source_id=rec.id, source_key=f"damage_recovery:{rec.id}",
                    actor_id=uid, description=f"Recovery for damaged stock {ref(r.id)} from {v.company_name}: {what}", lines=lines)
    record(db, user["sub"], "DAMAGE_RECOVERY", module="inventory", entity_type="damage_report", entity_id=r.id,
           details=f"{ref(r.id)}: {what}" + (f"; ledger JE-{e.id:06d}" if e is not None else ""),
           new={"kind": rec.kind, "quantity": rec.quantity, "amount": str(amount), "method": rec.method, "received_on": on.isoformat(),
                "batch_id": rec.batch_id})
    told = set(staff_with(db, ("Owner", "Accountant"), "accounts")) | {r.reported_by}
    notify(db, told - {uid}, kind="damage_report", link="/damage", title=f"Recovery received for {ref(r.id)}",
           body=f"{v.company_name}: {what}.")
    return rec, True


def serialize_recovery(db: Session, x: models.DamageRecovery, names: dict | None = None) -> dict:
    names = names or {}
    b = db.get(B, x.batch_id) if x.batch_id else None
    return {"id": x.id, "kind": x.kind, "quantity": x.quantity, "amount": float(x.amount), "method": x.method,
            "method_label": METHOD_LABEL.get(x.method) if x.method else None, "reference": x.reference, "note": x.note,
            "received_on": x.received_on.isoformat(), "batch": {"id": b.id, "batch_number": b.batch_number, "location": locations.name(b.location_id)} if b else None,
            "recorded_by": names.get(x.recorded_by), "recorded_at": x.recorded_at.isoformat()}


# ------------------------------------------------------------------------------------------------------- reading

def serialize(db: Session, r: models.DamageReport, got: dict | None = None, recoveries: bool = False) -> dict:
    p = db.get(models.Product, r.product_id)
    b = db.get(B, r.batch_id) if r.batch_id else None
    v = db.get(models.Vendor, r.vendor_id) if r.vendor_id else None
    got = got if got is not None else recovered(db, [r.id])[r.id]
    recs = db.query(REC).filter(REC.damage_id == r.id).order_by(REC.received_on, REC.id).all() if recoveries else []
    ids = [x for x in (r.reported_by, r.decided_by, *[x.recorded_by for x in recs]) if x]
    names = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_(ids)).all())
    cost_source = "batch" if b is not None else "product"
    out = {"id": r.id, "ref": ref(r.id),
           "product": {"id": p.id, "name": p.name, "unit": p.unit, "image_url": p.image_url, "barcode": p.barcode, "category": p.category},
           "batch": {"id": b.id, "batch_number": b.batch_number, "expires_on": b.expires_on.isoformat() if b.expires_on else None} if b else None,
           "location": locations.name(r.location_id), "location_code": "store" if r.location_id == models.STORE_ID else "godown",
           "quantity": r.quantity, "unit_cost": float(r.unit_cost) if r.unit_cost is not None else None, "cost_source": cost_source,
           "unit_price": float(r.unit_price) if r.unit_price is not None else None,
           "reason": r.reason, "reason_label": REASON_LABEL[r.reason], "description": r.description, "status": r.status,
           "recovery_type": r.recovery_type, "recovery_type_label": RECOVERY_LABEL[r.recovery_type],
           "vendor": {"id": v.id, "company_name": v.company_name} if v else None,
           "expected_quantity": r.expected_quantity, "expected_amount": float(r.expected_amount) if r.expected_amount is not None else None,
           "reported_by": names.get(r.reported_by), "reported_at": r.reported_at.isoformat(),
           "decided_by": names.get(r.decided_by), "decided_at": r.decided_at.isoformat() if r.decided_at else None,
           "decision_note": r.decision_note, **figures(r, got)}
    out["loss_value"] = out["cost_value"]   # the name older screens used
    if recoveries:
        out["recoveries"] = [serialize_recovery(db, x, names) for x in recs]
    return out


def serialize_many(db: Session, rows: list[models.DamageReport]) -> list[dict]:
    got = recovered(db, [r.id for r in rows])
    return [serialize(db, r, got[r.id]) for r in rows]


def ledger_net_loss(db: Session, since: date | None = None) -> Decimal:
    """Inventory Write-offs posted for damage (write-offs, cost catch-ups, recoveries): must equal the net loss."""
    E, L = models.JournalEntry, models.JournalLine
    acc = ledger.account(db, "write_off")
    q = (db.query(func.coalesce(func.sum(L.debit), 0) - func.coalesce(func.sum(L.credit), 0)).join(E, E.id == L.entry_id)
         .filter(L.account_id == acc.id, E.source_type.in_(("damage", "damage_recovery"))))
    if since is not None:
        q = q.filter(E.entry_date >= since)
    return money(q.scalar())


def totals(db: Session) -> dict:
    """Totals for the Damage & Loss page, from the same per-report figures (approved reports only count as loss)."""
    t = finance.today_ist()
    first = t.replace(day=1)
    start = finance.day_start(first)
    approved = db.query(DR).filter(DR.status == "approved").all()
    got = recovered(db, [r.id for r in approved])
    cost = sum((money(r.cost_value) for r in approved if r.cost_value is not None), ZERO)
    month_cost = sum((money(r.cost_value) for r in approved if r.cost_value is not None and r.decided_at >= start), ZERO)
    rec = sum((got[r.id]["replacement_value"] + got[r.id]["compensation"] for r in approved), ZERO)
    month_rec = money(db.query(func.coalesce(func.sum(REC.amount), 0)).filter(REC.received_on >= first).scalar())
    potential = sum((money(r.unit_price * r.quantity) for r in approved if r.unit_price is not None), ZERO)
    pending_rec, pending_unknown = ZERO, 0
    for r in approved:
        f = figures(r, got[r.id])
        if r.recovery_type != "own_loss":
            if f["pending_recovery"] is None:
                pending_unknown += 1 if f["recovery_status"] != "recovered" else 0
            else:
                pending_rec += money(f["pending_recovery"])
    counts = defaultdict(int, {s: n for s, n in db.query(DR.status, func.count(DR.id)).group_by(DR.status)})
    missing = db.query(func.count(DR.id)).filter(DR.status == "approved", DR.cost_value.is_(None)).scalar()
    missing_pending = db.query(func.count(DR.id)).filter(DR.status == "pending", DR.unit_cost.is_(None)).scalar()
    on_ledger = ledger_net_loss(db)
    net = money(cost - rec)
    return {"damage_cost_total": float(cost), "confirmed_recovery_total": float(money(rec)), "net_loss_total": float(net),
            "pending_recovery_total": float(pending_rec), "pending_recovery_unknown": pending_unknown,
            "potential_sales_value_total": float(potential),
            "damage_cost_this_month": float(month_cost), "recovery_this_month": float(month_rec),
            "net_loss_this_month": float(money(month_cost - month_rec)),
            "approved_missing_cost": int(missing), "pending_missing_cost": int(missing_pending),
            "ledger_net_loss": float(on_ledger), "ledger_matches": on_ledger == net,
            # the names older screens used
            "approved_loss_total": float(net), "approved_loss_this_month": float(money(month_cost - month_rec)),
            "pending": counts["pending"], "approved": counts["approved"], "rejected": counts["rejected"]}


def vendor_credit_notes(db: Session, vendor_id: int) -> list[models.DamageRecovery]:
    """Supplier credit notes received as damage compensation: they reduce what the shop owes this vendor."""
    return (db.query(REC).join(DR, DR.id == REC.damage_id)
            .filter(DR.vendor_id == vendor_id, REC.kind == "compensation", REC.method == "credit_note").all())


def vendor_claims(db: Session, vendor_id: int) -> dict:
    """The vendor's damage claims: expected, received and still pending (for the vendor profile)."""
    rows = db.query(DR).filter(DR.vendor_id == vendor_id, DR.status != "rejected").order_by(DR.reported_at.desc()).all()
    items = serialize_many(db, rows)
    return {"items": items, "recovered": float(sum((money(i["recovered"]) for i in items), ZERO)),
            "pending_recovery": float(sum((money(i["pending_recovery"]) for i in items if i["pending_recovery"] is not None), ZERO)),
            "open_claims": sum(1 for i in items if i["recovery_status"] in ("awaiting_approval", "pending", "partly_recovered"))}

