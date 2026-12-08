"""Stock audit: a physical count of one location (Store or Godown), applied in one transaction.

Each counted product becomes an ordinary stock count entry (app.services.stock.apply_entry, the same service as Record
stock), so the ledger keeps the previous quantity, the counted quantity and the difference, with who and when; batches
follow the count (units missing from the shelf come out of the earliest batches first). Products whose count matches
are recorded as checked, without a ledger entry. All entries of one audit share the reference AUD-<id>, so the audit
can be listed as a whole. The same client_request_id twice does nothing the second time."""
import uuid

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models
from app.schemas.inventory import StockEntryIn
from app.services import locations
from app.services.audit import record
from app.services.stock import apply_entry


def run(db: Session, user: dict, location: str, lines: list[dict], note: str | None, request_id: uuid.UUID) -> dict:
    if user.get("role") not in ("Owner", "Store Manager"):
        raise HTTPException(status_code=403, detail="Only the Owner or Store Manager can record a stock audit")
    loc = locations.CODE_TO_ID[location]
    ref = f"AUD-{str(request_id)[:8].upper()}"
    M = models.StockMovement
    if db.query(M.id).filter(M.reference == ref).first() is not None or \
            db.query(models.AuditLog.id).filter(models.AuditLog.action == "STOCK_AUDIT", models.AuditLog.entity_id == ref).first():
        raise HTTPException(status_code=409, detail=f"Stock audit {ref} was already saved")
    if len({x["product_id"] for x in lines}) != len(lines):
        raise HTTPException(status_code=422, detail="Each product can be counted once per audit")
    P = models.Product
    prods = {p.id: p for p in db.query(P).filter(P.id.in_([x["product_id"] for x in lines] or [-1])).order_by(P.id).with_for_update()}
    out = []
    for x in lines:
        p = prods.get(x["product_id"])
        if p is None:
            raise HTTPException(status_code=404, detail="Product not found")
        before = locations.quantity(db, p, loc, lock=True)
        counted = x["counted"]
        if before == counted:
            out.append({"product_id": p.id, "name": p.name, "unit": p.unit, "before": before, "counted": counted, "difference": 0})
            continue
        why = x.get("reason") or "count difference"
        apply_entry(db, p, StockEntryIn(kind="count", location=location, quantity=counted, reference=ref,
                                        reason=f"Stock audit {ref}: {why}" + (f". {note}" if note else ""),
                                        client_request_id=uuid.uuid5(request_id, str(p.id))), user["sub"])
        out.append({"product_id": p.id, "name": p.name, "unit": p.unit, "before": before, "counted": counted,
                    "difference": counted - (before or 0)})
    changed = [o for o in out if o["difference"]]
    record(db, user["sub"], "STOCK_AUDIT", details=f"{ref} {locations.name(loc)}: {len(out)} counted, {len(changed)} corrected",
           entity_type="stock_audit", entity_id=ref, new={"lines": out}, reason=note, module="inventory")
    return {"ref": ref, "location": locations.name(loc), "counted": len(out), "corrected": len(changed), "lines": out}


def history(db: Session) -> list[dict]:
    A = models.AuditLog
    rows = db.query(A).filter(A.action == "STOCK_AUDIT").order_by(A.id.desc()).limit(50).all()
    return [{"ref": a.entity_id, "details": a.details, "by": a.user_email, "at": a.created_at.isoformat() + "Z" if a.created_at else None,
             "note": a.reason} for a in rows]
