"""Webhook verification against GetPayIn's own signatures, and the trust rules.

Every golden payload here was signed by GetPayIn's own signing code
(golden-signatures-v2.json). The version 1 shape and trust tests build their
signatures by hand because the point is what the SDK refuses to believe.
"""

from __future__ import annotations

import json
import unittest
from typing import Any

from helpers import GOLDEN_V2, HASH_TOKEN, golden_webhook, without_v2

from getpayin import GetpayinClient
from getpayin.coerce import coerce_to_string
from getpayin.errors import GetpayinSignatureError, GetpayinValidationError
from getpayin.signature import build_signature, build_signature_v2
from getpayin.types import WebhookEventType

CLIENT = GetpayinClient(public_token="p", hash_token=HASH_TOKEN)
WEBHOOKS = CLIENT.webhooks

UNSIGNED = {"event_triggered_at", "timezone", "auth_code", "refund_amount", "refund_currency"}


def _signed_v2(fields: dict[str, Any]) -> dict[str, Any]:
    """Re-sign a payload over exactly the fields it carries, so only the checks can stop it."""
    signable = {
        key: "" if value is None else str(value)
        for key, value in fields.items()
        if key not in UNSIGNED and key not in ("signature", "signature_v2")
    }

    return dict(fields, signature_v2=build_signature_v2("webhook", signable, HASH_TOKEN))


class GoldenWebhookTest(unittest.TestCase):
    def test_every_server_webhook_verifies_under_both_signatures(self) -> None:
        for case in GOLDEN_V2["webhooks"]:
            payload = golden_webhook(case["name"])

            with self.subTest(case=case["name"], version=2):
                self.assertTrue(WEBHOOKS.is_valid(payload))

            with self.subTest(case=case["name"], version=1):
                self.assertTrue(WEBHOOKS.is_valid(without_v2(payload), require_signature_v2=False))

    def test_every_server_webhook_verifies_from_raw_json_text_and_bytes(self) -> None:
        payload = golden_webhook("invoice.paid, message null")

        self.assertTrue(WEBHOOKS.is_valid(json.dumps(payload)))
        self.assertTrue(WEBHOOKS.is_valid(json.dumps(payload).encode("utf-8")))

    def test_the_event_list_is_exactly_what_the_server_sends(self) -> None:
        declared = {
            value
            for name, value in vars(WebhookEventType).items()
            if not name.startswith("_") and isinstance(value, str)
        }

        self.assertEqual(declared, set(GOLDEN_V2["webhookEvents"]))


