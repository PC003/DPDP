"""Detect standalone Indian Financial System Codes by format."""

import re

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_IFSC_PATTERN = re.compile(
    r"""
    (?<![\w@])
    [A-Za-z]{4}       # Bank code.
    0                 # Literal zero, never the letter O.
    [A-Za-z0-9]{6}    # Alphanumeric branch code.
    (?![\w@])
    """,
    re.VERBOSE,
)


def find_ifsc_candidates(normalized: str) -> list[Entity]:
    """Return all candidates. The active policy decides which to mask."""
    return [
        Entity("IFSC", match.start(), match.end())
        for match in _IFSC_PATTERN.finditer(normalized)
    ]


def detect_ifsc(text: str) -> list[Entity]:
    return find_ifsc_candidates(normalize_for_detection(text))
