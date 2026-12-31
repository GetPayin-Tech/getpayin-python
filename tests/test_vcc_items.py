"""vcc.charge with saved products, and the answers a charge can get."""

from __future__ import annotations

import unittest

from helpers import GOLDEN_V2, FakeTransport, failure, make_client, ok, snake_keys

from getpayin import (
    GetpayinApiError,
    GetpayinChargeAlreadySubmittedError,
    GetpayinChargeUnconfirmedError,
    GetpayinIdempotencyKeyError,
    GetpayinValidationError,
)

CHARGED = {
    "invoice_id": 5,
    "invoice_number": "INV-5",
    "amount": 24690,
    "currency": "USD",
    "paid_status": "PAID",
}
CARD = dict(
    first_name="Sam", last_name="Smith", card_number="4111111111111111",
    card_expiry_month="12", card_expiry_year="2030", country="EG", address="5 Nile St",
    city="Cairo",
)  # fmt: skip
ITEMS = [{"product_id": "p1", "quantity": 2}, {"product_id": "p2", "quantity": 1}]


class VccChargeTest(unittest.TestCase):
    def test_a_charge_without_items_keeps_the_body_and_signatures_it_always_had(self) -> None:
        case = next(
            c for c in GOLDEN_V2["requests"] if c["name"] == "vcc.charge in the United States"
        )
        transport = FakeTransport(ok(CHARGED, 201))

        make_client(transport).vcc.charge(**snake_keys(case["sdkInput"]))

        self.assertEqual(transport.sent()["signature"], case["signature"])
        self.assertEqual(transport.sent()["signature_v2"], case["signature_v2"])

    def test_items_are_sent_and_signed_after_the_state_block(self) -> None:
        case = next(
            c
            for c in GOLDEN_V2["requests"]
            if c["name"].startswith("vcc.charge with twelve items")
        )
        transport = FakeTransport(ok(CHARGED, 201))

        make_client(transport).vcc.charge(**snake_keys(case["sdkInput"]))

        body = transport.sent()
        self.assertEqual(len(body["items"]), 12)
        self.assertEqual(body["signature"], case["signature"])
        self.assertEqual(body["signature_v2"], case["signature_v2"])
        self.assertEqual(body["us_state"], "NY")

    def test_items_need_no_price_product_or_currency_id_and_map_the_answer(self) -> None:
        transport = FakeTransport(ok(CHARGED, 201))

        result = make_client(transport).vcc.charge(**CARD, items=ITEMS)

        body = transport.sent()
        self.assertEqual(body["items"], ITEMS)
        for name in ("price", "product", "currency_id"):
            self.assertNotIn(name, body)
        self.assertEqual(result.invoice_id, 5)
        self.assertEqual(result.amount, 24690)
        self.assertEqual(result.paid_status, "PAID")

    def test_a_currency_id_is_still_allowed_with_items(self) -> None:
        transport = FakeTransport(ok(CHARGED, 201))

        make_client(transport).vcc.charge(**CARD, items=ITEMS, currency_id=1)

        self.assertEqual(transport.sent()["currency_id"], "1")

    def test_price_and_product_are_refused_next_to_items_and_needed_without(self) -> None:
        client = make_client(FakeTransport(ok(CHARGED)))

        for field in ("price", "product"):
            with self.subTest(refused=field):
                with self.assertRaises(GetpayinValidationError) as raised:
                    client.vcc.charge(**CARD, items=ITEMS, **{field: "x"})

                self.assertEqual(raised.exception.field, field)

        full = dict(currency_id=1, price="10", product="W")
        for field in full:
            with self.subTest(required=field):
                with self.assertRaises(GetpayinValidationError) as raised:
                    client.vcc.charge(**CARD, **dict(full, **{field: None}))

                self.assertEqual(raised.exception.field, field)

    def test_a_list_the_server_would_refuse_is_refused_before_sending(self) -> None:
        transport = FakeTransport(ok(CHARGED))

        with self.assertRaises(GetpayinValidationError) as raised:
            make_client(transport).vcc.charge(**CARD, items=[])

        self.assertEqual(raised.exception.field, "items")
        self.assertEqual(transport.calls, [])


class VccAnswersTest(unittest.TestCase):
    def test_a_repeated_charge_is_typed_and_never_retried(self) -> None:
        message = "This charge was already submitted with the same idempotency key."
        transport = FakeTransport(failure(422, message=message), ok(CHARGED))

        with self.assertRaises(GetpayinChargeAlreadySubmittedError):
            make_client(transport).vcc.charge(
                **CARD, currency_id=1, price="1", product="W", idempotency_key="k"
            )

        self.assertEqual(len(transport.calls), 1)

    def test_an_unanswered_charge_is_typed_and_never_retried(self) -> None:
        transport = FakeTransport(
            failure(422, message="The bank did not answer.", unconfirmed=True), ok(CHARGED)
        )

        with self.assertRaises(GetpayinChargeUnconfirmedError):
            make_client(transport).vcc.charge(
                **CARD, currency_id=1, price="1", product="W", idempotency_key="k"
            )

        self.assertEqual(len(transport.calls), 1)

    def test_a_reused_key_with_a_different_request_is_an_idempotency_key_error(self) -> None:
        response = failure(
            422, message="Invalid.", errors={"idempotency_key": ["Used for another request."]}
        )

        with self.assertRaises(GetpayinIdempotencyKeyError):
            make_client(FakeTransport(response)).vcc.charge(
                **CARD, currency_id=1, price="1", product="W", idempotency_key="k"
            )

    def test_a_decline_is_a_plain_api_error(self) -> None:
        with self.assertRaises(GetpayinApiError) as raised:
            make_client(FakeTransport(failure(422, message="Declined."))).vcc.charge(
                **CARD, currency_id=1, price="1", product="W"
            )

        self.assertIs(type(raised.exception), GetpayinApiError)


if __name__ == "__main__":
    unittest.main()
