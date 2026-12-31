"""The version 2 signing primitive, against the text GetPayIn signs."""

from __future__ import annotations

import unittest

from helpers import GOLDEN_V2, HASH_TOKEN

from getpayin.signature import (
    build_signature_v2,
    canonical_signature_payload,
    escape_signature_value,
)


class CanonicalPayloadTest(unittest.TestCase):
    def test_header_names_the_context_and_the_operation(self) -> None:
        self.assertEqual(canonical_signature_payload("webhook", {"a": "1"}), "webhook\na=1")
        self.assertEqual(
            canonical_signature_payload("request", {"a": "1"}, "integration.v2.init"),
            "request:integration.v2.init\na=1",
        )

    def test_fields_sort_in_byte_order_not_locale_order(self) -> None:
        fields = {"b": "2", "B": "1", "_": "3", "a": "4", "é": "5", "z": "6"}

        self.assertEqual(
            canonical_signature_payload("webhook", fields).split("\n")[1:],
            ["B=1", "_=3", "a=4", "b=2", "z=6", "é=5"],
        )

    def test_a_list_index_of_ten_sorts_before_two(self) -> None:
        fields = {"items.2.quantity": "1", "items.10.quantity": "1", "items.1.quantity": "1"}

        lines = canonical_signature_payload("request", fields).split("\n")[1:]

        self.assertEqual(
            [line.split("=")[0] for line in lines],
            ["items.1.quantity", "items.10.quantity", "items.2.quantity"],
        )

    def test_values_escape_backslash_newline_and_carriage_return(self) -> None:
        self.assertEqual(escape_signature_value("a\\b\nc\rd"), "a\\\\b\\nc\\rd")

    def test_an_escaped_value_cannot_start_a_new_line(self) -> None:
        text = canonical_signature_payload("webhook", {"message": "x\nsuccess=1"})

        self.assertEqual(text, "webhook\nmessage=x\\nsuccess=1")

    def test_every_server_webhook_text_and_signature_matches(self) -> None:
        unsigned = {"event_triggered_at", "timezone", "auth_code", "refund_amount"}
        unsigned.add("refund_currency")

        for case in GOLDEN_V2["webhooks"]:
            with self.subTest(case=case["name"]):
                fields = {
                    key: "" if value is None else str(value)
                    for key, value in case["payload"].items()
                    if key not in unsigned
                }

                text = canonical_signature_payload("webhook", fields)

                self.assertEqual(text, case["signed_text_v2"])
                self.assertEqual(
                    build_signature_v2("webhook", fields, HASH_TOKEN), case["signature_v2"]
                )


if __name__ == "__main__":
    unittest.main()
