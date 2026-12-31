"""A US or CA billing address is refused before sending when its state or postal code is missing."""

from __future__ import annotations

import unittest
from typing import Any, Callable

from helpers import FakeTransport, make_client, ok

from getpayin import GetpayinValidationError

PAID = {
    "invoice_id": 11,
    "invoice_number": "INV-11",
    "amount": 100,
    "currency": "USD",
    "paid_status": "PAID",
    "card_token": "tok_1",
}
CARD_BASE = dict(
    card_token="tok_1", initiator="customer", currency="USD", price="100.00", product="Widget"
)
VCC_BASE = dict(
    first_name="Sam", last_name="Smith", card_number="4111111111111111",
    card_expiry_month="12", card_expiry_year="2030", address="5 Nile St", city="Cairo",
    items=[{"product_id": "p1", "quantity": 1}],
)  # fmt: skip
US = dict(country="US", us_state="NY", postal_code="10001")
CA = dict(country="CA", canada_state="ON", postal_code="K1A 0B1")


def _card(transport: FakeTransport, **params: Any) -> Any:
    return make_client(transport).cards.charge(**dict(CARD_BASE, **params))


def _vcc(transport: FakeTransport, **params: Any) -> Any:
    return make_client(transport).vcc.charge(**dict(VCC_BASE, **params))


CALLS: dict[str, Callable[..., Any]] = {"cards.charge": _card, "vcc.charge": _vcc}


def _without(address: dict[str, Any], key: str, value: Any = None) -> dict[str, Any]:
    changed = dict(address)
    if value is None:
        del changed[key]
    else:
        changed[key] = value
    return changed


class CountryStateBlockTest(unittest.TestCase):
    def _refused(self, call: str, field: str, **params: Any) -> GetpayinValidationError:
        transport = FakeTransport(ok(PAID, 201))

        with self.assertRaises(GetpayinValidationError) as raised:
            CALLS[call](transport, **params)

        self.assertEqual(transport.calls, [])
        self.assertEqual(raised.exception.field, field)
        self.assertIn(f"`{field}`", str(raised.exception))
        return raised.exception

    def test_a_us_address_without_its_state_or_postal_code_is_refused_by_name(self) -> None:
        for call in CALLS:
            for field in ("us_state", "postal_code"):
                with self.subTest(call=call, field=field):
                    error = self._refused(call, field, **_without(US, field))

                    self.assertEqual(
                        str(error),
                        f"A United States billing address requires `{field}`; "
                        "the card issuer checks it against the card.",
                    )

    def test_a_canadian_address_without_its_state_or_postal_code_is_refused_by_name(self) -> None:
        for call in CALLS:
            for field in ("canada_state", "postal_code"):
                with self.subTest(call=call, field=field):
                    error = self._refused(call, field, **_without(CA, field))

                    self.assertEqual(
                        str(error),
                        f"A Canadian billing address requires `{field}`; "
                        "the card issuer checks it against the card.",
                    )

    def test_none_empty_and_blank_values_count_as_missing(self) -> None:
        for call in CALLS:
            for blank in (None, "", "   ", "\t\n", " "):
                with self.subTest(call=call, blank=blank):
                    self._refused(call, "us_state", **dict(US, us_state=blank))
                    self._refused(call, "postal_code", **dict(CA, postal_code=blank))

    def test_the_state_is_checked_before_the_postal_code(self) -> None:
        for call in CALLS:
            with self.subTest(call=call):
                self._refused(call, "us_state", country="US")
                self._refused(call, "canada_state", country="CA")

    def test_the_country_is_trimmed_and_upper_cased_before_it_is_checked(self) -> None:
        for call in CALLS:
            for country in ("us", " US ", " uS"):
                with self.subTest(call=call, country=country):
                    self._refused(call, "us_state", country=country, postal_code="10001")
            for country in ("ca", " Ca\t"):
                with self.subTest(call=call, country=country):
                    self._refused(call, "canada_state", country=country, postal_code="K1A")

    def test_a_complete_address_still_sends(self) -> None:
        for call in CALLS:
            for address in (US, CA, dict(US, country=" us "), dict(CA, country="ca")):
                with self.subTest(call=call, country=address["country"]):
                    transport = FakeTransport(ok(PAID, 201))

                    CALLS[call](transport, **address)

                    self.assertEqual(len(transport.calls), 1)
                    sent = transport.sent()["country"]
                    self.assertEqual(sent, address["country"].strip().upper())

    def test_a_numeric_postal_code_counts_as_present(self) -> None:
        for call in CALLS:
            for address in (
                dict(country="US", us_state="NY", postal_code=10001),
                dict(country="CA", canada_state="ON", postal_code=12345),
            ):
                with self.subTest(call=call, country=address["country"]):
                    transport = FakeTransport(ok(PAID, 201))

                    CALLS[call](transport, **address)

                    self.assertEqual(transport.sent()["postal_code"], str(address["postal_code"]))

    def test_a_float_postal_code_counts_as_present(self) -> None:
        for call in CALLS:
            with self.subTest(call=call):
                transport = FakeTransport(ok(PAID, 201))

                CALLS[call](transport, country="US", us_state="NY", postal_code=10001.0)

                self.assertEqual(len(transport.calls), 1)

    def test_a_boolean_postal_code_is_refused(self) -> None:
        """A boolean is not a postal code: sent, `True` would sign as the text `1`."""
        for call in CALLS:
            for value in (True, False):
                with self.subTest(call=call, value=value):
                    self._refused(
                        call, "postal_code", country="US", us_state="NY", postal_code=value
                    )

    def test_other_countries_need_neither_field(self) -> None:
        for call in CALLS:
            with self.subTest(call=call):
                transport = FakeTransport(ok(PAID, 201))

                CALLS[call](transport, country="EG")

                self.assertEqual(len(transport.calls), 1)

    def test_a_charge_with_no_country_needs_no_state(self) -> None:
        transport = FakeTransport(ok(PAID, 201))

        _card(transport)

        self.assertEqual(len(transport.calls), 1)
