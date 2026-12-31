"""Shared test helpers: the server-generated golden vectors and a fake transport."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Iterator

from getpayin import GetpayinClient
from getpayin.config import HttpResponse

HERE = Path(__file__).parent

GOLDEN_V2: dict[str, Any] = json.loads((HERE / "golden-signatures-v2.json").read_text())
HASH_TOKEN: str = GOLDEN_V2["hashToken"]


def camel_to_snake(key: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()


def snake_keys(value: Any) -> Any:
    """Convert the camelCase keys of a golden input to snake_case, at any depth."""
    if isinstance(value, dict):
        return {camel_to_snake(key): snake_keys(item) for key, item in value.items()}
    if isinstance(value, list):
        return [snake_keys(item) for item in value]
    return value


def golden_webhook(name: str) -> dict[str, Any]:
    """The payload the server delivered for a named golden case, with both signatures."""
    found = next(case for case in GOLDEN_V2["webhooks"] if case["name"].startswith(name))

    return dict(
        found["payload"], signature=found["signature"], signature_v2=found["signature_v2"]
    )


def without_v2(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key != "signature_v2"}


def ok(data: Any, status: int = 200) -> HttpResponse:
    return HttpResponse(status=status, text=json.dumps({"success": True, "data": data}))


def failure(
    status: int, headers: dict[str, str] | None = None, **envelope: Any
) -> HttpResponse:
    return HttpResponse(
        status=status, text=json.dumps({"success": False, **envelope}), headers=headers or {}
    )


class FakeTransport:
    """Records every call and answers from a queue of responses or exceptions."""

    def __init__(self, *responses: Any) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, method, url, headers, body, timeout):  # type: ignore[no-untyped-def]
        self.calls.append({"method": method, "url": url, "headers": dict(headers), "body": body})
        item = self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]
        if isinstance(item, Exception):
            raise item
        return item

    def sent(self, index: int = -1) -> dict[str, Any]:
        """The JSON body of one recorded call."""
        return json.loads(self.calls[index]["body"].decode("utf-8"))


def make_client(transport: FakeTransport, max_retries: int = 2, **kwargs: Any) -> GetpayinClient:
    """A client on a fake transport with instant, deterministic backoff."""
    client = GetpayinClient(
        public_token="pub_token",
        hash_token=HASH_TOKEN,
        max_retries=max_retries,
        transport=transport,
        **kwargs,
    )
    client._config.sleep = lambda _seconds: None
    client._config.rng = lambda: 0.0

    return client


class _MultiValueFake(Mapping):
    """A mapping that keeps repeated names and shows one value for each name.

    The one value is the last, as a Django ``QueryDict`` and a Werkzeug
    ``MultiDict`` do, so a reader that only looks at ``items()`` misses a repeat.
    """

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._pairs = list(pairs)

    def _grouped(self) -> dict[str, list[str]]:
        grouped: dict[str, list[str]] = {}
        for name, value in self._pairs:
            grouped.setdefault(name, []).append(value)

        return grouped

    def __getitem__(self, key: str) -> str:
        return self._grouped()[key][-1]

    def __iter__(self) -> Iterator[str]:
        return iter(self._grouped())

    def __len__(self) -> int:
        return len(self._grouped())

    def items(self) -> Any:
        return [(name, values[-1]) for name, values in self._grouped().items()]


class FakeQueryDict(_MultiValueFake):
    """The reading surface of a Django ``QueryDict``: ``lists()``."""

    def lists(self) -> list[tuple[str, list[str]]]:
        return list(self._grouped().items())


class FakeMultiDict(_MultiValueFake):
    """The reading surface of a Werkzeug or Flask ``MultiDict``: ``lists()``."""

    def lists(self) -> Any:
        return iter(self._grouped().items())


class FakeQueryParams(_MultiValueFake):
    """The reading surface of a Starlette ``QueryParams``: ``multi_items()``."""

    def multi_items(self) -> list[tuple[str, str]]:
        return list(self._pairs)
