"""recurring calls refuse a mandate id that is `.` or `..`, before anything is sent."""

from __future__ import annotations

import functools
import unittest
from typing import Any

from helpers import FakeTransport, make_client, ok

from getpayin import GetpayinValidationError


def _pay_early(recurring: Any, mandate: str) -> Any:
    return recurring.pay_early(mandate, "remaining")


class MandateIdTest(unittest.TestCase):
    def test_an_id_of_dots_is_refused_before_sending(self) -> None:
        for dots in (".", ".."):
            with self.subTest(id=dots):
                transport = FakeTransport(ok({}))
                recurring = make_client(transport).recurring

                calls = (
                    recurring.status,
                    recurring.cancel,
                    recurring.pause,
                    recurring.resume,
                    functools.partial(_pay_early, recurring),
                )

                for call in calls:
                    with self.assertRaises(GetpayinValidationError):
                        call(dots)

                self.assertEqual(transport.calls, [])

    def test_a_blank_id_is_refused_before_sending(self) -> None:
        for blank in ("", "   "):
            with self.subTest(id=blank):
                transport = FakeTransport(ok({}))
                recurring = make_client(transport).recurring

                calls = (
                    recurring.status,
                    recurring.cancel,
                    functools.partial(_pay_early, recurring),
                )

                for call in calls:
                    with self.assertRaises(GetpayinValidationError):
                        call(blank)

                self.assertEqual(transport.calls, [])

    def test_an_ordinary_id_is_still_sent(self) -> None:
        transport = FakeTransport(ok({"status": "cancelled"}))

        make_client(transport).recurring.cancel("M1")

        self.assertEqual(len(transport.calls), 1)
