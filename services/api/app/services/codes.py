"""Product codes: barcodes and QR codes that identify a product, or one exact batch of it.

  * A product has any number of codes (product_codes); an active code belongs to exactly one product (unique index).
  * A batch code (batch_id set) identifies the product AND that batch; a product code never picks a batch by itself:
    the sale takes batches first-expiry-first-out (billing), or the person chooses one (transfers).
  * One active primary barcode per product, mirrored in products.barcode for the screens that show a single code.
  * Codes are disabled, never deleted (who, when, why are kept).
  * Codes GROZIA generates: QR "GRZ-QR-00001", and EAN-13 barcodes in the GS1 in-store range (prefix 200), numbered
    from product_code_seq so they never repeat. Product and batch references (GRZ-PROD-00012 / GRZ-BATCH-00007) are
    made from the record id: they reveal nothing else, and the lookup only returns what the caller's pages allow.
"""
import re

from fastapi import HTTPException
from sqlalchemy import and_, func, or_, text
from sqlalchemy.orm import Session

from app import models
from app.services.audit import record

PRODUCT_REF = re.compile(r"(?i)^GRZ-PROD-0*(\d{1,9})$")
BATCH_REF = re.compile(r"(?i)^GRZ-BATCH-0*(\d{1,9})$")
CODE128_RE = re.compile(r"^[\x20-\x7E]{1,48}$")
SYMBOLOGY_LABEL = {"ean13": "EAN-13", "ean8": "EAN-8", "upca": "UPC-A", "code128": "Code 128", "qr": "QR code"}


def product_ref(pid: int) -> str:
    return f"GRZ-PROD-{pid:05d}"


def batch_ref(bid: int) -> str:
    return f"GRZ-BATCH-{bid:05d}"


def check_digit(body: str) -> int:
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10


def detect(code: str) -> str:
    if code.isdigit() and len(code) in (8, 12, 13) and check_digit(code[:-1]) == int(code[-1]):
        return {8: "ean8", 12: "upca", 13: "ean13"}[len(code)]
    return "code128"


def validate(raw: str, kind: str, symbology: str | None) -> tuple[str, str]:
    """(code, symbology) or 422. Barcodes: EAN-13 / EAN-8 / UPC-A with a correct check digit, or Code 128 (printable
    characters). QR codes: up to 200 printable characters."""
    code = (raw or "").strip()
    if not code:
        raise HTTPException(status_code=422, detail="Enter or scan the code")
    if kind == "qr":
        if len(code) > 200 or not code.isprintable():
            raise HTTPException(status_code=422, detail="A QR code can hold at most 200 printable characters here")
        return normalize(code), "qr"
    if symbology is None and code.isdigit() and len(code) in (8, 12, 13) and detect(code) == "code128":
        # looks like an EAN / UPC but the check digit is wrong: most likely a typing mistake, so do not guess
        kind_name = {8: "EAN-8", 12: "UPC-A", 13: "EAN-13"}[len(code)]
        raise HTTPException(status_code=422, detail=f"This looks like an {kind_name} barcode but its last digit is not a valid "
                                                    f"check digit (it should end in {check_digit(code[:-1])}). Check the number, "
                                                    "or choose Code 128 if it really is a Code 128 label.")
    sym = symbology or detect(code)
    if sym in ("ean13", "ean8", "upca"):
        n = {"ean13": 13, "ean8": 8, "upca": 12}[sym]
        if not (code.isdigit() and len(code) == n):
            raise HTTPException(status_code=422, detail=f"An {SYMBOLOGY_LABEL[sym]} barcode has exactly {n} digits")
        if check_digit(code[:-1]) != int(code[-1]):
            raise HTTPException(status_code=422, detail=f"The last digit of this {SYMBOLOGY_LABEL[sym]} barcode is not a valid "
                                                        f"check digit. Check the number (it should end in {check_digit(code[:-1])}).")
        return code, sym
    if sym != "code128":
        raise HTTPException(status_code=422, detail="Choose EAN-13, EAN-8, UPC-A or Code 128")
    if not CODE128_RE.fullmatch(code):
        raise HTTPException(status_code=422, detail="A Code 128 barcode is 1-48 letters, digits or symbols")
    return code, "code128"


def _next(db: Session) -> int:
    return int(db.execute(text("SELECT nextval('product_code_seq')")).scalar())


