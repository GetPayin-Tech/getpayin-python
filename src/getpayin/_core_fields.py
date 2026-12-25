"""The shape of the four fields every webhook and return link signs."""

from __future__ import annotations

import re
from typing import Any

__all__ = ["has_valid_core_shape"]

#: Every ``invoice_status`` a webhook or return link can carry: the paid
#: statuses, plus the authorization statuses a payment that is only held reports.
_KNOWN_INVOICE_STATUSES = frozenset(
    {
        "UNPAID",
        "PARTIALLY_PAID",
        "PARTIALLY_CAPTURED",
        "PAID",
        "VOIDED",
        "REVERSED",
        "REFUNDED",
        "PARTIALLY_REFUNDED",
        "AUTHORIZED",
        "CAPTURED",
    }
)

_INVOICE_ID = re.compile(r"[1-9][0-9]{0,17}")
_MAX_INVOICE_ID = 10**18


def _is_plain_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def has_valid_core_shape(success: Any, invoice_id: Any, invoice_status: Any, message: Any) -> bool:
    """Whether the four signed fields have the shape the server really sends.

    ``success`` is ``0`` or ``1``, ``invoice_id`` is a positive whole number,
    ``invoice_status`` is one of the known statuses, and ``message`` is text or
    absent. A boolean is not a ``0`` or ``1`` here: the server sends digits.

    Version 2 binds each value to its field and to the event, so the SDK trusts
    more fields under it. Under version 1 the core fields are held to their real
    shapes before the signature is compared.
    """
    success_ok = (_is_plain_int(success) and success in (0, 1)) or (
        isinstance(success, str) and success in ("0", "1")
    )
    invoice_id_ok = (_is_plain_int(invoice_id) and 0 < invoice_id < _MAX_INVOICE_ID) or (
        isinstance(invoice_id, str) and _INVOICE_ID.fullmatch(invoice_id) is not None
    )
    status_ok = isinstance(invoice_status, str) and invoice_status in _KNOWN_INVOICE_STATUSES
    message_ok = message is None or isinstance(message, str)

    return success_ok and invoice_id_ok and status_ok and message_ok
