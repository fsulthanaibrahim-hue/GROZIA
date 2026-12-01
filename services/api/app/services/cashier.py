"""The Cashier's own day, for the Dashboard: bills and collections they took today and their return requests.

Only the signed-in person's own records (a Cashier does not see the shop's sales totals). Dates are shop-local (IST).
Refunds count on the day they were paid; cancelled returns are counted separately and never as refunds.
"""

from decimal import Decimal


def _f(x) -> float:
    return float(Decimal(x or 0))