def generate(db: Session, kind: str) -> tuple[str, str]:
    """A new code that no active code uses."""
    for _ in range(5):
        n = _next(db)
        if kind == "qr":
            code, sym = f"GRZ-QR-{n:05d}", "qr"
        else:
            body = f"200{n:09d}"[-12:]
            code, sym = body + str(check_digit(body)), "ean13"
        if not _clash(db, code, kind):
            return code, sym
    raise HTTPException(status_code=409, detail="Could not generate a free code. Try again.")


# How codes compare. A QR code's text is compared exactly: links are case-sensitive (https://q.me-qr.com/s4l451w2 and
# .../S4L451w2 are two different QR codes). Barcodes (EAN / UPC / Code 128) are compared ignoring capitals. The database
# enforces it with two unique indexes among active codes: uq_product_codes_active_code (barcodes, lower(code)) and
# uq_product_codes_active_qr (QR codes, exact code); _clash() also keeps a QR code from equalling a barcode's text.
GRZ_QR = re.compile(r"(?i)^grz-qr-\d+$")


def normalize(code: str) -> str:
    """GROZIA's own QR codes have one form (GRZ-QR-00012), however they were typed; any other QR text is kept as is."""
    code = (code or "").strip()
    return code.upper() if GRZ_QR.match(code) else code


def _active(db: Session, code: str) -> models.ProductCode | None:
    """The active code a scanned value identifies (an exact match first)."""
    C = models.ProductCode
    code = normalize(code)
    return (db.query(C).filter(C.is_active.is_(True), or_(and_(C.kind == "qr", C.code == code),
                                                          and_(C.kind != "qr", func.lower(C.code) == code.lower())))
            .order_by((C.code == code).desc(), C.id).first())


def _clash(db: Session, code: str, kind: str, product_id: int | None = None) -> models.ProductCode | None:
    """An active code a new `kind` code with this value would be confused with: the same text exactly, or the same text
    ignoring capitals unless both are QR codes (two QR links that differ only in capitals are different codes).

    Also a barcode held only in the products.barcode mirror (a product saved outside the codes service, e.g. an older
    import, so it has no product_codes row): resolve() still sells that product when the code is scanned, so the code is
    taken. The mirror is cleared whenever its code is disabled or replaced, so this never blocks a retired code. The
    product's own mirror is not a clash: registering it on that product is how such a code gets its proper record.
    Returned as an unsaved ProductCode (id None) describing the owner."""
    C = models.ProductCode
    code = normalize(code)
    loose = func.lower(C.code) == code.lower()
    if kind == "qr":
        loose = and_(loose, C.kind != "qr")
    row = (db.query(C).filter(C.is_active.is_(True), or_(C.code == code, loose))
           .order_by((C.code == code).desc(), C.id).first())
    if row is not None or not code:
        return row
    P = models.Product
    q = db.query(P).filter(P.barcode.isnot(None), func.lower(P.barcode) == code.lower())
    if product_id is not None:
        q = q.filter(P.id != product_id)
    legacy = q.order_by(P.is_active.desc(), P.id).first()
    if legacy is None:
        return None
    return C(product_id=legacy.id, code=legacy.barcode, kind="barcode", batch_id=None)


def check(db: Session, code: str, kind: str, product_id: int | None = None) -> dict:
    """Is this code free to add to product_id? {free, same_product, owner, existing}: what the forms show before saving,
    using exactly the rule the save uses."""
    taken = _clash(db, (code or "").strip(), kind, product_id)
    if taken is None:
        return {"free": True, "same_product": False, "owner": None, "existing": None}
    owner = db.get(models.Product, taken.product_id)
    return {"free": False, "same_product": taken.product_id == product_id,
            "owner": {"id": owner.id, "name": owner.name, "product_ref": product_ref(owner.id)},
            "existing": {"id": taken.id, "code": taken.code, "kind": taken.kind, "batch_id": taken.batch_id}}


def ensure_free(db: Session, code: str, product_id: int | None = None, kind: str = "barcode") -> None:
    code = normalize(code) if kind == "qr" else code
    taken = _clash(db, code, kind, product_id)
    if taken is None:
        return
    owner = db.get(models.Product, taken.product_id)
    what = "QR code" if taken.kind == "qr" else "barcode"
    if taken.product_id == product_id:   # a duplicate on the same product: nothing new to save
        raise HTTPException(status_code=409, detail=f"Duplicate: {code} is already one of {owner.name}'s {what}s, so nothing was "
                                                    "added. Scan or type a different code to add another one.")
    raise HTTPException(status_code=409, detail=f"The code {code} is already registered to {owner.name} ({product_ref(owner.id)}) "
                                                f"as its {what}. A code can belong to one product only.")


