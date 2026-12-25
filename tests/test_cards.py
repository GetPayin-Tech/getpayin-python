"""The cards resource against a fake transport."""

from __future__ import annotations

import unittest

from helpers import FakeTransport, failure, make_client, ok

from getpayin.errors import GetpayinApiError

TOKENIZATION = {
    "tokenization_id": "tz_1",
    "tokenization_url": "https://pay.getpayin.com/integration/checkout?x=1",
    "verification_amount": 100,
    "verification_currency": "EGP",
    "external_reference": "tok-ref-1",
    "status": "pending",
    "card_token": None,
    "expires_at": "2026-12-25T12:00:00+00:00",
}


class CreateTokenizationTest(unittest.TestCase):
    def test_it_posts_to_tokens_init_with_both_signatures_and_maps_the_result(self) -> None:
        transport = FakeTransport(ok(TOKENIZATION))
        client = make_client(transport)

        result = client.cards.create_tokenization(
            first_name="A", last_name="B", external_reference="tok-ref-1", currency="egp"
        )

        body = transport.sent()
        self.assertEqual(
            transport.calls[0]["url"], "https://pay.getpayin.com/api/v2/integration/tokens/init"
        )
        self.assertEqual(body["currency"], "EGP")
        self.assertIn("signature", body)
        self.assertIn("signature_v2", body)
        self.assertNotIn("card_number", body)
        self.assertEqual(result.tokenization_id, "tz_1")
        self.assertEqual(result.tokenization_url, TOKENIZATION["tokenization_url"])
        self.assertEqual(result.verification_amount, 100)
        self.assertEqual(result.verification_currency, "EGP")
        self.assertEqual(result.external_reference, "tok-ref-1")
        self.assertEqual(result.status, "pending")
        self.assertIsNone(result.card_token)
        self.assertEqual(result.expires_at, "2026-12-25T12:00:00+00:00")

    def test_it_returns_the_card_of_a_run_that_already_finished(self) -> None:
        finished = dict(
            TOKENIZATION, status="completed", card_token="CRD-9a07", external_reference=None
        )
        client = make_client(FakeTransport(ok(finished)))

        result = client.cards.create_tokenization(first_name="A", last_name="B")

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.card_token, "CRD-9a07")
        self.assertIsNone(result.external_reference)

    def test_it_carries_no_idempotency_key_and_is_never_retried(self) -> None:
        transport = FakeTransport(failure(503, message="down"), ok(TOKENIZATION))
        client = make_client(transport)

        with self.assertRaises(GetpayinApiError):
            client.cards.create_tokenization(first_name="A", last_name="B")

        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn("Idempotency-Key", transport.calls[0]["headers"])

    def test_the_removed_raw_card_call_is_gone(self) -> None:
        client = make_client(FakeTransport(ok({})))

        self.assertFalse(hasattr(client.cards, "tokenize"))


if __name__ == "__main__":
    unittest.main()