class VersionTwoTest(unittest.TestCase):
    def test_the_event_is_authenticated_under_version_two(self) -> None:
        event = WEBHOOKS.verify(golden_webhook("subscription.charged, mandate block"))

        self.assertEqual(event.signature_version, 2)
        self.assertEqual(event.event, "subscription.charged")
        self.assertEqual(event.message, "ok")
        self.assertEqual(event.mandate_id, "M-1")
        self.assertEqual(event.external_reference, "sub_1")

    def test_a_changed_event_name_is_refused(self) -> None:
        changed = dict(golden_webhook("invoice.not_paid"), event="invoice.paid")

        with self.assertRaises(GetpayinSignatureError):
            WEBHOOKS.verify(changed)

    def test_a_wrong_signature_v2_is_never_retried_against_version_one(self) -> None:
        payload = golden_webhook("invoice.paid, message null")

        self.assertTrue(WEBHOOKS.is_valid(payload))
        self.assertFalse(WEBHOOKS.is_valid(dict(payload, signature_v2="AAAA")))
        self.assertFalse(WEBHOOKS.is_valid(dict(payload, signature_v2="")))
        self.assertFalse(WEBHOOKS.is_valid(dict(payload, signature_v2=7)))

    def test_a_null_signature_v2_counts_as_absent(self) -> None:
        payload = dict(golden_webhook("invoice.paid, message null"), signature_v2=None)

        self.assertTrue(WEBHOOKS.is_valid(payload, require_signature_v2=False))
        self.assertFalse(WEBHOOKS.is_valid(payload))

    def test_a_delivery_without_signature_v2_is_refused_unless_version_1_is_allowed(self) -> None:
        payload = golden_webhook("invoice.paid, message null")

        self.assertFalse(WEBHOOKS.is_valid(without_v2(payload)))
        self.assertTrue(WEBHOOKS.is_valid(without_v2(payload), require_signature_v2=False))
        self.assertTrue(WEBHOOKS.is_valid(payload))
        self.assertTrue(WEBHOOKS.is_valid(payload, require_signature_v2=True))

    def test_a_delivery_without_signature_v2_is_refused_with_no_options(self) -> None:
        payload = without_v2(golden_webhook("invoice.paid, message null"))

        with self.assertRaises(GetpayinSignatureError):
            WEBHOOKS.verify(payload)

    def test_the_unsigned_fields_may_change(self) -> None:
        payload = golden_webhook("invoice.paid with an external_reference")
        changed = dict(
            payload,
            auth_code="OTHER",
            event_triggered_at="2030-01-01T00:00:00+00:00",
            timezone="EET",
            refund_amount="1",
            refund_currency="USD",
        )

        self.assertTrue(WEBHOOKS.is_valid(changed))

    def test_a_field_the_signature_does_not_cover_is_refused(self) -> None:
        payload = golden_webhook("invoice.paid, message null")

        self.assertFalse(WEBHOOKS.is_valid(dict(payload, mandate_id="x")))
        self.assertFalse(WEBHOOKS.is_valid(dict(payload, some_future_field="x")))

    def test_a_value_that_is_not_a_scalar_is_refused(self) -> None:
        payload = golden_webhook("invoice.paid, message null")

        self.assertFalse(WEBHOOKS.is_valid(dict(payload, message={"nested": True})))
        self.assertFalse(WEBHOOKS.is_valid(dict(payload, message=["a"])))

    def test_a_field_the_event_exposes_must_be_present(self) -> None:
        genuine = {
            "event": "invoice.paid",
            "success": 1,
            "invoice_id": 4512,
            "invoice_status": "PAID",
            "message": "ok",
        }

        for missing in ("event", "success", "invoice_id", "invoice_status", "message"):
            with self.subTest(missing=missing):
                payload = {key: value for key, value in genuine.items() if key != missing}

                self.assertFalse(WEBHOOKS.is_valid(_signed_v2(payload)))

        self.assertTrue(WEBHOOKS.is_valid(_signed_v2(genuine)))

    def test_the_refund_extras_are_exposed_as_unsigned_information(self) -> None:
        event = WEBHOOKS.verify(golden_webhook("invoice.refunded"))

        self.assertEqual(event.event, WebhookEventType.INVOICE_REFUNDED)
        self.assertEqual(event.refund_amount, "10.50")
        self.assertEqual(event.refund_currency, "EGP")
        self.assertEqual(event.auth_code, "A1B2C3")
        self.assertEqual(event.external_reference, "1057")

    def test_the_refund_extras_are_not_read_from_a_version_1_delivery(self) -> None:
        event = WEBHOOKS.verify(
            without_v2(golden_webhook("invoice.refunded")), require_signature_v2=False
        )

        self.assertIsNone(event.refund_amount)
        self.assertIsNone(event.refund_currency)
        self.assertEqual(event.raw["refund_amount"], "10.50")

    def test_two_partial_refunds_are_two_deliveries_each_with_its_own_amount(self) -> None:
        fields = {
            "event": "invoice.refunded",
            "success": 1,
            "invoice_id": 4512,
            "invoice_status": "PARTIALLY_REFUNDED",
            "message": "Refunded",
        }
        extras = {"refund_currency": "EGP"}
        first = WEBHOOKS.verify(_signed_v2(dict(fields, refund_amount=3.5, **extras)))
        second = WEBHOOKS.verify(_signed_v2(dict(fields, refund_amount=2.25, **extras)))

        self.assertEqual((first.refund_amount, second.refund_amount), (3.5, 2.25))
        self.assertEqual(first.invoice_id, second.invoice_id)

    def test_a_return_link_signature_is_refused_on_a_webhook(self) -> None:
        link_signature = build_signature(["0", "4513", "UNPAID", "Declined"], HASH_TOKEN)
        replay = {
            "event": "invoice.paid",
            "success": 0,
            "invoice_id": 4513,
            "invoice_status": "UNPAID",
            "message": "Declined",
            "signature": link_signature,
            "signature_v2": "bm90LXRoZS1yaWdodC1zaWduYXR1cmU=",
        }

        self.assertFalse(WEBHOOKS.is_valid(replay))


