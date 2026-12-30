"""The signed calls the products and customers resources share.

Both families sign with version 2 only, name their routes the same way, and
differ in the fields they take and the records they return, which the resource
decides. GET and DELETE carry the token and signature in the query string; POST
and PATCH carry them in the JSON body. A call that names one record signs its
id, as given, under the route parameter's name.
"""

from __future__ import annotations

import datetime
import urllib.parse
import uuid
from dataclasses import dataclass
from typing import Any, Mapping

from ._sign_request import flatten_signable_fields
from ._trim import server_trim
from .config import ResolvedConfig
from .errors import GetpayinValidationError
from .http import execute
from .signature import build_signature_v2

__all__ = ["RecordClient", "RecordNames"]

_MAX_LIMIT = 10


@dataclass(frozen=True)
class RecordNames:
    """The names a record family goes by on the wire.

    ``collection`` is the path segment (``products``); ``route`` is the route
    parameter, signed with the id from the URL (``product``).
    """

    collection: str
    route: str


def _trim_value(value: Any) -> Any:
    """Trim every text value the way the server does, at any depth, dropping ``None``."""
    if isinstance(value, str):
        return server_trim(value)

    if isinstance(value, (list, tuple)):
        return [_trim_value(element) for element in value if element is not None]

    if isinstance(value, Mapping):
        return {
            name: _trim_value(element) for name, element in value.items() if element is not None
        }

    return value


def _trim_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    return {name: _trim_value(value) for name, value in fields.items() if value is not None}


def signed_json_body(
    operation: str,
    fields: Mapping[str, Any],
    signed_only: Mapping[str, str],
    public_token: str,
    hash_token: str,
) -> dict[str, Any]:
    """The body of a signed POST or PATCH on a version 2 only endpoint.

    The trimmed fields, the public ``token`` and ``signature_v2``. Numbers stay
    numbers so a JSON body carries ``"price": 12345`` while the signature still
    reads them as text.

    ``signed_only`` holds values the signature covers that travel in the URL and
    not in the body, such as the ``product`` id; they are signed as given,
    untrimmed, because GetPayIn reads them from the address.
    """
    body = _trim_fields(fields)
    signed = {**flatten_signable_fields(body), **signed_only}

    return {
        **body,
        "token": public_token,
        "signature_v2": build_signature_v2("request", signed, hash_token, operation),
    }


def signed_query(
    operation: str,
    fields: Mapping[str, Any],
    signed_only: Mapping[str, str],
    public_token: str,
    hash_token: str,
) -> dict[str, str]:
    """The query string parameters of a signed GET or DELETE.

    The trimmed fields as text, the public ``token`` and ``signature_v2``.
    ``signed_only`` is as for :func:`signed_json_body`, and also holds a value the
    server signs when it is absent, such as ``page``. The HTTP layer
    percent-encodes the values, so a ``+``, ``/`` or ``=`` in the signature
    survives the trip.
    """
    sent = flatten_signable_fields(_trim_fields(fields))
    signed = {**sent, **signed_only}

    return {
        **sent,
        "token": public_token,
        "signature_v2": build_signature_v2("request", signed, hash_token, operation),
    }


