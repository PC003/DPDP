"""Step 20 synthetic cases for checksum, multilingual cues and policy integration."""

import json

import pytest

from app.detectors.context_rules import classify_message
from app.detectors.presidio import CustomPresidioDetector, PolicyDetector
from app.detectors.regex.credit_card import detect_credit_card, passes_luhn
from app.detectors.regex.otp import detect_otp
from app.models.entity import Entity
from app.policy import PrivacyPolicy
from app.services.detector import detect_entities
from app.services.redactor import redact
from evaluation.__main__ import evaluate_policy
from tools.annotate import check_record
from tools.build_context_dataset import build_examples


def test_luhn_includes_the_check_digit_and_rejects_single_digit_changes():
    assert passes_luhn("79927398713")
    assert not passes_luhn("") and not passes_luhn("123X")
    for value in ("4111111111111111", "378282246310005"):
        for i, original in enumerate(value):
            for digit in "0123456789":
                if digit != original:
                    assert not passes_luhn(value[:i] + digit + value[i + 1:])


@pytest.mark.parametrize("value", [
    "4222222222222", "3056 930902 5904", "3782-822463-10005",
    "4111111111111111", "5555 5555 5555 4444", "4000000000000000006",
    "4000 0000 0000 0000 006", "４１１１\u00a0११११‑১১১১–૧૧૧૧",
])
def test_card_masks_all_internal_separators_at_original_positions(value):
    prefix = "💳 माझे कार्ड ("
    text = prefix + value + ")।"
    assert detect_credit_card(text) == [Entity("CREDIT_CARD", len(prefix), len(prefix + value))]
    assert redact(text).redacted_text == prefix + "[CREDIT_CARD])।"


@pytest.mark.parametrize("text", [
    "Card 4111 1111 1111 1112", "4111111111111112", "0000000000000000",
    "79927398713", "UTR 123456789012", "Order ORD-784239", "Order 1234567890123456",
    "9876543210", "2345 6789 0124", "41111111111111111111", "4111 1111 1111 1111 1111",
    "X4111111111111111", "4111111111111111A", "4111111111111111@demo",
    "4111111111111111.shop@example.com", "4111 1111\n1111 1111", "**** **** **** 1111",
])
def test_card_rejects_bad_checksums_partial_tokens_and_other_numbers(text):
    assert detect_credit_card(text) == []


@pytest.mark.parametrize(("cue", "code"), [
    ("OTP:", "0123"), ("OTP hai", "12345"), ("One-time password is", "012345"),
    ("Your OTP code is", "1234567"), ("verification code", "12345678"),
    ("Login code", "123-456"), ("One time password (OTP) is", "０００１２３"),
    ("आपका ओटीपी है", "१२३४५६"), ("सत्यापन कोड", "१२३४ ५६७८"),
    ("वन टाइम पासवर्ड", "६५४३२१"), ("OTP No.", "912345"),
    ("पडताळणी कोड", "००१२"), ("আপনার ওটিপি হলো", "০১২৩৪৫"),
    ("તમારો ઓટીપી", "૯૮૭૬"), ("சரிபார்ப்பு குறியீடு", "௧௨௩௪௫௬"),
    ("ఓటీపీ", "౧౨౩౪"), ("ಒಟಿಪಿ", "೧೨೩೪"), ("ഒടിപി", "൧൨൩൪"),
    ("ਓਟੀਪੀ", "੧੨੩੪"), ("او ٹی پی", "۱۲۳۴"), ("ＯＴＰ：", "１２３‑４５６"),
])
def test_left_cue_and_unicode_offsets(cue, code):
    prefix = f"🔐 {cue} "
    text = prefix + code + "।"
    assert detect_otp(text) == [Entity("OTP", len(prefix), len(prefix + code))]
    assert redact(text).redacted_text == prefix + "[OTP]।"
    (prediction,) = classify_message(text)
    assert prediction.predicted_label == "OTP"
    assert prediction.evidence[0].direction == "left"


@pytest.mark.parametrize("suffix", [
    "is your OTP", "is my verification code", "is your one time password",
    "aapka OTP hai", "आपका ओटीपी है", "हा तुमचा ओटीपी आहे", "আপনার ওটিপি",
    "તમારો ઓટીપી છે", "உங்கள் ஓடிபி", "OTP hai", "ओटीपी आहे",
])
def test_right_cue(suffix):
    text = f"०१२३४५ {suffix}"
    assert redact(text).redacted_text == f"[OTP] {suffix}"
    (prediction,) = classify_message(text)
    assert prediction.predicted_label == "OTP"
    assert prediction.evidence[0].direction == "right"


@pytest.mark.parametrize("text", [
    "123456", "Order 123456", "UTR 12345678", "OTP pending, order 123456",
    "OTP for ₹5000", "OTP 123.45", "OTP 1234.50", "OTP 2026-01-10",
    "OTP 123", "OTP 123456789", "OTP 98765 43210", "OTP 4111 1111 1111 1111",
    "OTP\n123456", "OTP failed. 123456", "nototp 123456", "OTP ABC123456",
    "OTP 123456@demo", "OTP 123456.shop@example.com", "PIN 1234", "OTP 123456X",
])
def test_otp_needs_a_nearby_cue_and_standalone_code(text):
    assert detect_otp(text) == []


def test_only_the_correct_occurrence_of_repeated_digits_is_masked():
    text = "Order 123456 OTP 123456, ₹123456, 123456 is your OTP"
    result = redact(text)
    assert result.redacted_text == "Order 123456 OTP [OTP], ₹123456, [OTP] is your OTP"
    assert result.counts["OTP"] == 2


@pytest.mark.parametrize("profile", ["payments", "strict"])
def test_presidio_and_registry_resolve_overlaps_identically(profile):
    policy = PrivacyPolicy.from_profile(profile)
    text = "Card 4111 1111 1111 1111, OTP १२३४५६, A/C 4111111111111111, 123456@demo"
    spans = detect_entities(text, policy=policy)
    assert [e.type for e in spans] == ["CREDIT_CARD", "OTP", "BANK_ACCOUNT", "UPI"]
    assert CustomPresidioDetector(policy=policy)(text) == PolicyDetector(policy)(text) == spans
    result = redact(text, policy=policy)
    assert result.redacted_text == "Card [CREDIT_CARD], OTP [OTP], A/C [BANK_ACCOUNT], [UPI]"
    assert result.total == 4 and result.counts["CREDIT_CARD"] == result.counts["OTP"] == 1


def test_context_examples_and_reports_exclude_card_and_otp_values():
    row = {
        "id": "MSG_904", "template_id": "card_code", "languages": ["en-Latn"],
        "text": "Card 4111 1111 1111 1111, OTP 083521",
        "entities": [
            {"type": "CREDIT_CARD", "start": 5, "end": 24},
            {"type": "OTP", "start": 30, "end": 36},
        ],
        "expected_redacted_text": "Card [CREDIT_CARD], OTP [OTP]",
    }
    check_record(row)
    examples, review = build_examples([row])
    assert not review and [item["label"] for item in examples] == ["OTP"]
    report = evaluate_policy([row], PolicyDetector())
    assert report["overall"]["exact_messages"] == 1
    assert report["overall"]["targets"] == 2
    serialized = json.dumps([examples, report])
    assert all(fragment not in serialized for fragment in ("4111", "1111", "083521"))