def register(db: Session, product: models.Product, actor_email: str, actor_id: int | None, *, kind: str, code: str | None = None,
             symbology: str | None = None, generate_code: bool = False, batch_id: int | None = None,
             primary: bool = False, label: str | None = None, action: str = "PRODUCT_CODE_ADD") -> models.ProductCode:
    if kind not in ("barcode", "qr"):
        raise HTTPException(status_code=422, detail="kind must be barcode or qr")
    if generate_code:
        code, symbology = generate(db, kind)
    else:
        code, symbology = validate(code or "", kind, symbology)
    ensure_free(db, code, product.id, kind)
    if batch_id is not None:
        b = db.get(models.StockBatch, batch_id)
        if b is None or b.product_id != product.id:
            raise HTTPException(status_code=422, detail="That batch does not belong to this product")
        primary = False
    if primary:
        if kind != "barcode":
            raise HTTPException(status_code=422, detail="Only a barcode can be the primary code")
        old = (db.query(models.ProductCode).filter(models.ProductCode.product_id == product.id, models.ProductCode.is_primary.is_(True),
                                                   models.ProductCode.is_active.is_(True)).with_for_update().first())
        if old is not None:
            old.is_primary = False
    row = models.ProductCode(product_id=product.id, batch_id=batch_id, code=code, kind=kind, symbology=symbology,
                             is_primary=primary, generated=generate_code, is_active=True, created_by=actor_id,
                             label=(label or "").strip() or None)
    db.add(row)
    db.flush()
    if primary:
        product.barcode = code
    record(db, actor_email, action, details=f"{product_ref(product.id)} {product.name}: {SYMBOLOGY_LABEL[symbology]} {code}"
           + (f" for batch {batch_ref(batch_id)}" if batch_id else "") + (" (primary)" if primary else ""),
           entity_type="product_code", entity_id=row.id,
           new={"code": code, "kind": kind, "symbology": symbology, "product_id": product.id, "batch_id": batch_id, "label": row.label})
    return row


def disable(db: Session, row: models.ProductCode, actor_email: str, actor_id: int | None, reason: str) -> None:
    if not row.is_active:
        raise HTTPException(status_code=409, detail="This code is already disabled")
    product = db.get(models.Product, row.product_id)
    row.is_active, row.disabled_at, row.disabled_by, row.disable_reason = False, models.utcnow(), actor_id, reason
    if row.is_primary:
        row.is_primary = False
        if product.barcode and product.barcode.lower() == row.code.lower():
            product.barcode = None
    record(db, actor_email, "PRODUCT_CODE_DISABLE", details=f"{product_ref(product.id)} {product.name}: {row.code}",
           entity_type="product_code", entity_id=row.id, old={"code": row.code, "active": True}, new={"active": False}, reason=reason)


def activate(db: Session, row: models.ProductCode, actor_email: str, actor_id: int | None) -> None:
    """Turn a disabled code back on, if no other product has taken that code meanwhile."""
    if row.is_active:
        raise HTTPException(status_code=409, detail="This code is already active")
    ensure_free(db, row.code, row.product_id, row.kind)
    if row.batch_id is not None:
        b = db.get(models.StockBatch, row.batch_id)
        if b is None or b.product_id != row.product_id:
            raise HTTPException(status_code=409, detail="This code's batch no longer belongs to its product")
    product = db.get(models.Product, row.product_id)
    row.is_active, row.disabled_at, row.disabled_by, row.disable_reason = True, None, None, None
    row.updated_at, row.updated_by = models.utcnow(), actor_id
    record(db, actor_email, "PRODUCT_CODE_ACTIVATE", details=f"{product_ref(product.id)} {product.name}: {row.code}",
           entity_type="product_code", entity_id=row.id, old={"active": False}, new={"active": True})


