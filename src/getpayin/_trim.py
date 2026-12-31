"""Trim text the way GetPayIn does before it checks a signature.

GetPayIn strips, from both ends of every text value it receives, all Unicode
white space, NUL and the invisible characters that text pasted from a web page
or a chat can carry (no-break space, soft hyphen, zero-width space and joiners,
left-to-right and right-to-left marks, the Arabic letter mark, the ideographic
space, the byte order mark and the rest of that character set).
:meth:`str.strip` misses several of them, and a value that is signed untrimmed
then fails verification.
"""

from __future__ import annotations

__all__ = ["server_trim", "ascii_upper"]

_TRIMMED_RANGES: tuple[tuple[int, int], ...] = (
    (0x0000, 0x0000),
    (0x0009, 0x000D),
    (0x0020, 0x0020),
    (0x0085, 0x0085),
    (0x00A0, 0x00A0),
    (0x00AD, 0x00AD),
    (0x034F, 0x034F),
    (0x061C, 0x061C),
    (0x115F, 0x1160),
    (0x1680, 0x1680),
    (0x17B4, 0x17B5),
    (0x180E, 0x180E),
    (0x2000, 0x200F),
    (0x2028, 0x2029),
    (0x202F, 0x202F),
    (0x205F, 0x2065),
    (0x206A, 0x206F),
    (0x2800, 0x2800),
    (0x3000, 0x3000),
    (0x3164, 0x3164),
    (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0),
    (0x1D159, 0x1D159),
    (0x1D173, 0x1D17A),
    (0xE0020, 0xE0020),
)


def _is_trimmed(character: str) -> bool:
    code_point = ord(character)

    return any(low <= code_point <= high for low, high in _TRIMMED_RANGES)


def server_trim(value: str) -> str:
    """Trim ``value`` exactly as GetPayIn does.

    GetPayIn applies this to every text input except ``return_state``, and
    then reads a value that is empty as not sent; sign such a value as empty.
    Python strings are sequences of whole code points, so a character outside
    the Basic Multilingual Plane is never cut in half.
    """
    start = 0
    end = len(value)

    while start < end and _is_trimmed(value[start]):
        start += 1

    while end > start and _is_trimmed(value[end - 1]):
        end -= 1

    return value[start:end]


def ascii_upper(value: str) -> str:
    """Upper-case ASCII letters only, as GetPayIn does.

    :meth:`str.upper` is Unicode-aware and would also change letters such as
    ``ß`` or ``ı``, which GetPayIn leaves alone.
    """
    return "".join(c.upper() if "a" <= c <= "z" else c for c in value)
