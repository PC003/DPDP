import json
import re
from pathlib import Path

import pytest

from app.preprocessing import normalize_for_detection


@pytest.mark.parametrize(
    "digits",
    [
        "०१२३४५६७८९",  # Devanagari
        "০১২৩৪৫৬৭৮৯",  # Bengali
        "૦૧૨૩૪૫૬૭૮૯",  # Gujarati
        "௦௧௨௩௪௫௬௭௮௯",  # Tamil
        "౦౧౨౩౪౫౬౭౮౯",  # Telugu
        "೦೧೨೩೪೫೬೭೮೯",  # Kannada
        "൦൧൨൩൪൫൬൭൮൯",  # Malayalam
        "੦੧੨੩੪੫੬੭੮੯",  # Gurmukhi
        "০1२૩௪౫೬൭੮９",  # Multiple scripts in one identifier
    ],
)
def test_decimal_digits(digits):
    assert normalize_for_detection(digits) == "0123456789"


def test_fullwidth_upi_and_phone_separators():
    text = "ＵＰＩ ｒａｖｉ．७＠ｄｅｍｏ, ＋९१\u00a0१२३४५‑६७८९०"
    assert normalize_for_detection(text) == "UPI ravi.7@demo, +91 12345-67890"


@pytest.mark.parametrize("text", ["", "  test@DEMO\n\t", "👩‍💻 café e\u0301 ﬁ ² ① ₹", "माझा फ़ोन"])
def test_preserves_surrounding_text(text):
    assert normalize_for_detection(text) == text


def test_match_points_to_correct_occurrence_after_emoji_and_combining_marks():
    original = "📦 e\u0301 ﬁ Order 1234, फोन १२३४!"
    normalized = normalize_for_detection(original)
    first, second = re.finditer("1234", normalized)
    assert original[first.start():first.end()] == "1234"
    assert original[second.start():second.end()] == "१२३४"
    assert original[:second.start()] + "[PHONE]" + original[second.end():] == (
        "📦 e\u0301 ﬁ Order 1234, फोन [PHONE]!"
    )


def test_development_annotations_reuse_original_offsets():
    path = Path(__file__).resolve().parents[1] / "datasets" / "development.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        original = row["text"]
        normalized = normalize_for_detection(original)
        assert len(normalized) == len(original), row["id"]
        assert normalize_for_detection(normalized) == normalized, row["id"]
        for entity in row["entities"]:
            span = slice(entity["start"], entity["end"])
            assert normalized[span] == normalize_for_detection(original[span]), row["id"]
