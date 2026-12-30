"""Detect Indian Elector Photo Identity Card (EPIC) number candidates."""

import re

from app.detectors.regex.document import document_label, has_document_context
from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_VOTER_ID = re.compile(
    r"(?<![\w@])(?P<prefix>[A-Za-z]{3})[ -]?[0-9]{3}[ -]?[0-9]{4}(?![\w@]|-[0-9])"
)
_LABEL = document_label(
    r"(?:e-?)?epic|voter(?:[ -]?(?:id|card))?|वोटर आईडी|मतदाता(?: पहचान पत्र| आईडी)?|"
    r"मतदार(?: ओळखपत्र)?|ভোটার আইডি|મતદાર ઓળખપત્ર|வாக்காளர் அடையாள அட்டை"
)
_REFERENCE_PREFIXES = frozenset({"ORD", "TXN", "UTR", "RRN", "REF", "UPI", "OTP"})


def find_voter_id_candidates(normalized: str) -> list[Entity]:
    """Check EPIC shape only. A matching number does not prove registration."""
    return [
        Entity("VOTER_ID", match.start(), match.end())
        for match in _VOTER_ID.finditer(normalized)
        if has_document_context(match, _LABEL, _REFERENCE_PREFIXES)
    ]


def detect_voter_id(text: str) -> list[Entity]:
    return find_voter_id_candidates(normalize_for_detection(text))
