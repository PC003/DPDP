"""Find PAN-based GSTINs and optionally verify a single value's checksum."""

import re

from app.detectors.regex.pan import PAN_BODY
from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_GSTIN_PATTERN = re.compile(
    rf"""
    (?<![\w@])
    (?:0[1-9]|1[0-9]|2[0-4]|26|27|29|3[0-8]|97|99)  # E-way bill state codes.
    {PAN_BODY}
    [1-9A-Za-z]                   # Registration under this PAN.
    [Zz][0-9A-Za-z]               # Marker and check character.
    (?![\w@])
    """,
    re.VERBOSE,
)
_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def has_valid_gstin_checksum(value: str) -> bool:
    """Check one complete GSTIN locally. This cannot confirm registration."""
    normalized = normalize_for_detection(value)
    if not _GSTIN_PATTERN.fullmatch(normalized):
        return False

    # Luhn mod 36. Starting at the check character, double every second
    # value and add the two base-36 digits of each product.
    total = 0
    for position, char in enumerate(reversed(normalized.upper())):
        factor = 2 if position % 2 else 1
        high, low = divmod(_ALPHABET.index(char) * factor, 36)
        total += high + low
    return total % 36 == 0


def find_gstin_candidates(normalized: str) -> list[Entity]:
    """Mask the whole candidate even if a check character typo leaves its PAN intact."""
    return [
        Entity("GSTIN", match.start(), match.end())
        for match in _GSTIN_PATTERN.finditer(normalized)
    ]


def detect_gstin(text: str) -> list[Entity]:
    return find_gstin_candidates(normalize_for_detection(text))
