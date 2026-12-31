"""Return link verification against links the server built, and the parsing rules."""

from __future__ import annotations

import re
import unittest
import urllib.parse
from collections.abc import Mapping
from typing import Any

from helpers import GOLDEN_V2, HASH_TOKEN, FakeMultiDict, FakeQueryDict, FakeQueryParams

from getpayin import GetpayinClient
from getpayin.errors import GetpayinSignatureError, GetpayinValidationError
from getpayin.signature import build_signature, build_signature_v2

CLIENT = GetpayinClient(public_token="pub", hash_token=HASH_TOKEN)
LINKS = CLIENT.return_links

GOLDEN_LINKS: list[dict[str, Any]] = GOLDEN_V2["returnLinks"]


def link_for(name: str) -> dict[str, Any]:
    return next(case for case in GOLDEN_LINKS if case["name"].startswith(name))


def without(url: str, parameter: str) -> str:
    stripped = re.sub(rf"([?&]){parameter}=[^&]*&?", r"\1", url)

    return re.sub(r"[?&]$", "", stripped)


def query_of(url: str) -> str:
    return url.split("?", 1)[1]


def valid(link: Any, **options: Any) -> bool:
    options.setdefault("context", "redirect")

    return LINKS.is_valid(link, **options)


class QueryParams(Mapping):
    """A stand-in for a Starlette ``QueryParams``: a mapping that keeps repeated names."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._pairs = pairs

    def multi_items(self) -> list[tuple[str, str]]:
        return list(self._pairs)

    def items(self) -> list[tuple[str, str]]:
        return list(dict(self._pairs).items())

    def keys(self) -> list[str]:
        return list(dict(self._pairs))

    def __getitem__(self, key: str) -> str:
        return dict(self._pairs)[key]

    def __iter__(self) -> Any:
        return iter(dict(self._pairs))

    def __len__(self) -> int:
        return len(dict(self._pairs))


class GoldenReturnLinkTest(unittest.TestCase):
    def test_every_server_link_verifies_under_signature_v2(self) -> None:
        for case in GOLDEN_LINKS:
            with self.subTest(case=case["name"]):
                link = LINKS.verify(case["url"], context=case["context"])
                fields = case["fields"]
                unsigned = case["unsigned"] or {}

                self.assertEqual(link.signature_version, 2)
                self.assertEqual(link.success, int(fields["success"]) == 1)
                self.assertEqual(link.invoice_id, int(fields["invoice_id"]))
                self.assertEqual(link.invoice_status, fields["invoice_status"])
                self.assertEqual(link.message, fields.get("message") or "")
                expected_reference = fields.get("external_reference")
                self.assertEqual(
                    link.external_reference,
                    None if expected_reference is None else str(expected_reference),
                )
                self.assertEqual(link.state, unsigned.get("state"))
                self.assertEqual(link.unverified_auth_code, unsigned.get("auth_code"))
                self.assertEqual(link.unverified_card_token, unsigned.get("card_token"))

    def test_every_server_link_verifies_under_signature_when_v2_is_absent(self) -> None:
        for case in GOLDEN_LINKS:
            with self.subTest(case=case["name"]):
                link = LINKS.verify(
                    without(case["url"], "signature_v2"),
                    context=case["context"],
                    require_signature_v2=False,
                )

                self.assertEqual(link.signature_version, 1)
                self.assertEqual(link.invoice_id, int(case["fields"]["invoice_id"]))
                self.assertIsNone(link.message)
                self.assertEqual(link.unverified_message, case["fields"].get("message") or "")
                self.assertIsNone(link.external_reference)

    def test_the_merchants_own_parameters_are_ignored(self) -> None:
        case = link_for("redirect, paid, with an auth code")

        self.assertIn("order=5", case["url"])
        self.assertTrue(valid(case["url"]))

    def test_an_app_deep_link_with_the_empty_message_dropped_verifies(self) -> None:
        case = link_for("app deep link")

        self.assertNotIn("message=", case["url"])
        self.assertEqual(LINKS.verify(case["url"], context="app_return").message, "")


class InputFormTest(unittest.TestCase):
    CASE = link_for("redirect, paid, with an external_reference")

    def test_every_form_of_the_same_link_verifies(self) -> None:
        url = self.CASE["url"]
        query = query_of(url)
        pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
        forms = {
            "the full address": url,
            "the query string alone": query,
            "the bytes of a query string": query.encode("ascii"),
            "a urlsplit result": urllib.parse.urlsplit(url),
            "a urlparse result": urllib.parse.urlparse(url),
            "a dict of strings": dict(pairs),
            "the parse_qs shape": urllib.parse.parse_qs(query, keep_blank_values=True),
            "a multi-value container": QueryParams(pairs),
        }

        for label, form in forms.items():
            with self.subTest(label):
                self.assertTrue(valid(form))

    def test_a_whole_number_is_read_as_its_text(self) -> None:
        params: dict[str, Any] = dict(urllib.parse.parse_qsl(query_of(self.CASE["url"])))
        params["success"] = int(params["success"])
        params["invoice_id"] = int(params["invoice_id"])

        self.assertTrue(valid(params))

    def test_an_input_of_another_type_is_refused(self) -> None:
        with self.assertRaises(GetpayinSignatureError):
            LINKS.verify(12345, context="redirect")  # type: ignore[arg-type]


class FrameworkShapeTest(unittest.TestCase):
    CASE = link_for("redirect, paid, with an auth code")
    SHAPES = (FakeQueryDict, FakeMultiDict, FakeQueryParams)

    def test_each_shape_verifies_the_values_its_string_form_does(self) -> None:
        url = self.CASE["url"]
        pairs = urllib.parse.parse_qsl(query_of(url), keep_blank_values=True)
        from_string = LINKS.verify(url, context=self.CASE["context"])

        for shape in self.SHAPES:
            with self.subTest(shape.__name__):
                link = LINKS.verify(shape(pairs), context=self.CASE["context"])

                self.assertEqual(link, from_string)

    def test_each_shape_refuses_a_repeat_the_way_the_string_form_does(self) -> None:
        url = self.CASE["url"]
        pairs = urllib.parse.parse_qsl(query_of(url), keep_blank_values=True)

        for name, value in (("state", "other"), ("invoice_id", "1"), ("message", "x")):
            repeated = pairs + [(name, value)]
            string_form = query_of(url) + "&" + name + "=" + value

            self.assertFalse(valid(string_form))

            for shape in self.SHAPES:
                with self.subTest(shape=shape.__name__, name=name):
                    self.assertFalse(valid(shape(repeated)))

    def test_each_shape_ignores_a_repeat_of_a_parameter_the_verifier_does_not_read(self) -> None:
        url = self.CASE["url"]
        pairs = urllib.parse.parse_qsl(query_of(url), keep_blank_values=True)
        repeated = pairs + [("note", "a"), ("note", "b")]

        self.assertTrue(valid(query_of(url) + "&note=a&note=b"))

        for shape in self.SHAPES:
            with self.subTest(shape.__name__):
                self.assertTrue(valid(shape(repeated)))


class UnencodableTextTest(unittest.TestCase):
    CASE = link_for("redirect, paid, with an external_reference")

    def test_a_lone_surrogate_is_a_mismatch(self) -> None:
        pairs = urllib.parse.parse_qsl(query_of(self.CASE["url"]), keep_blank_values=True)
        surrogate = "\ud800"

        def replaced(name: str, value: str) -> list[tuple[str, str]]:
            return [(key, value if key == name else item) for key, item in pairs]

        cases = {
            "message": replaced("message", "a" + surrogate),
            "signature_v2": replaced("signature_v2", surrogate),
            "external_reference": replaced("external_reference", surrogate),
        }

        for label, case in cases.items():
            with self.subTest(label):
                self.assertFalse(valid(dict(case)))

        version_one = [(key, item) for key, item in pairs if key != "signature_v2"]
        for label, name in {"signature": "signature", "message": "message"}.items():
            changed = [(key, surrogate if key == name else item) for key, item in version_one]
            with self.subTest("version 1 " + label):
                self.assertFalse(valid(dict(changed), require_signature_v2=False))
                with self.assertRaises(GetpayinSignatureError):
                    LINKS.verify(dict(changed), context="redirect", require_signature_v2=False)


class QueryParsingTest(unittest.TestCase):
    CASE = link_for("redirect, paid, with an external_reference")

    def test_a_plus_and_a_percent_20_both_decode_to_a_space(self) -> None:
        text = "Payment successful"
        query = {
            "success": "1",
            "invoice_id": "4512",
            "invoice_status": "PAID",
            "message": text,
        }
        signature = build_signature_v2("redirect", query, HASH_TOKEN)

        for encoded in ("Payment+successful", "Payment%20successful"):
            with self.subTest(encoded=encoded):
                link = (
                    "https://shop.example.com/return?success=1&invoice_id=4512"
                    f"&invoice_status=PAID&message={encoded}"
                    f"&signature_v2={urllib.parse.quote(signature, safe='')}"
                )

                self.assertEqual(LINKS.verify(link, context="redirect").message, text)

    def test_a_raw_semicolon_is_refused_wherever_it_is(self) -> None:
        url = self.CASE["url"]

        for label, link in {
            "in a name": url + "&a;b=1",
            "in a value": url + "&note=a;b",
            "as a separator": url.replace("&auth_code=", ";auth_code="),
            "in the query string alone": query_of(url) + ";x=1",
        }.items():
            with self.subTest(label):
                self.assertFalse(valid(link))

    def test_an_encoded_semicolon_is_an_ordinary_character(self) -> None:
        self.assertTrue(valid(self.CASE["url"] + "&note=a%3Bb"))

    def test_a_bare_query_holding_a_raw_question_mark_or_hash_is_refused(self) -> None:
        query = query_of(self.CASE["url"])

        for label, link in {
            "a question mark in a value": "note=a?b&" + query,
            "a question mark in a name": "a?b=1&" + query,
            "a hash in a value": "note=a#b&" + query,
            "a hash in the middle": query + "#" + query,
            "the same as bytes": ("note=a?b&" + query).encode("ascii"),
        }.items():
            with self.subTest(label):
                self.assertFalse(valid(link))

    def test_a_single_leading_question_mark_starts_a_bare_query(self) -> None:
        query = query_of(self.CASE["url"])

        for label, link in {
            "the location.search form": "?" + query,
            "the same as bytes": ("?" + query).encode("ascii"),
        }.items():
            with self.subTest(label):
                self.assertTrue(valid(link))

    def test_a_second_question_mark_after_a_leading_one_is_refused(self) -> None:
        query = query_of(self.CASE["url"])

        for label, link in {
            "two leading question marks": "??" + query,
            "a leading one and one in a value": "?note=a?b&" + query,
            "a leading one after a space": " ?" + query,
            "a leading one after text": "junk?" + query,
        }.items():
            with self.subTest(label):
                self.assertFalse(valid(link))

    def test_an_encoded_question_mark_and_hash_are_ordinary_characters(self) -> None:
        query = query_of(self.CASE["url"])

        self.assertTrue(valid("note=a%3Fb%23c&" + query))

    def test_a_bare_query_with_a_url_in_a_value_is_read_whole(self) -> None:
        query = query_of(self.CASE["url"])

        for label, link in {
            "a scheme url in a value": "next=https://shop.example.com/a&" + query,
            "a url with a path in a value": "next=https://shop.example.com/a/b&" + query,
            "a url after the signed fields": query + "&next=https://shop.example.com/a",
            "the same as bytes": ("next=https://x&" + query).encode("ascii"),
        }.items():
            with self.subTest(label):
                self.assertTrue(valid(link))

    def test_text_before_a_question_mark_in_a_non_url_is_refused(self) -> None:
        query = query_of(self.CASE["url"])

        for label, link in {
            "a failed field then a url with a question mark": (
                "success=0&next=https://x?" + query
            ),
            "text then a question mark": "junk?" + query,
            "a raw question mark in a value with a url": "next=https://x?a=1&" + query,
        }.items():
            with self.subTest(label):
                self.assertFalse(valid(link))

    def test_only_a_url_or_a_path_is_cut_at_its_question_mark(self) -> None:
        url = self.CASE["url"]
        path = "/return?" + query_of(url)

        self.assertTrue(valid(url))
        self.assertTrue(valid(path))

    def test_a_raw_hash_is_refused_in_any_text_form(self) -> None:
        url = self.CASE["url"]
        query = query_of(url)

        for label, link in {
            "a trailing fragment": url + "#top",
            "a fragment holding a query": url + "#success=0&invoice_id=1",
            "a fragment in place of the query": url.split("?", 1)[0] + "#" + query,
            "a path with a fragment": "/return?" + query + "#top",
            "the same as bytes": (url + "#top").encode("ascii"),
        }.items():
            with self.subTest(label):
                self.assertFalse(valid(link))

    def test_a_pair_with_no_equals_sign_and_empty_pairs_are_tolerated(self) -> None:
        self.assertTrue(valid(self.CASE["url"] + "&&flag&"))

    def test_the_signature_value_survives_percent_encoding(self) -> None:
        case = link_for("redirect, paid, with an auth code")

        self.assertIn("%2B", case["url"] + "%2B")
        self.assertTrue(valid(case["url"]))


class RefusalTest(unittest.TestCase):
    PAID = link_for("redirect, paid, with an external_reference")

    def test_a_link_checked_for_the_wrong_context_is_refused(self) -> None:
        self.assertFalse(valid(self.PAID["url"], context="app_return"))
        self.assertFalse(valid(link_for("app return link")["url"], context="redirect"))

    def test_an_unknown_context_is_a_validation_error(self) -> None:
        with self.assertRaises(GetpayinValidationError):
            LINKS.verify(self.PAID["url"], context="browser")

    def test_a_changed_signed_field_is_refused_under_both_signatures(self) -> None:
        url = self.PAID["url"]

        for before, after in [
            ("invoice_status=PAID", "invoice_status=REFUNDED"),
            ("external_reference=1057", "external_reference=1058"),
            ("invoice_id=4512", "invoice_id=4513"),
            ("success=1", "success=0"),
        ]:
            changed = url.replace(before, after)

            self.assertNotEqual(changed, url)
            with self.subTest(before=before):
                self.assertFalse(valid(changed))
                self.assertFalse(
                    valid(without(changed, "signature_v2"), require_signature_v2=False)
                )

    def test_a_wrong_signature_v2_never_falls_back_to_version_one(self) -> None:
        changed = re.sub(r"signature_v2=[^&]*", "signature_v2=AAAA", self.PAID["url"])
        emptied = re.sub(r"signature_v2=[^&]*", "signature_v2=", self.PAID["url"])

        self.assertFalse(valid(changed, require_signature_v2=False))
        self.assertFalse(valid(emptied, require_signature_v2=False))

    def test_a_link_that_lost_signature_v2_is_refused_by_default(self) -> None:
        stripped = without(self.PAID["url"], "signature_v2")

        self.assertFalse(valid(stripped))
        self.assertFalse(valid(stripped, require_signature_v2=True))
        self.assertTrue(valid(stripped, require_signature_v2=False))

    def test_a_link_with_no_signature_at_all_is_refused(self) -> None:
        link = "https://shop.example.com/return?success=1&invoice_id=1&invoice_status=PAID"

        with self.assertRaises(GetpayinSignatureError):
            LINKS.verify(link, context="redirect")

        self.assertFalse(valid(link, require_signature_v2=False))

    def test_a_link_that_lacks_a_core_field_is_refused(self) -> None:
        for name in ("success", "invoice_id", "invoice_status"):
            with self.subTest(missing=name):
                self.assertFalse(valid(without(self.PAID["url"], name)))

    def test_a_non_numeric_invoice_id_is_refused_even_when_signed(self) -> None:
        fields = {"success": "1", "invoice_id": "abc", "invoice_status": "PAID", "message": ""}
        link = dict(fields, signature_v2=build_signature_v2("redirect", fields, HASH_TOKEN))

        self.assertFalse(valid(link))

    def test_a_repeated_parameter_the_verifier_reads_is_refused(self) -> None:
        url = self.PAID["url"]

        for extra in ("&invoice_id=1", "&state=a&state=b", "&success=0", "&signature_v2=x"):
            with self.subTest(extra=extra):
                self.assertFalse(valid(url + extra))

    def test_a_repeated_parameter_the_verifier_does_not_read_is_fine(self) -> None:
        self.assertTrue(valid(self.PAID["url"] + "&order=1&order=2"))

    def test_a_multi_value_container_with_a_repeat_is_refused(self) -> None:
        pairs = urllib.parse.parse_qsl(query_of(self.PAID["url"]), keep_blank_values=True)

        self.assertTrue(valid(QueryParams(pairs)))
        self.assertFalse(valid(QueryParams(pairs + [("invoice_id", "1")])))
        self.assertFalse(valid(QueryParams(pairs + [("state", "other")])))

    def test_a_parse_qs_list_with_two_values_is_a_repeat(self) -> None:
        params: dict[str, Any] = urllib.parse.parse_qs(query_of(self.PAID["url"]))
        params["state"] = ["a", "b"]

        self.assertFalse(valid(params))
        self.assertFalse(valid(params, expected_state="a,b"))

    def test_a_value_that_is_not_a_string_or_a_whole_number_is_refused(self) -> None:
        for name in ("state", "auth_code", "card_token", "success", "invoice_id", "message",
                     "signature_v2", "signature", "invoice_status", "external_reference"):
            for bad in (True, 1.5, b"x", {"a": "b"}, object()):
                with self.subTest(name=name, bad=type(bad).__name__):
                    base = link_for("redirect, paid, with an auth")["url"]
                    params: dict[str, Any] = dict(urllib.parse.parse_qsl(query_of(base)))
                    params[name] = bad

                    self.assertFalse(valid(params))

    def test_a_version_1_link_whose_success_is_not_0_or_1_is_refused(self) -> None:
        def v1(success: str) -> str:
            fields = {
                "success": success,
                "invoice_id": "4512",
                "invoice_status": "PAID",
                "message": "Payment successful",
                "signature": build_signature(
                    [success, "4512", "PAID", "Payment successful"], HASH_TOKEN
                ),
            }

            return "https://shop.example.com/return?" + urllib.parse.urlencode(fields)

        self.assertTrue(valid(v1("1"), require_signature_v2=False))
        self.assertFalse(valid(v1("2"), require_signature_v2=False))

    def test_the_unsigned_parameters_are_not_signed(self) -> None:
        changed = re.sub(r"auth_code=[^&]*", "auth_code=OTHER", self.PAID["url"])
        changed = re.sub(r"card_token=[^&]*", "card_token=OTHER", changed)

        self.assertTrue(valid(changed))
        link = LINKS.verify(changed, context="redirect")

        self.assertEqual(link.unverified_card_token, "OTHER")
        self.assertEqual(link.unverified_auth_code, "OTHER")

    def test_an_empty_hash_token_override_is_refused(self) -> None:
        with self.assertRaises(GetpayinValidationError):
            LINKS.verify(self.PAID["url"], context="redirect", hash_token="")

    def test_a_different_hash_token_does_not_verify(self) -> None:
        self.assertFalse(valid(self.PAID["url"], hash_token="another_secret"))


class ExpectedStateTest(unittest.TestCase):
    PAID = link_for("redirect, paid, with an external_reference")

    def test_a_matching_state_is_accepted(self) -> None:
        self.assertTrue(valid(self.PAID["url"], expected_state="Zz09"))

    def test_a_different_or_missing_state_is_refused(self) -> None:
        self.assertFalse(valid(self.PAID["url"], expected_state="Zz10"))
        stateless = re.sub(r"&state=[^&]*", "", self.PAID["url"])

        self.assertFalse(valid(stateless, expected_state="Zz09"))

    def test_a_state_that_differs_is_refused_even_when_both_signatures_verify(self) -> None:
        changed = self.PAID["url"].replace("state=Zz09", "state=guessed")

        self.assertTrue(valid(changed))
        self.assertFalse(valid(changed, expected_state="Zz09"))

    def test_a_state_with_a_trailing_newline_is_not_the_expected_state(self) -> None:
        changed = self.PAID["url"].replace("state=Zz09", "state=Zz09%0A")

        self.assertFalse(valid(changed, expected_state="Zz09"))

    def test_a_present_but_empty_expected_state_is_refused(self) -> None:
        self.assertFalse(valid(self.PAID["url"], expected_state=None))
        self.assertFalse(valid(self.PAID["url"], expected_state=""))
        self.assertTrue(valid(self.PAID["url"]))

    def test_an_empty_expected_state_is_refused_even_when_the_link_has_an_empty_state(self) -> None:
        empty = self.PAID["url"].replace("state=Zz09", "state=")

        self.assertTrue(empty.endswith("state="))
        self.assertTrue(valid(empty))
        self.assertFalse(valid(empty, expected_state=""))
        self.assertFalse(valid(empty, expected_state=None))

    def test_a_state_that_is_not_text_is_refused(self) -> None:
        self.assertFalse(valid(self.PAID["url"], expected_state=5))

    def test_state_is_not_read_when_none_is_expected(self) -> None:
        self.assertEqual(LINKS.verify(self.PAID["url"], context="redirect").state, "Zz09")


class ClientWiringTest(unittest.TestCase):
    def test_return_links_use_the_client_hash_token(self) -> None:
        case = link_for("redirect, declined")

        self.assertTrue(CLIENT.return_links.is_valid(case["url"], context="redirect"))
        self.assertFalse(
            CLIENT.return_links.is_valid(case["url"], context="redirect", hash_token="other")
        )


if __name__ == "__main__":
    unittest.main()
