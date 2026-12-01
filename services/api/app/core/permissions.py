"""Roles and pages. Access is checked per page assignment (user_pages), see app.api.dependencies."""

ROLES = ("Owner", "Store Manager", "Accountant", "Cashier")

ALL_PAGES = ["billing", "returns", "products", "customers", "complaints", "alerts", "accounts", "settings"]

# Only used to seed initial assignments. Not a runtime fallback.
DEFAULT_PAGES = {
    "owner@grozia.com": ["billing", "products", "customers", "complaints", "alerts", "accounts", "settings"],
    "manager@grozia.com": ["billing", "products", "customers", "complaints", "alerts"],
    "accountant@grozia.com": ["customers", "accounts"],
    "cashier@grozia.com": ["billing", "returns", "products", "customers"],
}


# The usual pages of each role: a new staff account (and a role change) starts with these; the Owner can adjust them.
ROLE_DEFAULT_PAGES = {
    "Owner": DEFAULT_PAGES["owner@grozia.com"],
    "Store Manager": DEFAULT_PAGES["manager@grozia.com"],
    "Accountant": DEFAULT_PAGES["accountant@grozia.com"],
    "Cashier": DEFAULT_PAGES["cashier@grozia.com"],
}

# Owner-only areas: decided by the role, never by page assignment, so no page tick can grant them.
OWNER_ONLY = ("staff management", "audit logs", "business settings", "page assignment")
