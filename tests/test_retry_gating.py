"""Which calls the SDK may replay after a transient failure, endpoint by endpoint.

A key counts as retry-safe only on the endpoints that honor it. On every other
write the SDK sends no key and never replays, because a replay after a lost
answer could act twice.
"""

from __future__ import annotations

import json
import socket
import unittest
from typing import Any, Callable

from helpers import FakeTransport, failure, make_client, ok

from getpayin import GetpayinApiError, GetpayinConnectionError, GetpayinValidationError
from getpayin.config import HttpResponse

REVOKE_BODY = {"success": True, "message": "Token revoked."}
PAYMENT = {"invoice_id": 1, "paid_status": "PAID", "auth_code": "A"}
CHECKOUT = {"checkout_url": "https://x/y", "invoice_id": 1, "expires_at": "t"}
CHARGE = {
    "invoice_id": 1,
    "invoice_number": "N",
    "amount": 1,
    "currency": "USD",
    "paid_status": "PAID",
    "card_token": "tok",
}
MANDATE = {"mandate_id": "m", "status": "active", "amount": 1, "completed_cycles": 0}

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
RECURRING = dict(
    first_name="S", last_name="D", email="s@e.com", order_title="G", order_amount="5",
    currency="USD", cadence_interval="month", cadence_count=1, consent_text="ok",
)  # fmt: skip

#: (label, success data, call taking (client, **extra), takes a key, replayed by default)
Call = Callable[..., Any]


def _success(label: str, data: Any) -> HttpResponse:
    """The server's success answer for a call, which for a revoke carries no ``data``."""
    if label == "cards.revoke":
        return HttpResponse(status=200, text=json.dumps(REVOKE_BODY))

    return ok(data)


def _calls() -> list[tuple[str, Any, Call, str, bool]]:
    """Each public call with a success body, whether it honors a key, and its default."""
    return [
        ("invoices.create", CHECKOUT, lambda c, **k: c.invoices.create(**INIT, **k), "key", False),
        ("vcc.charge", CHARGE, lambda c, **k: c.vcc.charge(**VCC, **k), "key", False),
        ("cards.charge", CHARGE, lambda c, **k: c.cards.charge(**CARD, **k), "key", False),
        (
            "payments.refund",
            PAYMENT,
            lambda c, **k: c.payments.refund(invoice_id=1, amount="1", **k),
            "key",
            False,
        ),
        (
            "recurring.create",
            {"checkout_url": "u", "mandate_id": "m", "invoice_id": 1, "expires_at": "t"},
            lambda c, **k: c.recurring.create(**RECURRING, **k),
            "key",
            False,
        ),
        (
            "payments.settle",
            PAYMENT,
            lambda c: c.payments.settle(invoice_id=1, amount="1"),
            "",
            False,
        ),
        ("payments.void", PAYMENT, lambda c: c.payments.void(invoice_id=1), "", False),
        (
            "payments.reverse_authorization",
            PAYMENT,
            lambda c: c.payments.reverse_authorization(invoice_id=1),
            "",
            False,
        ),
        (
            "cards.revoke",
            None,
            lambda c: c.cards.revoke(card_token="tok"),
            "",
            False,
        ),
        (
            "cards.create_tokenization",
            {
                "tokenization_id": "t", "tokenization_url": "u", "verification_amount": 1,
                "verification_currency": "EGP", "status": "pending", "expires_at": "t",
            },
            lambda c: c.cards.create_tokenization(first_name="A", last_name="B"),
            "",
            False,
        ),  # fmt: skip
        ("recurring.cancel", {"status": "cancelled"}, lambda c: c.recurring.cancel("m"), "", False),
        ("recurring.pause", {"status": "paused"}, lambda c: c.recurring.pause("m"), "", False),
        ("recurring.resume", {"status": "active"}, lambda c: c.recurring.resume("m"), "", False),
        (
            "payments.check_status",
            PAYMENT,
            lambda c: c.payments.check_status(invoice_id=1),
            "",
            True,
        ),
        ("recurring.status", MANDATE, lambda c: c.recurring.status("m"), "", True),
    ]


