"""Customer accounts: what a customer owes, receipts (payments towards bills sold on account), statements and the
receivables ageing. Rules live in app.services.customer_accounts.

  GET  /api/customers/{id}/account          totals, open bills (due dates, overdue), recent receipts
  GET  /api/customers/{id}/statement        ?date_from=&date_to=&format=json|pdf|csv
  POST /api/customers/{id}/receipts         record a payment (allocated to open bills)
  GET  /api/customer-receipts               receipt register ?customer_id=&date_from=&date_to=&status=&method=
  GET  /api/customer-receipts/{id}          one receipt;  /pdf  printable receipt
  POST /api/customer-receipts/{id}/void     void with a reason (Owner, Store Manager, Accountant)
  GET  /api/receivables                     who owes what, aged by due date ?as_of=&search=&format=json|csv
"""
import csv
import io
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import forbid_roles, require_any_page
from app.db.session import get_db
from app.schemas.customer_accounts import CustomerReceiptIn, VoidReceiptIn
from app.services import account_pdf, audit, customer_accounts as svc, postings, stock
from app.services.finance import today_ist
from app.services.settings import shop_profile
from app.services.shifts import open_shift
from app.utils.pagination import PageParams, envelope, page_params, paginate

router = APIRouter()
VIEW = require_any_page(["customers", "accounts"])
VOID_ROLES = "Only the Owner, Store Manager or Accountant can void a receipt."


def _customer(db: Session, cid: int, lock: bool = False) -> models.Customer:
    q = db.query(models.Customer).filter(models.Customer.id == cid)
    c = (q.with_for_update() if lock else q).first()
    if c is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return c


