"""Shared context checks for ambiguous identity document numbers."""

import re
import unicodedata


def document_label(names: str) -> re.Pattern[str]:
    """Match a document name immediately before the candidate on the same line."""
    return re.compile(
        rf"(?<![\w@.])(?:{names})"
        r"(?:[ \t]+(?:number|no\.?|num|id|नंबर|नं\.?|क्रमांक|संख्या|নম্বর|નંબર|எண்))?"
        r"(?:[ \t]+(?:is|hai|है|आहे))?[ \t]*[:#=-]?[ \t]*\Z",
        re.IGNORECASE,
    )


def has_document_context(
    match: re.Match[str], label: re.Pattern[str], reference_prefixes: frozenset[str],
) -> bool:
    """Accept compact IDs by default. Require a cue for common payment references."""
    text, start = match.string, match.start()
    prefix = match["prefix"].upper()
    separated = " " in match[0] or "-" in match[0]
    # Avoid treating a suffix in ORD-P1234567 as an independent passport.
    attached = start >= 2 and text[start - 1] in ".-" and text[start - 2].isalnum()
    if not separated and not attached and prefix not in reference_prefixes:
        return True
    before = unicodedata.normalize("NFC", text[max(0, start - 64):start])
    return label.search(before) is not None