def update(db: Session, row: models.ProductCode, changes: dict, actor_email: str, actor_id: int | None, role: str | None) -> list[str]:
    """Edit what a code is linked to and its label. The value itself never changes here (see replace()).
      label       any text up to 80 characters (empty: none)
      batch_id    a batch of the code's product, or None (identifies the product only). A primary barcode stays product-level.
      product_id  Owner only: the code moves to another product (its batch link is cleared unless a batch of the new
                  product is given). Bills keep their own product and batch, so no sale or stock record changes."""
    if not row.is_active:
        raise HTTPException(status_code=409, detail="Activate this code before editing it")
    old, new = {}, {}
    product = db.get(models.Product, row.product_id)
    if "product_id" in changes and changes["product_id"] != row.product_id:
        if role != "Owner":
            raise HTTPException(status_code=403, detail="Only the Owner can move a code to another product")
        target = db.query(models.Product).filter(models.Product.id == changes["product_id"]).with_for_update().first()
        if target is None:
            raise HTTPException(status_code=404, detail="That product does not exist")
        old["product_id"], new["product_id"] = row.product_id, target.id
        if row.is_primary:  # the old product loses its primary barcode mirror; the code is an extra code of the new one
            row.is_primary = False
            if product.barcode and product.barcode.lower() == row.code.lower():
                product.barcode = None
        row.product_id = target.id
        if "batch_id" not in changes:
            changes["batch_id"] = None
        product = target
    if "batch_id" in changes and changes["batch_id"] != row.batch_id:
        bid = changes["batch_id"]
        if bid is not None:
            b = db.get(models.StockBatch, bid)
            if b is None or b.product_id != row.product_id:
                raise HTTPException(status_code=422, detail="That batch does not belong to this code's product")
            if row.is_primary:
                raise HTTPException(status_code=422, detail="The primary barcode identifies the product; add another code for the batch")
        old["batch_id"], new["batch_id"] = row.batch_id, bid
        row.batch_id = bid
    if "label" in changes:
        label = (changes["label"] or "").strip() or None
        if label != row.label:
            old["label"], new["label"] = row.label, label
            row.label = label
    if new:
        row.updated_at, row.updated_by = models.utcnow(), actor_id
        record(db, actor_email, "PRODUCT_CODE_EDIT", details=f"{product_ref(product.id)} {product.name}: {row.code} ({', '.join(sorted(new))})",
               entity_type="product_code", entity_id=row.id, old=old, new=new)
    return sorted(new)


def replace(db: Session, row: models.ProductCode, actor_email: str, actor_id: int | None, *, code: str | None = None,
            symbology: str | None = None, generate_code: bool = False, reason: str = "") -> models.ProductCode:
    """A new value for a code: the old record is disabled (kept, with the reason) and a new one takes its product, batch,
    label and primary flag. Nothing is overwritten."""
    if not row.is_active:
        raise HTTPException(status_code=409, detail="Only an active code can be replaced")
    product = db.query(models.Product).filter(models.Product.id == row.product_id).with_for_update().first()
    was_primary, batch_id, label, kind = row.is_primary, row.batch_id, row.label, row.kind
    disable(db, row, actor_email, actor_id, reason or "Replaced by a new code")
    db.flush()
    new_row = register(db, product, actor_email, actor_id, kind=kind, code=code, symbology=symbology, generate_code=generate_code,
                       batch_id=batch_id, primary=was_primary, label=label, action="PRODUCT_CODE_REPLACE")
    return new_row


def history(db: Session, code_id: int) -> list[dict]:
    A = models.AuditLog
    rows = db.query(A).filter(A.entity_type == "product_code", A.entity_id == str(code_id)).order_by(A.id).all()
    return [{"id": a.id, "action": a.action, "by": a.user_email, "role": a.role, "at": a.created_at.isoformat() + "Z" if a.created_at else None,
             "details": a.details, "old": a.old_value, "new": a.new_value, "reason": a.reason} for a in rows]


def set_primary_barcode(db: Session, product: models.Product, code: str | None, actor_email: str, actor_id: int | None,
                        generate_code: bool = False) -> None:
    """The product form's single barcode field: the new value becomes the primary barcode; a replaced one is
    disabled (kept in the history); an empty field disables the current primary barcode."""
    C = models.ProductCode
    current = (db.query(C).filter(C.product_id == product.id, C.is_primary.is_(True), C.is_active.is_(True)).with_for_update().first()
               if product.id else None)
    if generate_code:
        if current is not None:
            disable(db, current, actor_email, actor_id, "Replaced by a generated barcode")
        register(db, product, actor_email, actor_id, kind="barcode", generate_code=True, primary=True)
        return
    if code and current is not None and current.code.lower() == code.lower():
        return
    if current is not None:
        disable(db, current, actor_email, actor_id, "Replaced in the product form" if code else "Removed in the product form")
    if code:
        same = _clash(db, code, "barcode", product.id)   # its own legacy mirror is not a row to promote: register it
        if same is not None and same.product_id == product.id and same.batch_id is None and same.kind == "barcode":
            same.is_primary = True       # one of its own extra barcodes becomes the primary one
            product.barcode = same.code
        else:
            register(db, product, actor_email, actor_id, kind="barcode", code=code, primary=True)
    else:
        product.barcode = None


