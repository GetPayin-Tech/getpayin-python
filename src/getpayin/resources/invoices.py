"""Checkout invoices."""

from __future__ import annotations

from typing import Any, Mapping, Sequence, Union

from .._field_orders import INVOICE_CREATE
from .._sign_request import is_blank
from .._validation import refuse, refuse_together_with_items, require_present
from ..types import CreateInvoiceResult, HostedFieldsHandoff
from ._base import Resource

__all__ = ["Invoices"]

Numeric = Union[int, float, str]
Items = Sequence[Mapping[str, Any]]

_MIN_INSTALLMENTS = 2
_MAX_INSTALLMENTS = 24


class Invoices(Resource):
    def create(
        self,
        *,
        first_name: str | None = None,
        last_name: str | None = None,
        email: str | None = None,
        order_title: str | None = None,
        order_amount: Numeric | None = None,
        currency: str | None = None,
        customer_id: str | None = None,
        items: Items | None = None,
        address: str | None = None,
        city: str | None = None,
        country: str | None = None,
        state: str | None = None,
        redirection_url: str | None = None,
        webhook_url: str | None = None,
        order_details: str | None = None,
        payment_mode: str | None = None,
        iframe: bool | None = None,
        installments_enabled: bool | None = None,
        installments: int | None = None,
        tokenize: bool | None = None,
        tokenization_consent_text: str | None = None,
        mode: str | None = None,
        external_reference: str | None = None,
        return_state: str | None = None,
        idempotency_key: str | None = None,
    ) -> CreateInvoiceResult:
        """Create an invoice and return a temporary signed checkout URL.

        ``POST /api/v2/integration/init``. Redirect the payer to ``checkout_url``.
        ``redirection_url``/``webhook_url`` must be HTTPS URLs on the
        integration's registered domain, and ``redirection_url`` must not
        contain a ``#fragment``.

        Pass ``customer_id`` to charge a saved customer: ``first_name``,
        ``last_name`` and ``email`` become optional, and stay required without
        it. A blank ``customer_id`` is not sent and not signed. Pass ``items``
        (1 to 50 saved products, each ``{"product_id": ..., "quantity": ...}``
        with a whole quantity from 1 to 10000) to charge saved products: they
        replace ``order_title`` and ``order_amount``, which are then refused, and
        ``currency`` becomes optional (the products' currency is used). A call
        the server would refuse for a missing or conflicting field raises
        :class:`~getpayin.GetpayinValidationError` first.

        ``payment_mode`` (``capture`` or ``authorize``), ``iframe``,
        ``installments_enabled`` and ``installments`` (2 to 24), ``tokenize``,
        ``tokenization_consent_text``, ``mode`` (``redirect`` or ``fields``),
        ``external_reference`` (your own id for the order, a string of at most
        255 characters) and ``return_state`` (a value you choose, up to 128
        letters, digits, ``-`` and ``_``) are sent in the request body but
        excluded from the signature.

        Pass ``tokenize=True`` to keep the payer's card as well as charging it;
        the result then carries a ``tokenization_id`` and the card arrives on the
        ``card_token.created`` webhook. With ``mode="fields"`` it also needs
        ``tokenization_consent_text``. Pass ``mode="fields"`` to collect the card
        on your own page; the result then also carries a ``fields`` block.

        Pass ``idempotency_key`` to make a retry safe. Depending on the
        integration, a reused key with a different request returns the first
        invoice or is refused with
        :class:`~getpayin.GetpayinIdempotencyKeyError` (422).
        """
        params = {
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "order_title": order_title,
            "order_amount": order_amount,
            "currency": currency,
            "customer_id": customer_id,
            "items": items,
            "address": address,
            "city": city,
            "country": country,
            "state": state,
            "redirection_url": redirection_url,
            "webhook_url": webhook_url,
            "order_details": order_details,
            "payment_mode": payment_mode,
            "iframe": iframe,
            "installments_enabled": installments_enabled,
            "installments": installments,
            "tokenize": tokenize,
            "tokenization_consent_text": tokenization_consent_text,
            "mode": mode,
            "external_reference": external_reference,
            "return_state": return_state,
        }

        _assert_invoice_params(params)

        data = self._post(INVOICE_CREATE, params, idempotency_key=idempotency_key)

        return CreateInvoiceResult(
            checkout_url=data["checkout_url"],
            invoice_id=data["invoice_id"],
            expires_at=str(data["expires_at"]),
            external_reference=_text_or_none(data.get("external_reference")),
            tokenization_id=_text_or_none(data.get("tokenization_id")),
            fields=_handoff(data.get("fields")),
        )


def _text_or_none(value: Any) -> str | None:
    return None if value is None else str(value)


def _handoff(raw: Any) -> HostedFieldsHandoff | None:
    if not raw:
        return None

    return HostedFieldsHandoff(
        client_token=raw["client_token"],
        sdk_url=raw["sdk_url"],
        origin=raw["origin"],
        expires_at=str(raw["expires_at"]),
    )


def _assert_invoice_params(params: dict[str, Any]) -> None:
    """Refuse a call the server would answer with a 422, naming the SDK field that is wrong.

    The payer fields the call needs when it names no customer, the order fields
    it needs without items and refuses with them, an external reference that is
    not text, installments, and the consent text hosted fields need to keep a
    card.
    """
    if is_blank(params["customer_id"]):
        require_present(
            params, ("first_name", "last_name", "email"), "unless you pass a `customer_id`"
        )

    if params["items"] is not None:
        refuse_together_with_items(params, ("order_title", "order_amount"))
    else:
        require_present(
            params, ("order_title", "order_amount", "currency"), "unless you pass `items`"
        )

    reference = params["external_reference"]

    if reference is not None and not isinstance(reference, str):
        refuse("`external_reference` must be a string.", "external_reference")

    _assert_installments(params["installments_enabled"], params["installments"])

    if (
        params["tokenize"] is True
        and params["mode"] == "fields"
        and is_blank(params["tokenization_consent_text"])
    ):
        refuse(
            'Saving a card with `mode="fields"` requires `tokenization_consent_text`: '
            "the exact wording the payer agreed to.",
            "tokenization_consent_text",
        )


def _assert_installments(enabled: Any, installments: Any) -> None:
    if enabled is True and installments is None:
        refuse("`installments` is required when `installments_enabled` is true.", "installments")

    if installments is not None and (
        not isinstance(installments, int)
        or isinstance(installments, bool)
        or not _MIN_INSTALLMENTS <= installments <= _MAX_INSTALLMENTS
    ):
        refuse(
            f"`installments` must be a whole number from {_MIN_INSTALLMENTS} to "
            f"{_MAX_INSTALLMENTS}.",
            "installments",
        )
