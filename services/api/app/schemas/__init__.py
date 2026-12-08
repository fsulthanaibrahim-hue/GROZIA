"""Pydantic request and response bodies, one module per area (`from app.schemas import CheckoutIn` works for all)."""
from app.schemas.accounts import (  # noqa: F401
    DENOMINATIONS,
    CashCorrectionIn,
    CashMovementIn,
    CashVerificationIn,
    ExpenseIn,
    VoidIn,
)
from app.schemas.alerts import AlertRuleIn  # noqa: F401
from app.schemas.billing import (  # noqa: F401
    BillItemIn,
    CheckoutIn, QuoteIn,
    DiscountApprovalIn,
    HeldBillIn,
    OptionalReasonIn,
    PaymentIn,
    PrintBillIn,
    ReasonIn,
    ShiftCloseIn,
    ShiftOpenIn,
)
from app.schemas.common import MOBILE_ERROR, MOBILE_RE, MONEY, ROLE_NAMES, check_discount, check_mobile  # noqa: F401
from app.schemas.complaint import COMPLAINT_CATEGORIES, ComplaintCreate, ComplaintStatusUpdate  # noqa: F401
from app.schemas.customer import CreditCustomerIn, CustomerContactUpdate, CustomerCreate, CustomerUpdate  # noqa: F401
from app.schemas.product import (  # noqa: F401
    IMAGE_URL_ERROR,
    REMOVED_CATEGORIES,
    OpeningStockIn,
    ProductCreate,
    check_image_url,
)
from app.schemas.returns import (  # noqa: F401
    CancelReturnIn,
    CompleteReturnIn,
    EmailRetryIn,
    RemarksIn,
    RequiredTextIn,
    ReturnBatchIn,
    ReturnRequestIn,
)
