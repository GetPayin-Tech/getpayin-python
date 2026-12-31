"""Exception hierarchy for the GetPayIn SDK.

Every failure raised by the SDK is a subclass of :class:`GetpayinError`, so a
caller can catch that to handle any GetPayIn failure generically, or narrow to a
subclass for specific handling.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

__all__ = [
    "GetpayinError",
    "GetpayinConfigError",
    "GetpayinApiError",
    "GetpayinNotFoundError",
    "GetpayinConflictError",
    "GetpayinIdempotencyKeyError",
    "GetpayinChargeAlreadySubmittedError",
    "GetpayinOutcomeUnknownError",
    "GetpayinChargeUnconfirmedError",
    "GetpayinSignatureError",
    "GetpayinConnectionError",
    "GetpayinValidationError",
]


class GetpayinError(Exception):
    """Base class for every error raised by the SDK."""

    def __init__(self, message: str, *, cause: Optional[BaseException] = None) -> None:
        super().__init__(message)
        self.message = message
        if cause is not None:
            self.__cause__ = cause


class GetpayinConfigError(GetpayinError):
    """Raised when the client is constructed with missing or invalid configuration.

    For example, an empty public/hash token or a non-positive timeout.
    """


class GetpayinApiError(GetpayinError):
    """Raised when the API responds with an error.

    The API returned either a non-2xx status or a ``{"success": false}``
    envelope. Carries the HTTP ``status``, the server-provided per-field
    ``errors`` mapping, and the ``raw`` response body (parsed, or the raw text if
    it was not valid JSON) for inspection.

    Use :attr:`is_idempotency_conflict` (409), :attr:`is_not_found` (404),
    :attr:`is_idempotency_key_rejected` (422 under ``idempotency_key``),
    :attr:`is_rate_limited` (429) and :attr:`is_forbidden` (403, for example card
    tokenization or recurring payments not enabled for the account) to branch on
    the common cases without matching on status codes. Those statuses are also
    raised as :class:`GetpayinNotFoundError`, :class:`GetpayinConflictError` and
    :class:`GetpayinIdempotencyKeyError`, which are still ``GetpayinApiError``
    instances; ``message`` always carries GetPayIn's own explanation.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int,
        errors: Optional[Mapping[str, Any]] = None,
        raw: Any = None,
        retry_after_seconds: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.errors = errors
        self.raw = raw
        #: Seconds the server asked us to wait before retrying, parsed from the
        #: ``Retry-After`` header (present on 429s). The SDK already honors this
        #: for replay-safe requests; it is exposed so callers can schedule their
        #: own retry of a request the SDK will not replay on its own.
        self.retry_after_seconds = retry_after_seconds

    @property
    def is_idempotency_conflict(self) -> bool:
        """True when the API answered 409.

        A refund or recurring request that reused a key or reference with
        different terms, or a delete refused because the record is still in use.
        ``message`` says which.
        """
        return self.status == 409

    @property
    def is_not_found(self) -> bool:
        """True when the API could not find what the request named (HTTP 404)."""
        return self.status == 404

    @property
    def is_idempotency_key_rejected(self) -> bool:
        """True when the API refused the ``Idempotency-Key`` (HTTP 422 under ``idempotency_key``).

        The key was already used for a different request, it is longer than 64
        characters, or the record it created was deleted since. Send a new key
        for a new request.
        """
        return self.status == 422 and self.errors is not None and "idempotency_key" in self.errors

    @property
    def is_rate_limited(self) -> bool:
        """True when the request was rate limited (HTTP 429)."""
        return self.status == 429

    @property
    def is_forbidden(self) -> bool:
        """True when the API forbade the request (HTTP 403).

        Typically because the relevant product (e.g. card tokenization or
        recurring payments) is not enabled for the integration's account.
        """
        return self.status == 403


class GetpayinNotFoundError(GetpayinApiError):
    """Raised when the API answers 404: what the request named does not exist for this integration.

    ``message`` is the server's explanation.
    """


class GetpayinConflictError(GetpayinApiError):
    """Raised when the API answers 409.

    A refund or a recurring request answers 409 when its key or reference was
    already used with different terms; a delete answers 409 while the record is
    still in use. ``message`` is the server's explanation, so show it to whoever
    can act on it.
    """


