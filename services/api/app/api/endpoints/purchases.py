"""Purchases across vendors (logic: app.services.purchases). Owner and Accountant only (Cashiers / Managers: 403).

  GET /api/purchases/summary?date_from=&date_to=&vendor_id=        cash / credit purchases, payments, payables, credit stock sold
  GET /api/purchases?purchase_type=&vendor_id=&payment_status=&sales_status=&date_from=&date_to=&search=
                                                                    purchase register, one row per invoiced delivery, with sales tracking
  GET /api/supplier-receipts?search=&vendor_id=&date_from=&date_to= payment receipts (every supplier payment)
  GET /api/supplier-receipts/{id}                                   one receipt
  GET /api/vouchers?type=purchase|payment|journal&search=&vendor_id=&date_from=&date_to=
"""
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import models
from app.api.dependencies import require_role
from app.db.session import get_db
from app.services import purchases as svc

router = APIRouter()
FIN = require_role(["Owner", "Accountant"])


@router.get("/api/purchases/summary")
def purchase_summary(date_from: Optional[date] = None, date_to: Optional[date] = None, vendor_id: Optional[int] = None,
                     db: Session = Depends(get_db), user: dict = Depends(FIN)):
    return svc.summary(db, date_from, date_to, vendor_id)


@router.get("/api/purchases")
def purchase_register(purchase_type: Optional[Literal["cash", "credit"]] = None, vendor_id: Optional[int] = None,
                      payment_status: Optional[str] = Query(default=None, pattern="^(unpaid|partly_paid|paid|overdue|open|cancelled)$"),
                      sales_status: Optional[Literal["not_sold", "partially_sold", "fully_sold"]] = None,
                      date_from: Optional[date] = None, date_to: Optional[date] = None, search: str = Query(default="", max_length=80),
                      db: Session = Depends(get_db), user: dict = Depends(FIN)):
    return svc.register(db, purchase_type, vendor_id, date_from, date_to, search, payment_status, sales_status)


@router.get("/api/supplier-receipts")
def supplier_receipts(search: str = Query(default="", max_length=80), vendor_id: Optional[int] = None, date_from: Optional[date] = None,
                      date_to: Optional[date] = None, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    return svc.receipts(db, search, vendor_id, date_from, date_to)


@router.get("/api/supplier-receipts/{pid}")
def supplier_receipt(pid: int, db: Session = Depends(get_db), user: dict = Depends(FIN)):
    p = db.get(models.SupplierPayment, pid)
    if p is None:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return next(r for r in svc.receipts(db, f"SPAY-{pid}", p.vendor_id) if r["id"] == pid)


@router.get("/api/vouchers")
def voucher_register(type: Optional[Literal["purchase", "payment", "journal"]] = None, search: str = Query(default="", max_length=80),
                     vendor_id: Optional[int] = None, date_from: Optional[date] = None, date_to: Optional[date] = None,
                     db: Session = Depends(get_db), user: dict = Depends(FIN)):
    return svc.vouchers(db, type, search, vendor_id, date_from, date_to)
