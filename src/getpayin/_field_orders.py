"""The signed-field registry.

Each :class:`EndpointSpec` lists the request fields for one endpoint in the EXACT
order GetPayIn concatenates them when it rebuilds the HMAC signature (the
documented field order of the endpoint, minus ``token``/``signature``, and minus
``payment_mode`` which is sent but not signed). Getting this order right is the
whole job of the SDK.

Rules encoded here, mirroring the server:

* Absent optional fields (``None`` at call time) are skipped entirely,
  contributing nothing to the body or the signature.
* ``signed=False`` fields (``payment_mode``, ``iframe``) are sent in the body but
  excluded from the signature.
* ``country_state_block`` adds the per-country state fields right after the field
  named by ``country_state_after`` (or after the last field when none is named):
  US -> ``us_state``, ``postal_code``; CA -> ``canada_state``, ``postal_code``.
* ``idempotent`` marks an endpoint that honors the ``Idempotency-Key`` header.
  Only on those does a key make a request safe to retry, and only those are sent
  the key: the API does not read it on settle, void and reverse, so a replay of one
  of those after a lost answer could act twice.
* ``operation`` is the route name the server gives the endpoint. Version 2
  signatures are bound to it, so a signature made for one endpoint never
  verifies on another.
* ``skip_blank`` fields are treated as not sent when they are empty after
  trimming; ``uppercase`` fields are upper-cased the way the server does before
  it verifies; ``items`` marks the list of saved products a payment may carry,
  which signs after every other field.

Because the SDK uses snake_case parameters that match the wire names, each field
is a single name that is both the keyword argument and the wire key.
"""

from __future__ import annotations

from dataclasses import dataclass, field

__all__ = [
    "FieldSpec",
    "EndpointSpec",
    "INVOICE_CREATE",
    "PAYMENT_VOID",
    "PAYMENT_REFUND",
    "PAYMENT_SETTLE",
    "PAYMENT_REVERSE_AUTHORIZATION",
    "PAYMENT_CHECK_STATUS",
    "VCC_CHARGE",
    "TOKENIZATION_CREATE",
    "CARD_CHARGE",
    "CARD_AUTHENTICATION_SETUP",
    "CARD_AUTHENTICATION_COMPLETE",
    "CARD_REVOKE",
    "RECURRING_CREATE",
]


@dataclass(frozen=True)
class FieldSpec:
    """One request field: its snake_case wire name and how it is signed."""

    name: str
    signed: bool = True
    uppercase: bool = False
    skip_blank: bool = False
    items: bool = False


@dataclass(frozen=True)
class EndpointSpec:
    """One endpoint's signing contract: path, operation, ordered fields, state block."""

    path: str
    operation: str
    fields: tuple[FieldSpec, ...]
    country_state_block: bool = field(default=False)
    country_state_after: str | None = None
    idempotent: bool = False


def _f(*names: str) -> tuple[FieldSpec, ...]:
    return tuple(FieldSpec(name) for name in names)


INVOICE_CREATE = EndpointSpec(
    path="/api/v2/integration/init",
    operation="integration.v2.init",
    idempotent=True,
    fields=(
        *_f(
            "first_name",
            "last_name",
            "email",
            "order_title",
            "order_amount",
            "address",
            "city",
            "country",
            "state",
            "currency",
            "redirection_url",
            "webhook_url",
            "order_details",
        ),
        FieldSpec("customer_id", skip_blank=True),
        FieldSpec("items", items=True),
        FieldSpec("payment_mode", signed=False),
        FieldSpec("iframe", signed=False),
        FieldSpec("installments_enabled", signed=False),
        FieldSpec("installments", signed=False),
        FieldSpec("tokenize", signed=False),
        FieldSpec("tokenization_consent_text", signed=False),
        FieldSpec("mode", signed=False),
        FieldSpec("external_reference", signed=False),
        FieldSpec("return_state", signed=False),
    ),
)

_INVOICE_ID = FieldSpec("invoice_id")

PAYMENT_VOID = EndpointSpec(
    path="/api/integration/void",
    operation="integration.void",
    fields=(_INVOICE_ID,),
)

