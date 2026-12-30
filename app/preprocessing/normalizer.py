"""Create a position-preserving view of a message for identifier matching."""

import unicodedata


def _normalize_character(char: str) -> str:
    """Return exactly one Unicode code point for each input code point."""
    if char.isascii():
        return char

    digit = unicodedata.decimal(char, None)
    if digit is not None:
        return str(digit)

    # Limit NFKC to fullwidth ASCII. Elsewhere it can expand one character
    # into several (e.g. "ﬁ" becomes "fi") and shift subsequent offsets.
    if "\uff01" <= char <= "\uff5e":
        return unicodedata.normalize("NFKC", char)

    if unicodedata.category(char) == "Zs":
        return " "
    if char in "‐‑–−":  # Hyphen, non-breaking hyphen, en dash, minus sign.
        return "-"
    return char


def normalize_for_detection(text: str) -> str:
    """Normalize decimal digits, fullwidth ASCII and common separators.

    Search this string and apply each match's [start, end) to the original
    text. Every substitution preserves its index in Python code points.
    """
    return "".join(_normalize_character(char) for char in text)
