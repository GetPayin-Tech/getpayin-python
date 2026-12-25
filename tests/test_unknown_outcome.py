"""A 2xx answer that is not a JSON object is a typed unknown outcome, never retried."""

from __future__ import annotations

import unittest
from typing import Any, Callable

from helpers import FakeTransport, make_client

from getpayin import (
    GetpayinApiError,
    GetpayinChargeUnconfirmedError,
    GetpayinOutcomeUnknownError,
)
from getpayin.config import HttpResponse

CARD = dict(
    first_name="A",
    last_name="B",
    card_number="4111111111111111",
    card_expiry_month=12,
    card_expiry_year=2030,
    country="EG",
    address="a",
    city="c",
    currency_id=1,
    price="10.00",
    product="Widget",
)
CHARGE_BASE = dict(
    card_token="tok_1", initiator="customer", currency="USD", price="100.00", product="Widget"
)

CHARGES: dict[str, Callable[[Any], Any]] = {
    "cards.charge": lambda c: c.cards.charge(**CHARGE_BASE, idempotency_key="key-1"),
    "cards.complete_authentication": lambda c: c.cards.complete_authentication(
        card_token="tok_1", invoice_id=1, authentication_transaction_id="txn_1"
    ),
    "vcc.charge": lambda c: c.vcc.charge(**CARD, idempotency_key="key-1"),
}
OPERATIONS: dict[str, Callable[[Any], Any]] = {
    "payments.settle": lambda c: c.payments.settle(invoice_id=1, amount="5.00"),
    "payments.void": lambda c: c.payments.void(invoice_id=1),
    "payments.reverse_authorization": lambda c: c.payments.reverse_authorization(invoice_id=1),
}
BODIES = ("<html>ok</html>", "", "[1]")


class UnknownOutcomeTest(unittest.TestCase):
    def test_a_charge_with_an_unreadable_success_answer_is_unconfirmed(self) -> None:
        for name, call in CHARGES.items():
            for status in (200, 201, 202):
                for text in BODIES:
                    with self.subTest(call=name, status=status, text=text):
                        transport = FakeTransport(HttpResponse(status=status, text=text))

                        with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                            call(make_client(transport))

                        self.assertEqual(raised.exception.status, status)
                        self.assertIn("outcome is unknown", str(raised.exception))
                        self.assertIn("may have gone through", str(raised.exception))
                        self.assertEqual(len(transport.calls), 1)

    def test_settle_void_and_reverse_raise_an_unknown_outcome_error(self) -> None:
        for name, call in OPERATIONS.items():
            for text in BODIES:
                with self.subTest(call=name, text=text):
                    transport = FakeTransport(HttpResponse(status=200, text=text))

                    with self.assertRaises(GetpayinOutcomeUnknownError) as raised:
                        call(make_client(transport))

                    self.assertNotIsInstance(raised.exception, GetpayinChargeUnconfirmedError)
                    self.assertEqual(raised.exception.status, 200)
                    self.assertIn("outcome is unknown", str(raised.exception))
                    self.assertIn("may have taken effect", str(raised.exception))
                    self.assertEqual(len(transport.calls), 1)

    def test_both_errors_are_api_errors(self) -> None:
        self.assertTrue(issubclass(GetpayinOutcomeUnknownError, GetpayinApiError))
        self.assertTrue(issubclass(GetpayinChargeUnconfirmedError, GetpayinOutcomeUnknownError))
