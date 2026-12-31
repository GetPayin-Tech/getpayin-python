"""Typed API errors, the refund amount, and the connection error mapping."""

from __future__ import annotations

import json
import unittest

from helpers import FakeTransport, failure, make_client, ok

from getpayin import (
    GetpayinApiError,
    GetpayinChargeAlreadySubmittedError,
    GetpayinChargeUnconfirmedError,
    GetpayinConflictError,
    GetpayinIdempotencyKeyError,
    GetpayinNotFoundError,
)
from getpayin.config import HttpResponse

ALREADY_SUBMITTED = "This charge was already submitted with the same idempotency key."

VCC = dict(
    first_name="S", last_name="S", currency_id=1, price="10", product="W",
    card_number="4111111111111111", card_expiry_month="12", card_expiry_year="2030",
    country="EG", address="A", city="C",
)  # fmt: skip
CARD = dict(
    card_token="tok", initiator="merchant", first_name="A", last_name="B",
    currency="USD", price="10", product="W", country="EG", address="A", city="C",
)  # fmt: skip
INIT = dict(
    first_name="J", last_name="D", email="j@e.com",
    order_title="X", order_amount="10.00", currency="USD",
)  # fmt: skip


def _raised(response: HttpResponse, call: str = "init") -> GetpayinApiError:
    client = make_client(FakeTransport(response), max_retries=0)

    try:
        if call == "vcc":
            client.vcc.charge(**VCC)
        elif call == "card":
            client.cards.charge(**CARD)
        elif call == "refund":
            client.payments.refund(invoice_id=1, amount="1")
        else:
            client.invoices.create(**INIT)
    except GetpayinApiError as error:
        return error

    raise AssertionError("expected GetpayinApiError")


