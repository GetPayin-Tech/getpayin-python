import math
import unittest

from getpayin.coerce import coerce_to_string
from getpayin.errors import GetpayinError


class CoerceTest(unittest.TestCase):
    def test_none_becomes_empty_string(self) -> None:
        self.assertEqual(coerce_to_string(None), "")

    def test_bool_becomes_one_or_zero(self) -> None:
        self.assertEqual(coerce_to_string(True), "1")
        self.assertEqual(coerce_to_string(False), "0")

    def test_str_passes_through(self) -> None:
        self.assertEqual(coerce_to_string("250.00"), "250.00")

    def test_int(self) -> None:
        self.assertEqual(coerce_to_string(250), "250")

    def test_integer_valued_float_has_no_trailing_zero(self) -> None:
        self.assertEqual(coerce_to_string(250.0), "250")

    def test_fractional_float(self) -> None:
        self.assertEqual(coerce_to_string(250.5), "250.5")

    def test_a_large_float_is_written_without_an_exponent(self) -> None:
        self.assertEqual(coerce_to_string(1e16), "10000000000000000")
        self.assertEqual(coerce_to_string(1e22), "10000000000000000000000")
        self.assertEqual(coerce_to_string(-1e16), "-10000000000000000")

    def test_a_small_float_is_written_without_an_exponent(self) -> None:
        self.assertEqual(coerce_to_string(1e-7), "0.0000001")
        self.assertEqual(coerce_to_string(1.5e-5), "0.000015")
        self.assertEqual(coerce_to_string(-2.5e-6), "-0.0000025")

    def test_a_float_keeps_the_shortest_digits_that_round_trip(self) -> None:
        self.assertEqual(coerce_to_string(0.1 + 0.2), "0.30000000000000004")
        self.assertEqual(coerce_to_string(10.5), "10.5")
        self.assertEqual(coerce_to_string(123456789.125), "123456789.125")

    def test_negative_zero_is_zero(self) -> None:
        self.assertEqual(coerce_to_string(-0.0), "0")

    def test_non_finite_float_raises(self) -> None:
        with self.assertRaises(GetpayinError):
            coerce_to_string(math.inf)

    def test_unsupported_type_raises(self) -> None:
        with self.assertRaises(GetpayinError):
            coerce_to_string(["a"])


if __name__ == "__main__":
    unittest.main()
