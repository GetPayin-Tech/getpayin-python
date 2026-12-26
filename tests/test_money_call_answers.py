"""A 2xx failure envelope on a money call is an unknown outcome, never a plain decline."""

from __future__ import annotations

import json
import unittest

from helpers import FakeTransport, make_client
from test_unknown_outcome import CHARGE_BASE, CHARGES, OPERATIONS

from getpayin import (
    GetpayinApiError,
    GetpayinChargeUnconfirmedError,
    GetpayinOutcomeUnknownError,
)
from getpayin.config import HttpResponse

FAILURES = (
    '{"success": false, "message": "Declined"}',
    '{"success": false, "message": "Declined", "data": {"invoice_id": 1}}',
)


class MoneyCallAnswersTest(unittest.TestCase):
    def test_a_2xx_failure_envelope_on_a_charge_is_unconfirmed(self) -> None:
        for name, call in CHARGES.items():
            for status in (200, 201):
                for text in FAILURES:
                    with self.subTest(call=name, status=status, text=text):
                        transport = FakeTransport(HttpResponse(status=status, text=text))

                        with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                            call(make_client(transport))

                        self.assertEqual(raised.exception.status, status)
                        self.assertEqual(len(transport.calls), 1)

    def test_a_2xx_failure_envelope_on_an_operation_is_an_unknown_outcome(self) -> None:
        for name, call in OPERATIONS.items():
            for text in FAILURES:
                with self.subTest(call=name, text=text):
                    transport = FakeTransport(HttpResponse(status=200, text=text))

                    with self.assertRaises(GetpayinOutcomeUnknownError) as raised:
                        call(make_client(transport))

                    self.assertNotIsInstance(raised.exception, GetpayinChargeUnconfirmedError)
                    self.assertEqual(raised.exception.status, 200)
                    self.assertEqual(len(transport.calls), 1)

    def test_a_non_2xx_failure_envelope_is_unchanged(self) -> None:
        for name, call in {**CHARGES, **OPERATIONS}.items():
            with self.subTest(call=name):
                transport = FakeTransport(
                    HttpResponse(status=422, text='{"success": false, "message": "Declined"}')
                )

                with self.assertRaises(GetpayinApiError) as raised:
                    call(make_client(transport))

                self.assertNotIsInstance(raised.exception, GetpayinOutcomeUnknownError)
                self.assertEqual(raised.exception.status, 422)

    def test_a_check_status_failure_envelope_is_still_a_plain_api_error(self) -> None:
        transport = FakeTransport(
            HttpResponse(status=200, text='{"success": false, "message": "No"}')
        )

        with self.assertRaises(GetpayinApiError) as raised:
            make_client(transport).payments.check_status(invoice_id=1)

        self.assertNotIsInstance(raised.exception, GetpayinOutcomeUnknownError)

    def test_a_202_requires_authentication_is_still_a_result(self) -> None:
        body = {
            "success": False,
            "status": "requires_authentication",
            "message": "m",
            "data": {
                "invoice_id": 1,
                "card_token": "tok_1",
                "step_up_url": "https://x",
                "access_token": "a",
                "authentication_transaction_id": "t",
            },
        }
        transport = FakeTransport(HttpResponse(status=202, text=json.dumps(body)))

        result = make_client(transport).cards.charge(**CHARGE_BASE, idempotency_key="key-1")

        self.assertTrue(result.requires_authentication)


if __name__ == "__main__":
    unittest.main()
