"""Request signatures against GetPayIn's own, in both versions.

Every expected value comes from golden-signatures-v2.json, which
GetPayIn produces with its own signing and trimming code.
Nothing here is derived from the SDK's builder.
"""

from __future__ import annotations

import unittest
import urllib.parse
from typing import Any

from helpers import GOLDEN_V2, HASH_TOKEN, FakeTransport, make_client, ok, snake_keys

from getpayin import _field_orders as orders
from getpayin._field_orders import EndpointSpec
from getpayin._sign_request import build_request_signature_v2, build_signed_body
from getpayin.signature import build_signature_v2

SPECS = {
    name: value for name, value in vars(orders).items() if isinstance(value, EndpointSpec)
}

def _unsupported(case: dict[str, Any]) -> bool:
    """Whether the case uses a spec or a field this version of the SDK does not have yet.

    UNSUPPORTED_UNTIL_THE_LAST_FEATURE_COMMIT: the last feature commit replaces this with an
    assertion that no golden case is skipped.
    """
    spec = SPECS.get(case["spec"])

    if spec is None:
        return True

    declared = {field.name for field in spec.fields} | {
        "us_state",
        "canada_state",
        "postal_code",
    }

    return any(key not in declared for key in snake_keys(case["sdkInput"]))


class GoldenRequestTest(unittest.TestCase):
    def test_every_server_request_is_signed_in_both_versions(self) -> None:
        checked = 0

        for case in GOLDEN_V2["requests"]:
            if _unsupported(case):
                continue

            with self.subTest(case=case["name"]):
                spec = SPECS[case["spec"]]
                body = build_signed_body(
                    spec, snake_keys(case["sdkInput"]), "pub_token", HASH_TOKEN
                )

                self.assertEqual(spec.operation, case["operation"])
                self.assertEqual(body["signature_v2"], case["signature_v2"])
                self.assertEqual(body["signature"], case["signature"])
                self.assertEqual(body["token"], "pub_token")

                sent = {
                    name: value
                    for name, value in body.items()
                    if name not in ("token", "signature", "signature_v2")
                }
                self.assertEqual(sent, case["body"])
                checked += 1

        self.assertGreater(checked, 0)

    def test_the_signed_text_of_a_trimmed_init_with_a_blank_field_is_the_servers(self) -> None:
        case = next(c for c in GOLDEN_V2["requests"] if c["name"].startswith("init with invisible"))
        body = build_signed_body(
            SPECS["INVOICE_CREATE"], snake_keys(case["sdkInput"]), "pub", HASH_TOKEN
        )

        self.assertEqual(body["address"], "")
        self.assertIn("\naddress=\n", case["signed_text_v2"])
        self.assertEqual(body["signature_v2"], case["signature_v2"])

    def test_every_endpoint_sends_both_signatures(self) -> None:
        for name, spec in SPECS.items():
            with self.subTest(spec=name):
                body = build_signed_body(spec, {}, "pub", "k")

                self.assertIn("signature", body)
                self.assertIn("signature_v2", body)
                self.assertTrue(spec.operation.startswith("integration."))


class MandateCallTest(unittest.TestCase):
    def test_each_mandate_action_signs_the_uid_in_both_versions(self) -> None:
        for case in GOLDEN_V2["mandates"]:
            action = case["action"]

            with self.subTest(action=action):
                transport = FakeTransport(
                    ok(
                        {
                            "mandate_id": "m",
                            "status": "active",
                            "amount": 1,
                            "completed_cycles": 0,
                        }
                    )
                )
                client = make_client(transport, max_retries=0)
                call = {
                    "status": client.recurring.status,
                    "cancel": client.recurring.cancel,
                    "pause": client.recurring.pause,
                    "resume": client.recurring.resume,
                }.get(action)

                if call is None:
                    continue

                call(case["mandate"])

                recorded = transport.calls[0]
                query = urllib.parse.urlsplit(recorded["url"]).query
                carried = (
                    dict(urllib.parse.parse_qsl(query)) if action == "status" else transport.sent(0)
                )
                self.assertEqual(carried["signature"], case["signature"])
                self.assertEqual(carried["signature_v2"], case["signature_v2"])


