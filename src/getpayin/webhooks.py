"""Inbound webhook signature verification.

Every delivery carries two signatures. ``signature_v2`` signs each field by name
together with the event name, under the ``webhook`` context, so the event name is
authenticated. ``signature`` (version 1) does not cover the event name; it is
checked only when ``signature_v2`` is absent, and then only against the exact
shape the server sends.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Mapping, Union

from ._core_fields import has_valid_core_shape
from .coerce import coerce_to_string
from .config import ResolvedConfig
from .errors import (
    GetpayinError,
    GetpayinSignatureError,
    GetpayinValidationError,
)
from .signature import build_signature, build_signature_v2, signatures_equal
from .types import WebhookEvent

__all__ = ["Webhooks"]

#: Always-signed webhook fields, in concatenation order (``None`` renders as '').
_ALWAYS_SIGNED = ("success", "invoice_id", "invoice_status", "message")

#: Fields a webhook carries that neither signature covers. GetPayIn leaves
#: these out of the signature, so a version 2 check leaves them out too, and a
#: receiver must not treat any of them as authenticated.
_UNSIGNED = frozenset(
    {
        "signature",
        "signature_v2",
        "event_triggered_at",
        "timezone",
        "auth_code",
        "refund_amount",
        "refund_currency",
    }
)

#: The names a webhook field can have: lowercase letters, digits and underscores.
#: A version 2 signature is a list of ``name=value`` lines, so a name holding an
#: equals sign or a line break is refused. The pattern is applied with
#: ``fullmatch``: ``$`` would also match before a trailing newline.
_FIELD_NAME = re.compile(r"[a-z0-9_]+")

#: Fields every version 2 delivery carries, because the verified event exposes them.
_REQUIRED_V2 = ("event",) + _ALWAYS_SIGNED

# The fields a recurring mandate adds, in the order GetPayIn signs them.
#
# Membership here is an EITHER/OR, not an additive safety net. GetPayIn signs
# every field of a webhook except ``signature``, ``signature_v2`` and a short list
# of fields it sends unsigned, such as ``auth_code``, which is why ``auth_code``
# is deliberately absent here. For any new field: if GetPayIn signs it, it MUST be
# listed here in the signing order; if GetPayIn sends it unsigned, it MUST NOT be
# listed. See CONTRIBUTING.md.
_MANDATE_SIGNED = ("mandate_id", "external_reference", "subscription_status")

# The fields a card-token event adds, in the order GetPayIn signs them.
#
# ``card_token.created`` and ``card_token.failed`` are the only events that carry
# a tokenisation, and both are on by default for every integration. The event
# carries ``tokenization_id`` and ``external_reference`` first, then the card's
# details, and only when the card was actually saved, so a failed tokenisation
# signs the first two alone.
#
# Order matters because the signature is a separator-less concatenation: on an
# event with no mandate, ``external_reference`` is signed AFTER
# ``tokenization_id``, not at the position it holds on a subscription event.
_TOKENIZATION_SIGNED = (
    "tokenization_id",
    "external_reference",
    "card_token",
    "card_brand",
    "card_last4",
    "card_exp_month",
    "card_exp_year",
)

WebhookInput = Union[Mapping[str, Any], str, bytes]


class Webhooks:
    """Verify inbound webhook signatures against the integration ``hash_token``."""

    def __init__(self, config: ResolvedConfig) -> None:
        self._config = config

    def verify(
        self,
        payload: WebhookInput,
        *,
        hash_token: str | None = None,
        require_signature_v2: bool = True,
    ) -> WebhookEvent:
        """Verify a webhook and return the parsed event.

        Accepts the decoded mapping, or the raw JSON string/bytes. Raises
        :class:`GetpayinSignatureError` if the signature is missing or does not
        match.

        A payload must carry a ``signature_v2`` that verifies; a payload without
        one is refused. When the payload carries ``signature_v2`` and it does
        not match, it is never retried against version 1. Pass
        ``require_signature_v2=False`` to accept a payload with no
        ``signature_v2``: it is then checked against ``signature``, and that
        result has ``signature_version`` 1, leaves ``event`` as ``None`` (the
        name is not covered by version 1, see ``unverified_event``) and vouches
        only for ``success``, ``invoice_id`` and ``invoice_status``;
        ``message`` is on ``unverified_message``.

        A body that is not JSON, is not a JSON object, is not UTF-8 or is nested
        too deeply raises :class:`GetpayinSignatureError`.

        ``hash_token`` overrides the client's token (for example to verify a
        webhook for a different integration); an empty value is refused with
        :class:`GetpayinValidationError` rather than verified against an empty key.

        Note: GetPayIn webhook signatures carry no timestamp, so this does not
        protect against replay; pair it with your own idempotency on
        ``invoice_id``.
        """
        parsed = self._parse(payload)
        secret = self._secret(hash_token)
        provided_v2 = parsed.get("signature_v2")

        if provided_v2 is not None:
            if not isinstance(provided_v2, str) or provided_v2 == "":
                raise GetpayinSignatureError("Webhook payload has an empty signature_v2.")

            try:
                expected = self._compute_signature_v2(parsed, secret)
            except UnicodeEncodeError as error:
                raise GetpayinSignatureError() from error

            if not signatures_equal(expected, provided_v2):
                raise GetpayinSignatureError()

            return self._to_event(parsed)

        if require_signature_v2:
            raise GetpayinSignatureError("Webhook payload is missing signature_v2.")

        provided = parsed.get("signature")
        if not isinstance(provided, str) or provided == "":
            raise GetpayinSignatureError("Webhook payload is missing a signature.")

        self._assert_version_one_shape(parsed)

        try:
            expected = self._compute_signature(parsed, secret)
        except UnicodeEncodeError as error:
            raise GetpayinSignatureError() from error

        if not signatures_equal(expected, provided):
            raise GetpayinSignatureError()

        return self._to_legacy_event(parsed)

    def is_valid(
        self,
        payload: WebhookInput,
        *,
        hash_token: str | None = None,
        require_signature_v2: bool = True,
    ) -> bool:
        """Non-throwing variant of :meth:`verify`, with the same defaults."""
        try:
            self.verify(
                payload, hash_token=hash_token, require_signature_v2=require_signature_v2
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

    def _compute_signature(self, payload: Mapping[str, Any], hash_token: str) -> str:
        """Rebuild the expected version 1 signature the way GetPayIn assembles it.

        The signed fields come in whole blocks (the mandate fields when the
        invoice belongs to one, the tokenisation fields when the event is about
        a card), and a field signs once, at the position it first appears. A
        block is therefore gated on its own leading field rather than on the
        individual fields inside it: ``external_reference`` belongs to whichever
        block introduced it, and is never signed twice.

        When no block carried it, an invoice opened with an ``external_reference``
        has it appended after everything else, so it follows ``message`` on a
        plain invoice event.
        """
        keys: list[str] = list(_ALWAYS_SIGNED)

        for block in (_MANDATE_SIGNED, _TOKENIZATION_SIGNED):
            if block[0] not in payload:
                continue

            for key in block:
                if key in payload and key not in keys:
                    keys.append(key)

        if "external_reference" in payload and "external_reference" not in keys:
            keys.append("external_reference")

        return build_signature([_scalar_text(key, payload.get(key)) for key in keys], hash_token)

    def _compute_signature_v2(self, payload: Mapping[str, Any], hash_token: str) -> str:
        """The version 2 signature of a payload, rebuilt the way GetPayIn builds it.

        Every field the payload carries except the unsigned ones, with the event
        name among them, under the ``webhook`` context.

        GetPayIn signs every field of a webhook except the unsigned ones, so a
        field that is not on that list counts. A payload with an extra field
        therefore does not verify, and neither does a value that is not a
        scalar, since such a value cannot have been signed.

        Every name must be a plain field name, and the fields the verified event
        exposes must all be present, so a payload with its fields moved between
        keys or left out is refused.
        """
        fields: dict[str, str] = {}

        for key, value in payload.items():
            if not isinstance(key, str) or _FIELD_NAME.fullmatch(key) is None:
                raise GetpayinSignatureError("Webhook payload has a field with an invalid name.")

            if key in _UNSIGNED:
                continue

            fields[key] = _scalar_text(key, value)

        for key in _REQUIRED_V2:
            if key not in payload:
                raise GetpayinSignatureError(f'Webhook payload is missing "{key}".')

        return build_signature_v2("webhook", fields, hash_token)

    def _assert_version_one_shape(self, payload: Mapping[str, Any]) -> None:
        """Refuse a payload that does not have the shape the server sends.

        Version 2 binds each value to its field and to the event, so the SDK
        trusts more fields under it. Under version 1 the core fields are pinned
        to their real shapes: ``success`` is one digit, ``invoice_id`` is digits,
        and ``invoice_status`` is one of a closed list.
        """
        valid = has_valid_core_shape(
            payload.get("success"),
            payload.get("invoice_id"),
            payload.get("invoice_status"),
            payload.get("message"),
        )

        if not valid:
            raise GetpayinSignatureError("Webhook payload does not have the expected shape.")

    def _parse(self, payload: WebhookInput) -> dict[str, Any]:
        if isinstance(payload, Mapping):
            return dict(payload)

        try:
            raw = payload.decode("utf-8") if isinstance(payload, bytes) else payload
            decoded = json.loads(raw)
        except (ValueError, RecursionError, TypeError) as error:
            raise GetpayinSignatureError("Webhook payload is not valid JSON.") from error

        if not isinstance(decoded, dict):
            raise GetpayinSignatureError("Webhook payload must decode to a JSON object.")

        return decoded

    def _to_event(self, payload: Mapping[str, Any]) -> WebhookEvent:
        """The event for a payload whose version 2 signature verified.

        Every field of the payload that the signature covers is authenticated,
        the event name included. ``event_triggered_at``, ``timezone``, ``auth_code``,
        ``refund_amount`` and ``refund_currency`` are delivered outside the
        signature and are not.
        """
        return WebhookEvent(
            signature_version=2,
            event=payload.get("event"),
            event_triggered_at=payload.get("event_triggered_at"),
            timezone=payload.get("timezone"),
            success=_as_int(payload.get("success")) == 1,
            invoice_id=_whole_invoice_id(payload.get("invoice_id")),
            invoice_status=payload.get("invoice_status"),
            message=payload.get("message"),
            auth_code=payload.get("auth_code"),
            refund_amount=payload.get("refund_amount"),
            refund_currency=payload.get("refund_currency"),
            mandate_id=payload.get("mandate_id"),
            external_reference=payload.get("external_reference"),
            subscription_status=payload.get("subscription_status"),
            raw=dict(payload),
            tokenization_id=payload.get("tokenization_id"),
            card_token=payload.get("card_token"),
            card_brand=payload.get("card_brand"),
            card_last4=payload.get("card_last4"),
            card_exp_month=payload.get("card_exp_month"),
            card_exp_year=payload.get("card_exp_year"),
        )

    def _to_legacy_event(self, payload: Mapping[str, Any]) -> WebhookEvent:
        """The event for a payload that only a version 1 signature vouched for.

        Only ``success``, ``invoice_id`` and ``invoice_status`` are trusted,
        because their shapes are fixed. Version 2 binds each value to its field
        and to the event, so the SDK trusts more fields under it: ``message``,
        the fields after it (a reference, a mandate or card detail) and the
        event name are not trusted here. The claimed event name is on
        ``unverified_event`` and the claimed message on ``unverified_message``;
        the rest stay on ``raw``.
        """
        return WebhookEvent(
            signature_version=1,
            unverified_event=payload.get("event"),
            success=_as_int(payload.get("success")) == 1,
            invoice_id=int(payload["invoice_id"]),
            invoice_status=payload.get("invoice_status"),
            unverified_message=payload.get("message"),
            raw=dict(payload),
        )


def _scalar_text(key: str, value: Any) -> str:
    """The signed text of one webhook value, refusing what cannot have been signed."""
    if value is not None and not isinstance(value, (str, int, float)):
        raise GetpayinSignatureError(f'Webhook field "{key}" is not a scalar value.')

    try:
        return coerce_to_string(value)
    except GetpayinError as error:
        raise GetpayinSignatureError(f'Webhook field "{key}" is not a scalar value.') from error


def _whole_invoice_id(value: Any) -> int:
    """The invoice id as a whole number, refusing anything that is not one.

    A boolean, a float with a fraction (or a non-finite one) and a string with
    anything but digits are refused.
    """
    if isinstance(value, bool):
        raise GetpayinSignatureError("Webhook invoice_id is not a whole number.")

    if isinstance(value, int):
        return value

    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)

    if isinstance(value, str) and re.fullmatch(r"[0-9]+", value) is not None:
        return int(value)

    raise GetpayinSignatureError("Webhook invoice_id is not a whole number.")


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
