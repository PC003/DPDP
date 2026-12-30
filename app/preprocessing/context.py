"""Create a separate, label-free view of each possible numeric identifier."""

import re
from dataclasses import dataclass

from app.detectors.regex.bank_account import find_bank_account_candidates
from app.detectors.regex.otp import find_otp_candidates
from app.detectors.regex.phone import find_phone_candidates
from app.preprocessing.normalizer import normalize_for_detection


DEFAULT_WINDOW = 6
_OTHER = "[OTHER_NUMBER]"
# Cover dotted email domains and unknown handles too. They are never number targets.
_ADDRESS = re.compile(r"(?<![\w.+%'-])[\w.+%'-]+[ \t]*@[ \t]*[\w-]+(?:\.[\w-]+)*")
_REFERENCE = re.compile(r"(?<![\w@+])(?:ORD-[0-9]+|[0-9]{10,12})(?![\w@])", re.I)
_MARKERS = re.compile(r"\[(?:TARGET|OTHER_NUMBER|ADDRESS|NUM)\]", re.I)
# Retain cues such as "order no." and "ref." immediately before the number.
_BOUNDARY = re.compile(r"(?<!\bno)(?<!\bref)(?<!\btel)(?<!क्र)\.+|[!?।॥。؟\r\n]+", re.I)


@dataclass(frozen=True, slots=True)
class TargetContext:
    start: int
    end: int
    left: str
    right: str
    marked_text: str


def _number_spans(text: str) -> list[tuple[int, int]]:
    """Merge candidate positions without using annotations or exposing labels."""
    spans = {(e.start, e.end) for e in find_phone_candidates(text)}
    spans.update((e.start, e.end) for e in find_bank_account_candidates(text))
    spans.update((e.start, e.end) for e in find_otp_candidates(text))
    spans.update(match.span() for match in _REFERENCE.finditer(text))
    # Prefer the whole prefix and number over a nested block of ten digits.
    selected = []
    for start, end in sorted(spans, key=lambda s: (s[0], -s[1])):
        if not selected or start >= selected[-1][1]:
            selected.append((start, end))
    return selected


def _clip(side: str, window: int, *, before: bool) -> str:
    """Keep nearby whitespace-delimited tokens without splitting Indic letters."""
    if before:
        side = _BOUNDARY.split(side)[-1]
    elif boundary := _BOUNDARY.search(side):
        side = side[:boundary.end()]
    words = list(re.finditer(r"\S+", side))
    if len(words) <= window:
        return side
    return side[words[-window].start():] if before else side[:words[window - 1].end()]


def extract_contexts(text: str, *, window: int = DEFAULT_WINDOW) -> list[TargetContext]:
    """Return bounded contexts in original Python [start, end) coordinates.

    Only text is required at inference time. No annotation, ID or language tag
    participates in candidate selection or masking.
    """
    if type(window) is not int or window < 1:
        raise ValueError("window must be a positive integer")
    normalized = normalize_for_detection(text)
    # Hide addresses from the number matchers without shifting subsequent offsets.
    searchable = _ADDRESS.sub(lambda m: "X" * len(m[0]), normalized)
    spans = _number_spans(searchable)
    if not spans:
        return []

    # Slice by position before changing lengths. Only the gaps between targets survive.
    gaps = []
    cursor = 0
    for start, end in [*spans, (len(text), len(text))]:
        gap = _MARKERS.sub("[LITERAL]", normalized[cursor:start])
        gap = _ADDRESS.sub("[ADDRESS]", gap)
        gaps.append(re.sub(r"[0-9]+", "[NUM]", gap))
        cursor = end

    contexts = []
    for i, (start, end) in enumerate(spans):
        # Neighboring candidates have the same neutral marker regardless of label.
        before = _OTHER.join(gaps[max(0, i - window):i + 1])
        after = _OTHER.join(gaps[i + 1:i + 2 + window])
        left = _clip(before, window, before=True).lstrip()
        right = _clip(after, window, before=False).rstrip()
        contexts.append(TargetContext(
            start, end, left.strip(), right.strip(), left + "[TARGET]" + right
        ))
    return contexts