class RequestHelpersTest(unittest.TestCase):
    def test_a_signature_is_bound_to_the_operation(self) -> None:
        one = build_signature_v2("request", {"invoice_id": "1"}, "k", "integration.void")
        two = build_signature_v2("request", {"invoice_id": "1"}, "k", "integration.check-status")

        self.assertNotEqual(one, two)

    def test_a_none_field_is_left_out_as_a_field_never_sent(self) -> None:
        operation = "integration.v2.products.store"

        self.assertEqual(
            build_request_signature_v2(operation, {"name": "a", "x": None}, "k"),
            build_request_signature_v2(operation, {"name": "a"}, "k"),
        )

    def test_a_list_signs_one_line_per_element_and_an_empty_one_as_empty(self) -> None:
        with_images = build_request_signature_v2("op", {"images": ["a", "b"]}, "k")
        expanded = build_signature_v2("request", {"images.0": "a", "images.1": "b"}, "k", "op")
        empty = build_request_signature_v2("op", {"images": []}, "k")

        self.assertEqual(with_images, expanded)
        self.assertEqual(empty, build_signature_v2("request", {"images": ""}, "k", "op"))

    def test_the_documented_init_with_items_example_matches_the_server(self) -> None:
        fields = {
            "first_name": "John",
            "last_name": "Doe",
            "email": "john.doe@example.com",
            "items": [
                {"product_id": "8c3f1e7a2b9d4", "quantity": 2},
                {"product_id": "5d2a9c7e1f3b8", "quantity": 1},
            ],
        }

        self.assertEqual(
            build_request_signature_v2("integration.v2.init", fields, "secret"),
            "LRisETO/0rqspAndS0Gezem/0cs8VouuB8Vc/ZazrPE=",
        )

    def test_the_server_list_cases(self) -> None:
        for case in GOLDEN_V2["lists"]:
            with self.subTest(case=case["name"]):
                self.assertEqual(
                    build_request_signature_v2(case["operation"], case["fields"], HASH_TOKEN),
                    case["signature_v2"],
                )

    def test_items_ten_sorts_before_two_by_byte_order(self) -> None:
        case = next(
            c for c in GOLDEN_V2["lists"] if c["name"].startswith("tokens.charge with twelve")
        )
        lines = case["signed_text_v2"].split("\n")

        self.assertLess(
            lines.index("items.10.product_id=prod10"), lines.index("items.2.product_id=prod2")
        )


class TrimmedValuesTest(unittest.TestCase):
    def test_invisible_characters_at_either_end_do_not_change_either_signature(self) -> None:
        spec = SPECS["PAYMENT_REFUND"]
        plain = build_signed_body(spec, {"invoice_id": "42", "amount": "10.50"}, "pub", "k")

        for label, character in {
            "a no-break space": " ",
            "a left-to-right mark": "‎",
            "a right-to-left mark": "‏",
            "an Arabic letter mark": "؜",
            "a zero-width space": "​",
            "a byte order mark": "﻿",
            "an ideographic space": "　",
        }.items():
            with self.subTest(label):
                body = build_signed_body(
                    spec,
                    {"invoice_id": f"{character}42{character}", "amount": f"{character}10.50"},
                    "pub",
                    "k",
                )

                self.assertEqual(body["invoice_id"], "42")
                self.assertEqual(body["amount"], "10.50")
                self.assertEqual(body["signature"], plain["signature"])
                self.assertEqual(body["signature_v2"], plain["signature_v2"])

    def test_str_strip_alone_would_miss_them(self) -> None:
        self.assertNotEqual("​x​".strip(), "x")


if __name__ == "__main__":
    unittest.main()
