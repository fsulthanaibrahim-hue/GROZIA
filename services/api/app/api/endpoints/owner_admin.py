"""Owner-only administration: business settings and the audit log (read-only; there is no edit or delete route, and a
database trigger refuses UPDATE / DELETE on audit_log for everyone)."""
import csv
import io
from datetime import date, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_any_page, require_role
from app.db.session import get_db
from app.services import finance, settings
from app.services.audit import MODULES, module_for
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()
OWNER = require_role(["Owner"])
A = models.AuditLog


# ---------------------------------------------------------------------------- settings

@router.get("/api/settings")
def get_settings(db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    return settings.load(db)


@router.put("/api/settings/{section}")
def put_settings(section: str, body: dict = Body(...), db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    return settings.save(db, section, body, user["sub"], user.get("uid"))


@router.get("/api/settings/product-defaults")
def product_defaults(db: Session = Depends(get_db), user: dict = Depends(require_any_page(["products"]))):
    """The GST slab suggested for a new product (Settings > Tax); the product form can change it."""
    return {"default_gst_rate": settings.load(db)["tax"].get("default_gst_rate")}


# ---------------------------------------------------------------------------- audit log

def _naive_utc(d):
    return d.astimezone(timezone.utc).replace(tzinfo=None)


def _filtered(db: Session, user: str, module: str | None, action: str | None, search: str,
              date_from: date | None, date_to: date | None, entity_type: str | None, entity_id: str | None):
    q = db.query(A)
    if user.strip():
        q = q.filter(A.user_email.ilike(f"%{user.strip()}%"))
    if module:
        q = q.filter(A.module == module)
    if action:
        q = q.filter(A.action == action)
    if search.strip():
        q = q.filter(or_(A.details.ilike(f"%{search.strip()}%"), A.reason.ilike(f"%{search.strip()}%")))
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="The start date is after the end date")
    if date_from:
        q = q.filter(A.created_at >= _naive_utc(finance.day_start(date_from)))  # shop days (IST); stored as UTC
    if date_to:
        q = q.filter(A.created_at < _naive_utc(finance.bounds(date_to, date_to)[1]))
    if entity_type:
        q = q.filter(A.entity_type == entity_type)
    if entity_id:
        q = q.filter(A.entity_id == entity_id)
    return q.order_by(A.id.desc())


def _row(a: models.AuditLog) -> dict:
    return {"id": a.id, "at": a.created_at.isoformat() + "Z" if a.created_at else None, "user_id": a.user_id,
            "user": a.user_email, "role": a.role, "module": a.module or module_for(a.action), "action": a.action,
            "details": a.details, "entity_type": a.entity_type, "entity_id": a.entity_id, "old": a.old_value,
            "new": a.new_value, "reason": a.reason}


def _params(user: str = "", module: str | None = Query(default=None, max_length=30), action: str | None = Query(default=None, max_length=60),
            search: str = Query(default="", max_length=100), date_from: date | None = None, date_to: date | None = None,
            entity_type: str | None = Query(default=None, max_length=40), entity_id: str | None = Query(default=None, max_length=40)):
    return dict(user=user, module=module, action=action, search=search, date_from=date_from, date_to=date_to,
                entity_type=entity_type, entity_id=entity_id)


@router.get("/api/audit-logs")
def audit_logs(f: dict = Depends(_params), p: PageParams | None = Depends(page_params), db: Session = Depends(get_db),
               user: dict = Depends(OWNER)):
    q = _filtered(db, **f)
    if p is None:
        return [_row(a) for a in q.limit(100).all()]
    rows, total, p = paginate(q, p)
    return envelope([_row(a) for a in rows], total, p)


@router.get("/api/audit-logs/facets")
def audit_facets(db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    actions = [a for (a,) in db.query(A.action).distinct().order_by(A.action).all()]
    users = [u for (u,) in db.query(A.user_email).distinct().order_by(A.user_email).all()]
    used = {m for (m,) in db.query(A.module).distinct().all() if m}
    return {"modules": sorted(used | set(MODULES)), "actions": actions, "users": users,
            "total": db.query(func.count(A.id)).scalar()}


@router.get("/api/audit-logs/export")
def audit_export(f: dict = Depends(_params), db: Session = Depends(get_db), user: dict = Depends(OWNER)):
    """CSV of the filtered entries (newest first, at most 20,000). The export itself is recorded."""
    rows = _filtered(db, **f).limit(20000).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "time (UTC)", "user", "role", "module", "action", "record", "details", "reason", "old value", "new value"])
    for a in rows:
        r = _row(a)
        w.writerow([r["id"], r["at"], r["user"], r["role"] or "", r["module"], r["action"],
                    f"{r['entity_type']} {r['entity_id']}" if r["entity_type"] else "", r["details"] or "", r["reason"] or "",
                    "" if r["old"] is None else r["old"], "" if r["new"] is None else r["new"]])
    db.add(models.AuditLog(user_email=user["sub"], action="EXPORT_AUDIT_LOG", module="audit",
                           details=f"{len(rows)} entries; filters: {({k: str(v) for k, v in f.items() if v})}"[:1000]))
    db.commit()
    return Response(content="﻿" + buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="grozia-audit-log-{finance.today_ist()}.csv"',
                             "Cache-Control": "no-store"})
