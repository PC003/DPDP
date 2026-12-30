"""Detect standalone Permanent Account Numbers by structure and holder type."""

import re

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


# GSTIN embeds these ten characters without standalone token boundaries.
PAN_BODY = r"""
    (?ai:[A-Z]{3}[ABCFGHJLPT][A-Z])  # Series, holder type, name initial.
    (?!0000)[0-9]{4}               # Serial number from 0001 to 9999.
    [A-Za-z]                       # Final check letter, format only.
"""
_PAN_PATTERN = re.compile(rf"(?<![\w@]){PAN_BODY}(?![\w@])", re.VERBOSE)


def find_pan_candidates(normalized: str) -> list[Entity]:
    """Keep Unicode word boundaries while matching only ASCII letters."""
    return [
        Entity("PAN", match.start(), match.end())
        for match in _PAN_PATTERN.finditer(normalized)
    ]


def detect_pan(text: str) -> list[Entity]:
    return find_pan_candidates(normalize_for_detection(text))
