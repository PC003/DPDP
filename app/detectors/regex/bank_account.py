"""Recognize numeric account candidates only with an adjacent account cue."""

import re
import unicodedata

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


# A project heuristic for synthetic messages. Banks use different formats.
_NUMBER = re.compile(
    r"""
    (?<![\w@+])(?<![0-9]-)
    (?:
        [0-9]{9,18}
        |
        [0-9]{2,6}(?:[ -][0-9]{2,6}){0,4}[ -][0-9]{1,6}(?![ -][0-9])
    )
    (?![\w@]|-[0-9]|\.[\w.+%-]{0,64}@)   # Avoid partial numbers and address usernames.
    """,
    re.VERBOSE,
)
_LABEL = (
    r"(?:account|acct|acc|a/c|khata|khaata|खाता|खाते|खातं|खात्याचा|खात्याची|"
    r"अकाउंट|अकाऊंट|অ্যাকাউন্ট|হিসাব|ખાતા|ખાતું|એકાઉન્ટ|கணக்கு)"
    r"(?:[ \t]*(?:number|no\.?|num|nambar|sankhya|kramank|नंबर|नम्बर|संख्या|क्रमांक|क्र\.?|"
    r"নম্বর|નંબર|எண்))?"
)
_BEFORE = re.compile(
    rf"(?<![\w@.])(?P<label>{_LABEL}|ac[ \t]+(?:number|no\.?))"
    r"(?:[ \t]+(?:is|hai|है|आहे))?[ \t]*[:#=-]?[ \t]*\Z", re.IGNORECASE,
)
# A bare label to the right can introduce the next number. Require a linking phrase.
_AFTER = re.compile(
    rf"[ \t]*(?:is (?:my|the) (?:bank )?|mera |मेरा |माझा |माझे |আমার |મારું |என் )"
    rf"(?P<label>{_LABEL})(?![\w@])", re.IGNORECASE,
)


def account_cue(left: str, right: str) -> tuple[str, str] | None:
    """Return only the matched label and side, never the account value."""
    before = unicodedata.normalize("NFC", left[-80:])
    after = unicodedata.normalize("NFC", right[:80])
    if match := _BEFORE.search(before):
        return match["label"].casefold(), "left"
    if match := _AFTER.match(after):
        if re.match(r"[ \t:#=-]*(?:[0-9]|\[OTHER_NUMBER\])", after[match.end():]):
            return None
        return match["label"].casefold(), "right"
    return None


def find_bank_account_candidates(normalized: str) -> list[Entity]:
    spans = []
    for match in _NUMBER.finditer(normalized):
        digits = match[0].replace(" ", "").replace("-", "")
        if not 9 <= len(digits) <= 18:
            continue
        start, end = match.span()
        if account_cue(normalized[max(0, start - 80):start], normalized[end:end + 80]):
            spans.append(Entity("BANK_ACCOUNT", start, end))
    return spans


def detect_bank_account(text: str) -> list[Entity]:
    return find_bank_account_candidates(normalize_for_detection(text))
