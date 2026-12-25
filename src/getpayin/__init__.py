"""Official Python SDK for the GetPayIn / GetPayIn payment integration API.

Wraps every integration endpoint (checkouts, payment operations, card tokens,
recurring mandates) and computes the order-sensitive HMAC-SHA256 signatures for
you, plus webhook signature verification. Server-side only — the ``hash_token``
signing secret must never reach a browser or mobile client.
"""

from __future__ import annotations

from ._version import __version__
from .client import GetpayinClient
from .config import HttpResponse, Transport
from .errors import (
    GetpayinApiError,
    GetpayinChargeAlreadySubmittedError,
    GetpayinChargeUnconfirmedError,
    GetpayinConfigError,
    GetpayinConflictError,
    GetpayinConnectionError,
    GetpayinError,
    GetpayinIdempotencyKeyError,
    GetpayinNotFoundError,
    GetpayinSignatureError,
    GetpayinValidationError,
)
from .record_types import (
    Customer,
    CustomersStats,
    CustomersStatsSeriesEntry,
    CustomerStats,
    CustomerStatsSeriesEntry,
    DeleteResult,
    Money,
    Page,
    PageMeta,
    Product,
    ProductsStats,
    ProductsStatsSeriesEntry,
    ProductStats,
    ProductStatsSeriesEntry,
    StatsRange,
    TopCustomerEntry,
    TopCustomers,
    TopProductEntry,
    TopProducts,
)
from .return_links import VerifiedReturnLink
from .types import (
    ChargeTokenResult,
    CreateInvoiceResult,
    CreateRecurringResult,
    CreateTokenizationResult,
    MandateActionResult,
    MandateStatusResult,
    PaymentResult,
    RefundResult,
    RevokeTokenResult,
    VccChargeResult,
    WebhookEvent,
    WebhookEventType,
)

__all__ = [
    "__version__",
    "GetpayinClient",
    "HttpResponse",
    "Transport",
    "GetpayinError",
    "GetpayinConfigError",
    "GetpayinApiError",
    "GetpayinNotFoundError",
    "GetpayinConflictError",
    "GetpayinIdempotencyKeyError",
    "GetpayinChargeAlreadySubmittedError",
    "GetpayinChargeUnconfirmedError",
    "GetpayinSignatureError",
    "GetpayinConnectionError",
    "GetpayinValidationError",
    "WebhookEvent",
    "WebhookEventType",
    "VerifiedReturnLink",
    "Customer",
    "CustomerStats",
    "CustomerStatsSeriesEntry",
    "CustomersStats",
    "CustomersStatsSeriesEntry",
    "DeleteResult",
    "Money",
    "Page",
    "PageMeta",
    "Product",
    "ProductStats",
    "ProductStatsSeriesEntry",
    "ProductsStats",
    "ProductsStatsSeriesEntry",
    "StatsRange",
    "TopCustomerEntry",
    "TopCustomers",
    "TopProductEntry",
    "TopProducts",
    "CreateInvoiceResult",
    "PaymentResult",
    "RefundResult",
    "VccChargeResult",
    "CreateTokenizationResult",
    "ChargeTokenResult",
    "RevokeTokenResult",
    "CreateRecurringResult",
    "MandateStatusResult",
    "MandateActionResult",
]
