"""cards.charge, 3-D Secure setup and completion, and the typed 202 answer."""

from __future__ import annotations

import json
import unittest
from typing import Any

from helpers import FakeTransport, failure, make_client, ok

from getpayin import (
    ChargeTokenAuthenticationRequired,
    ChargeTokenResult,
    GetpayinApiError,
    GetpayinChargeAlreadySubmittedError,
    GetpayinChargeUnconfirmedError,
    GetpayinIdempotencyKeyError,
    GetpayinValidationError,
)
from getpayin.config import HttpResponse

PAID = {
    "invoice_id": 11,
    "invoice_number": "INV-11",
    "amount": 100,
    "currency": "USD",
    "paid_status": "PAID",
    "card_token": "tok_1",
}
CHALLENGE = HttpResponse(
    status=202,
    text=json.dumps(
        {
            "success": False,
            "status": "requires_authentication",
            "message": "The issuer needs the payer to authenticate.",
            "data": {
                "invoice_id": 12,
                "card_token": "tok_1",
                "step_up_url": "https://issuer.example/stepup",
                "access_token": "jwt.value",
                "authentication_transaction_id": "txn_8841",
            },
        }
    ),
)
BASE = dict(
    card_token="tok_1", initiator="customer", currency="USD", price="100.00", product="Widget"
)
AUTH = dict(
    authentication_reference_id="ref_9f2c",
    authentication_return_url="https://shop.example.com/3ds/return",
)


def _charge(response: Any, max_retries: int = 2, **params: Any) -> tuple[Any, FakeTransport]:
    transport = FakeTransport(response)
    result = make_client(transport, max_retries=max_retries).cards.charge(**dict(BASE, **params))

    return result, transport


class UnchangedChargeTest(unittest.TestCase):
    def test_it_sends_the_body_it_always_sent_and_returns_a_paid_result(self) -> None:
        result, transport = _charge(
            ok(PAID, 201), first_name="A", last_name="B", country="EG", address="a", city="c"
        )

        self.assertEqual(
            sorted(transport.sent()),
            sorted(
                [
                    "address", "card_token", "city", "country", "currency", "first_name",
                    "initiator", "last_name", "price", "product", "signature", "signature_v2",
                    "token",
                ]
            ),
        )  # fmt: skip
        self.assertIsInstance(result, ChargeTokenResult)
        self.assertFalse(result.requires_authentication)
        self.assertEqual(result.invoice_id, 11)
        self.assertEqual(result.card_token, "tok_1")

    def test_it_needs_no_name_or_address_now(self) -> None:
        _, transport = _charge(ok(PAID, 201))

        self.assertNotIn("first_name", transport.sent())
        self.assertNotIn("country", transport.sent())

    def test_a_lowercase_country_is_sent_upper_cased_and_signs_the_state_fields(self) -> None:
        _, lower = _charge(ok(PAID, 201), country=" us ", us_state="NY", postal_code="10001")
        _, upper = _charge(ok(PAID, 201), country="US", us_state="NY", postal_code="10001")
        _, other = _charge(ok(PAID, 201), country="EG", us_state="NY", postal_code="10001")

        self.assertEqual(lower.sent()["country"], "US")
        self.assertEqual(lower.sent()["us_state"], "NY")
        self.assertEqual(lower.sent()["signature"], upper.sent()["signature"])
        self.assertEqual(lower.sent()["signature_v2"], upper.sent()["signature_v2"])
        self.assertNotIn("us_state", other.sent())
        self.assertNotEqual(other.sent()["signature"], upper.sent()["signature"])


