"""The customers resource against a fake transport."""

from __future__ import annotations

import json
import unittest
import urllib.parse
from typing import Any

from helpers import FakeTransport, failure, make_client, ok

from getpayin import (
    GetpayinApiError,
    GetpayinConflictError,
    GetpayinNotFoundError,
    GetpayinValidationError,
)
from getpayin.config import HttpResponse
from getpayin.record_types import Customer, Money

RAW_CUSTOMER = {
    "id": "8a2b4c6d8e0f1",
    "display_name": "John D.",
    "first_name": "John",
    "last_name": "Doe",
    "contact_name": None,
    "email": "john.doe@example.com",
    "phone": "+201000000000",
    "website": None,
    "vat_number": None,
    "currency": "EGP",
    "external_reference": "crm-42",
    "created_at": "2026-12-24T10:00:00Z",
    "updated_at": "2026-12-24T11:00:00Z",
}
CUSTOMER = Customer(
    id="8a2b4c6d8e0f1",
    display_name="John D.",
    first_name="John",
    last_name="Doe",
    email="john.doe@example.com",
    phone="+201000000000",
    currency="EGP",
    external_reference="crm-42",
    created_at="2026-12-24T10:00:00Z",
    updated_at="2026-12-24T11:00:00Z",
)
RANGE = {"from": "2026-05-01", "to": "2026-05-31", "timezone": "Africa/Cairo"}


def _query(call: dict[str, Any]) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(call["url"]).query))


