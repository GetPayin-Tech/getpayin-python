"""The products resource against a fake transport."""

from __future__ import annotations

import datetime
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
from getpayin.record_types import Money, Product, StatsRange

RAW_PRODUCT = {
    "id": "6f1c2a9b8d3e4",
    "name": "Coffee beans 1 kg",
    "description": "Whole beans",
    "price": 12345,
    "currency": "USD",
    "unit": "Box",
    "images": ["https://cdn.example.com/beans.png"],
    "external_reference": "sku-1001",
    "created_at": "2026-12-24T10:00:00Z",
    "updated_at": "2026-12-24T11:00:00Z",
}
PRODUCT = Product(
    id="6f1c2a9b8d3e4",
    name="Coffee beans 1 kg",
    description="Whole beans",
    price=12345,
    currency="USD",
    unit="Box",
    images=["https://cdn.example.com/beans.png"],
    external_reference="sku-1001",
    created_at="2026-12-24T10:00:00Z",
    updated_at="2026-12-24T11:00:00Z",
)
RANGE = {"from": "2026-05-01", "to": "2026-05-31", "timezone": "Africa/Cairo"}
PAGE = {
    "success": True,
    "data": [],
    "meta": {"current_page": 1, "last_page": 1, "per_page": 20, "total": 0},
}


def _page(data: list[Any]) -> HttpResponse:
    return HttpResponse(status=200, text=json.dumps(dict(PAGE, data=data)))


def _query(call: dict[str, Any]) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(call["url"]).query))


class ListTest(unittest.TestCase):
    def test_it_maps_the_page_and_the_meta_and_signs_in_the_query(self) -> None:
        body = {
            "success": True,
            "data": [RAW_PRODUCT],
            "meta": {"current_page": 2, "last_page": 3, "per_page": 20, "total": 47},
        }
        transport = FakeTransport(HttpResponse(status=200, text=json.dumps(body)))

        page = make_client(transport).products.list(page=2)

        self.assertEqual(page.data, [PRODUCT])
        self.assertEqual(
            (page.meta.current_page, page.meta.last_page, page.meta.per_page, page.meta.total),
            (2, 3, 20, 47),
        )
        call = transport.calls[0]
        self.assertEqual(call["method"], "GET")
        self.assertIsNone(call["body"])
        self.assertNotIn("Content-Type", call["headers"])
        self.assertEqual(_query(call)["token"], "pub_token")

    def test_a_search_and_a_signature_are_percent_encoded_so_plus_slash_and_equals_survive(
        self,
    ) -> None:
        transport = FakeTransport(_page([]))

        make_client(transport).products.list(search="a+b/c=d e&f")

        call = transport.calls[0]
        raw = call["url"].split("?", 1)[1]
        params = _query(call)

        self.assertEqual(params["search"], "a+b/c=d e&f")
        self.assertIn("search=a%2Bb%2Fc%3Dd", raw)
        self.assertEqual(
            raw.split("signature_v2=")[1].split("&")[0],
            urllib.parse.quote_plus(params["signature_v2"]),
        )
        self.assertNotRegex(raw, r"signature_v2=[^&]*[+/=]")

    def test_a_bad_page_is_refused_before_sending(self) -> None:
        for page in (0, -1, 1.5, True, "2"):
            with self.subTest(page=page):
                transport = FakeTransport(_page([]))

                with self.assertRaises(GetpayinValidationError):
                    make_client(transport).products.list(page=page)  # type: ignore[arg-type]

                self.assertEqual(transport.calls, [])

    def test_a_read_is_retried_after_a_transient_failure(self) -> None:
        transport = FakeTransport(failure(503, message="down"), _page([]))

        make_client(transport).products.list()

        self.assertEqual(len(transport.calls), 2)