class AuthenticationRequiredTest(unittest.TestCase):
    def test_a_202_is_returned_as_a_result_not_raised(self) -> None:
        result, transport = _charge(CHALLENGE, authentication_challenge="mandate", **AUTH)

        self.assertIsInstance(result, ChargeTokenAuthenticationRequired)
        self.assertTrue(result.requires_authentication)
        self.assertEqual(result.invoice_id, 12)
        self.assertEqual(result.card_token, "tok_1")
        self.assertEqual(result.step_up_url, "https://issuer.example/stepup")
        self.assertEqual(result.access_token, "jwt.value")
        self.assertEqual(result.authentication_transaction_id, "txn_8841")
        self.assertEqual(result.message, "The issuer needs the payer to authenticate.")
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.sent()["authentication_reference_id"], "ref_9f2c")
        self.assertEqual(transport.sent()["authentication_challenge"], "mandate")

    def test_the_paid_result_comes_back_when_the_issuer_did_not_challenge(self) -> None:
        result, _ = _charge(ok(PAID, 201), **AUTH)

        self.assertIsInstance(result, ChargeTokenResult)
        self.assertFalse(result.requires_authentication)

    def test_a_202_is_never_retried_even_with_a_key(self) -> None:
        _, transport = _charge(CHALLENGE, idempotency_key="k", **AUTH)

        self.assertEqual(len(transport.calls), 1)

    def test_the_two_authentication_fields_go_together_and_point_at_setup(self) -> None:
        for label, fields, field in [
            (
                "a return url without a reference id",
                {"authentication_return_url": "https://x.example/r"},
                "authentication_reference_id",
            ),
            (
                "a reference id without a return url",
                {"authentication_reference_id": "ref"},
                "authentication_return_url",
            ),
        ]:
            with self.subTest(label):
                transport = FakeTransport(ok(PAID))

                with self.assertRaises(GetpayinValidationError) as raised:
                    make_client(transport).cards.charge(**dict(BASE, **fields))

                self.assertEqual(raised.exception.field, field)
                self.assertIn("cards.setup_authentication", raised.exception.message)
                self.assertEqual(transport.calls, [])

    def test_an_unknown_challenge_preference_is_refused(self) -> None:
        with self.assertRaises(GetpayinValidationError) as raised:
            make_client(FakeTransport(ok(PAID))).cards.charge(
                **BASE, **AUTH, authentication_challenge="always"
            )

        self.assertEqual(raised.exception.field, "authentication_challenge")

    def test_a_success_status_with_a_body_that_is_not_json_keeps_its_status(self) -> None:
        for status in (200, 201, 202):
            for text in ("<html>ok</html>", "", "[1]"):
                with self.subTest(status=status, text=text):
                    transport = FakeTransport(HttpResponse(status=status, text=text))
                    client = make_client(transport)

                    with self.assertRaises(GetpayinApiError) as raised:
                        client.cards.charge(**dict(BASE, idempotency_key="key-1"))

                    self.assertEqual(raised.exception.status, status)
                    self.assertIn("outcome is unknown", str(raised.exception))
                    self.assertIn("may have gone through", str(raised.exception))
                    self.assertEqual(len(transport.calls), 1)

    def test_a_202_that_names_no_step_is_unconfirmed(self) -> None:
        odd = HttpResponse(
            status=202, text=json.dumps({"success": False, "message": "Something else."})
        )

        with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
            _charge(odd, **AUTH)

        self.assertEqual(raised.exception.status, 202)

    def test_a_202_that_names_the_step_without_its_details_is_an_unconfirmed_charge(self) -> None:
        broken = HttpResponse(
            status=202, text=json.dumps({"success": False, "status": "requires_authentication"})
        )

        with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
            _charge(broken, **AUTH)

        self.assertEqual(raised.exception.status, 202)

    def test_a_202_step_without_an_object_of_details_says_it_lacks_its_details(self) -> None:
        for label, extra in (
            ("no data", {}),
            ("list", {"data": [json.loads(CHALLENGE.text)["data"]]}),
            ("string", {"data": "x"}),
        ):
            with self.subTest(data=label):
                body = {"success": False, "status": "requires_authentication", **extra}
                answer = HttpResponse(status=202, text=json.dumps(body))

                with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                    _charge(answer, **AUTH)

                self.assertEqual(raised.exception.status, 202)
                self.assertEqual(raised.exception.raw, body)
                self.assertIn("without its details", str(raised.exception))
                self.assertNotIn("without the expected data", str(raised.exception))

    def test_a_step_status_that_is_not_a_202_with_success_false_raises_with_the_real_status(
        self,
    ) -> None:
        step = json.loads(CHALLENGE.text)["data"]
        paid_with_step = dict(PAID, **step)

        for status, body in (
            (201, {"success": True, "status": "requires_authentication", "data": PAID}),
            (201, {"success": True, "status": "requires_authentication", "data": paid_with_step}),
            (201, {"success": True, "status": "requires_authentication", "data": step}),
            (200, {"success": False, "status": "requires_authentication", "data": step}),
            (202, {"success": True, "status": "requires_authentication", "data": step}),
            (202, {"status": "requires_authentication", "data": step}),
        ):
            with self.subTest(status=status, body=body):
                answer = HttpResponse(status=status, text=json.dumps(body))
                transport = FakeTransport(answer, ok(PAID))

                with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                    make_client(transport).cards.charge(**dict(BASE, idempotency_key="key-1"))

                self.assertEqual(raised.exception.status, status)
                self.assertEqual(raised.exception.raw, body)
                self.assertIn("may have gone through", str(raised.exception))
                self.assertEqual(len(transport.calls), 1)

                if status != 202:
                    self.assertNotIn("202 and", str(raised.exception))

    def test_a_step_with_a_detail_missing_or_null_is_an_unconfirmed_charge(self) -> None:
        fields = (
            "invoice_id",
            "card_token",
            "step_up_url",
            "access_token",
            "authentication_transaction_id",
        )

        for field in fields:
            for how in ("missing", "null", "list"):
                with self.subTest(field=field, how=how):
                    body = json.loads(CHALLENGE.text)

                    if how == "missing":
                        del body["data"][field]
                    else:
                        body["data"][field] = None if how == "null" else ["x"]

                    answer = HttpResponse(status=202, text=json.dumps(body))

                    with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                        _charge(answer, **AUTH)

                    self.assertEqual(raised.exception.status, 202)
                    self.assertEqual(raised.exception.raw, body)
                    self.assertIn("without its details", str(raised.exception))

    def test_a_202_with_success_true_is_unconfirmed_whatever_its_data_holds(self) -> None:
        partial = {key: PAID[key] for key in ("invoice_id", "amount")}

        for label, data in (("full", PAID), ("partial", partial)):
            with self.subTest(data=label):
                envelope = {"success": True, "data": data}
                answer = HttpResponse(status=202, text=json.dumps(envelope))
                transport = FakeTransport(answer, ok(PAID))

                with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                    make_client(transport).cards.charge(**dict(BASE, idempotency_key="key-1"))

                self.assertEqual(raised.exception.status, 202)
                self.assertEqual(raised.exception.raw, envelope)
                self.assertIn("may have gone through", str(raised.exception))
                self.assertEqual(len(transport.calls), 1)

    def test_a_data_object_without_success_true_is_unconfirmed_with_the_real_status(self) -> None:
        for status in (200, 201, 202):
            for envelope in ({"data": PAID}, {"success": False, "data": PAID}):
                with self.subTest(status=status, envelope=envelope):
                    answer = HttpResponse(status=status, text=json.dumps(envelope))

                    with self.assertRaises(GetpayinChargeUnconfirmedError) as raised:
                        _charge(answer)

                    self.assertEqual(raised.exception.status, status)
                    self.assertEqual(raised.exception.raw, envelope)
                    self.assertIn("may have gone through", str(raised.exception))

                    if status != 202:
                        self.assertNotIn("202", str(raised.exception))

    def test_a_data_object_without_success_true_is_never_retried(self) -> None:
        answer = HttpResponse(status=200, text=json.dumps({"data": PAID}))
        transport = FakeTransport(answer, ok(PAID))

        with self.assertRaises(GetpayinChargeUnconfirmedError):
            make_client(transport).cards.charge(**dict(BASE, idempotency_key="key-1"))

        self.assertEqual(len(transport.calls), 1)