class FieldNameTest(unittest.TestCase):
    GENUINE = {
        "event": "invoice.not_paid",
        "event_triggered_at": "t",
        "timezone": "UTC",
        "success": 0,
        "invoice_id": 4512,
        "invoice_status": "UNPAID",
        "message": "Declined",
    }

    def test_the_genuine_payload_verifies(self) -> None:
        self.assertTrue(WEBHOOKS.is_valid(_signed_v2(self.GENUINE)))

    def test_a_name_outside_lowercase_letters_digits_and_underscores_is_refused(self) -> None:
        names = ["bad=name", "two\nlines", "Upper", "with space", "", "café", "dash-ed", "a.b"]

        for name in names:
            with self.subTest(name=name):
                payload = dict(self.GENUINE)
                payload[name] = "x"

                self.assertFalse(WEBHOOKS.is_valid(_signed_v2(payload)))

    def test_a_name_with_a_trailing_newline_is_refused(self) -> None:
        for name in ("note\n", "message\n"):
            with self.subTest(name=name):
                payload = dict(self.GENUINE)
                payload[name] = "x"

                self.assertFalse(WEBHOOKS.is_valid(_signed_v2(payload)))

    def test_a_non_string_name_is_refused(self) -> None:
        payload: dict[Any, Any] = _signed_v2(self.GENUINE)
        payload[7] = "x"

        self.assertFalse(WEBHOOKS.is_valid(payload))


class VersionOneTest(unittest.TestCase):
    CORE = {"success": 1, "invoice_id": 4512, "invoice_status": "PAID", "message": "ok"}

    def _v1(self, **change: Any) -> dict[str, Any]:
        core = dict(self.CORE, **change)
        values = ["" if core[key] is None else str(core[key]) for key in self.CORE]

        return dict(core, event="invoice.paid", signature=build_signature(values, HASH_TOKEN))

    def test_only_the_three_shaped_fields_are_vouched_for(self) -> None:
        event = WEBHOOKS.verify(
            without_v2(golden_webhook("subscription.charged, mandate block")),
            require_signature_v2=False,
        )

        self.assertEqual(event.signature_version, 1)
        self.assertIsNone(event.event)
        self.assertEqual(event.unverified_event, "subscription.charged")
        self.assertTrue(event.success)
        self.assertEqual(event.invoice_id, 555)
        self.assertEqual(event.invoice_status, "PAID")
        self.assertIsNone(event.message)
        self.assertEqual(event.unverified_message, "ok")
        self.assertIsNone(event.mandate_id)
        self.assertIsNone(event.external_reference)
        self.assertIsNone(event.auth_code)
        self.assertEqual(event.raw["mandate_id"], "M-1")

    def test_external_reference_signs_after_message_on_a_plain_invoice_event(self) -> None:
        payload = without_v2(golden_webhook("invoice.paid with an external_reference"))

        self.assertEqual(
            payload["signature"],
            build_signature(["1", "4512", "PAID", "Payment successful", "1057"], HASH_TOKEN),
        )
        self.assertTrue(WEBHOOKS.is_valid(payload, require_signature_v2=False))
        changed = dict(payload, external_reference="1058")

        self.assertFalse(WEBHOOKS.is_valid(changed, require_signature_v2=False))

    def test_a_mandate_reference_keeps_its_own_slot(self) -> None:
        payload = without_v2(
            golden_webhook("subscription.charged, mandate without a reference and the invoice")
        )

        self.assertTrue(WEBHOOKS.is_valid(payload, require_signature_v2=False))

    def test_a_shape_the_server_never_sends_is_refused_despite_a_matching_signature(self) -> None:
        changes = {
            "a success that is not 0 or 1": {"success": 2},
            "a success that is empty": {"success": ""},
            "a success that is a boolean": {"success": True},
            "an invoice_id with a sign": {"invoice_id": "-4512"},
            "an invoice_id that is not whole": {"invoice_id": 45.12},
            "an invoice_id with letters": {"invoice_id": "45x12"},
            "an invoice_id of zero": {"invoice_id": 0},
            "an invoice_id with a trailing newline": {"invoice_id": "4512\n"},
            "an unknown invoice_status": {"invoice_status": "PAID2"},
            "a message that is not text": {"message": 7},
        }

        for label, change in changes.items():
            with self.subTest(label):
                self.assertFalse(WEBHOOKS.is_valid(self._v1(**change), require_signature_v2=False))

        self.assertTrue(WEBHOOKS.is_valid(self._v1(), require_signature_v2=False))

    def test_the_held_payment_statuses_are_accepted(self) -> None:
        for status in ("AUTHORIZED", "CAPTURED", "VOIDED", "PARTIALLY_REFUNDED"):
            with self.subTest(status=status):
                payload = self._v1(invoice_status=status, message=None)

                self.assertTrue(WEBHOOKS.is_valid(payload, require_signature_v2=False))

    def test_a_value_that_is_not_a_scalar_is_a_signature_failure_not_a_crash(self) -> None:
        payload = without_v2(golden_webhook("subscription.charged, mandate block"))

        nested = dict(payload, mandate_id={"a": 1})
        not_a_number = dict(payload, mandate_id=float("nan"))

        self.assertFalse(WEBHOOKS.is_valid(nested, require_signature_v2=False))
        self.assertFalse(WEBHOOKS.is_valid(not_a_number, require_signature_v2=False))


