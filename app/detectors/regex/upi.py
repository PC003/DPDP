"""Find UPI address candidates using local syntax and a handle allowlist."""

import re
from collections.abc import Collection

from app.models.entity import Entity
from app.preprocessing import normalize_for_detection


# Bare suffixes for V1. These identify candidates, not registered accounts.
DEFAULT_UPI_HANDLES = frozenset({
    "demo",  # Synthetic dataset
    "upi",  # BHIM
    "okaxis", "okhdfcbank", "okicici", "oksbi",  # Google Pay
    "axl", "ibl", "ybl",  # PhonePe
    "ptaxis", "pthdfc", "ptsbi", "ptyes", "paytm",  # Includes legacy Paytm IDs
})

_UPI_PATTERN = re.compile(
    r"""
    (?<![\w.@+%-])                # Avoid starting inside a longer address.
    [A-Za-z0-9]+                  # First username segment, possibly all digits.
    (?:[._-][A-Za-z0-9]+)*        # Optional segments such as .shop or -12.
    @
    (?P<handle>[A-Za-z][A-Za-z0-9]*)
    (?![\w@+-]|\.+\w)             # Reject token continuations and dotted domains.
    """,
    re.VERBOSE,
)


def detect_upi(
    text: str, *, allowed_handles: Collection[str] = DEFAULT_UPI_HANDLES
) -> list[Entity]:
    """Return full UPI spans in original-text coordinates, in reading order.

    Pass bare handle names (without @) to replace the default allowlist.
    Unknown suffixes are skipped. A single-label email on an allowed suffix
    has the same shape as a UPI ID and will be marked as UPI.
    """
    return find_upi_candidates(normalize_for_detection(text), allowed_handles=allowed_handles)


def find_upi_candidates(
    normalized: str, *, allowed_handles: Collection[str]
) -> list[Entity]:
    """Search the position-preserving text shared by the V1 detectors."""
    handles = {handle.lower() for handle in allowed_handles}
    return [
        Entity(type="UPI", start=match.start(), end=match.end())
        for match in _UPI_PATTERN.finditer(normalized)
        if match["handle"].lower() in handles
    ]