class CustomersTest(unittest.TestCase):
    def test_a_page_is_listed_with_its_meta(self) -> None:
        body = {
            "success": True,
            "data": [RAW_CUSTOMER],
            "meta": {"current_page": 1, "last_page": 1, "per_page": 20, "total": 1},
        }
        transport = FakeTransport(HttpResponse(status=200, text=json.dumps(body)))

        page = make_client(transport).customers.list(search="jo+hn", external_reference="crm-42")

        self.assertEqual(page.data, [CUSTOMER])
        self.assertEqual(page.meta.total, 1)
        self.assertEqual(_query(transport.calls[0])["search"], "jo+hn")
        self.assertEqual(_query(transport.calls[0])["external_reference"], "crm-42")

    def test_create_sends_snake_case_fields_and_maps_the_answer(self) -> None:
        transport = FakeTransport(ok(RAW_CUSTOMER, 201))

        customer = make_client(transport).customers.create(
            first_name="John",
            last_name="Doe",
            display_name="John D.",
            email="john.doe@example.com",
            external_reference="crm-42",
        )

        body = transport.sent()
        self.assertEqual(customer, CUSTOMER)
        self.assertEqual(
            transport.calls[0]["url"], "https://pay.getpayin.com/api/v2/integration/customers"
        )
        self.assertEqual(body["first_name"], "John")
        self.assertEqual(body["display_name"], "John D.")
        self.assertNotIn("phone", body)
        self.assertNotIn("signature", body)
        self.assertIn("signature_v2", body)

    def test_an_update_with_no_field_is_refused(self) -> None:
        transport = FakeTransport(ok(RAW_CUSTOMER))

        with self.assertRaises(GetpayinValidationError) as raised:
            make_client(transport).customers.update("8a2b4c6d8e0f1")

        self.assertEqual(raised.exception.field, "fields")
        self.assertEqual(transport.calls, [])

    def test_update_patches_and_delete_deletes(self) -> None:
        transport = FakeTransport(ok(RAW_CUSTOMER))
        client = make_client(transport)

        client.customers.update("8a2b4c6d8e0f1", phone="")
        self.assertEqual(transport.calls[0]["method"], "PATCH")
        self.assertEqual(transport.sent(0)["phone"], "")

        transport = FakeTransport(ok({"deleted": True}))
        result = make_client(transport).customers.delete("8a2b4c6d8e0f1")
        self.assertTrue(result.deleted)
        self.assertEqual(transport.calls[0]["method"], "DELETE")
        self.assertIsNone(transport.calls[0]["body"])

    def test_a_blank_id_is_refused_before_sending(self) -> None:
        transport = FakeTransport(ok({}))
        client = make_client(transport)

        for call in (client.customers.retrieve, client.customers.delete):
            for blank in ("", "  ", None):
                with self.assertRaises(GetpayinValidationError):
                    call(blank)  # type: ignore[arg-type]

        self.assertEqual(transport.calls, [])

    def test_an_id_of_dots_is_refused_before_sending(self) -> None:
        for dots in (".", ".."):
            with self.subTest(id=dots):
                transport = FakeTransport(ok({}))
                client = make_client(transport)

                for call in (client.customers.retrieve, client.customers.delete):
                    with self.assertRaises(GetpayinValidationError):
                        call(dots)

                with self.assertRaises(GetpayinValidationError):
                    client.customers.retrieve_stats(dots)

                with self.assertRaises(GetpayinValidationError):
                    client.customers.update(dots, phone="1")

                self.assertEqual(transport.calls, [])

    def test_404_409_and_422_map_to_their_errors(self) -> None:
        with self.assertRaises(GetpayinNotFoundError):
            make_client(FakeTransport(failure(404, message="Not found."))).customers.retrieve("x")

        with self.assertRaises(GetpayinConflictError) as conflict:
            conflicting = FakeTransport(failure(409, message="Has pay requests."))
            make_client(conflicting).customers.delete("x")
        self.assertEqual(conflict.exception.message, "Has pay requests.")

        with self.assertRaises(GetpayinApiError) as invalid:
            make_client(
                FakeTransport(failure(422, message="Invalid.", errors={"email": ["Taken."]}))
            ).customers.create(first_name="A", last_name="B", email="a@b.co")
        self.assertIs(type(invalid.exception), GetpayinApiError)
        self.assertEqual(invalid.exception.errors, {"email": ["Taken."]})

    def test_stats_maps_a_series(self) -> None:
        data = {
            "range": RANGE,
            "customers": 10,
            "added": 2,
            "paying": 1,
            "series": [{"period_start": "2026-05-01", "added": 2, "paying": 1}],
        }

        stats = make_client(FakeTransport(ok(data))).customers.stats(granularity="month")

        self.assertEqual((stats.customers, stats.added, stats.paying), (10, 2, 1))
        self.assertEqual(stats.series[0].paying, 1)  # type: ignore[index]
        self.assertEqual(stats.range.timezone, "Africa/Cairo")

    def test_one_customer_keeps_money_per_currency_in_minor_units(self) -> None:
        data = {
            "range": RANGE,
            "payments_count": 3,
            "paid": [
                {"currency": "USD", "amount": 12345},
                {"currency": "EGP", "amount": 5000},
            ],
            "refunded": [{"currency": "USD", "amount": 100}],
            "last_payment_at": "2026-05-30",
            "open_pay_requests": 1,
            "series": [
                {
                    "period_start": "2026-05-01",
                    "payments_count": 3,
                    "paid": [{"currency": "USD", "amount": 12345}],
                    "refunded": [],
                }
            ],
        }
        transport = FakeTransport(ok(data))

        stats = make_client(transport).customers.retrieve_stats("8a2b4c6d8e0f1", from_="2026-05-01")

        self.assertEqual(
            urllib.parse.urlsplit(transport.calls[0]["url"]).path,
            "/api/v2/integration/customers/8a2b4c6d8e0f1/stats",
        )
        self.assertEqual(
            stats.paid,
            [Money(currency="USD", amount=12345), Money(currency="EGP", amount=5000)],
        )
        self.assertEqual(stats.refunded, [Money(currency="USD", amount=100)])
        self.assertEqual(stats.open_pay_requests, 1)
        self.assertEqual(stats.last_payment_at, "2026-05-30")
        self.assertEqual(stats.series[0].refunded, [])  # type: ignore[index]

    def test_top_maps_each_customer_in_full(self) -> None:
        data = {
            "range": RANGE,
            "limit": 3,
            "customers": [
                {
                    "customer": RAW_CUSTOMER,
                    "payments_count": 4,
                    "paid": [{"currency": "USD", "amount": 900}],
                }
            ],
        }

        top = make_client(FakeTransport(ok(data))).customers.top(limit=3)

        self.assertEqual(top.customers[0].customer, CUSTOMER)
        self.assertEqual(top.customers[0].payments_count, 4)
        self.assertEqual(top.customers[0].paid, [Money(currency="USD", amount=900)])


if __name__ == "__main__":
    unittest.main()
