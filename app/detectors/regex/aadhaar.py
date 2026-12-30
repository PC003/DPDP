"""Detect standalone Aadhaar candidates using the Verhoeff check digit."""

import re

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_AADHAAR_PATTERN = re.compile(
    r"""
    (?<![\w@+])                  # Exclude longer tokens and country prefixes.
    (?:
        [2-9][0-9]{11}           # Compact form.
        |
        (?<!\b[0-9]{4}[ -])      # Avoid taking three blocks from a grouped card.
        [2-9][0-9]{3}(?:[ -][0-9]{4}){2}
        (?![ -][0-9]{4}\b)
    )
    (?![\w@])
    """,
    re.VERBOSE,
)

# Standard Verhoeff tables. Each row is indexed by a single decimal digit.
_MULTIPLY = (
    "0123456789", "1234067895", "2340178956", "3401289567", "4012395678",
    "5987604321", "6598710432", "7659821043", "8765932104", "9876543210",
)
_PERMUTE = (
    "0123456789", "1576283094", "5803796142", "8916043527",
    "9453126870", "4286573901", "2793806415", "7046913258",
)


def _passes_verhoeff(digits: str) -> bool:
    """Check all 12 digits from right to left, including the check digit."""
    state = 0
    for position, digit in enumerate(reversed(digits)):
        permuted = int(_PERMUTE[position % 8][int(digit)])
        state = int(_MULTIPLY[state][permuted])
    return state == 0


def find_aadhaar_candidates(normalized: str) -> list[Entity]:
    """Remove separators for the checksum only. Keep them inside the mask."""
    spans = []
    for match in _AADHAAR_PATTERN.finditer(normalized):
        digits = match[0].replace(" ", "").replace("-", "")
        if _passes_verhoeff(digits):
            spans.append(Entity("AADHAAR", match.start(), match.end()))
    return spans


def detect_aadhaar(text: str) -> list[Entity]:
    return find_aadhaar_candidates(normalize_for_detection(text))
