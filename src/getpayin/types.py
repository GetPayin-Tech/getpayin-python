"""Public result types and the webhook event catalogue.

Resource methods accept snake_case keyword arguments and return the dataclasses
below (snake_case attributes). ``raw`` on a webhook event holds the full decoded
payload.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

__all__ = [
    "WebhookEventType",
    "HostedFieldsHandoff",
    "CreateInvoiceResult",
    "PaymentResult",
    "RefundResult",
    "VccChargeResult",
    "CreateTokenizationResult",
    "ChargeTokenResult",
    "ChargeTokenAuthenticationRequired",
    "SetupAuthenticationResult",
    "RevokeTokenResult",
    "CreateRecurringResult",
    "MandateStatusResult",
    "PayEarlyResult",
    "MandateActionResult",
    "WebhookEvent",
]


class WebhookEventType:
    """Every webhook event type GetPayIn can deliver."""

    INVOICE_PAID = "invoice.paid"
    INVOICE_NOT_PAID = "invoice.not_paid"
    INVOICE_VOIDED = "invoice.voided"
    INVOICE_REFUNDED = "invoice.refunded"
    INVOICE_AUTHORIZATION_REVERSED = "invoice.authorization_reversed"
    INVOICE_AUTHORIZED = "invoice.authorized"
    SUBSCRIPTION_ACTIVATED = "subscription.activated"
    SUBSCRIPTION_CHARGED = "subscription.charged"
    SUBSCRIPTION_PAYMENT_FAILED = "subscription.payment_failed"
    SUBSCRIPTION_SUSPENDED = "subscription.suspended"
    SUBSCRIPTION_CANCELLED = "subscription.cancelled"
    SUBSCRIPTION_COMPLETED = "subscription.completed"
    INSTALLMENT_PLAN_ACTIVATED = "installment.plan_activated"
    INSTALLMENT_CHARGED = "installment.charged"
    INSTALLMENT_PAYMENT_FAILED = "installment.payment_failed"
    INSTALLMENT_PLAN_SUSPENDED = "installment.plan_suspended"
    INSTALLMENT_PLAN_COMPLETED = "installment.plan_completed"
    VCC_PAYMENT_SUCCESS = "vcc.payment_success"
    VCC_PAYMENT_FAILED = "vcc.payment_failed"
    CARD_TOKEN_CHARGE_SUCCEEDED = "card_token.charge_succeeded"
    CARD_TOKEN_CHARGE_FAILED = "card_token.charge_failed"
    CARD_TOKEN_CREATED = "card_token.created"
    CARD_TOKEN_FAILED = "card_token.failed"


@dataclass(frozen=True)
class HostedFieldsHandoff:
    """What a page needs to mount the hosted card fields (``mode="fields"``)."""

    client_token: str
    sdk_url: str
    origin: str
    expires_at: str


@dataclass(frozen=True)
class CreateInvoiceResult:
    """A created checkout.

    ``external_reference`` is present when the call sent one, as the server
    stored it. ``tokenization_id`` is present when the call asked to keep the
    card (``tokenize=True``). ``fields`` is present with ``mode="fields"``;
    ``checkout_url`` comes back either way and stays the fallback.
    """

    checkout_url: str
    invoice_id: int
    expires_at: str
    external_reference: str | None = None
    tokenization_id: str | None = None
    fields: HostedFieldsHandoff | None = None


@dataclass(frozen=True)
class PaymentResult:
    invoice_id: int
    paid_status: str
    auth_code: Optional[str] = None


@dataclass(frozen=True)
class RefundResult:
    invoice_id: int
    paid_status: str
    auth_code: Optional[str] = None
    refund_amount: Optional[float] = None


@dataclass(frozen=True)
class VccChargeResult:
    """A card charged through ``vcc.charge``.

    ``amount`` is the invoice total in hundredths of the currency's major unit
    (the ``price`` you send times 100, or the total of the ``items``), for every
    currency. It does not include fees passed on to the customer. The SDK returns
    it as the server sent it and converts nothing.
    """

    invoice_id: int
    invoice_number: str
    amount: int
    currency: str
    paid_status: str


@dataclass(frozen=True)
class CreateTokenizationResult:
    """A hosted tokenization the payer completes on GetPayIn's checkout.

    Send the payer to ``tokenization_url``. The card token arrives on the signed
    ``card_token.created`` webhook (``card_token.failed`` when the card could not
    be stored), not in this answer.
    """

    tokenization_id: str
    tokenization_url: str
    verification_amount: float
    verification_currency: str
    status: str
    expires_at: str
    external_reference: str | None = None
    card_token: str | None = None


@dataclass(frozen=True)
class ChargeTokenResult:
    """A charge of a stored card that went through the gateway.

    ``requires_authentication`` is always ``False`` here; it tells this result
    apart from :class:`ChargeTokenAuthenticationRequired`.

    ``amount`` is the invoice total in hundredths of the currency's major unit
    (the ``price`` you send times 100, or the total of the ``items``), for every
    currency. On ``cards.charge`` and ``cards.complete_authentication`` it includes
    any fees your account passes on to the customer. The SDK returns it as the
    server sent it and converts nothing.
    """

    invoice_id: int
    invoice_number: str
    amount: int
    currency: str
    paid_status: str
    card_token: str
    requires_authentication: bool = False


@dataclass(frozen=True)
class ChargeTokenAuthenticationRequired:
    """A charge the issuer holds for the payer to authenticate (HTTP 202).

    Nothing was charged and nothing was declined. Show the payer the issuer's
    page by posting ``access_token`` to ``step_up_url``; when the payer returns,
    call ``cards.complete_authentication`` with ``invoice_id`` and
    ``authentication_transaction_id``. ``requires_authentication`` is always
    ``True`` here.
    """

    invoice_id: int
    card_token: str
    step_up_url: str
    access_token: str
    authentication_transaction_id: str
    message: str | None = None
    requires_authentication: bool = True


@dataclass(frozen=True)
class SetupAuthenticationResult:
    """The device-data collection step of a 3-D Secure charge."""

    card_token: str
    reference_id: str
    access_token: str
    device_data_collection_url: str


@dataclass(frozen=True)
class RevokeTokenResult:
    message: str


@dataclass(frozen=True)
class CreateRecurringResult:
    checkout_url: str
    mandate_id: str
    invoice_id: int
    expires_at: str


@dataclass(frozen=True)
class MandateStatusResult:
    mandate_id: str
    status: str
    amount: int
    completed_cycles: int
    total_cycles: Optional[int] = None
    next_charge_at: Optional[str] = None


@dataclass(frozen=True)
class PayEarlyResult:
    """A checkout for an installment plan's early payment."""

    checkout_url: str
    mandate_id: str
    invoice_id: int
    intent: str
    amount: int
    currency: str
    cycle: int
    expires_at: str


