"""Customer complaints: list with search and status counts, log, change status, delete (Owner)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app import models
from app.services.notifications import notify, staff_with
from app.api.dependencies import forbid_roles, require_page, require_role
from app.db.session import get_db
from app.schemas import ComplaintCreate, ComplaintStatusUpdate
from app.services.audit import write_audit
from app.services.complaints import COMPLAINT_CATEGORY_LABELS, serialize_complaint
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()


@router.get("/api/complaints")
def list_complaints(status: str | None = Query(default=None, pattern="^(open|replied|resolved)$"), search: str = "",
                    p: PageParams | None = Depends(page_params),
                    db: Session = Depends(get_db), user: dict = Depends(require_page("complaints"))):
    C = models.Complaint
    query = db.query(C)
    # Counts per status for the header and filter chips: every complaint, whatever the search.
    counts = dict(db.query(C.status, func.count(C.id)).group_by(C.status).all())
    term = search.strip()
    if term:
        labels = [k for k, label in COMPLAINT_CATEGORY_LABELS.items() if term.lower() in label.lower()]
        conds = [C.customer_name.ilike(f"%{term}%"), C.description.ilike(f"%{term}%"), C.category.ilike(f"%{term}%")]
        if labels:
            conds.append(C.category.in_(labels))
        if term.lstrip("#").isdigit():
            conds.append(C.id == int(term.lstrip("#")))
        query = query.filter(or_(*conds))
    if p is None:  # full list (dashboard counters)
        if status:
            query = query.filter(C.status == status)
        return [serialize_complaint(c) for c in query.order_by(C.id.desc()).all()]
    if status:
        query = query.filter(C.status == status)
    rows, total, p = paginate(query.order_by(C.id.desc()), p)
    return envelope([serialize_complaint(c) for c in rows], total, p,
                    counts={"all": sum(counts.values()), **{k: counts.get(k, 0) for k in ("open", "replied", "resolved")}})


@router.post("/api/complaints")
def create_complaint(complaint: ComplaintCreate, db: Session = Depends(get_db), user: dict = Depends(require_page("complaints"))):
    n = models.Complaint(customer_name=complaint.customer_name, description=complaint.description,
                         category=complaint.category, product_id=None, status="open")
    db.add(n)
    write_audit(db, user["sub"], "CREATE_COMPLAINT", f"Complaint: {complaint.description}")
    db.flush()
    # The Owner and Store Managers who handle complaints are told (not the person who logged it).
    actor = db.query(models.User.id).filter(models.User.email == user["sub"]).scalar()
    notify(db, [u for u in staff_with(db, ("Owner", "Store Manager"), "complaints") if u != actor], kind="complaint",
           title=f"New complaint from {n.customer_name}", body=f"{n.category}: {n.description}"[:500], link="/complaints")
    db.commit()
    db.refresh(n)
    return {"id": n.id, "message": "Complaint logged"}


@router.patch("/api/complaints/{complaint_id}")
def update_complaint_status(complaint_id: int, body: ComplaintStatusUpdate, db: Session = Depends(get_db),
                            user: dict = Depends(require_page("complaints")),
                            _ro: dict = Depends(forbid_roles(["Cashier"]))):
    c = db.get(models.Complaint, complaint_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if c.status != body.status:
        write_audit(db, user["sub"], "UPDATE_COMPLAINT", f"#{c.id}: {c.status} -> {body.status}")
        c.status = body.status
        db.commit()
    return {"id": c.id, "status": c.status}


@router.delete("/api/complaints/{complaint_id}")
def delete_complaint(complaint_id: int, db: Session = Depends(get_db),
                     user: dict = Depends(require_role(["Owner"]))):
    c = db.get(models.Complaint, complaint_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    db.delete(c)
    write_audit(db, user["sub"], "DELETE_COMPLAINT", f"#{complaint_id}: {c.description[:80]}")
    db.commit()
    return {"message": "Complaint deleted"}