class RetryGatingTest(unittest.TestCase):
    def test_a_keyed_call_is_replayed_only_where_the_api_honors_the_key(self) -> None:
        for label, data, call, takes_key, _ in _calls():
            if takes_key == "":
                continue

            with self.subTest(label):
                transport = FakeTransport(failure(503, message="down"), _success(label, data))
                call(make_client(transport), idempotency_key="k-1")

                self.assertEqual(len(transport.calls), 2)
                for sent in transport.calls:
                    self.assertEqual(sent["headers"]["Idempotency-Key"], "k-1")

    def test_a_keyless_write_is_never_replayed(self) -> None:
        for label, data, call, _, replayed in _calls():
            if replayed:
                continue

            with self.subTest(label):
                transport = FakeTransport(failure(503, message="down"), _success(label, data))

                with self.assertRaises(GetpayinApiError):
                    call(make_client(transport))

                self.assertEqual(len(transport.calls), 1)
                self.assertNotIn("Idempotency-Key", transport.calls[0]["headers"])

    def test_a_read_is_replayed_without_a_key(self) -> None:
        for label, data, call, _, replayed in _calls():
            if not replayed:
                continue

            with self.subTest(label):
                transport = FakeTransport(failure(503, message="down"), _success(label, data))
                call(make_client(transport))

                self.assertEqual(len(transport.calls), 2)

    def test_a_lost_connection_is_replayed_only_when_replay_is_safe(self) -> None:
        for label, data, call, takes_key, replayed in _calls():
            with self.subTest(label):
                transport = FakeTransport(ConnectionResetError("reset"), _success(label, data))
                client = make_client(transport)

                if replayed:
                    call(client)
                    self.assertEqual(len(transport.calls), 2)
                elif takes_key:
                    call(client, idempotency_key="k-2")
                    self.assertEqual(len(transport.calls), 2)
                else:
                    with self.assertRaises(GetpayinConnectionError):
                        call(client)
                    self.assertEqual(len(transport.calls), 1)

    def test_settle_void_and_reverse_take_no_key_at_all(self) -> None:
        client = make_client(FakeTransport(ok(PAYMENT)))

        with self.assertRaises(TypeError):
            client.payments.settle(invoice_id=1, amount="1", idempotency_key="k")  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            client.payments.void(invoice_id=1, idempotency_key="k")  # type: ignore[call-arg]
        with self.assertRaises(TypeError):
            client.payments.reverse_authorization(invoice_id=1, idempotency_key="k")  # type: ignore[call-arg]

    def test_a_blank_key_is_not_sent_and_does_not_make_a_call_retryable(self) -> None:
        for blank in ("", "   ", "\t"):
            with self.subTest(key=repr(blank)):
                transport = FakeTransport(failure(503, message="down"), ok(CHECKOUT))
                client = make_client(transport)

                with self.assertRaises(GetpayinApiError):
                    client.invoices.create(**INIT, idempotency_key=blank)

                self.assertEqual(len(transport.calls), 1)
                self.assertNotIn("Idempotency-Key", transport.calls[0]["headers"])

    def test_a_charge_that_was_already_submitted_is_never_retried_even_with_a_key(self) -> None:
        message = "This charge was already submitted with the same idempotency key."

        for label, call in {
            "cards.charge": lambda c: c.cards.charge(**CARD, idempotency_key="k"),
            "vcc.charge": lambda c: c.vcc.charge(**VCC, idempotency_key="k"),
        }.items():
            with self.subTest(label):
                transport = FakeTransport(failure(422, message=message), ok(CHARGE))

                with self.assertRaises(GetpayinApiError):
                    call(make_client(transport))

                self.assertEqual(len(transport.calls), 1)


class IdempotencyKeyValidationTest(unittest.TestCase):
    def _refused(self, key: Any) -> None:
        transport = FakeTransport(ok(CHECKOUT))
        client = make_client(transport)

        with self.assertRaises(GetpayinValidationError) as raised:
            client.invoices.create(**INIT, idempotency_key=key)

        self.assertEqual(raised.exception.field, "idempotency_key")
        self.assertEqual(transport.calls, [])

    def test_a_key_that_cannot_be_sent_as_written_is_refused_before_sending(self) -> None:
        for label, key in {
            "a leading space": " abc",
            "a trailing space": "abc ",
            "a tab inside": "a\tb",
            "a trailing newline": "abc\n",
            "a control character": "a\x01b",
            "a non-ASCII letter": "café",
            "an emoji": "k-\U0001f600",
            "a number": 12345,
        }.items():
            with self.subTest(label):
                self._refused(key)

    def test_a_key_longer_than_64_characters_is_refused(self) -> None:
        self._refused("k" * 65)

    def test_a_key_of_exactly_64_characters_and_inner_spaces_is_sent(self) -> None:
        for key in ("k" * 64, "order 1057 retry", "a-b_c.d:e/f"):
            with self.subTest(key=key):
                transport = FakeTransport(ok(CHECKOUT))
                make_client(transport).invoices.create(**INIT, idempotency_key=key)

                self.assertEqual(transport.calls[0]["headers"]["Idempotency-Key"], key)


class TransportFailureTest(unittest.TestCase):
    def test_every_failure_after_the_request_was_sent_is_a_connection_error(self) -> None:
        import http.client
        import ssl
        import urllib.error

        failures = [
            ConnectionResetError("reset"),
            BrokenPipeError("pipe"),
            socket.timeout("timed out"),
            TimeoutError("timed out"),
            ssl.SSLError("tls"),
            http.client.IncompleteRead(b"par", 10),
            http.client.RemoteDisconnected("closed"),
            urllib.error.URLError("dns"),
            OSError("other"),
            RuntimeError("anything a custom transport raises"),
        ]

        for error in failures:
            with self.subTest(error=type(error).__name__):
                transport = FakeTransport(error)

                with self.assertRaises(GetpayinConnectionError) as raised:
                    make_client(transport).payments.settle(invoice_id=1, amount="1")

                self.assertIs(raised.exception.__cause__, error)
                self.assertEqual(len(transport.calls), 1)


if __name__ == "__main__":
    unittest.main()
