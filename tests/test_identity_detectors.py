"""Synthetic Step 16 examples, separate from the held-out benchmark."""

import pytest

from app.detectors.presidio import CustomPresidioDetector, PolicyDetector
from app.detectors.regex.aadhaar import detect_aadhaar
from app.detectors.regex.pan import detect_pan
from app.models.entity import Entity
from app.policy import PrivacyPolicy
from app.services.detector import detect_entities
from app.services.redactor import redact
from evaluation.evaluator import evaluate


@pytest.mark.parametrize("value", [
    "234567890124", "3456 7890 1238", "9999-9999-0019",
    "२३४५ ६७८९ ०१२४", "২৩৪৫-৬৭৮৯-০১২৪", "２３４５\u00a0৬৭৮৯‑૦૧૨૪",
])
def test_aadhaar_preserves_original_offsets(value):
    prefix = "📱 मेरा आधार "
    text = prefix + value + "।"
    assert detect_aadhaar(text) == [Entity("AADHAAR", len(prefix), len(prefix + value))]
    assert redact(text).redacted_text == prefix + "[AADHAAR]।"


@pytest.mark.parametrize("text", [
    "123456789010", "012345678902", "23456789012", "2345678901240",
    "UTR 234567890123", "Order 2345 6789 0123", "XXXX XXXX 0124",
    "2345 6789 0124 5555", "5555-2345-6789-0124", "A234567890124",
    "234567890124@demo", "234567890124B", "2345\n6789 0124",
])
def test_aadhaar_rejects_invalid_and_embedded_numbers(text):
    assert detect_aadhaar(text) == []


def test_every_single_digit_substitution_fails_the_checksum():
    value = "234567890124"
    for index in range(len(value)):
        for digit in "0123456789":
            if digit != value[index]:
                assert detect_aadhaar(value[:index] + digit + value[index + 1:]) == []


def test_separate_numbers_do_not_trigger_the_grouped_card_guard():
    text = "9876543210 2345 6789 0124, 234567890124 234567890124"
    result = redact(text)
    assert result.redacted_text == "[PHONE] [AADHAAR], [AADHAAR] [AADHAAR]"
    assert result.counts["AADHAAR"] == 3


@pytest.mark.parametrize("value", [
    "ABCPX1234D", "abcpx0001z", "AbCCx9999d", "ＡＢＣＰＸ१२३४ｄ", "ABCFT১২৩৪D",
])
def test_pan_preserves_original_offsets(value):
    prefix = "💳 माझा पॅन "
    text = prefix + value + " आहे."
    assert detect_pan(text) == [Entity("PAN", len(prefix), len(prefix + value))]
    assert redact(text).redacted_text == prefix + "[PAN] आहे."


@pytest.mark.parametrize("code", list("ABCFGHJLPT"))
def test_pan_holder_types(code):
    assert detect_pan(f"ABC{code}X1234D") == [Entity("PAN", 0, 10)]


@pytest.mark.parametrize("text", [
    "ABCDE1234F", "ABCPX0000D", "ABCPX123D", "ABCPX12345", "ABCPX1234D9",
    "27ABCPX1234D1Z5", "ORDABCPX1234D", "ABCPX1234D@example.com", "AKCPX1234D",
])
def test_pan_rejects_bad_structure_and_longer_tokens(text):
    assert detect_pan(text) == []


@pytest.mark.parametrize("profile", ["payments", "strict"])
def test_mandatory_masks_and_upi_priority_across_both_paths(profile):
    policy = PrivacyPolicy.from_profile(profile)
    text = "UTR २३४५६७८९०१२४, abcpx1234d, ABCPX1234D.shop@demo, call 9876543210"
    spans = detect_entities(text, policy=policy)
    assert CustomPresidioDetector(policy=policy)(text) == PolicyDetector(policy)(text) == spans
    result = redact(text, policy=policy)
    assert result.redacted_text == "UTR [AADHAAR], [PAN], [UPI], call [PHONE]"
    assert result.total == 4
    assert all(result.counts[label] == 1 for label in ("PHONE", "UPI", "AADHAAR", "PAN"))
    assert ("IFSC" in result.counts) == (profile == "strict")


def test_benchmark_scores_both_types_without_masking_an_ordinary_order():
    row = {
        "id": "MSG_900", "template_id": "identity", "languages": ["en-Latn"],
        "text": "2345-6789-0124, ABCPX1234D, Order 234567890123",
        "entities": [
            {"type": "AADHAAR", "start": 0, "end": 14},
            {"type": "PAN", "start": 16, "end": 26},
            {"type": "ORDER_ID", "start": 34, "end": 46},
        ],
        "expected_redacted_text": "[AADHAAR], [PAN], Order 234567890123",
    }
    scores = evaluate([row], detect_entities)["overall"]
    assert scores["masked_orders"] == scores["exposed_targets"] == 0
    assert scores["entities"]["AADHAAR"]["f1"] == scores["entities"]["PAN"]["f1"] == 1