class ChargeFailureTest(unittest.TestCase):
    def test_a_decline_is_an_api_error_with_the_reason_and_no_invoice_id(self) -> None:
        with self.assertRaises(GetpayinApiError) as raised:
            _charge(failure(422, message="Card declined by the issuer.", reason_code="DECLINED"))

        self.assertIs(type(raised.exception), GetpayinApiError)
        self.assertEqual(raised.exception.message, "Card declined by the issuer.")
        self.assertEqual(raised.exception.raw["reason_code"], "DECLINED")
        self.assertNotIn("invoice_id", raised.exception.raw)

    def test_a_reused_key_with_a_different_request_is_an_idempotency_key_error(self) -> None:
        response = failure(
            422,
            message="The given data was invalid.",
            errors={"idempotency_key": ["This key was already used for a different request."]},
        )

        with self.assertRaises(GetpayinIdempotencyKeyError):
            _charge(response, idempotency_key="k")

    def test_the_already_submitted_answer_is_typed_and_never_retried(self) -> None:
        message = "This charge was already submitted with the same idempotency key."
        transport = FakeTransport(failure(422, message=message), ok(PAID, 201))

        with self.assertRaises(GetpayinChargeAlreadySubmittedError) as raised:
            make_client(transport).cards.charge(**BASE, idempotency_key="k")

        self.assertEqual(raised.exception.message, message)
        self.assertEqual(len(transport.calls), 1)

    def test_a_decline_with_field_errors_stays_a_plain_api_error(self) -> None:
        with self.assertRaises(GetpayinApiError) as raised:
            _charge(failure(422, message="Invalid.", errors={"cvv": ["The cvv is invalid."]}))

        self.assertIs(type(raised.exception), GetpayinApiError)

    def test_the_callers_key_is_reused_when_it_retries_after_a_5xx(self) -> None:
        transport = FakeTransport(failure(503, message="down"), ok(PAID, 201))

        make_client(transport).cards.charge(**BASE, idempotency_key="charge-9")

        self.assertEqual(
            [call["headers"]["Idempotency-Key"] for call in transport.calls], ["charge-9"] * 2
        )

    def test_a_charge_with_no_key_is_not_retried(self) -> None:
        transport = FakeTransport(failure(503, message="down"), ok(PAID, 201))

        with self.assertRaises(GetpayinApiError):
            make_client(transport).cards.charge(**BASE)

        self.assertEqual(len(transport.calls), 1)


