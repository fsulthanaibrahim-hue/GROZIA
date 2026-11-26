ALL_PAGES = ["billing", "returns", "products", "customers", "complaints", "alerts", "accounts", "settings"]

# Only used to seed initial assignments. Not a runtime fallback.
DEFAULT_PAGES = {
    "owner@grozia.com": ["billing", "products", "customers", "complaints", "alerts", "accounts", "settings"],
    "manager@grozia.com": ["billing", "products", "customers", "complaints", "alerts"],
    "accountant@grozia.com": ["customers", "accounts"],
    "cashier@grozia.com": ["billing", "returns", "products", "customers"],
}
