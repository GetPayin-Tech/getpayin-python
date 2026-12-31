"""A 2xx answer without a JSON ``data`` object is a typed unknown outcome, never retried."""

from __future__ import annotations

import json
import unittest
from typing import Any, Callable

from helpers import FakeTransport, make_client, ok

from getpayin import (
    GetpayinApiError,
    GetpayinChargeAlreadySubmittedError,
    GetpayinChargeUnconfirmedError,
    GetpayinConnectionError,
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
    "payments.refund": lambda c: c.payments.refund(invoice_id=1, amount="5.00"),
    "payments.refund+key": lambda c: c.payments.refund(
        invoice_id=1, amount="5.00", idempotency_key="key-1"
    ),
}
READS: dict[str, Callable[[Any], Any]] = {
    "payments.check_status": lambda c: c.payments.check_status(invoice_id=1),
    "products.retrieve": lambda c: c.products.retrieve("p1"),
    "customers.retrieve": lambda c: c.customers.retrieve("c1"),
    "recurring.status": lambda c: c.recurring.status("m1"),
}
BODIES = (
    "<html>ok</html>",
    "",
    "[1]",
    "{}",
    '{"success": true}',
    '{"success": true, "data": null}',
    '{"success": true, "data": []}',
    '{"success": true, "data": "x"}',
)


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

    def test_settle_void_reverse_and_refund_raise_an_unknown_outcome_error(self) -> None:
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

    def test_a_read_with_an_unreadable_success_answer_is_a_plain_api_error(self) -> None:
        for name, call in READS.items():
            for text in BODIES:
                with self.subTest(call=name, text=text):
                    transport = FakeTransport(HttpResponse(status=200, text=text))

                    with self.assertRaises(GetpayinApiError) as raised:
                        call(make_client(transport, max_retries=0))

                    self.assertNotIsInstance(raised.exception, GetpayinOutcomeUnknownError)
                    self.assertEqual(raised.exception.status, 200)

    def test_a_list_without_its_data_and_meta_is_a_plain_api_error(self) -> None:
        for name, call in {
            "products.list": lambda c: c.products.list(),
            "customers.list": lambda c: c.customers.list(),
        }.items():
            for text in BODIES + ('{"success": true, "data": []}', '{"data": {}, "meta": {}}'):
                with self.subTest(call=name, text=text):
                    transport = FakeTransport(HttpResponse(status=200, text=text))

                    with self.assertRaises(GetpayinApiError) as raised:
                        call(make_client(transport, max_retries=0))

                    self.assertEqual(raised.exception.status, 200)

    def test_a_genuine_202_requires_authentication_is_still_a_result(self) -> None:
        body = {
            "success": False,
            "status": "requires_authentication",
            "message": "Authenticate",
            "data": {
                "invoice_id": 7,
                "card_token": "tok_1",
                "step_up_url": "https://acs.example/x",
                "access_token": "at",
                "authentication_transaction_id": "t1",
            },
        }
        transport = FakeTransport(HttpResponse(status=202, text=json.dumps(body)))

        result = make_client(transport).cards.charge(**CHARGE_BASE)

        self.assertTrue(result.requires_authentication)

    def test_a_202_that_is_not_an_authentication_step_is_unconfirmed(self) -> None:
        for text in ('{"success": false, "message": "m"}', '{"success": false, "data": null}'):
            with self.subTest(text=text):
                transport = FakeTransport(HttpResponse(status=202, text=text))

                with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                    make_client(transport).cards.charge(**CHARGE_BASE)

                self.assertEqual(raised.exception.status, 202)

    def test_a_202_with_a_paid_looking_body_is_unconfirmed_on_every_charge(self) -> None:
        paid = {
            "invoice_id": 7,
            "invoice_number": "INV-7",
            "amount": 100,
            "currency": "USD",
            "paid_status": "PAID",
            "card_token": "tok_1",
        }
        envelope = {"success": True, "data": paid}

        for name, call in CHARGES.items():
            with self.subTest(call=name):
                transport = FakeTransport(HttpResponse(status=202, text=json.dumps(envelope)))

                with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                    call(make_client(transport))

                self.assertEqual(raised.exception.status, 202)
                self.assertEqual(raised.exception.raw, envelope)
                self.assertEqual(len(transport.calls), 1)

    def test_a_cut_off_body_is_a_connection_error_and_a_never_retried_call_is_sent_once(
        self,
    ) -> None:
        for name, call in {**CHARGES, **OPERATIONS}.items():
            with self.subTest(call=name):
                transport = FakeTransport(OSError("IncompleteRead"))

                with self.assertRaises(GetpayinConnectionError):
                    call(make_client(transport))

                keyed = name.endswith("+key") or name in ("cards.charge", "vcc.charge")
                self.assertEqual(len(transport.calls), 3 if keyed else 1)

    def test_unknown_outcome_answers_are_never_retried(self) -> None:
        for name, call in {**CHARGES, **OPERATIONS}.items():
            with self.subTest(call=name):
                transport = FakeTransport(HttpResponse(status=200, text="{}"))

                with self.assertRaises(GetpayinOutcomeUnknownError):
                    call(make_client(transport, max_retries=5))

                self.assertEqual(len(transport.calls), 1)

    def test_an_already_submitted_charge_is_an_unknown_outcome(self) -> None:
        self.assertTrue(
            issubclass(GetpayinChargeAlreadySubmittedError, GetpayinOutcomeUnknownError)
        )
        self.assertFalse(issubclass(GetpayinConnectionError, GetpayinApiError))
        self.assertFalse(
            issubclass(GetpayinChargeAlreadySubmittedError, GetpayinChargeUnconfirmedError)
        )

    def test_a_vcc_422_unconfirmed_stays_charge_unconfirmed(self) -> None:
        text = json.dumps({"success": False, "unconfirmed": True, "message": "No answer."})
        transport = FakeTransport(HttpResponse(status=422, text=text))

        with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
            make_client(transport).vcc.charge(**CARD, idempotency_key="key-1")

        self.assertEqual(raised.exception.status, 422)
        self.assertEqual(len(transport.calls), 1)

    def test_a_good_answer_is_still_a_result(self) -> None:
        data = {"invoice_id": 1, "paid_status": "paid", "auth_code": "A"}
        transport = FakeTransport(ok(data))

        result = make_client(transport).payments.settle(invoice_id=1, amount="1.00")

        self.assertEqual(result.paid_status, "paid")
