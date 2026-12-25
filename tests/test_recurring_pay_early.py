"""recurring.pay_early: only the mandate id is signed, and the call is never retried."""

from __future__ import annotations

import unittest

from helpers import GOLDEN_V2, FakeTransport, failure, make_client, ok

from getpayin import GetpayinApiError, GetpayinValidationError

ANSWER = {
    "checkout_url": "https://pay/checkout",
    "mandate_id": "M1",
    "invoice_id": 90,
    "intent": "remaining",
    "amount": 45000,
    "currency": "EGP",
    "cycle": 4,
    "expires_at": "2026-12-25T11:00:00Z",
}


class PayEarlyTest(unittest.TestCase):
    def test_it_signs_only_the_mandate_and_sends_the_intent_beside_the_signature(self) -> None:
        expected = next(m for m in GOLDEN_V2["mandates"] if m["action"] == "pay-early")
        transport = FakeTransport(ok(ANSWER))

        result = make_client(transport).recurring.pay_early(expected["mandate"], "remaining")

        self.assertEqual(
            transport.calls[0]["url"],
            f"https://pay.getpayin.com/api/v2/integration/recurring/{expected['mandate']}/pay-early",
        )
        self.assertEqual(
            transport.sent(),
            {
                "token": "pub_token",
                "intent": "remaining",
                "signature": expected["signature"],
                "signature_v2": expected["signature_v2"],
            },
        )
        self.assertEqual(result.checkout_url, "https://pay/checkout")
        self.assertEqual(result.mandate_id, "M1")
        self.assertEqual(result.invoice_id, 90)
        self.assertEqual(result.intent, "remaining")
        self.assertEqual(result.amount, 45000)
        self.assertEqual(result.currency, "EGP")
        self.assertEqual(result.cycle, 4)
        self.assertEqual(result.expires_at, "2026-12-25T11:00:00Z")

    def test_the_signature_is_the_same_for_either_intent(self) -> None:
        first = FakeTransport(ok(ANSWER))
        second = FakeTransport(ok(ANSWER))

        make_client(first).recurring.pay_early("M1", "next")
        make_client(second).recurring.pay_early("M1", "remaining")

        self.assertEqual(first.sent()["signature_v2"], second.sent()["signature_v2"])

    def test_an_unknown_intent_is_refused_before_sending(self) -> None:
        transport = FakeTransport(ok(ANSWER))

        for intent in ("all", "", None, "NEXT"):
            with self.subTest(intent=intent):
                with self.assertRaises(GetpayinValidationError) as raised:
                    make_client(transport).recurring.pay_early("M1", intent)  # type: ignore[arg-type]

                self.assertEqual(raised.exception.field, "intent")

        self.assertEqual(transport.calls, [])

    def test_a_403_or_a_422_is_an_api_error_with_the_message_and_is_not_retried(self) -> None:
        for status in (403, 422):
            with self.subTest(status=status):
                transport = FakeTransport(
                    failure(status, data={"message": "Not available."}), ok(ANSWER)
                )

                with self.assertRaises(GetpayinApiError) as raised:
                    make_client(transport).recurring.pay_early("M1", "next")

                self.assertEqual(raised.exception.status, status)
                self.assertEqual(raised.exception.message, "Not available.")
                self.assertEqual(len(transport.calls), 1)

    def test_it_is_not_retried_after_a_5xx_and_sends_no_key(self) -> None:
        transport = FakeTransport(failure(503, message="down"), ok(ANSWER))

        with self.assertRaises(GetpayinApiError):
            make_client(transport).recurring.pay_early("M1", "next")

        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn("Idempotency-Key", transport.calls[0]["headers"])


if __name__ == "__main__":
    unittest.main()
