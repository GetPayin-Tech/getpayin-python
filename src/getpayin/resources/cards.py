"""Hosted card tokenization and stored-card charges."""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence, Union

from .._field_orders import (
    CARD_AUTHENTICATION_COMPLETE,
    CARD_AUTHENTICATION_SETUP,
    CARD_CHARGE,
    CARD_REVOKE,
    TOKENIZATION_CREATE,
)
from .._sign_request import is_blank
from .._trim import server_trim
from .._validation import refuse, refuse_together_with_items, require_present
from ..errors import GetpayinChargeUnconfirmedError
from ..types import (
    ChargeTokenAuthenticationRequired,
    ChargeTokenResult,
    CreateTokenizationResult,
    RevokeTokenResult,
    SetupAuthenticationResult,
)
from ._base import Resource

__all__ = ["Cards"]

Numeric = Union[int, float, str]
Items = Sequence[Mapping[str, Any]]

#: The ``data`` fields the server always sends for a successful token charge, in
#: ``tokens/charge`` and ``tokens/authentication/complete``.
_CHARGE_FIELDS = (
    "invoice_id",
    "invoice_number",
    "amount",
    "currency",
    "paid_status",
    "card_token",
)

#: The ``data`` fields the server always sends with a ``requires_authentication`` step.
_STEP_FIELDS = (
    "invoice_id",
    "card_token",
    "step_up_url",
    "access_token",
    "authentication_transaction_id",
)

_CVV = re.compile(r"[0-9]{3,4}")


