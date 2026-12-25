"""HMAC-SHA256 signing primitive, byte-compatible with the server.

Mirrors ``ExternalPaymentIntegration::buildSignatureString()`` on the server:
``base64_encode(hash_hmac('sha256', implode('', $data), $hashToken, true))``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Mapping, Sequence

__all__ = [
    "build_signature",
    "build_signature_v2",
    "canonical_signature_payload",
    "escape_signature_value",
    "signatures_equal",
]


def build_signature(ordered_values: Sequence[str], hash_token: str) -> str:
    """HMAC-SHA256 over the empty-string join of the already-ordered values.

    Callers are responsible for supplying values in the exact wire order and
    coercing them with :func:`getpayin.coerce.coerce_to_string`.
    """
    concatenated = "".join(ordered_values)
    digest = hmac.new(
        hash_token.encode("utf-8"),
        concatenated.encode("utf-8"),
        hashlib.sha256,
    ).digest()

    return base64.b64encode(digest).decode("ascii")


def signatures_equal(a: str, b: str) -> bool:
    """Constant-time comparison.

    Text that cannot be encoded (a lone surrogate) is never equal to a signature.
    """
    try:
        return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))
    except UnicodeEncodeError:
        return False


def escape_signature_value(value: str) -> str:
    """Escape one value for the version 2 signed text.

    A backslash becomes ``\\\\``, a newline ``\\n`` and a carriage return ``\\r``,
    so no value can introduce a line separator of its own.
    """
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "\\r")


def canonical_signature_payload(
    context: str,
    fields: Mapping[str, str],
    operation: str | None = None,
) -> str:
    """The exact text a version 2 signature covers.

    The first line is the context (``webhook``, ``redirect``, ``app_return`` or
    ``request``), followed by ``:<operation>`` when an operation is given:
    requests name the route they are made for, for example
    ``request:integration.v2.init``, while webhooks and return links name none.
    Every other line is ``field=value``, sorted by field name in plain byte
    order so the order the caller built the fields in cannot change the result.
    Lines are joined with ``\\n`` and there is no trailing newline.

    ``fields`` holds already-stringified values: a missing value is the empty
    string, and a field that was never sent has no entry at all.
    """
    has_operation = operation is not None and operation.strip() != ""
    header = f"{context}:{operation}" if has_operation else context
    names = sorted(fields, key=lambda name: name.encode("utf-8"))

    lines = [f"{name}={escape_signature_value(fields[name])}" for name in names]

    return "\n".join([header] + lines)


def build_signature_v2(
    context: str,
    fields: Mapping[str, str],
    hash_token: str,
    operation: str | None = None,
) -> str:
    """HMAC-SHA256 over :func:`canonical_signature_payload`, base64-encoded."""
    digest = hmac.new(
        hash_token.encode("utf-8"),
        canonical_signature_payload(context, fields, operation).encode("utf-8"),
        hashlib.sha256,
    ).digest()

    return base64.b64encode(digest).decode("ascii")
