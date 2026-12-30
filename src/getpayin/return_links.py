"""Verification of the address a payer is sent back to after paying.

Both the browser redirect to your ``redirection_url`` and the return link of a
mobile app integration carry ``success``, ``invoice_id``, ``invoice_status``,
``message`` and, when you created the payment with an ``external_reference``,
``external_reference``, all signed. They also carry ``signature`` (version 1)
and ``signature_v2``. ``state`` (your ``return_state``) is added after the signatures and is not
covered by them. Other fields on the link are not verified.

A payer controls their own browser, so never mark an order paid from a return
link alone when a webhook can confirm it: verify the link to show the right
page, and let the webhook be the record.

Reading the query string
------------------------

The verifier reads the query string itself and splits it on ``&`` only. Python's
own ``urllib.parse.parse_qsl`` may also split on ``;`` on older interpreters, so
a raw ``;`` in the query is refused, which keeps every Python version and
framework reading the same values (GetPayIn percent-encodes every ``;`` it
writes as ``%3B``). A ``+``
and a ``%20`` both decode to a space, as ``parse_qsl`` and the Django and
Starlette query parsers decode them. A repeated parameter the verifier reads is
refused rather than resolved to one of its values, and so is a ``#`` in a string
or bytes you give it, because a browser never sends a fragment to your server.
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass
from typing import Any, Mapping, Union

from ._core_fields import has_valid_core_shape
from .config import ResolvedConfig
from .errors import GetpayinSignatureError, GetpayinValidationError
from .signature import build_signature, build_signature_v2, signatures_equal

__all__ = ["ReturnLinks", "VerifiedReturnLink", "ReturnLinkInput"]

#: A return link in any of the forms you may be holding: the full address (a web
#: page's ``https://...`` or an app's ``myapp://...`` deep link), just its query
#: string (text or the bytes of an ASGI ``query_string``), a parsed
#: ``urlsplit``/``urlparse`` result, or the query parameters as a mapping. A
#: mapping may be a plain dict, the ``parse_qs`` shape (one-element lists), a
#: Django ``QueryDict``, a Starlette ``QueryParams`` or a Werkzeug ``MultiDict``.
ReturnLinkInput = Union[
    str,
    bytes,
    urllib.parse.SplitResult,
    urllib.parse.ParseResult,
    Mapping[str, Any],
]

#: Parameters the signatures cover, in the order version 1 signs them.
_SIGNED_PARAMETERS = ("success", "invoice_id", "invoice_status", "message", "external_reference")

#: Parameters that must not be repeated: a repeat could be read either way.
_SINGLE_VALUE_PARAMETERS = frozenset(
    _SIGNED_PARAMETERS + ("signature", "signature_v2", "state", "auth_code", "card_token")
)

_FAILED = "Return link signature verification failed."
_CONTEXTS = ("redirect", "app_return")
_DIGITS = re.compile(r"[0-9]+")
_SCHEME_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")

#: Passed as ``expected_state`` by default: the key is absent, so the check is skipped.
_OMITTED: Any = object()


@dataclass(frozen=True)
class VerifiedReturnLink:
    """A return link whose signature verified.

    ``signature_version`` 2 means ``success``, ``invoice_id``, ``invoice_status``,
    ``message`` and ``external_reference`` are all authenticated. At version 1
    only ``success``, ``invoice_id`` and ``invoice_status`` are: ``message`` is
    ``None`` and the text the link claims is on ``unverified_message``, and
    ``external_reference`` is ``None`` (read it from ``raw``, knowing it is not
    authenticated there).

    ``state`` travels outside both signatures and is yours to compare, which
    ``expected_state`` does for you. ``unverified_auth_code`` and
    ``unverified_card_token`` are read from the link as it came and are not
    covered by either signature. Other fields on the link are not verified:
    act on the webhook for anything beyond the outcome.
    """

    signature_version: int
    success: bool
    invoice_id: int
    invoice_status: str
    raw: dict[str, str]
    message: str | None = None
    unverified_message: str | None = None
    external_reference: str | None = None
    state: str | None = None
    unverified_auth_code: str | None = None
    unverified_card_token: str | None = None


class ReturnLinks:
    """Verify a return link against the integration ``hash_token``."""

    def __init__(self, config: ResolvedConfig) -> None:
        self._config = config

    def verify(
        self,
        link: ReturnLinkInput,
        *,
        context: str,
        hash_token: str | None = None,
        expected_state: Any = _OMITTED,
        require_signature_v2: bool = True,
    ) -> VerifiedReturnLink:
        """Verify a return link and return its fields.

        Raises :class:`GetpayinSignatureError` when a signature is missing or
        does not match, when the link repeats or malforms a parameter the
        verifier reads, or when ``expected_state`` is given and the link's
        ``state`` differs.

        ``context`` is ``"redirect"`` for the address the payer's browser
        returns to and ``"app_return"`` for a mobile app's return link. Version
        2 signatures name the link they were made for, so a signature from one
        never verifies as the other.

        ``expected_state`` is the ``return_state`` you sent when you created the
        payment. When you pass it, the link's ``state`` must equal it, and a
        value that is ``None`` or empty is refused (it usually means the state
        you stored was lost, and skipping the check would accept any state).
        Leave the argument out to skip the check.

        When the link carries ``signature_v2`` it must verify, and a mismatch is
        never retried against version 1. A link with no ``signature_v2`` is
        refused unless you pass ``require_signature_v2=False``, which checks
        ``signature`` instead, and then only against the exact shape the server
        sends; that result leaves ``message`` as ``None``, see
        :class:`VerifiedReturnLink`.
        """
        if context not in _CONTEXTS:
            raise GetpayinValidationError('context must be "redirect" or "app_return".', "context")

        secret = self._secret(hash_token)
        params = _parameters(link)
        provided_v2 = params.get("signature_v2")

        if provided_v2 is not None:
            _assert_core_fields_present(params)

            try:
                expected = build_signature_v2(context, _signed_fields(params), secret)
            except UnicodeEncodeError as error:
                raise GetpayinSignatureError(_FAILED) from error

            if not signatures_equal(expected, provided_v2):
                raise GetpayinSignatureError(_FAILED)

            _assert_expected_state(params, expected_state)

            return _to_link(params, 2)

        if require_signature_v2:
            raise GetpayinSignatureError("Return link is missing signature_v2.")

        provided = params.get("signature")
        if provided is None or provided == "":
            raise GetpayinSignatureError("Return link is missing a signature.")

        if not has_valid_core_shape(
            params.get("success"),
            params.get("invoice_id"),
            params.get("invoice_status"),
            params.get("message"),
        ):
            raise GetpayinSignatureError("Return link does not have the expected shape.")

        try:
            expected_v1 = _signature_v1(params, secret)
        except UnicodeEncodeError as error:
            raise GetpayinSignatureError(_FAILED) from error

        if not signatures_equal(expected_v1, provided):
            raise GetpayinSignatureError(_FAILED)

        _assert_expected_state(params, expected_state)

        return _to_link(params, 1)

    def is_valid(
        self,
        link: ReturnLinkInput,
        *,
        context: str,
        hash_token: str | None = None,
        expected_state: Any = _OMITTED,
        require_signature_v2: bool = True,
    ) -> bool:
        """Non-throwing variant of :meth:`verify`."""
        try:
            self.verify(
                link,
                context=context,
                hash_token=hash_token,
                expected_state=expected_state,
                require_signature_v2=require_signature_v2,
            )
            return True
        except GetpayinSignatureError:
            return False

    def _secret(self, override: str | None) -> str:
        if override is None:
            return self._config.hash_token

        if not isinstance(override, str) or override.strip() == "":
            raise GetpayinValidationError(
                "hash_token must be a non-empty string when you override it.", "hash_token"
            )

        return override


def _signed_fields(params: Mapping[str, str]) -> dict[str, str]:
    """The signed fields exactly as GetPayIn signs them.

    The four core fields (a ``message`` the link does not carry was signed as
    empty, because an empty message is dropped from the query string) and
    ``external_reference`` only when the link has one.
    """
    fields = {name: params[name] for name in _SIGNED_PARAMETERS if name in params}
    fields.setdefault("message", "")

    return fields


def _signature_v1(params: Mapping[str, str], hash_token: str) -> str:
    fields = _signed_fields(params)

    ordered = [fields[name] for name in _SIGNED_PARAMETERS if name in fields]

    return build_signature(ordered, hash_token)


def _assert_core_fields_present(params: Mapping[str, str]) -> None:
    """Refuse a version 2 link that lacks a field the verified result reports.

    The server always signs ``success``, ``invoice_id`` and ``invoice_status``.
    Only ``message`` may be missing, because an empty one is dropped from the
    query.
    """
    for name in ("success", "invoice_id", "invoice_status"):
        if name not in params:
            raise GetpayinSignatureError(f'Return link is missing "{name}".')


def _assert_expected_state(params: Mapping[str, str], expected: Any) -> None:
    """Compare the link's ``state`` with the one you sent, in constant time.

    A link with no ``state`` fails when one was expected. An ``expected_state``
    that is ``None`` or empty is refused rather than skipped.
    """
    if expected is _OMITTED:
        return

    if not isinstance(expected, str) or expected == "":
        raise GetpayinSignatureError("Return link expected_state is empty.")

    actual = params.get("state")

    if actual is None or not signatures_equal(actual, expected):
        raise GetpayinSignatureError("Return link state does not match the expected state.")


def _to_link(params: Mapping[str, str], version: int) -> VerifiedReturnLink:
    invoice_id = params.get("invoice_id", "")

    if _DIGITS.fullmatch(invoice_id) is None:
        raise GetpayinSignatureError("Return link invoice_id is not a whole number.")

    message = params.get("message", "")

    return VerifiedReturnLink(
        signature_version=version,
        success=params.get("success") == "1",
        invoice_id=int(invoice_id),
        invoice_status=params.get("invoice_status", ""),
        message=message if version == 2 else None,
        unverified_message=message if version == 1 else None,
        external_reference=params.get("external_reference") if version == 2 else None,
        state=params.get("state"),
        unverified_auth_code=params.get("auth_code"),
        unverified_card_token=params.get("card_token"),
        raw=dict(params),
    )


def _parameters(link: ReturnLinkInput) -> dict[str, str]:
    """The link's query parameters as one value each.

    A parameter the signatures or the ``state`` depend on that appears twice is
    refused: a framework may keep the first value, the last, or a list, so a
    link that repeats one could verify against one value and be acted on with
    another.
    """
    params: dict[str, str] = {}

    for name, value in _pairs(link):
        if name in _SINGLE_VALUE_PARAMETERS and name in params:
            raise GetpayinSignatureError(f'Return link repeats the "{name}" parameter.')

        params[name] = value

    return params


def _pairs(link: ReturnLinkInput) -> list[tuple[str, str]]:
    if isinstance(link, (urllib.parse.SplitResult, urllib.parse.ParseResult)):
        return _query_pairs(link.query)

    if isinstance(link, bytes):
        return _text_pairs(link.decode("latin-1"))

    if isinstance(link, str):
        return _text_pairs(link)

    if isinstance(link, Mapping):
        return _mapping_pairs(link)

    raise GetpayinSignatureError("Return link is not a string, bytes or a mapping of parameters.")


def _text_pairs(text: str) -> list[tuple[str, str]]:
    """The pairs of a link given as text.

    A URL (it starts with ``scheme://``) or a path (it starts with ``/``) is cut
    at its first ``?`` and the query is what follows. Anything else is a bare
    query string and is read whole, so a value that holds ``://`` does not make
    it a URL, and a raw ``?`` in it is refused rather than read as the start of
    a query. One leading ``?`` with nothing before it (the form of a browser's
    ``location.search``) is the start of that query and is dropped; a second
    ``?`` is refused.

    A ``#`` anywhere is refused. A browser never sends a fragment to a server,
    so a link a server received has none, and a link that has one was not
    received as it was sent.
    """
    if "#" in text:
        raise GetpayinSignatureError('Return link contains a "#".')

    is_address = _SCHEME_URL.match(text) is not None or text.startswith("/")

    if not is_address:
        return _query_pairs(text[1:] if text.startswith("?") else text)

    return _query_pairs(text.partition("?")[2])


def _query_pairs(query: str) -> list[tuple[str, str]]:
    """Split a query string on ``&`` only and decode each part like ``parse_qsl``.

    A raw ``;``, ``?`` or ``#`` is refused: the server percent-encodes all three
    in a value it writes, and frameworks disagree on how to read them raw.
    """
    for character in ";?#":
        if character in query:
            raise GetpayinSignatureError(f'Return link query contains a "{character}".')

    pairs: list[tuple[str, str]] = []

    for part in query.split("&"):
        if part == "":
            continue

        name, _, value = part.partition("=")
        pairs.append((urllib.parse.unquote_plus(name), urllib.parse.unquote_plus(value)))

    return pairs


def _mapping_pairs(link: Mapping[str, Any]) -> list[tuple[str, str]]:
    """The name and value pairs of a mapping of query parameters.

    A container that keeps repeated names (a Starlette ``QueryParams``, a Django
    ``QueryDict`` or a Werkzeug ``MultiDict``) is read through its own
    multi-value accessor, so a repeat is seen and refused rather than hidden
    behind ``items()``. A parameter the verifier reads must be a string or a
    whole number; a one-element list (the ``parse_qs`` shape) is read as its
    element, and a longer one is a repeat.
    """
    raw_pairs: list[tuple[Any, Any]]

    if callable(getattr(link, "multi_items", None)):
        raw_pairs = list(link.multi_items())  # type: ignore[attr-defined]
    elif callable(getattr(link, "lists", None)):
        raw_pairs = [(name, values) for name, values in link.lists()]  # type: ignore[attr-defined]
    else:
        raw_pairs = list(link.items())

    pairs: list[tuple[str, str]] = []

    for name, value in raw_pairs:
        if not isinstance(name, str) or value is None:
            continue

        if isinstance(value, (list, tuple)):
            if len(value) > 1 and name in _SINGLE_VALUE_PARAMETERS:
                raise GetpayinSignatureError(f'Return link repeats the "{name}" parameter.')

            elements = list(value)
        else:
            elements = [value]

        for element in elements:
            if element is None:
                continue

            pairs.append((name, _single_value(name, element)))

    return pairs


def _single_value(name: str, value: Any) -> str:
    if isinstance(value, str):
        return value

    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)

    if name in _SINGLE_VALUE_PARAMETERS:
        raise GetpayinSignatureError(f'Return link parameter "{name}" is not a single value.')

    return ""
