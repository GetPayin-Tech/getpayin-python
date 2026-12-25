"""The Idempotency-Key on products.create and customers.create, and the calls that carry none."""

from __future__ import annotations

import re
import unittest
from typing import Any

from helpers import FakeTransport, failure, make_client, ok

from getpayin import GetpayinApiError, GetpayinIdempotencyKeyError, GetpayinValidationError

PRODUCT = {"id": "p1", "name": "X", "price": 1}
CUSTOMER = {"id": "c1"}
NEW_PRODUCT = dict(name="X", price=1, currency="USD")
NEW_CUSTOMER = dict(first_name="A", last_name="B")


def _key(call: dict[str, Any]) -> Any:
    return call["headers"].get("Idempotency-Key")


class CreateKeyTest(unittest.TestCase):
    def test_it_sends_the_key_the_caller_gave(self) -> None:
        transport = FakeTransport(ok(PRODUCT, 201))
        client = make_client(transport)

        client.products.create(**NEW_PRODUCT, idempotency_key="order-1")
        client.customers.create(**NEW_CUSTOMER, idempotency_key="order-2")

        self.assertEqual([_key(call) for call in transport.calls], ["order-1", "order-2"])

    def test_it_makes_a_key_when_the_caller_gives_a_blank_one(self) -> None:
        for given in ("", "   "):
            with self.subTest(given=given):
                transport = FakeTransport(ok(PRODUCT, 201))
                make_client(transport).products.create(**NEW_PRODUCT, idempotency_key=given)

                self.assertRegex(_key(transport.calls[0]), r"^[0-9a-f-]{36}$")

    def test_it_makes_a_key_when_the_caller_gives_none(self) -> None:
        transport = FakeTransport(ok(PRODUCT, 201))

        make_client(transport).products.create(**NEW_PRODUCT)

        self.assertRegex(_key(transport.calls[0]), r"^[0-9a-f-]{36}$")

    def test_a_create_is_retried_after_a_5xx_with_the_same_generated_key(self) -> None:
        transport = FakeTransport(
            failure(503, message="down"), failure(503, message="down"), ok(PRODUCT, 201)
        )

        created = make_client(transport).products.create(**NEW_PRODUCT)

        self.assertEqual(created.id, "p1")
        self.assertEqual(len(transport.calls), 3)
        self.assertEqual(len({_key(call) for call in transport.calls}), 1)
        self.assertIsNotNone(_key(transport.calls[0]))

    def test_a_customer_create_is_retried_after_a_lost_connection_with_the_same_key(self) -> None:
        transport = FakeTransport(ConnectionResetError("hang up"), ok(CUSTOMER, 201))

        created = make_client(transport).customers.create(**NEW_CUSTOMER)

        self.assertEqual(created.id, "c1")
        self.assertEqual(len(transport.calls), 2)
        self.assertEqual(_key(transport.calls[0]), _key(transport.calls[1]))

    def test_the_callers_key_is_kept_across_retries(self) -> None:
        transport = FakeTransport(failure(500, message="boom"), ok(PRODUCT, 201))

        make_client(transport).products.create(**NEW_PRODUCT, idempotency_key="mine")

        self.assertEqual([_key(call) for call in transport.calls], ["mine", "mine"])

    def test_each_separate_call_gets_a_new_key(self) -> None:
        transport = FakeTransport(ok(PRODUCT, 201))
        client = make_client(transport)

        client.products.create(**NEW_PRODUCT)
        client.products.create(**NEW_PRODUCT)

        self.assertNotEqual(_key(transport.calls[0]), _key(transport.calls[1]))

    def test_a_reused_key_with_a_different_body_is_an_idempotency_key_error(self) -> None:
        reason = "This Idempotency-Key was already used for a different request."
        transport = FakeTransport(
            failure(
                422,
                message="The given data was invalid.",
                errors={"idempotency_key": [reason]},
            )
        )

        with self.assertRaises(GetpayinIdempotencyKeyError) as raised:
            make_client(transport).customers.create(**NEW_CUSTOMER, idempotency_key="k")

        self.assertEqual(raised.exception.message, reason)
        self.assertEqual(len(transport.calls), 1)

    def test_a_key_over_64_characters_is_refused_before_sending(self) -> None:
        transport = FakeTransport(ok(PRODUCT))

        with self.assertRaises(GetpayinValidationError) as raised:
            make_client(transport).products.create(**NEW_PRODUCT, idempotency_key="k" * 65)

        self.assertEqual(raised.exception.field, "idempotency_key")
        self.assertEqual(transport.calls, [])

    def test_a_generated_key_is_valid_for_the_header_rules(self) -> None:
        transport = FakeTransport(ok(PRODUCT, 201))
        make_client(transport).products.create(**NEW_PRODUCT)
        key = _key(transport.calls[0])

        self.assertLessEqual(len(key), 64)
        self.assertRegex(key, r"^[\x21-\x7e]+$")
        self.assertIsNotNone(re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", key))


class UpdateAndDeleteTest(unittest.TestCase):
    def test_updates_carry_no_key_and_are_not_retried(self) -> None:
        for label, call in {
            "products.update": lambda c: c.products.update("p1", price=200),
            "customers.update": lambda c: c.customers.update("c1", first_name="Jane"),
        }.items():
            with self.subTest(label):
                transport = FakeTransport(failure(503, message="down"))

                with self.assertRaises(GetpayinApiError) as raised:
                    call(make_client(transport, max_retries=3))

                self.assertEqual(raised.exception.status, 503)
                self.assertEqual(len(transport.calls), 1)
                self.assertEqual(transport.calls[0]["method"], "PATCH")
                self.assertIsNone(_key(transport.calls[0]))

    def test_a_delete_carries_no_key(self) -> None:
        transport = FakeTransport(ok({"deleted": True}))

        make_client(transport).products.delete("p1")

        self.assertIsNone(_key(transport.calls[0]))


if __name__ == "__main__":
    unittest.main()
