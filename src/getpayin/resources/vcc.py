"""Server-to-server raw-card charges."""

from __future__ import annotations

from typing import Any, Mapping, Sequence, Union

from .._field_orders import VCC_CHARGE
from .._validation import refuse_together_with_items, require_present
from ..errors import GetpayinChargeUnconfirmedError
from ..types import VccChargeResult
from ._base import Resource

__all__ = ["Vcc"]

Numeric = Union[int, float, str]
Items = Sequence[Mapping[str, Any]]

#: The ``data`` fields the server always sends for a successful raw-card charge.
_VCC_FIELDS = ("invoice_id", "invoice_number", "amount", "currency", "paid_status")


class Vcc(Resource):
    def charge(
        self,
        *,
        first_name: str,
        last_name: str,
        card_number: str,
        card_expiry_month: Numeric,
        card_expiry_year: Numeric,
        country: str,
        address: str,
        city: str,
        currency_id: Numeric | None = None,
        price: Numeric | None = None,
        product: str | None = None,
        items: Items | None = None,
        email: str | None = None,
        phone: str | None = None,
        reference_number: str | None = None,
        card_cvv: str | None = None,
        us_state: str | None = None,
        canada_state: str | None = None,
        postal_code: str | None = None,
        idempotency_key: str | None = None,
    ) -> VccChargeResult:
        """Charge raw card data directly (``POST /api/v2/integration/vcc/charge``).

        Sending PAN/CVV through your server puts it in PCI scope — prefer the
        hosted checkout or card tokens where possible. For ``country="US"`` pass
        ``us_state`` + ``postal_code``; for ``"CA"`` pass ``canada_state`` +
        ``postal_code``.

        Pass ``items`` (saved products, each ``{"product_id": ..., "quantity":
        ...}``) to charge them instead of ``price`` and ``product``; the products'
        currency is used, so ``currency_id`` becomes optional. Without ``items``,
        ``currency_id``, ``price`` and ``product`` are required.

        A declined card raises :class:`~getpayin.GetpayinApiError` (status 422)
        carrying the gateway's reason. Treat a decline as an answer, not a failed
        attempt: retrying under a fresh ``idempotency_key`` asks the issuer the
        same question again and opens another invoice. Reuse the same
        ``idempotency_key`` to replay an earlier outcome rather than charge twice.

        Not every 422 is a decline. When the bank never answered, or an earlier
        attempt for the same card and amount is still unanswered, the call raises
        :class:`~getpayin.GetpayinChargeUnconfirmedError`: the card may already be
        charged, so check your records or wait for the webhook before you charge
        again. A 2xx answer whose body is not a JSON object holding a ``data``
        object, is a ``{"success": false}`` envelope, is any 202 (a 202 here is never an
        authentication step), or has a ``data`` object that lacks ``invoice_id``,
        ``invoice_number``, ``amount``, ``currency`` or ``paid_status`` (or holds
        ``null`` for one), raises the same error with the real status. The
        ``amount`` of the result is the invoice total in hundredths of the currency's
        major unit (the ``price`` times 100, or the total of the ``items``), without
        fees passed on to the customer. A repeated charge can also raise
        :class:`~getpayin.GetpayinChargeAlreadySubmittedError`. Neither is ever
        retried by the SDK.
        """
        params = {
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "phone": phone,
            "currency_id": currency_id,
            "price": price,
            "product": product,
            "reference_number": reference_number,
            "card_number": card_number,
            "card_expiry_month": card_expiry_month,
            "card_expiry_year": card_expiry_year,
            "card_cvv": card_cvv,
            "country": country,
            "address": address,
            "city": city,
            "us_state": us_state,
            "canada_state": canada_state,
            "postal_code": postal_code,
            "items": items,
        }

        _assert_vcc_params(params)

        data = self._post(
            VCC_CHARGE,
            params,
            idempotency_key=idempotency_key,
            unknown_outcome=GetpayinChargeUnconfirmedError,
            confirm_success=True,
            required_fields=_VCC_FIELDS,
        )

        return VccChargeResult(
            invoice_id=data["invoice_id"],
            invoice_number=data["invoice_number"],
            amount=data["amount"],
            currency=data["currency"],
            paid_status=data["paid_status"],
        )


def _assert_vcc_params(params: dict[str, Any]) -> None:
    """Refuse a charge the server would answer with a 422, naming the SDK field that is wrong.

    ``price`` and ``product`` are refused next to ``items``, and ``currency_id``,
    ``price`` and ``product`` are required without it.
    """
    if params["items"] is not None:
        refuse_together_with_items(params, ("price", "product"))
    else:
        require_present(
            params, ("currency_id", "price", "product"), "unless you pass `items`"
        )
