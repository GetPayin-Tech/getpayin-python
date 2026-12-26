"""A data object missing a field a money call always gets is an unknown outcome."""

from __future__ import annotations

import json
import unittest
from typing import Any, Callable

from helpers import FakeTransport, make_client, ok
from test_unknown_outcome import CHARGE_BASE, CHARGES, OPERATIONS

from getpayin import (
    GetpayinChargeUnconfirmedError,
    GetpayinOutcomeUnknownError,
)
from getpayin.config import HttpResponse

CHARGE_DATA = {
    "invoice_id": 1,
    "invoice_number": "INV-1",
    "amount": 10000,
    "currency": "USD",
    "paid_status": "paid",
    "card_token": "tok_1",
}
PAYMENT_DATA = {"invoice_id": 1, "paid_status": "paid", "auth_code": "A"}
REFUND_DATA = {**PAYMENT_DATA, "refund_amount": "5.00"}
VCC_DATA = {key: CHARGE_DATA[key] for key in CHARGE_DATA if key != "card_token"}

CHARGE_CALLS: dict[str, tuple[Callable[[Any], Any], dict[str, Any]]] = {
    "cards.charge": (CHARGES["cards.charge"], CHARGE_DATA),
    "cards.complete_authentication": (CHARGES["cards.complete_authentication"], CHARGE_DATA),
    "vcc.charge": (CHARGES["vcc.charge"], VCC_DATA),
}
OPERATION_CALLS: dict[str, tuple[Callable[[Any], Any], dict[str, Any]]] = {
    "payments.settle": (OPERATIONS["payments.settle"], PAYMENT_DATA),
    "payments.void": (OPERATIONS["payments.void"], PAYMENT_DATA),
    "payments.reverse_authorization": (OPERATIONS["payments.reverse_authorization"], PAYMENT_DATA),
    "payments.refund": (OPERATIONS["payments.refund"], REFUND_DATA),
}
REQUIRED = {
    "cards.charge": (
        "invoice_id", "invoice_number", "amount", "currency", "paid_status", "card_token",
    ),
    "cards.complete_authentication": (
        "invoice_id", "invoice_number", "amount", "currency", "paid_status", "card_token",
    ),
    "vcc.charge": ("invoice_id", "invoice_number", "amount", "currency", "paid_status"),
    "payments.settle": ("invoice_id", "paid_status"),
    "payments.void": ("invoice_id", "paid_status"),
    "payments.reverse_authorization": ("invoice_id", "paid_status"),
    "payments.refund": ("invoice_id", "paid_status"),
}

class MoneyCallFieldsTest(unittest.TestCase):
    def test_a_missing_required_field_is_an_unknown_outcome_with_the_real_status(self) -> None:
        calls = {**CHARGE_CALLS, **OPERATION_CALLS}
        statuses = {"cards.charge": 201, "vcc.charge": 200}

        for name, (call, data) in calls.items():
            status = statuses.get(name, 200)
            expected = (
                GetpayinChargeUnconfirmedError
                if name in CHARGE_CALLS
                else GetpayinOutcomeUnknownError
            )

            for field in REQUIRED[name]:
                for removed in ("absent", "null"):
                    with self.subTest(call=name, field=field, removed=removed):
                        body = {k: v for k, v in data.items() if k != field}
                        if removed == "null":
                            body[field] = None
                        transport = FakeTransport(ok(body, status))

                        with self.assertRaises(expected) as raised:
                            call(make_client(transport))

                        self.assertEqual(raised.exception.status, status)
                        self.assertEqual(len(transport.calls), 1)

    def test_a_data_object_without_success_true_is_not_a_paid_charge(self) -> None:
        for name, (call, data) in CHARGE_CALLS.items():
            for status in (200, 201):
                for envelope in ({"data": data}, {"success": False, "data": data}):
                    with self.subTest(call=name, status=status, envelope=envelope):
                        answer = HttpResponse(status=status, text=json.dumps(envelope))
                        transport = FakeTransport(answer)

                        with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                            call(make_client(transport))

                        self.assertEqual(raised.exception.status, status)
                        self.assertEqual(raised.exception.raw, envelope)
                        self.assertEqual(len(transport.calls), 1)

    def test_an_optional_field_may_be_missing(self) -> None:
        settle = ok({"invoice_id": 1, "paid_status": "paid"})
        refund = ok({"invoice_id": 1, "paid_status": "paid"})

        self.assertIsNone(
            make_client(FakeTransport(settle)).payments.settle(invoice_id=1, amount="1").auth_code
        )
        self.assertIsNone(
            make_client(FakeTransport(refund))
            .payments.refund(invoice_id=1, amount="1")
            .refund_amount
        )

    def test_a_charge_answer_amount_is_returned_in_minor_units_unchanged(self) -> None:
        for name, (call, data) in CHARGE_CALLS.items():
            with self.subTest(call=name):
                result = call(make_client(FakeTransport(ok(dict(data, amount=10000)))))

                self.assertEqual(result.amount, 10000)
                self.assertIsInstance(result.amount, int)

    def test_a_complete_answer_is_still_a_result(self) -> None:
        result = make_client(FakeTransport(ok(CHARGE_DATA, 201))).cards.charge(
            **CHARGE_BASE, idempotency_key="key-1"
        )

        self.assertEqual(result.card_token, "tok_1")


if __name__ == "__main__":
    unittest.main()
