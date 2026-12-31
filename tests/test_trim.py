"""Trimming text the way GetPayIn does, against GetPayIn's own samples."""

from __future__ import annotations

import unittest

from helpers import GOLDEN_V2

from getpayin._trim import ascii_upper, server_trim


class ServerTrimTest(unittest.TestCase):
    def test_every_code_point_the_server_trims_is_trimmed(self) -> None:
        for code_point in GOLDEN_V2["trimmedCodePoints"]:
            with self.subTest(code_point=hex(code_point)):
                self.assertEqual(server_trim(f"{chr(code_point)}x{chr(code_point)}"), "x")

    def test_the_server_samples(self) -> None:
        for sample in GOLDEN_V2["trimSamples"]:
            with self.subTest(raw=sample["raw"]):
                self.assertEqual(server_trim(sample["raw"]), sample["trimmed"])

    def test_inner_characters_are_kept_and_an_empty_result_is_empty(self) -> None:
        self.assertEqual(server_trim("a​b"), "a​b")
        self.assertEqual(server_trim(" ​  "), "")

    def test_a_character_outside_the_basic_plane_is_not_cut(self) -> None:
        self.assertEqual(server_trim("\U0001d159x\U0001f600"), "x\U0001f600")


class AsciiUpperTest(unittest.TestCase):
    def test_only_ascii_letters_change(self) -> None:
        self.assertEqual(ascii_upper("egp-ßıx"), "EGP-ßıX")


if __name__ == "__main__":
    unittest.main()
