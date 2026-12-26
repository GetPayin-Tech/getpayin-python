"""Payment operations on an existing invoice."""

from __future__ import annotations

from typing import Any, Mapping, Optional, Union

from .._field_orders import (
    PAYMENT_CHECK_STATUS,
    PAYMENT_REFUND,
    PAYMENT_REVERSE_AUTHORIZATION,
    PAYMENT_SETTLE,
    PAYMENT_VOID,
)
from ..errors import GetpayinOutcomeUnknownError
from ..types import PaymentResult, RefundResult
from ._base import Resource

__all__ = ["Payments"]

Numeric = Union[int, float, str]

#: The ``data`` fields the server always sends for a void, refund, settle and reversal.
#: ``auth_code`` and ``refund_amount`` are sent too, but may be ``null``, so they stay optional.
_PAYMENT_FIELDS = ("invoice_id", "paid_status")


class Payments(Resource):
    def void(self, *, invoice_id: Numeric) -> PaymentResult:
        """Void a paid invoice (``POST /api/integration/void``).

        Never retried: the API does not read an ``Idempotency-Key`` here, so a
        replay could act twice. A 2xx answer whose body is not a JSON object holding a
        ``data`` object, is a ``{"success": false}`` envelope, or has a ``data`` object
        without ``invoice_id`` or ``paid_status`` (or holding ``null`` for one), raises
        :class:`~getpayin.GetpayinOutcomeUnknownError` with the real status: the void may have taken
        effect, so call :meth:`check_status` before you try again.
        """
        return _payment(
            self._post(
                PAYMENT_VOID,
                {"invoice_id": invoice_id},
                unknown_outcome=GetpayinOutcomeUnknownError,
                required_fields=_PAYMENT_FIELDS,
            )
        )

    def refund(
        self,
        *,
        invoice_id: Numeric,
        amount: Numeric,
        idempotency_key: Optional[str] = None,
    ) -> RefundResult:
        """Refund a paid invoice, full or partial (``POST /api/integration/refund``).

        Pass ``idempotency_key`` to make retries safe: the API honors it here, and
        the same key with different terms is refused with 409. ``refund_amount``
        is returned as the server sends it, in major units (``10.5`` for a
        refund of ``"10.50"``), and is never rounded or cut. A 2xx answer whose
        body is not a JSON object holding a ``data`` object, is a
        ``{"success": false}`` envelope, or has a ``data`` object without
        ``invoice_id`` or ``paid_status`` (or holding ``null`` for one), raises
        :class:`~getpayin.GetpayinOutcomeUnknownError` with the real status:
        the refund may have gone through, so call :meth:`check_status` before you refund again.
        """
        data = self._post(
            PAYMENT_REFUND,
            {"invoice_id": invoice_id, "amount": amount},
            idempotency_key=idempotency_key,
            unknown_outcome=GetpayinOutcomeUnknownError,
            required_fields=_PAYMENT_FIELDS,
        )

        return RefundResult(
            invoice_id=data["invoice_id"],
            paid_status=data["paid_status"],
            auth_code=data.get("auth_code"),
            refund_amount=data.get("refund_amount"),
        )

    def settle(self, *, invoice_id: Numeric, amount: Numeric) -> PaymentResult:
        """Capture an authorized invoice (``POST /api/integration/settle``).

        Never retried: the API does not read an ``Idempotency-Key`` here, so a
        replay after a lost answer could capture twice. If the answer is lost,
        call :meth:`check_status` before you capture again. A 2xx answer whose body
        is not a JSON object holding a ``data`` object, is a
        ``{"success": false}`` envelope, or has a ``data`` object without
        ``invoice_id`` or ``paid_status`` (or holding ``null`` for one), raises
        :class:`~getpayin.GetpayinOutcomeUnknownError` with the real status
        for the same reason.
        """
        return _payment(
            self._post(
                PAYMENT_SETTLE,
                {"invoice_id": invoice_id, "amount": amount},
                unknown_outcome=GetpayinOutcomeUnknownError,
                required_fields=_PAYMENT_FIELDS,
            )
        )

    def reverse_authorization(self, *, invoice_id: Numeric) -> PaymentResult:
        """Reverse an authorization hold (``POST /api/integration/reverse-authorization``).

        Never retried: the API does not read an ``Idempotency-Key`` here.
        A 2xx answer whose body is not a JSON object holding a ``data`` object,
        is a ``{"success": false}`` envelope, or has a ``data`` object without
        ``invoice_id`` or ``paid_status`` (or holding ``null`` for one), raises
        :class:`~getpayin.GetpayinOutcomeUnknownError` with the real status:
        the reversal may have taken effect, so call :meth:`check_status` before you try again.
        """
        return _payment(
            self._post(
                PAYMENT_REVERSE_AUTHORIZATION,
                {"invoice_id": invoice_id},
                unknown_outcome=GetpayinOutcomeUnknownError,
                required_fields=_PAYMENT_FIELDS,
            )
        )

    def check_status(self, *, invoice_id: Numeric) -> PaymentResult:
        """Query the current gateway status of an invoice.

        ``POST /api/integration/check-status``. A pure read despite being a POST,
        so it is retried on transient failures. A 2xx answer without a ``data``
        object raises :class:`~getpayin.GetpayinApiError` with the real status.
        """
        return _payment(
            self._post(PAYMENT_CHECK_STATUS, {"invoice_id": invoice_id}, replay_safe=True)
        )


def _payment(data: Mapping[str, Any]) -> PaymentResult:
    return PaymentResult(
        invoice_id=data["invoice_id"],
        paid_status=data["paid_status"],
        auth_code=data.get("auth_code"),
    )
