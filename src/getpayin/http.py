"""Request execution: envelope handling, retries, and error mapping.

Retries transient failures (429, 5xx, connection errors, timeouts) with
exponential backoff and full jitter, honoring ``Retry-After`` when the server
sends it. A request is only ever replayed when doing so cannot double-charge:
GETs, requests carrying an ``Idempotency-Key``, and calls explicitly flagged
``replay_safe``. A bare ``vcc.charge`` or ``cards.charge`` is NEVER retried. The
resources pass a key only to endpoints that honor it; settle, void and reverse
never carry one, so they are never replayed.
"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse
from email.utils import parsedate_to_datetime
from time import time
from typing import Any, Dict, Mapping, Optional, Sequence

from ._version import __version__
from .config import HttpResponse, ResolvedConfig
from .errors import (
    GetpayinApiError,
    GetpayinChargeAlreadySubmittedError,
    GetpayinChargeUnconfirmedError,
    GetpayinConflictError,
    GetpayinConnectionError,
    GetpayinIdempotencyKeyError,
    GetpayinNotFoundError,
    GetpayinOutcomeUnknownError,
    GetpayinValidationError,
)

__all__ = ["execute", "USER_AGENT", "MAX_IDEMPOTENCY_KEY_LENGTH"]

_RETRY_MAX_DELAY_SECONDS = 8.0

#: The longest ``Idempotency-Key`` the API accepts, counted in characters.
MAX_IDEMPOTENCY_KEY_LENGTH = 64

#: The sentence GetPayIn gives when
#: a charge repeats an idempotency key whose first attempt was recorded without a
#: paid result. GetPayIn always sends this sentence in English, whatever the
#: request language.
_CHARGE_ALREADY_SUBMITTED_MESSAGE = (
    "This charge was already submitted with the same idempotency key."
)

#: The message for a success status whose body is not a JSON object holding a
#: ``data`` object, is a ``{"success": false}`` envelope, or holds a ``data``
#: object that lacks a required field or holds ``null`` for it, by the error that
#: carries it. The answer cannot be read, so
#: the call may have taken effect. The error keeps the real status, and the call
#: is never retried.
_UNKNOWN_OUTCOME_MESSAGES: dict[type[GetpayinApiError], str] = {
    GetpayinChargeUnconfirmedError: (
        "The server answered with a success status but a body without the expected data, so the "
        "outcome is unknown and the charge may have gone through. Check your records or "
        "wait for the webhook before you charge again."
    ),
    GetpayinOutcomeUnknownError: (
        "The server answered with a success status but a body without the expected data, so the "
        "outcome is unknown and the operation may have taken effect. Check the payment "
        "status or wait for the webhook before you try again."
    ),
}

_UNCONFIRMED_MESSAGE = (
    "The server answered with a success status but did not confirm the charge, so the "
    "outcome is unknown and the charge may have gone through. Check your records or wait "
    "for the webhook before you charge again."
)

#: A key a header can carry unchanged: printable ASCII (0x21 to 0x7E), with
#: spaces allowed only between visible characters, because a client strips them
#: from the ends of a header value and the key sent would differ from the key held.
_IDEMPOTENCY_KEY = re.compile(r"[\x21-\x7E](?:[\x20-\x7E]*[\x21-\x7E])?")

USER_AGENT = f"getpayin-python/{__version__} python/{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"


def execute(
    config: ResolvedConfig,
    *,
    method: str,
    path: str,
    body: Mapping[str, Any] | None = None,
    query: Optional[Mapping[str, str]] = None,
    idempotency_key: Optional[str] = None,
    replay_safe: Optional[bool] = None,
    envelope: bool = False,
    accept_statuses: Sequence[int] = (),
    unknown_outcome: type[GetpayinApiError] | None = None,
    bare_success: bool = False,
    confirm_success: bool = False,
    required_fields: Sequence[str] = (),
) -> Any:
    """Run a request and return the ``data`` payload of the success envelope.

    Raises :class:`GetpayinApiError` (or one of its subclasses) for a non-success
    response and :class:`GetpayinConnectionError` when the request never produced
    an HTTP response. A blank ``idempotency_key`` is no key: it is not sent and
    does not make the request retryable. A key the server would refuse is
    refused here with :class:`GetpayinValidationError`, before anything is sent.

    ``body`` is the JSON body of a POST or PATCH. ``query`` holds the parameters
    of a GET or DELETE, which have no body, so those methods carry the token and
    signature there, percent-encoded. ``envelope=True`` returns the whole success
    envelope instead of its ``data``, for answers that carry more beside it (a
    list's ``meta``). ``accept_statuses`` lists HTTP statuses, other than 2xx
    successes, whose body is an answer and not an error: the call returns the
    whole body, unparsed into ``data``. A charge that waits for the payer to
    authenticate answers 202 with ``success: false``. ``unknown_outcome`` names the
    error (a key of ``_UNKNOWN_OUTCOME_MESSAGES``) raised when a 2xx answer is not
    a JSON object holding a ``data`` object, or is a ``success: false`` envelope,
    for a call that may have moved money; its status is the real one.
    ``bare_success=True`` is for a call whose success answer carries no ``data``
    (``{"success": true, "message": ...}``): the whole body is returned, and a body
    that is not a JSON object with ``success`` true is still an error.
    ``confirm_success=True`` (with ``unknown_outcome``) raises that error, with the
    real status, for a 2xx answer that holds a ``data`` object but not ``success``
    true, and for any 202 the call does not list in ``accept_statuses``. A 202 that
    is listed is returned to the caller to read only when it is the
    ``requires_authentication`` step; any other listed 202 is raised too.
    ``required_fields`` (with ``unknown_outcome``) lists the ``data`` fields the
    server always sends for the call: a 2xx answer whose ``data`` lacks one, or holds
    ``null`` for it, raises that error with the real status.
    """
    _assert_idempotency_key(idempotency_key)

    keyed = _has_idempotency_key(idempotency_key)
    replayable = replay_safe if replay_safe is not None else (method == "GET" or keyed)
    max_attempts = config.max_retries + 1 if replayable else 1

    attempt = 1
    while True:
        try:
            return _attempt_request(
                config,
                method=method,
                path=path,
                body=body,
                query=query,
                idempotency_key=idempotency_key if keyed else None,
                envelope=envelope,
                accept_statuses=accept_statuses,
                unknown_outcome=unknown_outcome,
                bare_success=bare_success,
                confirm_success=confirm_success,
                required_fields=required_fields,
            )
        except (GetpayinApiError, GetpayinConnectionError) as error:
            if attempt >= max_attempts or not _is_transient(error):
                raise
            config.sleep(_backoff_seconds(config, error, attempt))
            attempt += 1


def _has_idempotency_key(key: str | None) -> bool:
    """Whether the request carries a usable key. The server treats a blank one as none."""
    return key is not None and key.strip() != ""


def _assert_idempotency_key(key: str | None) -> None:
    if key is None or (isinstance(key, str) and key.strip() == ""):
        return

    if not isinstance(key, str) or _IDEMPOTENCY_KEY.fullmatch(key) is None:
        raise GetpayinValidationError(
            "The idempotency key must be printable ASCII, with no space or control character "
            "at either end.",
            "idempotency_key",
        )

    if len(key) > MAX_IDEMPOTENCY_KEY_LENGTH:
        raise GetpayinValidationError(
            f"The idempotency key must not exceed {MAX_IDEMPOTENCY_KEY_LENGTH} characters.",
            "idempotency_key",
        )


def _is_transient(error: Exception) -> bool:
    if isinstance(error, GetpayinOutcomeUnknownError):
        return False
    if isinstance(error, GetpayinConnectionError):
        return True
    if isinstance(error, GetpayinApiError):
        return error.status == 429 or error.status >= 500
    return False


def _backoff_seconds(config: ResolvedConfig, error: Exception, attempt: int) -> float:
    if isinstance(error, GetpayinApiError) and error.retry_after_seconds is not None:
        return min(error.retry_after_seconds, _RETRY_MAX_DELAY_SECONDS)

    ceiling = min(
        config.retry_base_delay_seconds * (2 ** (attempt - 1)),
        _RETRY_MAX_DELAY_SECONDS,
    )

    return config.rng() * ceiling


def _attempt_request(
    config: ResolvedConfig,
    *,
    method: str,
    path: str,
    body: Mapping[str, Any] | None,
    query: Mapping[str, str] | None,
    idempotency_key: str | None,
    envelope: bool = False,
    accept_statuses: Sequence[int] = (),
    unknown_outcome: type[GetpayinApiError] | None = None,
    bare_success: bool = False,
    confirm_success: bool = False,
    required_fields: Sequence[str] = (),
) -> Any:
    url = _build_url(config.base_url, path, query)

    headers: Dict[str, str] = {"Accept": "application/json", "User-Agent": USER_AGENT}
    encoded_body: Optional[bytes] = None

    if method in ("POST", "PATCH"):
        headers["Content-Type"] = "application/json"
        encoded_body = json.dumps(body or {}).encode("utf-8")

    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key

    try:
        response = config.transport(method, url, headers, encoded_body, config.timeout)
    except Exception as error:  # noqa: BLE001 - any transport failure is a connection error
        raise GetpayinConnectionError(f"Request to {path} failed.", cause=error) from error

    return _handle_response(
        response,
        path,
        envelope,
        accept_statuses,
        unknown_outcome,
        bare_success,
        confirm_success,
        required_fields,
    )

_STEP_MESSAGE = (
    "The server asked for authentication without its details, or in an answer that is not "
    "the 202 step, so the outcome is unknown and the charge may have gone through. Check "
    "your records or wait for the webhook before you charge again."
)


def _misplaced_step(response: HttpResponse, parsed: Any, accept_statuses: Sequence[int]) -> bool:
    """Tell whether an answer names the authentication step but is not a valid one.

    The step is a 202 with ``success`` false, ``status`` ``requires_authentication``
    and a ``data`` object. Any other 2xx answer that carries that status, or a 202
    step with no ``data`` object, is unconfirmed.
    """
    if not isinstance(parsed, dict) or parsed.get("status") != "requires_authentication":
        return False

    genuine = response.status in accept_statuses and parsed.get("success") is False

    return not genuine or not isinstance(parsed.get("data"), dict)


def _is_unconfirmed_accepted(parsed: Any) -> bool:
    """Tell whether an accepted status answer is no authentication step.

    A charge that must be confirmed accepts a 202 only as the
    ``requires_authentication`` step. Any other 202 holding ``data`` is
    unconfirmed, whatever its ``success`` says, so a paid-looking body is not
    read as a paid charge.
    """
    return bool(parsed.get("status") != "requires_authentication")


def _handle_response(
    response: HttpResponse,
    path: str,
    envelope: bool = False,
    accept_statuses: Sequence[int] = (),
    unknown_outcome: type[GetpayinApiError] | None = None,
    bare_success: bool = False,
    confirm_success: bool = False,
    required_fields: Sequence[str] = (),
) -> Any:
    parsed = _safe_json_parse(response.text)
    ok = 200 <= response.status < 300

    accepted = response.status in accept_statuses

    if (
        ok
        and accept_statuses
        and confirm_success
        and unknown_outcome is not None
        and _misplaced_step(response, parsed, accept_statuses)
    ):
        raise unknown_outcome(_STEP_MESSAGE, status=response.status, raw=parsed)

    if accepted and _has_data(parsed, strict=True, envelope=False):
        if (
            confirm_success
            and unknown_outcome is not None
            and _is_unconfirmed_accepted(parsed)
        ):
            raise unknown_outcome(
                _UNCONFIRMED_MESSAGE, status=response.status, raw=parsed
            )

        return parsed

    if (
        ok
        and confirm_success
        and unknown_outcome is not None
        and not accepted
        and _has_data(parsed, strict=True, envelope=False)
        and (parsed.get("success") is not True or response.status == 202)
    ):
        raise unknown_outcome(_UNCONFIRMED_MESSAGE, status=response.status, raw=parsed)

    if ok and bare_success and isinstance(parsed, dict) and parsed.get("success") is True:
        return parsed

    if ok and unknown_outcome is not None and _is_failure_envelope(parsed):
        raise _unreadable_success(response, parsed, unknown_outcome)

    if (
        ok
        and unknown_outcome is not None
        and _has_data(parsed, strict=True, envelope=False)
        and _lacks_field(parsed["data"], required_fields)
    ):
        raise _unreadable_success(response, parsed, unknown_outcome)

    if ok and not _has_data(
        parsed, strict=unknown_outcome is not None, envelope=envelope
    ):
        if accepted or not _is_failure_envelope(parsed):
            raise _unreadable_success(response, parsed, unknown_outcome)

    if not ok or _is_failure_envelope(parsed):
        raise _to_api_error(
            response.status,
            parsed,
            response.text,
            _parse_retry_after(response.get_header("Retry-After")),
        )

    if envelope:
        return parsed

    if isinstance(parsed, dict) and "data" in parsed:
        return parsed["data"]

    return parsed


def _lacks_field(data: Mapping[str, Any], required_fields: Sequence[str]) -> bool:
    """Whether ``data`` lacks a field the server always sends, or holds ``null`` for it."""
    return any(data.get(field) is None for field in required_fields)


def _has_data(parsed: Any, *, strict: bool, envelope: bool) -> bool:
    """Whether a success body is a JSON object holding the ``data`` the call needs.

    ``strict`` is a call that may move money: its ``data`` must be an object. A
    read of one record needs an object too. A list read (``envelope``) needs the
    ``data`` list and the ``meta`` object that goes with it.
    """
    if not isinstance(parsed, dict):
        return False

    data = parsed.get("data")

    if envelope and not strict:
        return isinstance(data, list) and isinstance(parsed.get("meta"), dict)

    return isinstance(data, dict)


def _unreadable_success(
    response: HttpResponse, parsed: Any, unknown_outcome: type[GetpayinApiError] | None
) -> GetpayinApiError:
    """The error for a 2xx answer that does not hold the data the call needs.

    A call that may have moved money names an unknown-outcome error, with the real
    status. A read gets a plain :class:`GetpayinApiError`.
    """
    raw = parsed if parsed is not None else response.text

    if unknown_outcome is None:
        return GetpayinApiError(
            "The server answered with a success status but a body without the expected data.",
            status=response.status,
            raw=raw,
        )

    return unknown_outcome(
        _UNKNOWN_OUTCOME_MESSAGES[unknown_outcome], status=response.status, raw=raw
    )


def _build_url(base_url: str, path: str, query: Optional[Mapping[str, str]]) -> str:
    url = f"{base_url}{path}"
    if not query:
        return url
    return f"{url}?{urllib.parse.urlencode(dict(query))}"


def _safe_json_parse(text: str) -> Any:
    if text is None or text.strip() == "":
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def _is_failure_envelope(parsed: Any) -> bool:
    return isinstance(parsed, dict) and parsed.get("success") is False


def _to_api_error(
    status: int,
    parsed: Any,
    raw_text: str,
    retry_after_seconds: float | None,
) -> GetpayinApiError:
    envelope = parsed if isinstance(parsed, dict) else {}
    nested = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    message = _first_string(envelope.get("message"), nested.get("message")) or (
        f"GetPayIn API request failed with status {status}."
    )
    errors = envelope.get("errors") if isinstance(envelope.get("errors"), dict) else None
    params: dict[str, Any] = {
        "status": status,
        "errors": errors,
        "raw": parsed if parsed is not None else raw_text,
        "retry_after_seconds": retry_after_seconds,
    }

    if status == 404:
        return GetpayinNotFoundError(message, **params)

    if status == 409:
        return GetpayinConflictError(message, **params)

    if status == 422 and envelope.get("unconfirmed") is True:
        return GetpayinChargeUnconfirmedError(message, **params)

    key_reason = _first_error_of(errors, "idempotency_key") if status == 422 else None

    if key_reason is not None:
        return GetpayinIdempotencyKeyError(key_reason, **params)

    if status == 422 and message == _CHARGE_ALREADY_SUBMITTED_MESSAGE and not errors:
        return GetpayinChargeAlreadySubmittedError(message, **params)

    return GetpayinApiError(message, **params)


def _first_error_of(errors: Mapping[str, Any] | None, field: str) -> str | None:
    """The first message the server gave for one field, or ``None`` when it gave none."""
    value = errors.get(field) if errors is not None else None

    if isinstance(value, str) and value.strip() != "":
        return value

    if isinstance(value, list):
        return _first_string(*value)

    return None


def _first_string(*values: Any) -> Optional[str]:
    for value in values:
        if isinstance(value, str) and value.strip() != "":
            return value
    return None


def _parse_retry_after(value: Optional[str]) -> Optional[float]:
    """``Retry-After`` is delta-seconds or an HTTP date. Returns seconds."""
    if value is None or value.strip() == "":
        return None

    try:
        return max(0.0, float(value))
    except ValueError:
        pass

    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None

    if parsed is None:
        return None

    return max(0.0, parsed.timestamp() - time())
