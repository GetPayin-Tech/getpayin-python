"""invoices.create: customer_id, items and the unsigned extras."""

from __future__ import annotations

import unittest
from typing import Any

from helpers import GOLDEN_V2, FakeTransport, make_client, ok, snake_keys

from getpayin import GetpayinValidationError
from getpayin._field_orders import INVOICE_CREATE
from getpayin._sign_request import build_signed_body

CHECKOUT = {"checkout_url": "https://pay/c", "invoice_id": 7, "expires_at": "2026-12-25T10:00:00Z"}
PAYER = dict(first_name="John", last_name="Doe", email="john@example.com")
ORDER = dict(order_title="Gold Plan", order_amount=250, currency="USD")
ITEMS = [
    {"product_id": "8c3f1e7a2b9d4", "quantity": 2},
    {"product_id": "5d2a9c7e1f3b8", "quantity": 1},
]


def _create(**params: Any) -> FakeTransport:
    transport = FakeTransport(ok(CHECKOUT))
    make_client(transport, max_retries=0).invoices.create(**params)

    return transport


def _refused(**params: Any) -> GetpayinValidationError:
    transport = FakeTransport(ok(CHECKOUT))

    with unittest.TestCase().assertRaises(GetpayinValidationError) as raised:
        make_client(transport, max_retries=0).invoices.create(**params)

    assert transport.calls == []

    return raised.exception


class UnchangedCallTest(unittest.TestCase):
    def test_a_call_without_the_new_fields_sends_exactly_the_body_it_always_sent(self) -> None:
        body = _create(**PAYER, **ORDER).sent()

        self.assertEqual(
            sorted(body),
            sorted(
                [
                    "currency", "email", "first_name", "last_name", "order_amount",
                    "order_title", "signature", "signature_v2", "token",
                ]
            ),
        )  # fmt: skip

    def test_the_golden_init_with_every_field_keeps_both_signatures(self) -> None:
        name = "init with every field and the unsigned extras"
        case = next(c for c in GOLDEN_V2["requests"] if c["name"] == name)

        body = _create(**snake_keys(case["sdkInput"])).sent()

        self.assertEqual(body["signature"], case["signature"])
        self.assertEqual(body["signature_v2"], case["signature_v2"])

    def test_return_state_is_never_trimmed(self) -> None:
        body = build_signed_body(
            INVOICE_CREATE, dict(PAYER, **ORDER, return_state=" keep-me "), "pub", "k"
        )

        self.assertEqual(body["return_state"], " keep-me ")
        self.assertEqual(body["first_name"], "John")


class CustomerTest(unittest.TestCase):
    def test_it_needs_no_payer_fields_and_sends_customer_id(self) -> None:
        body = _create(customer_id="8a2b4c6d8e0f1", **ORDER).sent()

        self.assertEqual(body["customer_id"], "8a2b4c6d8e0f1")
        self.assertNotIn("first_name", body)

    def test_each_payer_field_is_still_required_without_a_customer(self) -> None:
        for field in ("first_name", "last_name", "email"):
            with self.subTest(field=field):
                self.assertEqual(_refused(**dict(PAYER, **ORDER, **{field: None})).field, field)

    def test_a_blank_customer_id_is_not_sent_and_the_payer_is_required(self) -> None:
        body = _create(**PAYER, **ORDER, customer_id="     ").sent()

        self.assertNotIn("customer_id", body)
        self.assertIsInstance(_refused(customer_id="  ", **ORDER), GetpayinValidationError)

    def test_customer_id_signs_last_in_version_1_after_order_details(self) -> None:
        case = next(
            c
            for c in GOLDEN_V2["requests"]
            if c["name"].startswith("init with a customer_id after order_details")
        )

        body = build_signed_body(
            INVOICE_CREATE, snake_keys(case["sdkInput"]), "pub", GOLDEN_V2["hashToken"]
        )

        self.assertEqual(body["signature"], case["signature"])
        self.assertEqual(body["customer_id"], "8a2b4c6d8e0f1")