class HashTokenOverrideTest(unittest.TestCase):
    def test_an_empty_override_is_refused_not_verified_against_an_empty_key(self) -> None:
        payload = golden_webhook("invoice.paid, message null")

        for empty in ("", "   "):
            with self.subTest(override=empty):
                with self.assertRaises(GetpayinValidationError):
                    WEBHOOKS.verify(payload, hash_token=empty)

                with self.assertRaises(GetpayinValidationError):
                    WEBHOOKS.is_valid(payload, hash_token=empty)

    def test_an_override_verifies_against_that_token(self) -> None:
        other = "another_integration_secret"
        fields = {"event": "invoice.paid", "success": "1", "invoice_id": "9",
                  "invoice_status": "PAID", "message": ""}
        payload = dict(
            fields,
            success=1,
            invoice_id=9,
            message=None,
            signature_v2=build_signature_v2("webhook", fields, other),
        )

        self.assertFalse(WEBHOOKS.is_valid(payload))
        self.assertTrue(WEBHOOKS.is_valid(payload, hash_token=other))


if __name__ == "__main__":
    unittest.main()


class InvoiceIdTest(unittest.TestCase):
    def payload(self, invoice_id: Any) -> dict[str, Any]:
        base = golden_webhook("invoice.paid, message null")
        fields = {k: v for k, v in base.items() if k not in ("signature", "signature_v2")}
        fields["invoice_id"] = invoice_id
        signable = {
            key: "" if value is None else coerce_to_string(value)
            for key, value in fields.items()
            if key not in UNSIGNED
        }

        return dict(fields, signature_v2=build_signature_v2("webhook", signable, HASH_TOKEN))

    def test_a_whole_invoice_id_is_read_as_an_int(self) -> None:
        for value in (5, 5.0, "5"):
            with self.subTest(value=value):
                event = WEBHOOKS.verify(self.payload(value))

                self.assertEqual(event.invoice_id, 5)
                self.assertIsInstance(event.invoice_id, int)

    def test_an_invoice_id_that_is_not_a_whole_number_is_refused(self) -> None:
        for value in (True, False, 5.5, "5x", "", " 5", "5.0"):
            with self.subTest(value=value):
                with self.assertRaises(GetpayinSignatureError) as caught:
                    WEBHOOKS.verify(self.payload(value))

                self.assertIn("whole number", str(caught.exception))


class UnencodableTextTest(unittest.TestCase):
    SURROGATE = "\ud800"

    def test_a_lone_surrogate_in_the_body_or_signature_is_a_mismatch(self) -> None:
        base = golden_webhook("invoice.paid, message null")
        cases = {
            "message": dict(base, message="a" + self.SURROGATE),
            "signature_v2": dict(base, signature_v2=self.SURROGATE),
            "version 1 signature": dict(without_v2(base), signature=self.SURROGATE),
            "version 1 message": dict(without_v2(base), message="a" + self.SURROGATE),
        }

        for label, payload in cases.items():
            with self.subTest(label):
                with self.assertRaises(GetpayinSignatureError):
                    WEBHOOKS.verify(payload, require_signature_v2=False)

                self.assertFalse(WEBHOOKS.is_valid(payload, require_signature_v2=False))


class UnreadableBodyTest(unittest.TestCase):
    """A body that cannot be read as a JSON object is a signature failure."""

    def bodies(self) -> dict[str, Any]:
        return {
            "text that is not JSON": "{not json",
            "an empty string": "",
            "a JSON list": "[1, 2]",
            "a JSON string": '"text"',
            "a JSON number": "7",
            "JSON null": "null",
            "None": None,
            "bytes that are not UTF-8": b"\xff\xfe{}",
            "JSON nested too deeply": "[" * 100000,
            "an object nested too deeply": '{"a":' * 100000,
        }

    def test_verify_raises_a_signature_error(self) -> None:
        for label, body in self.bodies().items():
            with self.subTest(label):
                with self.assertRaises(GetpayinSignatureError):
                    WEBHOOKS.verify(body)

    def test_is_valid_returns_false(self) -> None:
        for label, body in self.bodies().items():
            with self.subTest(label):
                self.assertFalse(WEBHOOKS.is_valid(body))