class CreateTest(unittest.TestCase):
    def test_it_posts_a_signed_json_body_with_an_integer_price_and_maps_the_product(self) -> None:
        transport = FakeTransport(ok(RAW_PRODUCT, 201))

        product = make_client(transport).products.create(
            name="Coffee beans 1 kg",
            price=12345,
            currency="USD",
            images=["https://cdn.example.com/beans.png"],
            external_reference="sku-1001",
        )

        body = transport.sent()
        self.assertEqual(product, PRODUCT)
        self.assertEqual(transport.calls[0]["method"], "POST")
        self.assertEqual(
            transport.calls[0]["url"], "https://pay.getpayin.com/api/v2/integration/products"
        )
        self.assertIs(type(body["price"]), int)
        self.assertEqual(body["price"], 12345)
        self.assertEqual(body["images"], ["https://cdn.example.com/beans.png"])
        self.assertEqual(body["external_reference"], "sku-1001")
        self.assertNotIn("signature", body)
        self.assertIn("signature_v2", body)

    def test_a_price_that_is_not_a_whole_number_of_minor_units_is_refused(self) -> None:
        for price in (12.5, -1, 10**12, float("nan"), 123.45, True, "100", 100.0):
            with self.subTest(price=price):
                transport = FakeTransport(ok(RAW_PRODUCT))

                with self.assertRaises(GetpayinValidationError) as raised:
                    make_client(transport).products.create(
                        name="X", price=price, currency="USD"  # type: ignore[arg-type]
                    )

                self.assertEqual(raised.exception.field, "price")
                self.assertEqual(transport.calls, [])

    def test_the_limits_of_a_price_are_accepted(self) -> None:
        for price in (0, 999_999_999_999):
            with self.subTest(price=price):
                transport = FakeTransport(ok(RAW_PRODUCT))
                make_client(transport).products.create(name="X", price=price, currency="USD")

                self.assertEqual(transport.sent()["price"], price)

    def test_more_than_eight_images_are_refused(self) -> None:
        images = [f"https://cdn.example.com/{n}.png" for n in range(9)]

        with self.assertRaises(GetpayinValidationError) as raised:
            make_client(FakeTransport(ok(RAW_PRODUCT))).products.create(
                name="X", price=1, currency="USD", images=images
            )

        self.assertEqual(raised.exception.field, "images")

    def test_a_422_carries_the_fields_the_server_named(self) -> None:
        transport = FakeTransport(
            failure(
                422,
                message="The given data was invalid.",
                errors={"external_reference": ["Another product already uses this."]},
            )
        )

        with self.assertRaises(GetpayinApiError) as raised:
            make_client(transport).products.create(
                name="X", price=1, currency="USD", external_reference="dup"
            )

        self.assertEqual(raised.exception.status, 422)
        self.assertIn("external_reference", raised.exception.errors)


