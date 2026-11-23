ALL_PAGES = ["billing", "products", "customers", "complaints", "settings"]

# Only used to seed initial assignments. Not a runtime fallback.
DEFAULT_PAGES = {
    "owner@grozia.com": ["billing", "products", "customers", "complaints", "settings"],
    "manager@grozia.com": ["billing", "products", "customers", "complaints"],
    "accountant@grozia.com": ["customers"],
    "cashier@grozia.com": ["billing", "products", "customers"],
}