class ItemsTest(unittest.TestCase):
    def test_it_sends_the_list_and_needs_no_order_fields_and_no_currency(self) -> None:
        body = _create(**PAYER, items=ITEMS).sent()

        self.assertEqual(body["items"], ITEMS)
        self.assertNotIn("order_title", body)
        self.assertNotIn("currency", body)

    def test_order_title_and_order_amount_are_refused_next_to_items(self) -> None:
        for field in ("order_title", "order_amount"):
            with self.subTest(field=field):
                self.assertEqual(_refused(**PAYER, items=ITEMS, **{field: "x"}).field, field)

    def test_the_order_fields_are_required_without_items(self) -> None:
        for field in ("order_title", "order_amount", "currency"):
            with self.subTest(field=field):
                self.assertEqual(_refused(**PAYER, **dict(ORDER, **{field: None})).field, field)

    def test_a_list_the_server_would_refuse_is_refused_before_sending(self) -> None:
        bad_lists = {
            "an empty list": [],
            "51 entries": [{"product_id": "p", "quantity": 1}] * 51,
            "a zero quantity": [{"product_id": "p", "quantity": 0}],
            "a quantity over 10000": [{"product_id": "p", "quantity": 10001}],
            "a decimal quantity": [{"product_id": "p", "quantity": 1.5}],
            "a whole float quantity": [{"product_id": "p", "quantity": 2.0}],
            "a boolean quantity": [{"product_id": "p", "quantity": True}],
            "a text quantity": [{"product_id": "p", "quantity": "2"}],
            "a blank product id": [{"product_id": "  ", "quantity": 1}],
            "a missing product id": [{"quantity": 1}],
            "a product id over 64 characters": [{"product_id": "p" * 65, "quantity": 1}],
            "an entry that is not a mapping": ["p"],
            "a string instead of a list": "p",
        }

        for label, bad in bad_lists.items():
            with self.subTest(label):
                self.assertEqual(_refused(**PAYER, items=bad).field, "items")

    def test_the_smallest_and_largest_lists_are_accepted(self) -> None:
        _create(**PAYER, items=[{"product_id": "p", "quantity": 10000}])
        sent = _create(
            **PAYER, items=[{"product_id": f"p{n}", "quantity": 1} for n in range(50)]
        ).sent()

        self.assertEqual(len(sent["items"]), 50)

    def test_the_product_id_is_trimmed_in_the_body(self) -> None:
        sent = _create(**PAYER, items=[{"product_id": " abc ", "quantity": 1}]).sent()

        self.assertEqual(sent["items"], [{"product_id": "abc", "quantity": 1}])


class UnsignedFieldsTest(unittest.TestCase):
    def test_installments_consent_text_and_mode_are_sent_but_not_signed(self) -> None:
        body = _create(
            **PAYER,
            **ORDER,
            installments_enabled=True,
            installments=6,
            tokenize=True,
            mode="fields",
            tokenization_consent_text="I agree.",
            external_reference="order-1057",
            return_state="Ab12_-xyz",
        ).sent()
        plain = _create(**PAYER, **ORDER).sent()

        self.assertEqual(body["installments_enabled"], "1")
        self.assertEqual(body["installments"], "6")
        self.assertEqual(body["tokenize"], "1")
        self.assertEqual(body["mode"], "fields")
        self.assertEqual(body["tokenization_consent_text"], "I agree.")
        self.assertEqual(body["external_reference"], "order-1057")
        self.assertEqual(body["return_state"], "Ab12_-xyz")
        self.assertEqual(body["signature"], plain["signature"])
        self.assertEqual(body["signature_v2"], plain["signature_v2"])

    def test_installments_outside_2_to_24_are_refused(self) -> None:
        for installments in (1, 25, 2.5, True, "6"):
            with self.subTest(installments=installments):
                error = _refused(
                    **PAYER, **ORDER, installments_enabled=True, installments=installments
                )

                self.assertEqual(error.field, "installments")

    def test_installments_are_required_when_enabled(self) -> None:
        self.assertEqual(
            _refused(**PAYER, **ORDER, installments_enabled=True).field, "installments"
        )

    def test_the_consent_text_is_required_to_keep_a_card_with_hosted_fields(self) -> None:
        self.assertEqual(
            _refused(**PAYER, **ORDER, tokenize=True, mode="fields").field,
            "tokenization_consent_text",
        )

        self.assertEqual(len(_create(**PAYER, **ORDER, tokenize=True).calls), 1)

    def test_an_external_reference_must_be_a_string(self) -> None:
        self.assertEqual(
            _refused(**PAYER, **ORDER, external_reference=1057).field, "external_reference"
        )


class ResultTest(unittest.TestCase):
    def test_it_returns_the_reference_the_tokenization_id_and_the_fields_block(self) -> None:
        data = dict(
            CHECKOUT,
            external_reference="order-12",
            tokenization_id="tkz_1",
            fields={
                "client_token": "ct",
                "sdk_url": "https://pay/sdk.js",
                "origin": "https://shop.example.com",
                "expires_at": "2026-12-25T10:00:00Z",
            },
        )

        result = make_client(FakeTransport(ok(data))).invoices.create(**PAYER, **ORDER)

        self.assertEqual(result.checkout_url, "https://pay/c")
        self.assertEqual(result.invoice_id, 7)
        self.assertEqual(result.external_reference, "order-12")
        self.assertEqual(result.tokenization_id, "tkz_1")
        self.assertEqual(result.fields.client_token, "ct")  # type: ignore[union-attr]
        self.assertEqual(result.fields.sdk_url, "https://pay/sdk.js")  # type: ignore[union-attr]
        self.assertEqual(result.fields.origin, "https://shop.example.com")  # type: ignore[union-attr]

    def test_it_leaves_the_optional_fields_out_when_the_server_returns_none(self) -> None:
        result = make_client(FakeTransport(ok(CHECKOUT))).invoices.create(**PAYER, **ORDER)

        self.assertIsNone(result.external_reference)
        self.assertIsNone(result.tokenization_id)
        self.assertIsNone(result.fields)


if __name__ == "__main__":
    unittest.main()
