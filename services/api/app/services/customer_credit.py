"""Customer purchases and credit balances (Customers > Purchase history / Credit accounts).

Every figure is calculated from the bills and refunds in the database:

  amount paid   = what was collected for the bill. GROZIA creates a bill only after the cashier confirms cash, card or
                  UPI payment, so a bill with payment_status 'paid' was paid in full (cash handed over beyond the total
                  is change, never extra payment). Any other status has no payment recorded.
  balance       = bill amount - amount paid (never below zero). A cancelled bill owes nothing (balance 0): it was
                  voided and paid back the same day.
  status        = Paid (balance 0) · Partial (something paid, balance left) · Unpaid (nothing paid).
  refunded      = refunds actually paid out on the bill (returns with status 'completed'). A refund gives back money
                  that was paid; it never creates or reduces a balance owed.

A customer is a credit account only when the sum of their bills' balances is above zero. The credit *limit* on a
customer is how much they may owe, not money owed, and is managed separately (GET /api/customers).
"""

import re

from sqlalchemy import case, func, literal
from sqlalchemy.orm import Session

from app import models

B, C, R = models.Bill, models.Customer, models.ReturnRequest


PAID = case((B.payment_status == "paid", B.total), else_=literal(0))   # amount collected for the bill


BALANCE = case((B.payment_status == "cancelled", literal(0)), else_=B.total - PAID)


def bill_status(total: float, paid: float, payment_status: str = "paid") -> str:
    if payment_status == "cancelled":
        return "cancelled"
    if paid >= total:
        return "paid"
    return "unpaid" if paid <= 0 else "partial"


def _refunds(db: Session):
    return (db.query(R.bill_id.label("bill_id"), func.sum(R.refund_amount).label("refunded"))
            .filter(R.status == "completed").group_by(R.bill_id).subquery())


def _search(query, term: str):
    """Name, or phone digits (a +91 / 0 prefix is ignored), as on the customer directory."""
    term = term.strip()
    if not term:
        return query
    digits = re.sub(r"\D", "", term)
    if digits and not re.search(r"[A-Za-z]", term):
        if len(digits) > 10 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]
        return query.filter(C.phone.like(f"%{digits}%"))
    return query.filter(C.name.ilike(f"%{term}%"))