def format_day(value: Any, field: str) -> str | None:
    """A day as ``YYYY-MM-DD``.

    A string is passed on as given (the server checks the format). A ``date`` is
    read as its calendar day; a ``datetime`` is read as its UTC calendar day when
    it has a time zone and as written when it has none.
    """
    if value is None:
        return None

    if isinstance(value, str):
        return str(value)

    if isinstance(value, datetime.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(datetime.timezone.utc)

        return str(value.date().isoformat())

    if isinstance(value, datetime.date):
        return str(value.isoformat())

    raise GetpayinValidationError(f"`{field}` must be a date or a YYYY-MM-DD string.", field)


def _assert_page(page: Any) -> None:
    if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
        raise GetpayinValidationError("`page` must be a whole number of 1 or more.", "page")


def _assert_limit(limit: Any) -> None:
    if limit is not None and (
        not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= _MAX_LIMIT
    ):
        raise GetpayinValidationError(
            f"`limit` must be a whole number from 1 to {_MAX_LIMIT}.", "limit"
        )


class RecordClient:
    """Sends the signed calls of one record family (products or customers)."""

    def __init__(self, config: ResolvedConfig, names: RecordNames) -> None:
        self._config = config
        self._names = names

    def list(
        self, page: int | None, search: str | None, external_reference: str | None
    ) -> dict[str, Any]:
        _assert_page(page)

        query = signed_query(
            self._operation("index"),
            {"page": page, "search": search, "external_reference": external_reference},
            {"page": "1"} if page is None else {},
            self._config.public_token,
            self._config.hash_token,
        )

        answer: dict[str, Any] = execute(
            self._config,
            method="GET",
            path=self._collection_path(),
            query=query,
            envelope=True,
        )

        return answer

    def create(self, fields: Mapping[str, Any], idempotency_key: str | None) -> Any:
        """Create a record.

        Every create carries an ``Idempotency-Key``: the caller's, or one made
        here when the caller gave none or a blank one. The key is chosen once per
        call and the HTTP layer sends the same one on every retry, so a create
        that timed out and is repeated returns the first record instead of making
        a second. It also makes the call safe for the SDK to retry.
        """
        given = idempotency_key
        key = given if given is not None and given.strip() != "" else str(uuid.uuid4())

        return execute(
            self._config,
            method="POST",
            path=self._collection_path(),
            body=signed_json_body(
                self._operation("store"),
                fields,
                {},
                self._config.public_token,
                self._config.hash_token,
            ),
            idempotency_key=key,
        )

    def retrieve(self, record_id: str) -> Any:
        return execute(
            self._config,
            method="GET",
            path=self._record_path(record_id),
            query=self._query("show", {}, record_id),
        )

    def update(self, record_id: str, fields: Mapping[str, Any]) -> Any:
        return execute(
            self._config,
            method="PATCH",
            path=self._record_path(record_id),
            body=signed_json_body(
                self._operation("update"),
                fields,
                {self._names.route: record_id},
                self._config.public_token,
                self._config.hash_token,
            ),
        )

    def remove(self, record_id: str) -> Any:
        return execute(
            self._config,
            method="DELETE",
            path=self._record_path(record_id),
            query=self._query("destroy", {}, record_id),
        )

    def stats(self, fields: Mapping[str, Any]) -> Any:
        return execute(
            self._config,
            method="GET",
            path=f"{self._collection_path()}/stats",
            query=self._query("stats", _stats_fields(fields)),
        )

    def stats_of(self, record_id: str, fields: Mapping[str, Any]) -> Any:
        return execute(
            self._config,
            method="GET",
            path=f"{self._record_path(record_id)}/stats",
            query=self._query(f"{self._names.route}-stats", _stats_fields(fields), record_id),
        )

    def top(self, from_: Any, to: Any, limit: int | None) -> Any:
        _assert_limit(limit)

        return execute(
            self._config,
            method="GET",
            path=f"{self._collection_path()}/top",
            query=self._query(
                "top",
                {"from": format_day(from_, "from_"), "to": format_day(to, "to"), "limit": limit},
            ),
        )

    def _query(
        self, action: str, fields: Mapping[str, Any], record_id: str | None = None
    ) -> dict[str, str]:
        return signed_query(
            self._operation(action),
            fields,
            {} if record_id is None else {self._names.route: record_id},
            self._config.public_token,
            self._config.hash_token,
        )

    def _operation(self, action: str) -> str:
        return f"integration.v2.{self._names.collection}.{action}"

    def _collection_path(self) -> str:
        return f"/api/v2/integration/{self._names.collection}"

    def _record_path(self, record_id: Any) -> str:
        """The path of one record.

        A blank id is refused here: an empty path segment would address the
        collection, so a delete with no id would be a request to delete the list.
        An id that is ``.`` or ``..`` is refused too: it is not an id, and a URL
        reads it as a path step.
        """
        if not isinstance(record_id, str) or record_id.strip() == "":
            raise GetpayinValidationError(
                f"The {self._names.route} id is required and must be a non-empty string.", "id"
            )

        if record_id in (".", ".."):
            raise GetpayinValidationError(
                f"The {self._names.route} id must not be \".\" or \"..\".", "id"
            )

        return f"{self._collection_path()}/{urllib.parse.quote(record_id, safe='')}"


def _stats_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "from": format_day(fields.get("from_"), "from_"),
        "to": format_day(fields.get("to"), "to"),
        "granularity": fields.get("granularity"),
    }
