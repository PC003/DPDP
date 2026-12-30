"""Find common dotted-domain email addresses in payment support messages."""

import re

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


_EMAIL = re.compile(
    r"""
    (?<![\w.@%+'-])
    (?P<local>[A-Za-z0-9_%+'-]+(?:\.[A-Za-z0-9_%+'-]+)*)
    (?P<at>[ \t]*@[ \t]*)
    (?P<domain>
        (?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+
        [A-Za-z]{2,63}
    )
    (?![\w@+-]|\.+[\w@-])    # Allow sentence punctuation, reject partial domains.
    """,
    re.VERBOSE,
)
_MAIL_CUE = re.compile(
    r"(?<![\w@.])(?:e-?mail|mail|ईमेल|ई-मेल|इमेल|ইমেইল|ইমেল|ઈમેલ|மின்னஞ்சல்)"
    r"(?:[ \t]+(?:id|address|आईडी|आयडी|पता))?(?:[ \t]+(?:is|hai))?[ \t]*[:=-]?[ \t]*\Z",
    re.IGNORECASE,
)


def find_email_candidates(normalized: str) -> list[Entity]:
    """Require a nearby email label only for ambiguous spacing around @."""
    spans = []
    for match in _EMAIL.finditer(normalized):
        if len(match["local"]) > 64 or len(match["domain"]) > 253:
            continue
        if match["at"] != "@" and not _MAIL_CUE.search(
            normalized, max(0, match.start() - 64), match.start()
        ):
            continue
        spans.append(Entity("EMAIL", match.start(), match.end()))
    return spans


def detect_email(text: str) -> list[Entity]:
    return find_email_candidates(normalize_for_detection(text))