PAYMENT_REFUND = EndpointSpec(
    path="/api/integration/refund",
    idempotent=True,
    operation="integration.refund",
    fields=(_INVOICE_ID, FieldSpec("amount")),
)

PAYMENT_SETTLE = EndpointSpec(
    path="/api/integration/settle",
    operation="integration.settle",
    fields=(_INVOICE_ID, FieldSpec("amount")),
)

PAYMENT_REVERSE_AUTHORIZATION = EndpointSpec(
    path="/api/integration/reverse-authorization",
    operation="integration.reverse-authorization",
    fields=(_INVOICE_ID,),
)

PAYMENT_CHECK_STATUS = EndpointSpec(
    path="/api/integration/check-status",
    operation="integration.check-status",
    fields=(_INVOICE_ID,),
)

VCC_CHARGE = EndpointSpec(
    path="/api/v2/integration/vcc/charge",
    idempotent=True,
    operation="integration.v2.vcc.charge",
    country_state_block=True,
    country_state_after="city",
    fields=(
        *_f(
            "first_name",
            "last_name",
            "email",
            "phone",
            "currency_id",
            "price",
            "product",
            "reference_number",
            "card_number",
            "card_expiry_month",
            "card_expiry_year",
            "card_cvv",
            "country",
            "address",
            "city",
        ),
        FieldSpec("items", items=True),
    ),
)

#: Opens a hosted card tokenization. No card data is sent: the payer enters the
#: card on GetPayIn's checkout. Every field is signed, in the documented field order.
#: GetPayIn upper-cases ``currency`` before it checks the signature, so the SDK
#: does too.
TOKENIZATION_CREATE = EndpointSpec(
    path="/api/v2/integration/tokens/init",
    operation="integration.v2.tokens.init",
    fields=(
        *_f(
            "first_name",
            "last_name",
            "email",
            "customer_reference",
            "external_reference",
            "order_title",
        ),
        FieldSpec("currency", uppercase=True),
        *_f("redirection_url", "webhook_url"),
    ),
)

#: Charges a stored card. The fields sign in the documented field order: the billing
#: block, the per-country state fields right after ``city``, then the payer-device
#: and 3-D Secure fields, then ``items`` last.
CARD_CHARGE = EndpointSpec(
    path="/api/v2/integration/tokens/charge",
    operation="integration.v2.tokens.charge",
    idempotent=True,
    country_state_block=True,
    country_state_after="city",
    fields=(
        *_f(
            "card_token",
            "initiator",
            "first_name",
            "last_name",
            "email",
            "currency",
            "price",
            "product",
            "reference_number",
            "country",
            "address",
            "city",
            "cvv",
            "customer_ip",
            "user_agent",
            "device_fingerprint_id",
            "authentication_return_url",
            "authentication_challenge",
            "authentication_reference_id",
        ),
        FieldSpec("items", items=True),
    ),
)

#: The first step of a 3-D Secure charge: profile the payer's device. Nothing is charged.
CARD_AUTHENTICATION_SETUP = EndpointSpec(
    path="/api/v2/integration/tokens/authentication/setup",
    operation="integration.v2.tokens.authentication.setup",
    fields=_f("card_token", "reference"),
)

#: The last step of a 3-D Secure charge: finish the charge the issuer paused.
CARD_AUTHENTICATION_COMPLETE = EndpointSpec(
    path="/api/v2/integration/tokens/authentication/complete",
    operation="integration.v2.tokens.authentication.complete",
    fields=_f("card_token", "invoice_id", "authentication_transaction_id"),
)

CARD_REVOKE = EndpointSpec(
    path="/api/v2/integration/tokens/revoke",
    operation="integration.v2.tokens.revoke",
    fields=(FieldSpec("card_token"),),
)

RECURRING_CREATE = EndpointSpec(
    path="/api/v2/integration/recurring/init",
    idempotent=True,
    operation="integration.v2.recurring.init",
    fields=_f(
        "first_name",
        "last_name",
        "email",
        "order_title",
        "order_amount",
        "currency",
        "cadence_interval",
        "cadence_count",
        "total_cycles",
        "end_date",
        "consent_text",
        "external_reference",
        "redirection_url",
        "webhook_url",
    ),
)