@dataclass(frozen=True)
class MandateActionResult:
    """Result of cancel/pause/resume — the new mandate status plus the raw body."""

    status: Optional[str]
    raw: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class WebhookEvent:
    """A verified webhook event with snake_case fields; ``raw`` holds the body.

    ``signature_version`` says what vouched for it. At version 2 every signed
    field is authenticated, the event name included. At version 1 only
    ``success``, ``invoice_id`` and ``invoice_status`` are: ``event`` and
    ``message`` are ``None``, and what the payload claims is on
    ``unverified_event`` and ``unverified_message``. The rest stay on ``raw``.

    ``event_triggered_at``, ``timezone``, ``auth_code``, ``refund_amount`` and
    ``refund_currency`` are delivered outside both signatures: read them as
    information, not as something the signature vouched for. ``refund_amount`` is
    in major units, as delivered, and each partial refund is its own
    ``invoice.refunded`` webhook, so confirm the amount against your own records.

    The card fields are filled only on ``card_token.created``, and only once the
    card was actually saved: a ``card_token.failed`` event carries the
    tokenisation and nothing else.
    """

    signature_version: int
    success: bool
    raw: dict[str, Any]
    event: str | None = None
    unverified_event: str | None = None
    unverified_message: str | None = None
    invoice_id: int | None = None
    invoice_status: str | None = None
    message: str | None = None
    auth_code: str | None = None
    refund_amount: str | float | None = None
    refund_currency: str | None = None
    mandate_id: str | None = None
    external_reference: str | None = None
    subscription_status: str | None = None
    event_triggered_at: str | None = None
    timezone: str | None = None
    tokenization_id: str | None = None
    card_token: str | None = None
    card_brand: str | None = None
    card_last4: str | None = None
    card_exp_month: str | None = None
    card_exp_year: str | None = None