def _csv(name: str, header: list[str], rows: list[list]) -> Response:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return Response(content="﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/api/customers/{customer_id:int}/account")
def account(customer_id: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    c = _customer(db, customer_id)
    R = models.CustomerReceipt
    recent = db.query(R).filter(R.customer_id == c.id).order_by(R.receipt_date.desc(), R.id.desc()).limit(20).all()
    return {"customer": {"id": c.id, "name": c.name, "phone": c.phone, "email": c.email},
            "totals": svc.totals(db, c), "open_bills": svc.open_bills(db, c.id),
            "receipts": [svc.serialize_receipt(db, r) for r in recent],
            "can": {"receive": True, "void": user.get("role") != "Cashier", "edit_terms": user.get("role") != "Cashier"}}


@router.get("/api/customers/{customer_id:int}/statement")
def statement(customer_id: int, date_from: Optional[date] = None, date_to: Optional[date] = None,
              format: str = Query(default="json", pattern="^(json|pdf|csv)$"), db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    c = _customer(db, customer_id)
    if date_from and date_to and date_to < date_from:
        raise HTTPException(status_code=422, detail="The end date is before the start date")
    st = svc.statement(db, c, date_from, date_to)
    if format == "pdf":
        pdf = account_pdf.statement_pdf(st, svc.totals(db, c), shop_profile(db))
        return Response(content=pdf, media_type="application/pdf",
                        headers={"Content-Disposition": f'inline; filename="statement-{c.id}-{st["date_to"]}.pdf"'})
    if format == "csv":
        rows = [["", "", "Opening balance", "", "", st["opening_balance"]]]
        rows += [[x["date"], x["reference"], x["description"], x["debit"] or "", x["credit"] or "", x["balance"]] for x in st["lines"]]
        rows.append(["", "", "Closing balance", st["total_debit"], st["total_credit"], st["closing_balance"]])
        return _csv(f"statement-{c.id}-{st['date_to']}.csv", ["Date", "Reference", "Description", "Debit", "Credit", "Balance"], rows)
    return {**st, "totals": svc.totals(db, c)}


@router.post("/api/customers/{customer_id:int}/receipts", status_code=201)
def record_receipt(customer_id: int, body: CustomerReceiptIn, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    R = models.CustomerReceipt
    if body.client_txn_id is not None:  # a retried / double-clicked save returns the receipt already recorded
        done = db.query(R).filter(R.client_txn_id == body.client_txn_id).first()
        if done is not None:
            return {**svc.serialize_receipt(db, done), "replayed": True}
    uid = stock.user_id(db, user["sub"])
    shift = open_shift(db, uid) if uid else None
    if body.method == "cash" and user.get("role") == "Cashier" and shift is None:
        raise HTTPException(status_code=409, detail="Start your shift first: cash you take goes into your drawer.")
    on = body.receipt_date or today_ist()
    if on > today_ist():
        raise HTTPException(status_code=422, detail="The receipt date cannot be in the future")
    if body.method == "cash":
        V = models.CashVerification
        if db.query(V.id).filter(V.business_date == on, V.is_current.is_(True)).first():
            raise HTTPException(status_code=409, detail=f"The cash for {on:%d %b %Y} is already verified, so cash cannot be "
                                                        "added to that day. Use today's date.")
    if body.method in ("card", "upi", "bank") and not (body.reference or "").strip():
        raise HTTPException(status_code=422, detail="Enter the transaction reference for a card, UPI or bank payment")
    c = _customer(db, customer_id, lock=True)  # one receipt at a time per customer: allocations cannot overlap
    amount = svc.money(body.amount)
    plan = svc.plan_allocations(db, c.id, amount, body.allocations)
    r = R(customer_id=c.id, receipt_date=on, amount=amount, method=body.method, reference=(body.reference or "").strip() or None,
          notes=(body.notes or "").strip() or None, status="posted", shift_id=shift.id if shift and on == today_ist() else None,
          client_txn_id=body.client_txn_id, created_by=uid, created_at=models.utcnow())
    db.add(r)
    try:
        db.flush()
    except IntegrityError:  # the same client_txn_id raced in from a second click
        db.rollback()
        done = db.query(R).filter(R.client_txn_id == body.client_txn_id).first() if body.client_txn_id else None
        if done is None:
            raise
        return {**svc.serialize_receipt(db, done), "replayed": True}
    for bill_id, amt in plan:
        db.add(models.CustomerReceiptAllocation(receipt_id=r.id, bill_id=bill_id, amount=amt))
    db.flush()
    postings.customer_receipt(db, r, c, uid)
    audit.record(db, user["sub"], "CREATE_CUSTOMER_RECEIPT", module="customers", entity_type="customer_receipt", entity_id=r.id,
                 details=f"{svc.receipt_number(r.id)} from {c.name}: ₹{amount} by {r.method}",
                 new={"amount": str(amount), "method": r.method, "reference": r.reference, "receipt_date": on.isoformat(),
                      "allocations": {f"GZ-{b}": str(a) for b, a in plan}})
    db.commit()
    return {**svc.serialize_receipt(db, r), "replayed": False}


@router.get("/api/customer-receipts")
def receipts(customer_id: Optional[int] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
             status: Optional[str] = Query(default=None, pattern="^(posted|voided)$"),
             method: Optional[str] = Query(default=None, pattern="^(cash|card|upi|bank)$"),
             p: PageParams | None = Depends(page_params), db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    R = models.CustomerReceipt
    q = db.query(R)
    if customer_id is not None:
        q = q.filter(R.customer_id == customer_id)
    if date_from:
        q = q.filter(R.receipt_date >= date_from)
    if date_to:
        q = q.filter(R.receipt_date <= date_to)
    if status:
        q = q.filter(R.status == status)
    if method:
        q = q.filter(R.method == method)
    q = q.order_by(R.receipt_date.desc(), R.id.desc())
    if p is None:
        return [svc.serialize_receipt(db, r) for r in q.limit(500).all()]
    rows, total, p = paginate(q, p)
    return envelope([svc.serialize_receipt(db, r) for r in rows], total, p)


def _receipt(db: Session, rid: int, lock: bool = False) -> models.CustomerReceipt:
    q = db.query(models.CustomerReceipt).filter(models.CustomerReceipt.id == rid)
    r = (q.with_for_update() if lock else q).first()
    if r is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return r


@router.get("/api/customer-receipts/{receipt_id:int}")
def receipt(receipt_id: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    return svc.serialize_receipt(db, _receipt(db, receipt_id))


@router.get("/api/customer-receipts/{receipt_id:int}/pdf")
def receipt_pdf(receipt_id: int, db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    r = svc.serialize_receipt(db, _receipt(db, receipt_id))
    return Response(content=account_pdf.receipt_pdf(r, shop_profile(db)), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{r["number"]}.pdf"'})


@router.post("/api/customer-receipts/{receipt_id:int}/void")
def void_receipt(receipt_id: int, body: VoidReceiptIn, db: Session = Depends(get_db), user: dict = Depends(VIEW),
                 _ro: dict = Depends(forbid_roles(["Cashier"]))):
    r = _receipt(db, receipt_id, lock=True)
    if r.status == "voided":
        raise HTTPException(status_code=409, detail=f"{svc.receipt_number(r.id)} is already voided")
    uid = stock.user_id(db, user["sub"])
    r.status, r.voided_at, r.voided_by, r.void_reason = "voided", models.utcnow(), uid, body.reason
    db.flush()
    postings.customer_receipt_voided(db, r, uid)
    audit.record(db, user["sub"], "VOID_CUSTOMER_RECEIPT", module="customers", entity_type="customer_receipt", entity_id=r.id,
                 details=f"{svc.receipt_number(r.id)} (₹{r.amount}): {body.reason}", old={"status": "posted"},
                 new={"status": "voided"}, reason=body.reason)
    db.commit()
    return svc.serialize_receipt(db, r)


@router.get("/api/receivables")
def receivables(as_of: Optional[date] = None, search: str = "", format: str = Query(default="json", pattern="^(json|csv)$"),
                db: Session = Depends(get_db), user: dict = Depends(VIEW)):
    data = svc.receivables(db, as_of, search)
    if format == "csv":
        keys = [b["key"] for b in data["buckets"]]
        rows = [[r["customer"]["name"], r["customer"]["phone"] or "", r["credit_limit"], *[r[k] for k in keys], r["total"]] for r in data["rows"]]
        rows.append(["Total", "", "", *[data["totals"][k] for k in keys], data["totals"]["total"]])
        return _csv(f"receivables-{data['as_of']}.csv", ["Customer", "Phone", "Credit limit", *[b["label"] for b in data["buckets"]], "Total"], rows)
    return data
