"""Find payment card numbers using common groupings and the Luhn checksum."""

import re

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_CARD = re.compile(
    r"""
    (?<![\w@+])(?<![0-9]-)
    (?:
        [0-9]{13,19}                         # Compact.
        |
        (?<!\b[0-9]{4}[ -])                 # Avoid starting inside a longer run.
        [0-9]{4}[ -]
        (?:
            [0-9]{6}[ -][0-9]{4,5}          # 4-6-4 or 4-6-5.
            |
            [0-9]{4}[ -][0-9]{4}[ -]
            (?:[0-9]{4}[ -][0-9]{1,3}|[0-9]{1,4})
        )
        (?![ -][0-9]{1,4}\b)
    )
    (?![\w@]|-[0-9]|\.[\w.+%-]{0,64}@)
    """,
    re.VERBOSE,
)


def passes_luhn(digits: str) -> bool:
    """Check an ASCII digit string including its rightmost check digit."""
    if not digits.isascii() or not digits.isdecimal():
        return False
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        if position % 2:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def find_credit_card_candidates(normalized: str) -> list[Entity]:
    spans = []
    for match in _CARD.finditer(normalized):
        digits = match[0].replace(" ", "").replace("-", "")
        # Repeated placeholders such as all zeroes can pass Luhn.
        if len(set(digits)) > 1 and passes_luhn(digits):
            spans.append(Entity("CREDIT_CARD", match.start(), match.end()))
    return spans


def detect_credit_card(text: str) -> list[Entity]:
    return find_credit_card_candidates(normalize_for_detection(text))
