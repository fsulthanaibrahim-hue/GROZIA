"""SQLAlchemy models, one module per area. Importing this package registers every table on Base.metadata,
which is what Alembic compares against (alembic/env.py imports it).

Code uses `from app import models` and `models.Bill`, `models.Product`, ... as before."""
from app.db.base import Base  # noqa: F401,E402  - models.Base, as before
from app.models.accounts import (  # noqa: F401
    EXPENSE_CATEGORIES,
    EXPENSE_PAYMENT_MODES,
    CashMovement,
    CashVerification,
    Expense,
)
from app.models.ai import AI_PERIODS, AI_REPORT_KINDS, AIConversation, AIInsightReport, AIMessage  # noqa: F401
from app.models.alert import (ACTION_TYPES, ALERT_PRIORITIES, EXPIRY_LEVELS, Alert, AlertAction, AlertEmail, AlertRecipient,  # noqa: F401
                              AlertRule, JobRun)
from app.models.bill import Bill, BillItem, BillPayment, HeldBill  # noqa: F401
from app.models.common import _in, utcnow, utcnow_naive  # noqa: F401
from app.models.complaint import Complaint  # noqa: F401
from app.models.customer import Customer, CustomerReceipt, CustomerReceiptAllocation, Invoice  # noqa: F401
from app.models.inventory import (  # noqa: F401
    CODE_KINDS,
    STOCK_MOVEMENT_TYPES,
    SYMBOLOGIES,
    BatchAllocation,
    ProductCode,
    StockBatch,
    StockMovement,
)
from app.models.ledger import ACCOUNT_TYPES, JOURNAL_STATUSES, AccountingPeriod, JournalEntry, JournalLine, LedgerAccount  # noqa: F401
from app.models.location import (  # noqa: F401
    GODOWN_ID,
    STORE_ID,
    TRANSFER_STATUSES,
    LocationStock,
    StockLocation,
    StockTransfer,
    StockTransferBatch,
    StockTransferItem,
)
from app.models.notification import Notification  # noqa: F401
from app.models.vendor import (  # noqa: F401
    DAMAGE_REASONS,
    DAMAGE_STATUSES,
    SUPPLIER_PAYMENT_METHODS,
    DamageRecovery,
    DamageReport,
    RECOVERY_TYPES,
    PurchaseInvoice,
    PurchaseInvoiceLine,
    SupplierPayment,
    SupplierPaymentAllocation,
    Vendor,
)
from app.models.product import Product, Sale  # noqa: F401
from app.models.return_request import (  # noqa: F401
    ITEM_CONDITIONS,
    RESTOCKABLE_CONDITIONS,
    RETURN_REASONS,
    RETURN_EMAIL_KINDS,
    RETURN_EMAIL_STATUSES,
    RETURN_STATUSES,
    ReturnEmail,
    ReturnRequest,
)
from app.models.shift import CashierShift  # noqa: F401
from app.models.user import AuditLog, BusinessSettings, User, UserPage  # noqa: F401