class RetrieveUpdateDeleteTest(unittest.TestCase):
    def test_retrieve_puts_the_id_in_the_path(self) -> None:
        transport = FakeTransport(ok(RAW_PRODUCT))

        self.assertEqual(make_client(transport).products.retrieve("6f1c2a9b8d3e4"), PRODUCT)
        self.assertEqual(
            urllib.parse.urlsplit(transport.calls[0]["url"]).path,
            "/api/v2/integration/products/6f1c2a9b8d3e4",
        )

    def test_an_id_that_is_not_path_safe_is_encoded(self) -> None:
        transport = FakeTransport(ok(RAW_PRODUCT))

        make_client(transport).products.retrieve("a/b c")

        self.assertEqual(
            urllib.parse.urlsplit(transport.calls[0]["url"]).path,
            "/api/v2/integration/products/a%2Fb%20c",
        )

    def test_a_blank_id_never_addresses_the_collection(self) -> None:
        for blank in ("", "   ", None, 12):
            with self.subTest(id=blank):
                transport = FakeTransport(ok({}))
                client = make_client(transport)

                for call in (client.products.delete, client.products.retrieve):
                    with self.assertRaises(GetpayinValidationError):
                        call(blank)  # type: ignore[arg-type]

                self.assertEqual(transport.calls, [])

    def test_an_id_of_dots_is_refused_before_sending(self) -> None:
        for dots in (".", ".."):
            with self.subTest(id=dots):
                transport = FakeTransport(ok({}))
                client = make_client(transport)

                for call in (client.products.delete, client.products.retrieve):
                    with self.assertRaises(GetpayinValidationError):
                        call(dots)

                with self.assertRaises(GetpayinValidationError):
                    client.products.retrieve_stats(dots)

                with self.assertRaises(GetpayinValidationError):
                    client.products.update(dots, price=9900)

                self.assertEqual(transport.calls, [])

    def test_update_patches_only_the_fields_given(self) -> None:
        transport = FakeTransport(ok(RAW_PRODUCT))

        make_client(transport).products.update("6f1c2a9b8d3e4", price=9900)

        self.assertEqual(transport.calls[0]["method"], "PATCH")
        self.assertEqual(sorted(transport.sent()), ["price", "signature_v2", "token"])

    def test_an_update_with_no_field_is_refused(self) -> None:
        transport = FakeTransport(ok(RAW_PRODUCT))

        with self.assertRaises(GetpayinValidationError) as raised:
            make_client(transport).products.update("6f1c2a9b8d3e4")

        self.assertEqual(raised.exception.field, "fields")
        self.assertEqual(transport.calls, [])

    def test_an_update_may_clear_the_images_and_the_description(self) -> None:
        transport = FakeTransport(ok(RAW_PRODUCT))

        make_client(transport).products.update("6f1c2a9b8d3e4", images=[], description="")

        self.assertEqual(transport.sent()["images"], [])
        self.assertEqual(transport.sent()["description"], "")

    def test_an_update_is_not_retried(self) -> None:
        transport = FakeTransport(failure(503, message="down"), ok(RAW_PRODUCT))

        with self.assertRaises(GetpayinApiError):
            make_client(transport).products.update("6f1c2a9b8d3e4", price=1)

        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn("Idempotency-Key", transport.calls[0]["headers"])

    def test_delete_signs_in_the_query_and_has_no_body(self) -> None:
        transport = FakeTransport(ok({"deleted": True}))

        result = make_client(transport).products.delete("6f1c2a9b8d3e4")

        self.assertTrue(result.deleted)
        self.assertEqual(transport.calls[0]["method"], "DELETE")
        self.assertIsNone(transport.calls[0]["body"])
        self.assertNotIn("Content-Type", transport.calls[0]["headers"])
        self.assertIn("signature_v2", _query(transport.calls[0]))

    def test_a_delete_is_not_retried_after_a_5xx(self) -> None:
        transport = FakeTransport(failure(503, message="down"), ok({"deleted": True}))

        with self.assertRaises(GetpayinApiError):
            make_client(transport).products.delete("6f1c2a9b8d3e4")

        self.assertEqual(len(transport.calls), 1)

    def test_a_404_is_not_found_with_the_server_message(self) -> None:
        response = HttpResponse(
            status=404,
            text=json.dumps(
                {"success": False, "data": {"message": "Product not found for this integration."}}
            ),
        )

        with self.assertRaises(GetpayinNotFoundError) as raised:
            make_client(FakeTransport(response)).products.retrieve("nope")

        self.assertEqual(raised.exception.message, "Product not found for this integration.")

    def test_a_409_delete_is_a_conflict_with_the_server_message(self) -> None:
        response = HttpResponse(
            status=409,
            text=json.dumps(
                {"success": False, "data": {"message": "This product is on a pay request."}}
            ),
        )

        with self.assertRaises(GetpayinConflictError) as raised:
            make_client(FakeTransport(response)).products.delete("6f1c2a9b8d3e4")

        self.assertEqual(raised.exception.message, "This product is on a pay request.")


