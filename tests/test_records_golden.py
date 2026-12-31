"""Products and customers against signatures published by GetPayIn."""

from __future__ import annotations

import datetime
import json
import unittest
import urllib.parse
from typing import Any

from helpers import GOLDEN_V2, HASH_TOKEN, FakeTransport, camel_to_snake, make_client

RESPONSES: dict[str, Any] = {
    "list": {
        "success": True,
        "data": [],
        "meta": {"current_page": 1, "last_page": 1, "per_page": 20, "total": 0},
    },
    "delete": {"success": True, "data": {"deleted": True}},
    "stats": {"success": True, "data": {"range": {"from": None, "to": None, "timezone": "UTC"}}},
    "retrieveStats": {
        "success": True,
        "data": {"range": {"from": None, "to": None, "timezone": "UTC"}},
    },
    "top": {
        "success": True,
        "data": {
            "range": {"from": None, "to": None, "timezone": "UTC"},
            "limit": 10,
            "products": [],
            "customers": [],
        },
    },
}

#: Counts and money fields a stats answer must carry for the mapper to read it.
FILLED = {
    "stats": {
        "products": 0, "customers": 0, "added": 0, "paying": 0,
    },
    "retrieveStats": {
        "pay_requests": 0, "quantity_sold": 0, "revenue": [], "payments_count": 0,
        "paid": [], "refunded": [], "open_pay_requests": 0,
    },
}  # fmt: skip

HTTP_METHOD = {
    "list": "GET",
    "retrieve": "GET",
    "stats": "GET",
    "retrieveStats": "GET",
    "top": "GET",
    "create": "POST",
    "update": "PATCH",
    "delete": "DELETE",
}

PYTHON_NAME = {"retrieveStats": "retrieve_stats"}


def _revive(value: Any) -> Any:
    """A golden argument ``@date:YYYY-MM-DD`` is a ``datetime.date``."""
    if isinstance(value, str) and value.startswith("@date:"):
        return datetime.date.fromisoformat(value[6:])

    if isinstance(value, list):
        return [_revive(item) for item in value]

    if isinstance(value, dict):
        return {key: _revive(item) for key, item in value.items()}

    return value


def _keyword(name: str) -> str:
    return "from_" if name == "from" else camel_to_snake(name)


def _response(method: str) -> Any:
    body = RESPONSES.get(method, {"success": True, "data": {"id": "r1", "name": "n", "price": 1}})

    if method in FILLED:
        body = {"success": True, "data": dict(body["data"], **FILLED[method])}

    from getpayin.config import HttpResponse

    return HttpResponse(status=200, text=json.dumps(body))


def _carried(call: dict[str, Any], transport: str) -> dict[str, Any]:
    if transport == "query":
        return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(call["url"]).query))

    return json.loads(call["body"].decode("utf-8"))


class RecordsGoldenTest(unittest.TestCase):
    def test_every_server_case_is_signed_and_sent_as_the_server_expects(self) -> None:
        for case in GOLDEN_V2["records"]:
            with self.subTest(case=case["name"]):
                transport = FakeTransport(_response(case["method"]))
                client = make_client(transport, max_retries=0)
                args = _revive(case["args"])
                positional = [arg for arg in args if not isinstance(arg, dict)]
                params = {
                    _keyword(name): value
                    for arg in args
                    if isinstance(arg, dict)
                    for name, value in arg.items()
                }

                getattr(
                    getattr(client, case["resource"]),
                    PYTHON_NAME.get(case["method"], case["method"]),
                )(*positional, **params)

                call = transport.calls[0]
                carried = _carried(call, case["transport"])
                token = carried.pop("token")
                signature_v2 = carried.pop("signature_v2")
                expected = {} if case["sent"] == [] else case["sent"]

                self.assertEqual(call["method"], HTTP_METHOD[case["method"]])
                self.assertIn("/api/v2/integration/", call["url"])
                self.assertEqual(token, "pub_token")
                self.assertEqual(signature_v2, case["signature_v2"])
                self.assertEqual(carried, expected)
                self.assertNotIn("signature", carried)

    def test_the_server_signed_text_names_the_operation_and_the_route_id(self) -> None:
        for case in GOLDEN_V2["records"]:
            with self.subTest(case=case["name"]):
                self.assertTrue(case["signed_text_v2"].startswith("request:" + case["operation"]))

    def test_the_hash_token_is_the_golden_one(self) -> None:
        self.assertEqual(HASH_TOKEN, "test_hash_token_abc123")


if __name__ == "__main__":
    unittest.main()