class ItemsAndDeviceFieldsTest(unittest.TestCase):
    def test_price_and_product_are_refused_next_to_items_and_needed_without(self) -> None:
        items = [{"product_id": "p1", "quantity": 1}]
        client = make_client(FakeTransport(ok(PAID)))

        for field in ("price", "product"):
            with self.subTest(refused=field):
                with self.assertRaises(GetpayinValidationError) as raised:
                    client.cards.charge(
                        card_token="t", initiator="merchant", items=items, **{field: "x"}
                    )

                self.assertEqual(raised.exception.field, field)

        for field in ("currency", "price", "product"):
            with self.subTest(required=field):
                with self.assertRaises(GetpayinValidationError) as raised:
                    client.cards.charge(**dict(BASE, **{field: None}))

                self.assertEqual(raised.exception.field, field)

    def test_items_are_sent_with_no_price_product_or_currency(self) -> None:
        transport = FakeTransport(ok(PAID, 201))

        make_client(transport).cards.charge(
            card_token="t", initiator="merchant", items=[{"product_id": "p1", "quantity": 2}]
        )

        body = transport.sent()
        self.assertEqual(body["items"], [{"product_id": "p1", "quantity": 2}])
        for name in ("price", "product", "currency"):
            self.assertNotIn(name, body)

    def test_a_bad_security_code_is_refused_without_repeating_it(self) -> None:
        for cvv in ("12", "12345", "abcd", "12 3", "١٢٣"):
            with self.subTest(cvv=cvv):
                with self.assertRaises(GetpayinValidationError) as raised:
                    make_client(FakeTransport(ok(PAID))).cards.charge(**BASE, cvv=cvv)

                self.assertEqual(raised.exception.field, "cvv")
                self.assertNotIn(cvv, raised.exception.message)

        for cvv in ("123", "1234", " 123 ", "123\n"):
            with self.subTest(accepted=cvv):
                _, transport = _charge(ok(PAID, 201), cvv=cvv)

                self.assertEqual(transport.sent()["cvv"], cvv.strip())

    def test_the_device_fields_are_sent_and_signed(self) -> None:
        _, plain = _charge(ok(PAID, 201))
        _, device = _charge(
            ok(PAID, 201),
            customer_ip="203.0.113.7",
            user_agent="Mozilla/5.0",
            device_fingerprint_id="fp-1",
        )

        self.assertEqual(device.sent()["customer_ip"], "203.0.113.7")
        self.assertEqual(device.sent()["user_agent"], "Mozilla/5.0")
        self.assertEqual(device.sent()["device_fingerprint_id"], "fp-1")
        self.assertNotEqual(device.sent()["signature"], plain.sent()["signature"])
        self.assertNotEqual(device.sent()["signature_v2"], plain.sent()["signature_v2"])


