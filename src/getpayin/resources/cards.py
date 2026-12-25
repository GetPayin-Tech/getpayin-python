"""Hosted card tokenization and stored-card charges."""

from __future__ import annotations

from typing import Optional, Union

from .._field_orders import CARD_CHARGE, CARD_REVOKE, TOKENIZATION_CREATE
from ..types import ChargeTokenResult, CreateTokenizationResult, RevokeTokenResult
from ._base import Resource

__all__ = ["Cards"]

Numeric = Union[int, float, str]


class Cards(Resource):
    def create_tokenization(
        self,
        *,
        first_name: str,
        last_name: str,
        email: Optional[str] = None,
        customer_reference: Optional[str] = None,
        external_reference: Optional[str] = None,
        order_title: Optional[str] = None,
        currency: Optional[str] = None,
        redirection_url: Optional[str] = None,
        webhook_url: Optional[str] = None,
    ) -> CreateTokenizationResult:
        """Open a hosted card tokenization (``POST /api/v2/integration/tokens/init``).

        No card data is sent to this call: the payer enters the card on
        GetPayIn's checkout, which keeps your server out of card-data scope. The
        card is authorized for one unit of currency to prove it is live and
        released at once. You receive the reusable card token on the signed
        ``card_token.created`` webhook (or ``card_token.failed`` when it could
        not be stored), and charge it later with :meth:`charge`. Send the payer
        to ``tokenization_url``.

        The currency is sent upper-cased, as GetPayIn reads it. Pass
        ``external_reference`` to make a retry of your own safe: the same
        reference returns the run already opened, or the card it produced. The
        call carries no ``Idempotency-Key``, so the SDK does not retry it on its
        own. Refused with 403 when card saving is not enabled for the account.
        """
        data = self._post(
            TOKENIZATION_CREATE,
            {
                "first_name": first_name,
                "last_name": last_name,
                "email": email,
                "customer_reference": customer_reference,
                "external_reference": external_reference,
                "order_title": order_title,
                "currency": currency,
                "redirection_url": redirection_url,
                "webhook_url": webhook_url,
            },
        )

        return CreateTokenizationResult(
            tokenization_id=data["tokenization_id"],
            tokenization_url=data["tokenization_url"],
            verification_amount=data["verification_amount"],
            verification_currency=data["verification_currency"],
            external_reference=data.get("external_reference"),
            status=data["status"],
            card_token=data.get("card_token"),
            expires_at=str(data["expires_at"]),
        )

    def charge(
        self,
        *,
        card_token: str,
        initiator: str,
        first_name: str,
        last_name: str,
        currency: str,
        price: Numeric,
        product: str,
        country: str,
        address: str,
        city: str,
        email: Optional[str] = None,
        reference_number: Optional[str] = None,
        us_state: Optional[str] = None,
        canada_state: Optional[str] = None,
        postal_code: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> ChargeTokenResult:
        """Charge a previously vaulted card (``POST /api/v2/integration/tokens/charge``).

        ``initiator`` is ``"merchant"`` or ``"customer"``.

        A declined charge raises :class:`~getpayin.GetpayinApiError` with status
        422 and the gateway's reason in ``message``. A repeated charge can raise
        :class:`~getpayin.GetpayinChargeAlreadySubmittedError`: the first attempt
        was recorded and its outcome is unknown, so check your records or the
        webhook before you charge again. The SDK never retries a charge without
        an ``idempotency_key``, and never retries that answer.
        """
        data = self._post(
            CARD_CHARGE,
            {
                "card_token": card_token,
                "initiator": initiator,
                "first_name": first_name,
                "last_name": last_name,
                "email": email,
                "currency": currency,
                "price": price,
                "product": product,
                "reference_number": reference_number,
                "country": country,
                "address": address,
                "city": city,
                "us_state": us_state,
                "canada_state": canada_state,
                "postal_code": postal_code,
            },
            idempotency_key=idempotency_key,
        )

        return ChargeTokenResult(
            invoice_id=data["invoice_id"],
            invoice_number=data["invoice_number"],
            amount=data["amount"],
            currency=data["currency"],
            paid_status=data["paid_status"],
            card_token=data["card_token"],
        )

    def revoke(self, *, card_token: str) -> RevokeTokenResult:
        """Revoke a vaulted card token (``POST /api/v2/integration/tokens/revoke``)."""
        data = self._post(CARD_REVOKE, {"card_token": card_token})

        return RevokeTokenResult(message=data.get("message") or "Token revoked.")