def resolve(db: Session, raw: str) -> tuple[models.Product | None, models.StockBatch | None, models.ProductCode | None]:
    """What a scanned or typed code identifies: (product, batch or None, the code row or None).
    Accepted: any registered active code (product or batch code), GRZ-PROD / GRZ-BATCH references, the older
    grozia:product:<id> QR, and the identifiers inside a GS1 Digital Link, a JSON payload or a link (barcode / sku /
    gtin / code). Unknown text identifies nothing: a QR code is never assumed to be a product."""
    from app.services.billing import scanned_codes
    code = (raw or "").strip()
    if not code:
        return None, None, None
    row = _active(db, code)
    if row is None:  # the primary barcode mirror (products saved without the codes service, e.g. older imports)
        P = models.Product
        direct = db.query(P).filter(func.lower(P.barcode) == code.lower()).order_by(P.is_active.desc(), P.id).first()
        if direct is not None:
            return direct, None, None
    if row is None:
        m = PRODUCT_REF.match(code)
        if m:
            return db.get(models.Product, int(m.group(1))), None, None
        m = BATCH_REF.match(code)
        if m:
            b = db.get(models.StockBatch, int(m.group(1)))
            return (db.get(models.Product, b.product_id), b, None) if b else (None, None, None)
        pid, candidates = scanned_codes(code)
        if pid is not None:
            return db.get(models.Product, pid), None, None
        C = models.ProductCode
        for c in candidates:
            row = _active(db, c)
            if row is None and c.isdigit() and c.strip("0"):  # EAN-13 vs UPC-A: the same GTIN with or without leading zeros
                row = (db.query(C).filter(C.is_active.is_(True), func.ltrim(C.code, "0") == c.lstrip("0")).order_by(C.id).first())
            if row is None:
                P = models.Product
                direct = db.query(P).filter(P.barcode.isnot(None), (func.lower(P.barcode) == c.lower())
                                            | ((func.ltrim(P.barcode, "0") == c.lstrip("0")) if c.isdigit() and c.strip("0") else False))
                direct = direct.order_by(P.is_active.desc(), P.id).first()
                if direct is not None:
                    return direct, None, None
            if row is not None:
                break
    if row is None:
        return None, None, None
    product = db.get(models.Product, row.product_id)
    batch = db.get(models.StockBatch, row.batch_id) if row.batch_id else None
    return product, batch, row


def serialize(row: models.ProductCode, emails: dict[int, str] | None = None) -> dict:
    e = emails or {}
    return {"id": row.id, "code": row.code, "kind": row.kind, "symbology": row.symbology, "symbology_label": SYMBOLOGY_LABEL[row.symbology],
            "is_primary": row.is_primary, "is_active": row.is_active, "generated": row.generated, "batch_id": row.batch_id,
            "batch_ref": batch_ref(row.batch_id) if row.batch_id else None,
            "created_at": row.created_at.isoformat(), "created_by": e.get(row.created_by),
            "disabled_at": row.disabled_at.isoformat() if row.disabled_at else None, "disabled_by": e.get(row.disabled_by),
            "disable_reason": row.disable_reason, "label": row.label,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None, "updated_by": e.get(row.updated_by)}


def product_codes(db: Session, product_id: int) -> list[dict]:
    C = models.ProductCode
    rows = db.query(C).filter(C.product_id == product_id).order_by(C.is_active.desc(), C.is_primary.desc(), C.batch_id.nullsfirst(), C.id).all()
    ids = {x for r in rows for x in (r.created_by, r.disabled_by, r.updated_by) if x}
    emails = dict(db.query(models.User.id, models.User.email).filter(models.User.id.in_(ids)).all()) if ids else {}
    return [serialize(r, emails) for r in rows]
