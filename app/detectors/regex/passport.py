"""Detect two eight-character Indian passport number formats."""

import re

from app.detectors.regex.document import document_label, has_document_context
from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_PASSPORT = re.compile(
    r"""
    (?<![\w@])
    (?P<prefix>[A-Za-z](?P<second>[A-Za-z])?)
    [ -]?[0-9]{2}[ -]?
    (?(second)[0-9]{4}|[0-9]{5})    # Two letters + six digits, or one + seven.
    (?![\w@]|-[0-9])
    """,
    re.VERBOSE,
)
_LABEL = document_label(r"(?:e-?)?passport|पासपोर्ट|पारपत्र|পাসপোর্ট|પાસપોર્ટ|பாஸ்போர்ட்|கடவுச்சீட்டு")
_REFERENCE_PREFIXES = frozenset({"ID", "NO"})


def find_passport_candidates(normalized: str) -> list[Entity]:
    spans = []
    for match in _PASSPORT.finditer(normalized):
        # In "Passport No 123456", No is part of the label.
        if match["prefix"].upper() in _REFERENCE_PREFIXES and match[0][2] == " ":
            continue
        if has_document_context(match, _LABEL, _REFERENCE_PREFIXES):
            spans.append(Entity("PASSPORT", match.start(), match.end()))
    return spans


def detect_passport(text: str) -> list[Entity]:
    return find_passport_candidates(normalize_for_detection(text))