class Cards(Resource):
    def create_tokenization(
        self,
        *,
        first_name: str,
        last_name: str,
        email: str | None = None,
        customer_reference: str | None = None,
        external_reference: str | None = None,
        order_title: str | None = None,
        currency: str | None = None,
        redirection_url: str | None = None,
        webhook_url: str | None = None,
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
        currency: str | None = None,
        price: Numeric | None = None,
        product: str | None = None,
        items: Items | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        email: str | None = None,
        reference_number: str | None = None,
        country: str | None = None,
        address: str | None = None,
        city: str | None = None,
        us_state: str | None = None,
        canada_state: str | None = None,
        postal_code: str | None = None,
        cvv: str | None = None,
        customer_ip: str | None = None,
        user_agent: str | None = None,
        device_fingerprint_id: str | None = None,
        authentication_return_url: str | None = None,
        authentication_reference_id: str | None = None,
        authentication_challenge: str | None = None,
        idempotency_key: str | None = None,
    ) -> ChargeTokenResult | ChargeTokenAuthenticationRequired:
        """Charge a previously vaulted card (``POST /api/v2/integration/tokens/charge``).

        ``initiator`` is ``"merchant"`` or ``"customer"``. The cardholder name
        and the billing address are optional. Pass ``items`` (saved products,
        each ``{"product_id": ..., "quantity": ...}``) to charge them instead of
        ``price`` and ``product``; ``currency`` then becomes optional. Pass
        ``cvv``, ``customer_ip``, ``user_agent`` and ``device_fingerprint_id`` when
        the payer is present, for the gateway's checks. For ``country="US"`` pass
        ``us_state`` and ``postal_code``; for ``"CA"`` pass ``canada_state`` and
        ``postal_code``.

        To ask for 3-D Secure, run the flow below. A charge that sends no
        authentication fields never resolves to an authentication step.

        1. Call :meth:`setup_authentication`, and load its
           ``device_data_collection_url`` in the payer's browser with its
           ``access_token``.
        2. Call ``charge`` with ``authentication_reference_id`` set to the
           ``reference_id`` and ``authentication_return_url`` set to where the
           issuer returns the payer. ``authentication_challenge`` is
           ``"preference"`` or ``"mandate"``.
        3. If the answer is a :class:`~getpayin.ChargeTokenAuthenticationRequired`
           (``requires_authentication`` is ``True``), show the payer the issuer's
           page: post ``access_token`` to ``step_up_url``. Nothing was charged and
           nothing was declined. This answer is returned, not raised.
        4. When the payer returns, call :meth:`complete_authentication` with the
           ``invoice_id`` and ``authentication_transaction_id`` of that answer.

        A declined charge, including a failed authentication, raises
        :class:`~getpayin.GetpayinApiError` with status 422 and the gateway's
        reason in ``message`` (``raw["reason_code"]`` has its code). It has no
        invoice id; do not retry it as if it were a transient failure. A repeated
        charge can raise :class:`~getpayin.GetpayinChargeAlreadySubmittedError`:
        the first attempt was recorded and its outcome is unknown, so check your
        records or the webhook before you charge again. A 2xx answer whose body is
        not a JSON object holding a ``data`` object, that is a ``{"success": false}``
        envelope (only the 202 ``requires_authentication`` step above, with all
        five of its details, is returned), that holds a ``data`` object without
        ``success`` true, or whose ``data`` lacks ``invoice_id``, ``invoice_number``,
        ``amount``, ``currency``, ``paid_status`` or ``card_token`` (or holds
        ``null`` for one), raises
        :class:`~getpayin.GetpayinChargeUnconfirmedError` with the real status: the
        charge may have gone through, so check before you charge again. The SDK
        never retries a charge without an ``idempotency_key``, and never retries any
        of those answers. A 202 that is not the step raises the same error, and so
        does a step that lacks one of its five details or an answer that carries the
        status ``requires_authentication`` in any other form. The ``amount`` of the
        result is the invoice total in hundredths of the currency's major unit (the
        ``price`` times 100, or the total of the ``items``), fees passed on to the
        customer included.
        """
        params = {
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
            "cvv": cvv,
            "customer_ip": customer_ip,
            "user_agent": user_agent,
            "device_fingerprint_id": device_fingerprint_id,
            "authentication_return_url": authentication_return_url,
            "authentication_challenge": authentication_challenge,
            "authentication_reference_id": authentication_reference_id,
            "items": items,
        }

        _assert_charge_params(params)

        answer = self._post(
            CARD_CHARGE,
            params,
            idempotency_key=idempotency_key,
            envelope=True,
            accept_statuses=(202,),
            unknown_outcome=GetpayinChargeUnconfirmedError,
            confirm_success=True,
            required_fields=_CHARGE_FIELDS,
        )

        if isinstance(answer, dict) and answer.get("status") == "requires_authentication":
            return _to_authentication_required(answer)

        if answer.get("success") is not True:
            raise GetpayinChargeUnconfirmedError(
                "The server answered 202 without asking for authentication, so the outcome is "
                "unknown and the charge may have gone through. Check your records or wait for "
                "the webhook before you charge again.",
                status=202,
                raw=answer,
            )

        data = answer["data"]

        return _to_charge_result(data)

    def setup_authentication(
        self, *, card_token: str, reference: str | None = None
    ) -> SetupAuthenticationResult:
        """Begin 3-D Secure on a saved card.

        ``POST /api/v2/integration/tokens/authentication/setup``. Nothing is
        charged. Load the returned ``device_data_collection_url`` in the payer's
        browser with the ``access_token``, then pass ``reference_id`` as
        ``authentication_reference_id`` to :meth:`charge`. The call carries no
        idempotency key and the SDK does not retry it.
        """
        data = self._post(
            CARD_AUTHENTICATION_SETUP, {"card_token": card_token, "reference": reference}
        )

        return SetupAuthenticationResult(
            card_token=data["card_token"],
            reference_id=data["reference_id"],
            access_token=data["access_token"],
            device_data_collection_url=data["device_data_collection_url"],
        )

    def complete_authentication(
        self,
        *,
        card_token: str,
        invoice_id: Numeric,
        authentication_transaction_id: str,
    ) -> ChargeTokenResult:
        """Finish a charge the issuer paused for the payer.

        ``POST /api/v2/integration/tokens/authentication/complete``. Pass the
        ``invoice_id`` and ``authentication_transaction_id`` from the
        :class:`~getpayin.ChargeTokenAuthenticationRequired` answer once the payer
        is back. A failed authentication raises :class:`~getpayin.GetpayinApiError`
        with status 422. A 2xx answer whose body is not a JSON object holding a
        ``data`` object, is a ``{"success": false}`` envelope, is any 202, or has a
        ``data`` object that lacks ``invoice_id``, ``invoice_number``, ``amount``,
        ``currency``, ``paid_status`` or ``card_token`` (or holds ``null`` for
        one), raises
        :class:`~getpayin.GetpayinChargeUnconfirmedError` with the real status:
        the charge may have gone through. The ``amount`` of the result is the same
        invoice total as on :meth:`charge`, fees passed on to the customer
        included. The call carries no idempotency key and the SDK does not retry
        it.
        """
        data = self._post(
            CARD_AUTHENTICATION_COMPLETE,
            {
                "card_token": card_token,
                "invoice_id": invoice_id,
                "authentication_transaction_id": authentication_transaction_id,
            },
            unknown_outcome=GetpayinChargeUnconfirmedError,
            confirm_success=True,
            required_fields=_CHARGE_FIELDS,
        )

        return _to_charge_result(data)

    def revoke(self, *, card_token: str) -> RevokeTokenResult:
        """Revoke a saved card token (``POST /api/v2/integration/tokens/revoke``).

        The server answers ``{"success": true, "message": "Token revoked."}`` with
        no ``data``, so that body is the success. A 2xx body that is not a JSON
        object with ``success`` true raises :class:`~getpayin.GetpayinApiError`.
        """
        answer = self._post(CARD_REVOKE, {"card_token": card_token}, bare_success=True)
        message = answer.get("message")

        return RevokeTokenResult(
            message=message if isinstance(message, str) and message else "Token revoked."
        )


