"""Find Indian mobile number candidates in multilingual support messages."""

import re

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_PHONE_PATTERN = re.compile(
    r"""
    (?<![\w+@])             # Avoid starting inside a word, number or handle.
    (?:
        (?:\+91|\(\+91\))   # Optional country prefix: +91 or (+91).
        [ -]?               # Optional space or hyphen after the prefix.
    )?
    [6-9][0-9]{4}           # First five digits of the mobile number.
    [ -]?                   # Compact, space-separated or hyphenated groups.
    [0-9]{5}                # Last five digits.
    (?![\w@])               # Reject longer tokens and numeric UPI usernames.
    """,
    re.VERBOSE,
)


def detect_phone(text: str) -> list[Entity]:
    """Return phone-shaped spans in reading order, including any country prefix.

    A ten-digit order reference can have the same shape as a mobile number.
    The V1 regex uses format alone and leaves context to a later stage.
    """
    return find_phone_candidates(normalize_for_detection(text))


def find_phone_candidates(normalized: str) -> list[Entity]:
    """Search the position-preserving text shared by the V1 detectors."""
    return [
        Entity(type="PHONE", start=match.start(), end=match.end())
        for match in _PHONE_PATTERN.finditer(normalized)
    ]
