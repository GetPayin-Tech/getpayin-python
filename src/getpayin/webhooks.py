"""Inbound webhook signature verification."""

from __future__ import annotations

import json
from typing import Any, Dict, Mapping, Optional, Union

from .coerce import coerce_to_string
from .config import ResolvedConfig
from .errors import GetpayinError, GetpayinSignatureError
from .signature import build_signature, signatures_equal
from .types import WebhookEvent

__all__ = ["Webhooks"]

#: Always-signed webhook fields, in concatenation order (``None`` renders as '').
_ALWAYS_SIGNED = ("success", "invoice_id", "invoice_status", "message")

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

    def verify(self, payload: WebhookInput, *, hash_token: Optional[str] = None) -> WebhookEvent:
        """Verify a webhook and return the parsed event.

        Accepts the decoded mapping, or the raw JSON string/bytes. Raises
        :class:`GetpayinSignatureError` if the signature is missing or does not
        match.

        Note: GetPayIn webhook signatures carry no timestamp, so this does not
        protect against replay — pair it with your own idempotency on
        ``invoice_id``.
        """
        parsed = self._parse(payload)
        secret = hash_token if hash_token is not None else self._config.hash_token

        provided = parsed.get("signature")
        if not isinstance(provided, str) or provided == "":
            raise GetpayinSignatureError("Webhook payload is missing a signature.")

        if not signatures_equal(self._compute_signature(parsed, secret), provided):
            raise GetpayinSignatureError()

        return self._to_event(parsed)

    def is_valid(self, payload: WebhookInput, *, hash_token: Optional[str] = None) -> bool:
        """Non-throwing variant of :meth:`verify`."""
        try:
            self.verify(payload, hash_token=hash_token)
            return True
        except GetpayinSignatureError:
            return False

    def _compute_signature(self, payload: Mapping[str, Any], hash_token: str) -> str:
        """Rebuild the expected version 1 signature the way GetPayIn assembles it.

        The signed fields come in whole blocks (the mandate fields when the
        invoice belongs to one, the tokenisation fields when the event is about
        a card), and a field signs once, at the position it first appears. A
        block is therefore gated on its own leading field rather than on the
        individual fields inside it: ``external_reference`` belongs to whichever
        block introduced it, and is never signed twice.
        """
        keys = list(_ALWAYS_SIGNED)

        for block in (_MANDATE_SIGNED, _TOKENIZATION_SIGNED):
            if block[0] not in payload:
                continue

            for key in block:
                if key in payload and key not in keys:
                    keys.append(key)

        return build_signature([coerce_to_string(payload.get(key)) for key in keys], hash_token)

    def _parse(self, payload: WebhookInput) -> Dict[str, Any]:
        if isinstance(payload, Mapping):
            return dict(payload)

        raw = payload.decode("utf-8") if isinstance(payload, bytes) else payload

        try:
            decoded = json.loads(raw)
        except ValueError as error:
            raise GetpayinError("Webhook payload is not valid JSON.", cause=error) from error

        if not isinstance(decoded, dict):
            raise GetpayinError("Webhook payload must decode to a JSON object.")

        return decoded

    def _to_event(self, payload: Mapping[str, Any]) -> WebhookEvent:
        return WebhookEvent(
            event=payload.get("event"),
            event_triggered_at=payload.get("event_triggered_at"),
            timezone=payload.get("timezone"),
            success=_as_int(payload.get("success")) == 1,
            invoice_id=payload.get("invoice_id"),
            invoice_status=payload.get("invoice_status"),
            message=payload.get("message"),
            auth_code=payload.get("auth_code"),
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


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0
