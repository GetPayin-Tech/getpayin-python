"""Turn a snake_case params mapping into the signed wire body for an endpoint.

The returned dict is ready to POST as JSON: it holds the endpoint's fields, the
public ``token``, and both signatures, ``signature`` (version 1) and
``signature_v2`` (version 2, bound to the endpoint's operation name).

Both signatures are built from the same coerced, trimmed strings that go into
the body, skipping fields the caller did not provide, exactly how GetPayIn
reads them. Version 1
concatenates them in the spec's order; version 2 names each one and sorts them.
Sending both lets one SDK call work against an integration that still accepts
version 1 and one that requires version 2.

Every text value is trimmed the way GetPayIn trims it before it verifies (see
:func:`getpayin._trim.server_trim`), except ``return_state``, and a value that
is empty after trimming is sent and signed as empty.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping

from ._field_orders import EndpointSpec
from ._trim import ascii_upper, server_trim
from .coerce import coerce_to_string
from .errors import GetpayinValidationError
from .signature import build_signature, build_signature_v2

__all__ = ["build_signed_body", "build_request_signature_v2", "flatten_signable_fields", "is_blank"]

_MAX_ITEMS = 50
_MAX_ITEM_QUANTITY = 10_000
_MAX_PRODUCT_ID_LENGTH = 64

#: The one field the server does not trim: the value you chose is the value it keeps.
_UNTRIMMED_FIELDS = frozenset({"return_state"})

_Append = Callable[..., None]


def is_blank(value: Any) -> bool:
    """A value GetPayIn reads as not sent: nothing, or text that is empty once trimmed."""
    return value is None or (isinstance(value, str) and server_trim(value) == "")


def build_signed_body(
    spec: EndpointSpec,
    params: Mapping[str, Any],
    public_token: str,
    hash_token: str,
) -> dict[str, Any]:
    if spec.country_state_block:
        params = _with_normalized_country(params)
        _assert_country_state_block(params)

    signed_values: list[str] = []
    signed_fields: dict[str, str] = {}
    body: dict[str, Any] = {}

    def append(value: Any, wire_key: str, signed: bool, uppercase: bool = False) -> None:
        if value is None:
            return
        text = _normalize_text(coerce_to_string(value), wire_key, uppercase)
        body[wire_key] = text
        if signed:
            signed_values.append(text)
            signed_fields[wire_key] = text

    def append_block() -> None:
        if spec.country_state_block:
            _append_country_state_block(params, append)

    for spec_field in spec.fields:
        value = params.get(spec_field.name)

        if spec_field.items:
            _append_items(value, spec_field.name, body, signed_values, signed_fields)
        elif not (spec_field.skip_blank and is_blank(value)):
            append(value, spec_field.name, spec_field.signed, spec_field.uppercase)

        if spec_field.name == spec.country_state_after:
            append_block()

    if spec.country_state_after is None:
        append_block()

    return {
        **body,
        "token": public_token,
        "signature": build_signature(signed_values, hash_token),
        "signature_v2": build_signature_v2("request", signed_fields, hash_token, spec.operation),
    }


def build_request_signature_v2(
    operation: str,
    fields: Mapping[str, Any],
    hash_token: str,
) -> str:
    """The version 2 signature for a call built from its fields by wire name.

    Values are trimmed like GetPayIn trims them (except ``return_state``) and
    lists are expanded one line per element: ``images=["a", "b"]`` signs as
    ``images.0=a`` and ``images.1=b``, an empty list as ``images=``, and a list
    of objects as ``items.0.product_id=...``. A field that is ``None`` is left
    out, as a field that was never sent.

    ``operation`` is the route name the server gives the endpoint, for example
    ``integration.v2.init``.
    """
    return build_signature_v2(
        "request", flatten_signable_fields(fields), hash_token, operation
    )


def flatten_signable_fields(fields: Mapping[str, Any]) -> dict[str, str]:
    """The lines a version 2 signature is made of for a set of fields.

    One entry per value, trimmed, with lists and mappings expanded by position
    or key and a field that is ``None`` left out.
    """
    flat: dict[str, str] = {}

    for name, value in fields.items():
        _flatten_value(name, value, flat)

    return flat


def _flatten_value(name: str, value: Any, out: dict[str, str]) -> None:
    if value is None:
        return

    if isinstance(value, (list, tuple)):
        if len(value) == 0:
            out[name] = ""

        for position, element in enumerate(value):
            _flatten_value(f"{name}.{position}", element, out)

        return

    if isinstance(value, Mapping):
        if len(value) == 0:
            out[name] = ""

        for key, element in value.items():
            _flatten_value(f"{name}.{key}", element, out)

        return

    out[name] = _normalize_text(coerce_to_string(value), name, False)


def _normalize_text(text: str, wire_key: str, uppercase: bool) -> str:
    """The text the server will read for one value.

    Trimmed (except ``return_state``) and, for a field GetPayIn upper-cases
    before it verifies, upper-cased for ASCII letters only.
    """
    trimmed = text if wire_key in _UNTRIMMED_FIELDS else server_trim(text)

    return ascii_upper(trimmed) if uppercase else trimmed


def _append_items(
    value: Any,
    wire_key: str,
    body: dict[str, Any],
    signed_values: list[str],
    signed_fields: dict[str, str],
) -> None:
    """Add the ``items`` list.

    It is checked against the server's rules (1 to 50 entries, each a saved
    product's id and a whole quantity from 1 to 10000), sent as a list of
    ``{product_id, quantity}``, and signed one ``product_id`` and one
    ``quantity`` per entry in list order, which is how the server flattens it. A
    missing list is not sent. An empty list is refused here as it is by the
    server.
    """
    if value is None:
        return

    entries = _assert_items(value)
    body[wire_key] = entries

    for position, entry in enumerate(entries):
        quantity = str(entry["quantity"])

        signed_values.extend([entry["product_id"], quantity])
        signed_fields[f"{wire_key}.{position}.product_id"] = entry["product_id"]
        signed_fields[f"{wire_key}.{position}.quantity"] = quantity


def _assert_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, (list, tuple)) or not 1 <= len(value) <= _MAX_ITEMS:
        raise GetpayinValidationError(
            f"`items` must be a list of 1 to {_MAX_ITEMS} entries.", "items"
        )

    entries: list[dict[str, Any]] = []

    for position, entry in enumerate(value):
        raw_id = entry.get("product_id") if isinstance(entry, Mapping) else None
        quantity = entry.get("quantity") if isinstance(entry, Mapping) else None
        product_id = server_trim(raw_id) if isinstance(raw_id, str) else ""

        if product_id == "" or len(product_id) > _MAX_PRODUCT_ID_LENGTH:
            raise GetpayinValidationError(
                f"items[{position}].product_id must be the id of a saved product, "
                f"at most {_MAX_PRODUCT_ID_LENGTH} characters.",
                "items",
            )

        if (
            not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or not 1 <= quantity <= _MAX_ITEM_QUANTITY
        ):
            raise GetpayinValidationError(
                f"items[{position}].quantity must be a whole number from 1 to "
                f"{_MAX_ITEM_QUANTITY}.",
                "items",
            )

        entries.append({"product_id": product_id, "quantity": quantity})

    return entries


def _with_normalized_country(params: Mapping[str, Any]) -> Mapping[str, Any]:
    """Upper-case the billing country so the United States and Canada are recognized.

    GetPayIn reads the country trimmed and upper-cased, so ``us`` is the United
    States there. The upper-cased value is the one signed and sent, so GetPayIn
    rebuilds the same signature and the per-country state fields are signed for
    ``us`` as they are for ``US``.
    """
    country = params.get("country")

    if not isinstance(country, str):
        return params

    return {**params, "country": ascii_upper(server_trim(country))}


def _assert_country_state_block(params: Mapping[str, Any]) -> None:
    """Refuse a United States or Canadian address missing its state or postal code.

    The gateway checks both against the card. Failing here turns a 422 about a
    field the caller did not know was conditional into a message that names it.
    """
    country = params.get("country")

    if country == "US":
        _require_present(params.get("us_state"), "us_state", "United States")
        _require_present(params.get("postal_code"), "postal_code", "United States")
        return

    if country == "CA":
        _require_present(params.get("canada_state"), "canada_state", "Canadian")
        _require_present(params.get("postal_code"), "postal_code", "Canadian")


def _require_present(value: Any, field: str, country: str) -> None:
    """Raise unless ``value`` is text or a number that is not empty once trimmed."""
    if isinstance(value, str) and server_trim(value) != "":
        return

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return

    raise GetpayinValidationError(
        f"A {country} billing address requires `{field}`; "
        "the card issuer checks it against the card.",
        field,
    )


def _append_country_state_block(params: Mapping[str, Any], append: _Append) -> None:
    country = params.get("country")

    if country == "US":
        append(params.get("us_state"), "us_state", True)
        append(params.get("postal_code"), "postal_code", True)
        return

    if country == "CA":
        append(params.get("canada_state"), "canada_state", True)
        append(params.get("postal_code"), "postal_code", True)