class AuthenticationStepsTest(unittest.TestCase):
    def test_setup_maps_the_answer(self) -> None:
        data = {
            "card_token": "tok_1",
            "reference_id": "ref_9f2c",
            "access_token": "jwt",
            "device_data_collection_url": "https://issuer.example/ddc",
        }
        transport = FakeTransport(ok(data))

        result = make_client(transport).cards.setup_authentication(
            card_token="tok_1", reference=" order-77 "
        )

        self.assertEqual(
            transport.calls[0]["url"],
            "https://pay.getpayin.com/api/v2/integration/tokens/authentication/setup",
        )
        self.assertEqual(transport.sent()["reference"], "order-77")
        self.assertEqual(result.reference_id, "ref_9f2c")
        self.assertEqual(result.access_token, "jwt")
        self.assertEqual(result.device_data_collection_url, "https://issuer.example/ddc")

    def test_setup_with_only_the_token_sends_no_reference(self) -> None:
        transport = FakeTransport(
            ok(
                {
                    "card_token": "t",
                    "reference_id": "r",
                    "access_token": "a",
                    "device_data_collection_url": "u",
                }
            )
        )

        make_client(transport).cards.setup_authentication(card_token="t")

        self.assertNotIn("reference", transport.sent())

    def test_completion_returns_the_paid_result(self) -> None:
        transport = FakeTransport(ok(PAID))

        result = make_client(transport).cards.complete_authentication(
            card_token="tok_1", invoice_id=12, authentication_transaction_id="txn_8841"
        )

        self.assertEqual(
            transport.calls[0]["url"],
            "https://pay.getpayin.com/api/v2/integration/tokens/authentication/complete",
        )
        self.assertEqual(transport.sent()["invoice_id"], "12")
        self.assertIsInstance(result, ChargeTokenResult)
        self.assertEqual(result.paid_status, "PAID")

    def test_a_failed_authentication_is_a_422_api_error_and_never_retried(self) -> None:
        transport = FakeTransport(failure(422, message="Authentication failed."), ok(PAID))

        with self.assertRaises(GetpayinApiError) as raised:
            make_client(transport).cards.complete_authentication(
                card_token="tok_1", invoice_id=12, authentication_transaction_id="txn"
            )

        self.assertEqual(raised.exception.status, 422)
        self.assertEqual(len(transport.calls), 1)

    def test_a_completion_is_not_retried_after_a_5xx_and_sends_no_key(self) -> None:
        transport = FakeTransport(failure(502, message="bad gateway"), ok(PAID))

        with self.assertRaises(GetpayinApiError):
            make_client(transport).cards.complete_authentication(
                card_token="tok_1", invoice_id=12, authentication_transaction_id="txn"
            )

        self.assertEqual(len(transport.calls), 1)
        self.assertNotIn("Idempotency-Key", transport.calls[0]["headers"])


if __name__ == "__main__":
    unittest.main()