class StatisticsTest(unittest.TestCase):
    def test_stats_maps_a_series(self) -> None:
        data = {
            "range": RANGE,
            "products": 12,
            "added": 3,
            "series": [{"period_start": "2026-05-01", "added": 1}],
        }

        stats = make_client(FakeTransport(ok(data))).products.stats(
            from_="2026-05-01", to="2026-05-31", granularity="week"
        )

        self.assertEqual(
            stats.range, StatsRange(from_="2026-05-01", to="2026-05-31", timezone="Africa/Cairo")
        )
        self.assertEqual((stats.products, stats.added), (12, 3))
        self.assertEqual(
            [(e.period_start, e.added) for e in stats.series or []], [("2026-05-01", 1)]
        )

    def test_stats_leaves_the_series_out_when_the_answer_has_none(self) -> None:
        data = {"range": RANGE, "products": 12, "added": 3}

        self.assertIsNone(make_client(FakeTransport(ok(data))).products.stats().series)

    def test_one_product_keeps_quantity_decimals_and_money_in_minor_units(self) -> None:
        data = {
            "range": RANGE,
            "pay_requests": 4,
            "quantity_sold": 7.5,
            "revenue": [{"currency": "USD", "amount": 92587}],
            "first_sold_at": "2026-05-02",
            "last_sold_at": None,
            "series": [
                {
                    "period_start": "2026-05-01",
                    "pay_requests": 4,
                    "quantity_sold": 7.5,
                    "revenue": [{"currency": "USD", "amount": 92587}],
                }
            ],
        }
        transport = FakeTransport(ok(data))

        stats = make_client(transport).products.retrieve_stats(
            "6f1c2a9b8d3e4",
            from_=datetime.date(2026, 5, 1),
            to=datetime.datetime(2026, 5, 31, 23, 0, tzinfo=datetime.timezone.utc),
            granularity="day",
        )

        call = transport.calls[0]
        self.assertEqual(
            urllib.parse.urlsplit(call["url"]).path,
            "/api/v2/integration/products/6f1c2a9b8d3e4/stats",
        )
        self.assertEqual(_query(call)["from"], "2026-05-01")
        self.assertEqual(_query(call)["to"], "2026-05-31")
        self.assertEqual(stats.quantity_sold, 7.5)
        self.assertEqual(stats.revenue, [Money(currency="USD", amount=92587)])
        self.assertIsNone(stats.last_sold_at)
        self.assertEqual(stats.first_sold_at, "2026-05-02")
        self.assertEqual(stats.series[0].revenue, [Money(currency="USD", amount=92587)])  # type: ignore[index]

    def test_a_datetime_with_a_zone_is_read_as_its_utc_day(self) -> None:
        transport = FakeTransport(ok({"range": RANGE, "products": 0, "added": 0}))
        late = datetime.datetime(
            2026, 5, 1, 1, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=3))
        )

        make_client(transport).products.stats(from_=late)

        self.assertEqual(_query(transport.calls[0])["from"], "2026-04-30")

    def test_top_maps_each_product_in_full(self) -> None:
        data = {
            "range": RANGE,
            "limit": 10,
            "products": [
                {
                    "product": RAW_PRODUCT,
                    "quantity_sold": 3,
                    "revenue": [{"currency": "USD", "amount": 100}],
                }
            ],
        }

        top = make_client(FakeTransport(ok(data))).products.top(limit=10)

        self.assertEqual(top.limit, 10)
        self.assertEqual(top.products[0].product, PRODUCT)
        self.assertEqual(top.products[0].quantity_sold, 3)
        self.assertEqual(top.products[0].revenue, [Money(currency="USD", amount=100)])

    def test_a_bad_limit_is_refused(self) -> None:
        for limit in (0, 11, 2.5, True):
            with self.subTest(limit=limit):
                transport = FakeTransport(ok({}))

                with self.assertRaises(GetpayinValidationError) as raised:
                    make_client(transport).products.top(limit=limit)  # type: ignore[arg-type]

                self.assertEqual(raised.exception.field, "limit")
                self.assertEqual(transport.calls, [])

    def test_a_day_that_is_not_a_date_is_refused(self) -> None:
        with self.assertRaises(GetpayinValidationError) as raised:
            make_client(FakeTransport(ok({}))).products.stats(from_=20260501)

        self.assertEqual(raised.exception.field, "from_")


if __name__ == "__main__":
    unittest.main()