class TypedErrorTest(unittest.TestCase):
    def test_a_404_is_not_found_with_the_servers_message(self) -> None:
        error = _raised(failure(404, message="Product not found."))

        self.assertIsInstance(error, GetpayinNotFoundError)
        self.assertIsInstance(error, GetpayinApiError)
        self.assertEqual(error.message, "Product not found.")
        self.assertTrue(error.is_not_found)
        self.assertEqual(error.status, 404)

    def test_a_409_is_a_conflict_with_the_servers_message(self) -> None:
        error = _raised(failure(409, message="The key was used with different terms."), "refund")

        self.assertIsInstance(error, GetpayinConflictError)
        self.assertEqual(error.message, "The key was used with different terms.")
        self.assertTrue(error.is_idempotency_conflict)

    def test_a_422_under_idempotency_key_carries_the_field_error(self) -> None:
        reason = "The key was already used for a different request."
        error = _raised(
            failure(
                422, message="The given data was invalid.", errors={"idempotency_key": [reason]}
            )
        )

        self.assertIsInstance(error, GetpayinIdempotencyKeyError)
        self.assertEqual(error.message, reason)
        self.assertTrue(error.is_idempotency_key_rejected)
        self.assertEqual(error.errors, {"idempotency_key": [reason]})

    def test_a_422_about_another_field_is_a_plain_api_error(self) -> None:
        error = _raised(failure(422, message="Invalid.", errors={"email": ["Bad email."]}))

        self.assertIs(type(error), GetpayinApiError)
        self.assertFalse(error.is_idempotency_key_rejected)
        self.assertEqual(error.errors, {"email": ["Bad email."]})

    def test_a_422_with_an_empty_key_error_is_a_plain_api_error(self) -> None:
        error = _raised(failure(422, message="Invalid.", errors={"idempotency_key": []}))

        self.assertIs(type(error), GetpayinApiError)

    def test_a_charge_already_submitted_is_typed_on_both_charge_endpoints(self) -> None:
        for call in ("card", "vcc"):
            with self.subTest(call):
                error = _raised(failure(422, message=ALREADY_SUBMITTED), call)

                self.assertIsInstance(error, GetpayinChargeAlreadySubmittedError)
                self.assertIsInstance(error, GetpayinApiError)
                self.assertEqual(error.message, ALREADY_SUBMITTED)
                self.assertEqual(error.status, 422)

    def test_the_same_sentence_with_field_errors_is_not_already_submitted(self) -> None:
        error = _raised(failure(422, message=ALREADY_SUBMITTED, errors={"price": ["Bad."]}), "vcc")

        self.assertIs(type(error), GetpayinApiError)

    def test_a_different_sentence_is_not_already_submitted(self) -> None:
        error = _raised(failure(422, message="This charge was declined."), "vcc")

        self.assertIs(type(error), GetpayinApiError)

    def test_the_sentence_on_another_status_is_not_already_submitted(self) -> None:
        error = _raised(failure(400, message=ALREADY_SUBMITTED), "vcc")

        self.assertIs(type(error), GetpayinApiError)

    def test_a_vcc_422_with_unconfirmed_true_is_a_charge_unconfirmed_error(self) -> None:
        error = _raised(
            failure(
                422, message="The bank did not answer.", unconfirmed=True, code="charge_unconfirmed"
            ),
            "vcc",
        )

        self.assertIsInstance(error, GetpayinChargeUnconfirmedError)
        self.assertEqual(error.message, "The bank did not answer.")
        self.assertEqual(error.raw["code"], "charge_unconfirmed")

    def test_a_422_with_unconfirmed_false_is_a_decline(self) -> None:
        error = _raised(failure(422, message="Declined.", unconfirmed=False), "vcc")

        self.assertIs(type(error), GetpayinApiError)

    def test_a_charge_that_may_have_gone_through_is_never_replayed(self) -> None:
        for label, response in {
            "already submitted": failure(422, message=ALREADY_SUBMITTED),
            "unconfirmed": failure(422, message="Unanswered.", unconfirmed=True),
        }.items():
            with self.subTest(label):
                transport = FakeTransport(response, ok({}))
                client = make_client(transport)

                with self.assertRaises(GetpayinApiError):
                    client.vcc.charge(**VCC, idempotency_key="k")

                self.assertEqual(len(transport.calls), 1)

    def test_the_status_flags_still_hold(self) -> None:
        self.assertTrue(_raised(failure(429, message="slow")).is_rate_limited)
        self.assertTrue(_raised(failure(403, message="no")).is_forbidden)


class RefundAmountTest(unittest.TestCase):
    """``refund_amount`` is in major units, as the server sends it, never truncated."""

    def _refund(self, amount: object):
        transport = FakeTransport(
            HttpResponse(
                status=200,
                text=json.dumps(
                    {
                        "success": True,
                        "data": {
                            "invoice_id": 7,
                            "paid_status": "PARTIALLY_REFUNDED",
                            "auth_code": None,
                            "refund_amount": amount,
                        },
                    }
                ),
            )
        )

        return transport, make_client(transport).payments.refund(invoice_id=7, amount="10.50")

    def test_a_fractional_amount_is_not_cut_to_a_whole_number(self) -> None:
        transport, result = self._refund(10.5)

        self.assertEqual(result.refund_amount, 10.5)
        self.assertIsInstance(result.refund_amount, float)
        self.assertEqual(transport.sent()["amount"], "10.50")

    def test_the_amount_is_returned_exactly_as_delivered(self) -> None:
        for delivered in (0.99, 0.01, 1234.56, 10, 3.0):
            with self.subTest(delivered=delivered):
                _, result = self._refund(delivered)

                self.assertEqual(result.refund_amount, delivered)
                self.assertEqual(type(result.refund_amount), type(delivered))

    def test_a_missing_amount_is_none(self) -> None:
        transport = FakeTransport(ok({"invoice_id": 7, "paid_status": "REFUNDED"}))
        result = make_client(transport).payments.refund(invoice_id=7, amount="1")

        self.assertIsNone(result.refund_amount)
        self.assertIsNone(result.auth_code)


if __name__ == "__main__":
    unittest.main()
