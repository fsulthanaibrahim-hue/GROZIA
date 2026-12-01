"""Every endpoint module, included in one router. The order matters where paths overlap (first match wins), and is the
order the routes were registered in before the restructure."""
from fastapi import APIRouter

from app.api.endpoints import (
    accounts,
    ai,
    ai_assistant,
    ai_finance,
    ai_inventory,
    alerts,
    auth,
    batches,
    billing,
    cashier,
    codes,
    complaints,
    customers,
    dashboard,
    health,
    image_check,
    inventory,
    inventory_insights,
    ledger,
    notifications,
    owner_admin,
    products,
    purchases,
    returns,
    shifts,
    staff,
    transfers,
    users,
    vendors,
)

api_router = APIRouter()
for module in (customers, codes, billing, accounts, ledger, vendors, purchases, alerts, returns, cashier, shifts, staff, owner_admin, image_check, notifications, ai, ai_inventory, ai_finance, ai_assistant, inventory, batches, transfers, inventory_insights, health, users, auth, products, complaints, dashboard):
    api_router.include_router(module.router)
