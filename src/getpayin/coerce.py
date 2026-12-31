"""Canonical value → string coercion.

Used for BOTH the signature concatenation and the JSON request body. Deriving
both from this single function guarantees the bytes we sign are exactly the bytes
we send, so the signature GetPayIn checks always matches the body.

``None`` becomes an empty string (relevant for webhook fields such as a null
``message``). For request bodies, absent optional fields are dropped *before*
reaching this function, so they never contribute an empty string.
"""

from __future__ import annotations

import math
from decimal import Decimal
from typing import Any

from .errors import GetpayinError

__all__ = ["coerce_to_string"]


def coerce_to_string(value: Any) -> str:
    """Coerce a scalar to the exact string sent on the wire and signed.

    An integer-valued float has no trailing ``.0``, so it matches a plain integer
    amount on the wire (and the JS and PHP SDKs). Any other float is written in
    plain decimal notation, never with an exponent: ``repr(1e-07)`` is
    ``'1e-07'``, which is not how PHP writes the same number.
    """
    if value is None:
        return ""

    # bool is a subclass of int, so it must be checked first.
    if isinstance(value, bool):
        return "1" if value else "0"

    if isinstance(value, str):
        return value

    if isinstance(value, int):
        return str(value)

    if isinstance(value, float):
        if not math.isfinite(value):
            raise GetpayinError(f"Cannot serialize non-finite number: {value}")
        if value.is_integer():
            return str(int(value))
        return format(Decimal(repr(value)), "f")

    raise GetpayinError(f"Cannot serialize value of type {type(value).__name__}.")
