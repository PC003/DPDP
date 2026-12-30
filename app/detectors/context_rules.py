"""Classify a masked number using only the words on either side of it."""

import re
import unicodedata
from dataclasses import dataclass

from app.detectors.regex.bank_account import account_cue
from app.detectors.regex.otp import otp_cue
from app.preprocessing.context import TargetContext, extract_contexts


# Deliberately omit generic words like "number", "ID", "refund" and "payment".
# A reference must directly describe the target. Phone verbs can be farther away.
_LEFT_REFERENCES = {
    "ORDER_ID": (
        "order", "order id", "order no", "order number", "booking id", "booking number",
        "order ka number", "order cha kramank", "ऑर्डर", "ऑर्डर नंबर", "ऑर्डर क्रमांक",
        "ऑर्डर आईडी", "ऑर्डरचा क्रमांक", "आर्डर", "ऑर्डर संख्या",
        "অর্ডার", "অর্ডার নম্বর", "ઓર્ડર", "ઓર્ડર નંબર", "ஆர்டர்", "ஆர்டர் எண்",
    ),
    "TRANSACTION_ID": (
        "utr", "utr no", "utr number", "transaction id", "transaction reference",
        "transaction ref", "txn id", "txn ref", "txn number", "rrn",
        "लेनदेन का संदर्भ क्रमांक", "लेनदेन संख्या", "व्यवहार क्रमांक", "यूटीआर",
        "vyavahar kramank", "লেনদেন নম্বর", "ટ્રાન્ઝેક્શન આઈડી", "பரிவர்த்தனை எண்",
    ),
}
# After a number, "order" can simply introduce the next topic or candidate.
# Require a more explicit phrase on this side.
_RIGHT_REFERENCES = {
    "ORDER_ID": (
        "is my order id", "is the order number", "is my order number", "mera order id hai",
        "मेरा ऑर्डर नंबर है", "हा ऑर्डर क्रमांक आहे",
    ),
    "TRANSACTION_ID": (
        "is my transaction id", "is the transaction id", "is the utr",
        "मेरा यूटीआर है", "हा व्यवहार क्रमांक आहे",
    ),
}
_PHONE_CUES = (
    "phone", "mobile", "mob", "call", "callback", "contact", "sms", "telephone",
    "registered number", "phone number", "mobile number", "call karo", "call kara",
    "my number", "mera number", "maza number", "मेरा नंबर", "मेरे नंबर", "माझा नंबर",
    "फोन", "फ़ोन", "फोनवर", "मोबाइल", "मोबाईल", "कॉल", "संपर्क", "संदेश",
    "मोबाइल नंबर", "মোবাইল", "ফোন", "কল", "বার্তা", "ફોન", "મોબાઇલ", "કૉલ",
    "தொலைபேசி", "மொபைல்", "அழைக்கவும்",
)
_STOP = re.compile(r"\[[A-Z_]+\]|[,;|،，；]", re.I)


@dataclass(frozen=True, slots=True)
class Evidence:
    label: str
    phrase: str
    direction: str
    distance: int  # Number of intervening words, zero for adjacent cues.


@dataclass(frozen=True, slots=True)
class Prediction:
    start: int
    end: int
    predicted_label: str
    reason: str
    evidence: tuple[Evidence, ...]


def _words(text: str) -> tuple[str, ...]:
    # Keep vowel signs and combining marks attached to Indic words. Only the
    # masked context is case-folded, so original message offsets stay valid.
    text = unicodedata.normalize("NFC", text.casefold())
    return tuple("".join(
        c if unicodedata.category(c)[0] in "LMN" else " " for c in text
    ).split())


_REFERENCES = {
    direction: {_words(phrase): (label, phrase)
                for label, phrases in rules.items() for phrase in phrases}
    for direction, rules in (("left", _LEFT_REFERENCES), ("right", _RIGHT_REFERENCES))
}
_PHONES = {_words(phrase): phrase for phrase in _PHONE_CUES}


def _reference_cue(words: tuple[str, ...], direction: str) -> Evidence | None:
    gap = int(direction == "left" and words[-1:] == ("is",))
    if gap:
        words = words[:-1]
    matches = []
    for tokens, (label, phrase) in _REFERENCES[direction].items():
        adjacent = words[-len(tokens):] if direction == "left" else words[:len(tokens)]
        if adjacent == tokens:
            matches.append(Evidence(label, phrase, direction, gap))
    return max(matches, key=lambda e: len(e.phrase), default=None)


def _phone_cue(words: tuple[str, ...], direction: str) -> Evidence | None:
    """Prefer the nearest phone cue and then the more specific phrase."""
    matches = []
    for tokens, phrase in _PHONES.items():
        for i in range(len(words) - len(tokens) + 1):
            if words[i:i + len(tokens)] == tokens:
                distance = len(words) - i - len(tokens) if direction == "left" else i
                if distance <= 3:
                    matches.append(Evidence("PHONE", phrase, direction, distance))
    return min(matches, key=lambda e: (e.distance, -len(e.phrase)), default=None)


def classify_context(context: TargetContext, *, numeric_start: bool = True) -> Prediction:
    """Return a role or abstain. No source labels, raw digits or language tags."""
    # A grouped eight-digit OTP occupies nine original characters.
    if numeric_start and 4 <= context.end - context.start <= 9:
        if cue := otp_cue(context.left, context.right):
            phrase, direction = cue
            evidence = Evidence("OTP", phrase, direction, 0)
            return Prediction(context.start, context.end, "OTP", "matched", (evidence,))

    if numeric_start and (cue := account_cue(context.left, context.right)):
        phrase, direction = cue
        evidence = Evidence("BANK_ACCOUNT", phrase, direction, 0)
        return Prediction(context.start, context.end, "BANK_ACCOUNT", "matched", (evidence,))

    left = _words(_STOP.split(context.left)[-1])
    right = _words(_STOP.split(context.right)[0])
    evidence = []
    for words, direction in ((left, "left"), (right, "right")):
        if cue := _reference_cue(words, direction):
            evidence.append(cue)
        if cue := _phone_cue(words, direction):
            evidence.append(cue)

    labels = {item.label for item in evidence}
    if len(labels) == 1:
        predicted, reason = labels.pop(), "matched"
    else:
        predicted = "UNKNOWN"
        reason = "conflict" if labels else "no_cue"
    return Prediction(context.start, context.end, predicted, reason, tuple(evidence))


def classify_message(text: str) -> list[Prediction]:
    # Country-prefixed phones and ORD- references cannot be bank accounts.
    return [
        classify_context(context, numeric_start=text[context.start].isdecimal())
        for context in extract_contexts(text)
    ]
