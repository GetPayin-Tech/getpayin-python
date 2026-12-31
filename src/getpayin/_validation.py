"""Checks shared by the resources that refuse a call the server would answer with a 422.

Failing here, naming the SDK field that is wrong, turns a 422 about a field the
caller did not know was conditional into a message that names it, before
anything is signed or sent.
"""

from __future__ import annotations

from typing import Any, NoReturn

from ._sign_request import is_blank
from .errors import GetpayinValidationError

__all__ = ["refuse", "require_present", "refuse_together_with_items"]


def refuse(message: str, field: str) -> NoReturn:
    raise GetpayinValidationError(message, field)


def require_present(params: dict[str, Any], fields: tuple[str, ...], reason: str) -> None:
    """Refuse the first of ``fields`` that is missing or blank."""
    for name in fields:
        if is_blank(params.get(name)):
            refuse(f"`{name}` is required {reason}.", name)


def refuse_together_with_items(params: dict[str, Any], fields: tuple[str, ...]) -> None:
    """Refuse the first of ``fields`` that is given next to ``items``."""
    for name in fields:
        if params.get(name) is not None:
            refuse(f"Do not send `{name}` together with `items`.", name)