def _to_charge_result(data: Mapping[str, Any]) -> ChargeTokenResult:
    return ChargeTokenResult(
        invoice_id=data["invoice_id"],
        invoice_number=data["invoice_number"],
        amount=data["amount"],
        currency=data["currency"],
        paid_status=data["paid_status"],
        card_token=data["card_token"],
    )


def _is_scalar(value: Any) -> bool:
    return isinstance(value, (str, int, float)) and not isinstance(value, bool)


def _to_authentication_required(answer: Mapping[str, Any]) -> ChargeTokenAuthenticationRequired:
    """Read the authentication step, or raise when the server left its details out.

    The step needs ``invoice_id``, ``card_token``, ``step_up_url``,
    ``access_token`` and ``authentication_transaction_id``, each present and a
    non-null string or number. A 202 that asks for authentication without them
    cannot be completed, and the charge may have gone through, so it raises
    :class:`~getpayin.GetpayinChargeUnconfirmedError` with status 202.
    """
    data = answer["data"]

    if not all(_is_scalar(data.get(field)) for field in _STEP_FIELDS):
        raise GetpayinChargeUnconfirmedError(
            "The server answered 202 and asked for authentication without its details, so "
            "the outcome is unknown and the charge may have gone through. Check your "
            "records or wait for the webhook before you charge again.",
            status=202,
            raw=answer,
        )

    return ChargeTokenAuthenticationRequired(
        invoice_id=data["invoice_id"],
        card_token=data["card_token"],
        step_up_url=data["step_up_url"],
        access_token=data["access_token"],
        authentication_transaction_id=data["authentication_transaction_id"],
        message=answer.get("message"),
    )


def _assert_charge_params(params: dict[str, Any]) -> None:
    """Refuse a charge the server would answer with a 422, naming the SDK field that is wrong.

    The price, product and currency a charge needs without ``items`` and refuses
    with them, the two 3-D Secure fields that go together, a challenge that is
    not one of the two the server knows, and a security code that is not 3 or 4
    digits (the message never repeats the code).
    """
    if params["items"] is not None:
        refuse_together_with_items(params, ("price", "product"))
    else:
        require_present(params, ("currency", "price", "product"), "unless you pass `items`")

    return_url = params["authentication_return_url"]
    reference = params["authentication_reference_id"]

    if is_blank(return_url) != is_blank(reference):
        refuse(
            "`authentication_return_url` and `authentication_reference_id` go together. "
            "Call `cards.setup_authentication` first for the reference id.",
            "authentication_reference_id" if is_blank(reference) else "authentication_return_url",
        )

    challenge = params["authentication_challenge"]

    if challenge is not None and challenge not in ("preference", "mandate"):
        refuse(
            '`authentication_challenge` must be "preference" or "mandate".',
            "authentication_challenge",
        )

    cvv = params["cvv"]

    if not is_blank(cvv) and _CVV.fullmatch(server_trim(str(cvv))) is None:
        refuse("`cvv` must be 3 or 4 digits.", "cvv")
