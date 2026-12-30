"""Recognize short numeric codes only with an adjacent one-time password cue."""

import re
import unicodedata

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_CODE = re.compile(
    r"(?<![\w@+₹$])(?<![0-9][.,/-])"
    r"(?:[0-9]{4}[ -][0-9]{4}|[0-9]{3}[ -][0-9]{3}|[0-9]{4,8})"
    r"(?![\w@]|[.,/ -][0-9]|\.[\w.+%-]{0,64}@)"
)
_LABEL = (
    r"(?P<label>otp(?:[ \t]+(?:code|number|no\.?))?|one[ -]?time[ -](?:password|passcode|code|pin)|"
    r"verification[ -]code|login[ -]code|ओटीपी|ओटीपि|वन टाइम पासवर्ड|सत्यापन कोड|पडताळणी कोड|"
    r"ওটিপি|যাচাইকরণ কোড|ઓટીપી|ચકાસણી કોડ|ஓடிபி|ஓடிபீ|சரிபார்ப்பு குறியீடு|"
    r"ఓటీపీ|ಒಟಿಪಿ|ഒടിപി|ਓਟੀਪੀ|او ٹی پی)"
)
_BEFORE = re.compile(
    rf"(?<![\w@.]){_LABEL}\)?(?:[ \t]+(?:नंबर|எண்))?"
    r"(?:[ \t]+(?:is|hai|ahe|है|आहे|છે|হল|হলো))?"
    r"[ \t]*[:#=-]?[ \t]*\Z", re.IGNORECASE,
)
# A bare "OTP" to the right might label the next number, e.g. "Order 1234 OTP 5678".
_AFTER = re.compile(
    r"[ \t]*(?:is (?:your |the |my )?|mera |aapka |आपका |मेरा |(?:हा )?तुमचा |माझा |"
    r"আপনার |તમારો |உங்கள் |మీ |ನಿಮ್ಮ |നിങ്ങളുടെ |ਤੁਹਾਡਾ |آپ کا )"
    rf"{_LABEL}(?![\w@])", re.IGNORECASE,
)
_AFTER_WITH_VERB = re.compile(
    rf"[ \t]*{_LABEL}[ \t]+(?:hai|ahe|है|आहे|છે)(?!\w)", re.IGNORECASE,
)


def otp_cue(left: str, right: str) -> tuple[str, str] | None:
    """Return only the cue and its side for the classifier and decision trace."""
    before = unicodedata.normalize("NFC", left[-80:])
    after = unicodedata.normalize("NFC", right[:80])
    if match := _BEFORE.search(before):
        return match["label"].casefold(), "left"
    if match := _AFTER.match(after) or _AFTER_WITH_VERB.match(after):
        if not re.match(r"[ \t:#=-]*(?:[0-9]|\[OTHER_NUMBER\])", after[match.end():]):
            return match["label"].casefold(), "right"
    return None


def find_otp_candidates(normalized: str) -> list[Entity]:
    spans = []
    for match in _CODE.finditer(normalized):
        start, end = match.span()
        left = normalized[max(0, start - 80):start]
        right = normalized[end:end + 80]
        if otp_cue(left, right):
            spans.append(Entity("OTP", start, end))
    return spans


def detect_otp(text: str) -> list[Entity]:
    return find_otp_candidates(normalize_for_detection(text))