class GetpayinIdempotencyKeyError(GetpayinApiError):
    """Raised when the API refuses the ``Idempotency-Key`` with 422 under ``idempotency_key``.

    Depending on the integration, a payment (``invoices.create``,
    ``cards.charge``, ``vcc.charge``) answers a reused key with a different
    request this way, where an older integration instead gets the first payment
    back. Products and customers always refuse it. The same refusal covers a key
    longer than 64 characters and a key whose record was deleted since.

    ``message`` is the server's sentence about the key. Nothing was charged: send
    a new key for a new request, or the same key with the same request to read
    the first result again.
    """


class GetpayinOutcomeUnknownError(GetpayinApiError):
    """Raised when a money-moving call may have taken effect but its outcome is unknown.

    A ``payments.settle``, ``payments.void``, ``payments.reverse_authorization``
    or ``payments.refund`` answered 2xx with a body that is not a JSON object
    holding a ``data`` object, is a ``{"success": false}`` envelope, or holds a
    ``data`` object that lacks a field the call always gets (or holds ``null``
    for it). The server accepted the request, so the operation
    may have taken effect. ``status`` is the real HTTP status. It is not a
    failure. A charge raises the subclasses :class:`GetpayinChargeUnconfirmedError`
    and :class:`GetpayinChargeAlreadySubmittedError`.

    A cut-off body or a timeout is a :class:`GetpayinConnectionError`, not this
    error. For a call the SDK never retries, a connection error also means the
    outcome is unknown.

    Treat the outcome as unknown. Call ``payments.check_status`` or wait for the
    webhook before you try again. The SDK never retries any error in this family.
    """


class GetpayinChargeAlreadySubmittedError(GetpayinOutcomeUnknownError):
    """Raised when a charge is answered with 422 "This charge was already submitted ...".

    The full message is "This charge was already submitted with the same
    idempotency key." and there are no field errors. A first attempt under this
    key was recorded, usually because an earlier attempt timed out or its answer
    was lost. A ``vcc.charge`` with no key that repeats the same card, amount,
    currency and purpose shortly after an earlier one gets it too. It is not a decline: that
    attempt may still be running, or waiting for the payer, and may yet succeed.

    Treat the outcome as unknown. Check the payment against your own records or
    wait for its webhook before you charge again, and use a new key for a new
    charge. The SDK never retries this answer.
    """


class GetpayinChargeUnconfirmedError(GetpayinOutcomeUnknownError):
    """Raised when a charge may have gone through but its outcome is unknown.

    Three cases. ``vcc.charge`` is answered with 422 and ``unconfirmed: true``
    (the server also gives it the code ``charge_unconfirmed``). Or
    ``cards.charge``, ``cards.complete_authentication`` or ``vcc.charge`` is
    answered with a 2xx status and a body that is not a JSON object holding a
    ``data`` object, is a ``{"success": false}`` envelope (the 202
    ``requires_authentication`` step of ``cards.charge`` is returned, not
    raised), or holds a ``data`` object that lacks a required field or holds
    ``null`` for one; ``status`` is then the real 2xx status. Or one of those
    three charges is answered with a 2xx status and a ``data`` object but
    without ``success`` true (a ``cards.charge`` 202 that is not the
    ``requires_authentication`` step is one); ``status`` is the real status.

    The bank never answered, or an earlier attempt for the same card and amount
    is still unanswered, so the card may already have been charged. It is not a
    decline.

    Treat the outcome as unknown. Check the payment against your own records or
    wait for its webhook before you charge again. The SDK never retries this
    answer.
    """


class GetpayinSignatureError(GetpayinError):
    """Raised by :meth:`Webhooks.verify` when a webhook signature does not match."""

    def __init__(self, message: str = "Webhook signature verification failed.") -> None:
        super().__init__(message)


class GetpayinConnectionError(GetpayinError):
    """Raised when the request never produced an HTTP response.

    A network failure, DNS error, or the configured timeout elapsing before the
    server replied.
    """


class GetpayinValidationError(GetpayinError):
    """Raised before a request leaves the SDK, when the parameters cannot make a valid call.

    Carries ``field``, the SDK name of the offending input, so a caller can point
    at its own input rather than parse a message.
    """

    def __init__(self, message: str, field: str) -> None:
        super().__init__(message)
        self.field = field
