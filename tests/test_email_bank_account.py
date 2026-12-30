"""Synthetic Step 18 examples kept separate from the held-out split."""

import json

import pytest

from app.detectors.context_rules import classify_message
from app.detectors.presidio import CustomPresidioDetector, PolicyDetector
from app.detectors.regex.bank_account import detect_bank_account
from app.detectors.regex.email import detect_email
from app.models.entity import Entity
from app.policy import PrivacyPolicy
from app.preprocessing.context import extract_contexts
from app.services.detector import detect_entities
from app.services.redactor import redact
from evaluation.__main__ import evaluate_policy
from tools.annotate import check_record
from tools.build_context_dataset import build_examples


@pytest.mark.parametrize("value", [
    "buyer@example.com", "a.b+Refund_3@shop-test.example.in", "o'neil@example.org",
    "９８７６５４３２１０＠ＤＥＭＯ．ＣＯＭ", "ravi.७@example.co.in",
])
def test_dotted_email_preserves_original_offsets(value):
    prefix = "🧾 इथे पाठवा <"
    text = prefix + value + ">।"
    assert detect_email(text) == [Entity("EMAIL", len(prefix), len(prefix + value))]
    assert redact(text).redacted_text == prefix + "[EMAIL]>।"


@pytest.mark.parametrize("prefix", ["Email ID:", "E-mail is", "ईमेल पता", "ইমেল", "ઈમેલ", "மின்னஞ்சல்"])
def test_spaced_email_requires_a_direct_label(prefix):
    address = "buyer.२ @ example.com"
    text = f"{prefix} {address}."
    assert redact(text).redacted_text == f"{prefix} [EMAIL]."
    assert detect_email(f"{prefix} pending. {address}") == []
    assert detect_email(f"{prefix}\n{address}") == []


@pytest.mark.parametrize("text", [
    "buyer@demo", "buyer@ybl", "Email user@unknown", "buyer@@example.com",
    ".buyer@example.com", "buyer..name@example.com", "buyer@example..com",
    "buyer@-example.com", "buyer@example-.com", "buyer@example.com_7",
    "buyer@example.c", "buyer@example.com@demo", "buyer\n@example.com",
    "a" * 65 + "@example.com", "buyer@" + "a" * 64 + ".com",
])
def test_reject_malformed_email_and_bare_handles(text):
    assert detect_email(text) == []


def test_email_upi_and_numeric_usernames_are_separate():
    text = "9876543210.shop@demo.com, 9876543210.shop@demo, ravi@unknown"
    result = redact(text)
    assert result.redacted_text == "[EMAIL], [UPI], ravi@unknown"
    assert result.total == 2 and result.counts["PHONE"] == 0


@pytest.mark.parametrize(("cue", "value"), [
    ("Bank account number is", "000123456"), ("A/C No.", "1234-5678-9012"),
    ("acct #", "123456789012345678"), ("Acc no:", "12345 67890"),
    ("mera khata number", "०१२३४५६७८९०१"), ("खाता संख्या", "१२३४ ५६७८ ९०१२"),
    ("माझा खाते क्रमांक", "९८७६५४३२१०"), ("হিসাব নম্বর", "১২৩৪৫৬৭৮৯০১২"),
    ("Khata sankhya", "0123 4567 8"),
    ("অ্যাকাউন্ট নম্বর", "০১২৩৪৫৬৭৮৯"), ("ખાતા નંબર", "૧૨૩૪૫૬૭૮૯૦૧૨"),
    ("கணக்கு எண்", "௦௧௨௩௪௫௬௭௮௯"), ("Ａ／Ｃ", "１２３４\u00a0５６７８‑９０１２"),
])
def test_label_and_normalized_digits_select_one_account(cue, value):
    prefix = f"🏦 {cue} "
    text = prefix + value + "।"
    assert detect_bank_account(text) == [Entity("BANK_ACCOUNT", len(prefix), len(prefix + value))]
    assert redact(text).redacted_text == prefix + "[BANK_ACCOUNT]।"
    (prediction,) = classify_message(text)
    assert prediction.predicted_label == "BANK_ACCOUNT"
    assert prediction.evidence[0].direction == "left"


@pytest.mark.parametrize("suffix", ["is my bank account number", "mera khata hai", "मेरा खाता है"])
def test_account_after_the_value(suffix):
    text = f"12345678901234 {suffix}"
    assert redact(text).redacted_text == f"[BANK_ACCOUNT] {suffix}"
    assert classify_message(text)[0].evidence[0].direction == "right"


@pytest.mark.parametrize("text", [
    "123456789012", "Refund 123456789012", "A/C 12345678", "A/C 1234567890123456789",
    "A/C 1234-5678-9012-3456-7890", "Account XXXX1234", "account pending 123456789012",
    "Account. 123456789012", "account\n123456789012", "myaccount 123456789012",
    "Account order no. 9876543210", "Account UTR 123456789012", "खाता बंद, फोन 9876543210",
    "A/C 1234567890@demo", "account 123456789012@example.com", "account +91 9876543210",
    "account 123456789012AB", "account ORD-123456789012",
])
def test_no_account_without_a_direct_cue_and_supported_format(text):
    assert detect_bank_account(text) == []


def test_right_cue_must_not_belong_to_the_next_value():
    text = "Call 9876543210 mera account number 123456789012"
    assert redact(text).redacted_text == "Call [PHONE] mera account number [BANK_ACCOUNT]"
    assert [p.predicted_label for p in classify_message(text)] == ["PHONE", "BANK_ACCOUNT"]


def test_a_period_can_start_the_next_sentence_or_continue_a_username():
    text = "Account 123456789012.Check account 123456789012.shop@demo"
    assert redact(text).redacted_text == "Account [BANK_ACCOUNT].Check account [UPI]"
    assert detect_bank_account(text) == [Entity("BANK_ACCOUNT", 8, 20)]


def test_country_prefix_is_not_an_account_even_after_a_cue():
    text = "Account +91 9876543210"
    assert classify_message(text)[0].predicted_label != "BANK_ACCOUNT"
    assert redact(text).redacted_text == "Account [PHONE]"


@pytest.mark.parametrize("profile", ["payments", "strict"])
def test_mixed_message_and_priority_in_both_paths(profile):
    policy = PrivacyPolicy.from_profile(profile)
    text = "Order 9876543210, UTR 123456789012, a/c 234567890124, account 8765432109, user@example.com"
    spans = detect_entities(text, policy=policy)
    assert CustomPresidioDetector(policy=policy)(text) == spans
    assert [e.type for e in spans] == ["PHONE", "BANK_ACCOUNT", "BANK_ACCOUNT", "EMAIL"]
    result = redact(text, policy=policy)
    prefix = "Order [ORDER_ID], UTR [TRANSACTION_ID]" if profile == "strict" else "Order 9876543210, UTR 123456789012"
    assert result.redacted_text == prefix + ", a/c [BANK_ACCOUNT], account [BANK_ACCOUNT], [EMAIL]"
    assert result.counts["EMAIL"] == 1 and result.counts["BANK_ACCOUNT"] == 2
    assert result.counts["AADHAAR"] == result.counts["PHONE"] == 0


def test_context_export_and_policy_report_exclude_sensitive_text():
    row = {
        "id": "MSG_902", "template_id": "refund_contact", "languages": ["en-Latn"],
        "text": "Email buyer @ example.com, account 1234-5678-9012",
        "entities": [
            {"type": "EMAIL", "start": 6, "end": 25},
            {"type": "BANK_ACCOUNT", "start": 35, "end": 49},
        ],
        "expected_redacted_text": "Email [EMAIL], account [BANK_ACCOUNT]",
    }
    check_record(row)
    examples, review = build_examples([row])
    assert not review and examples[0]["label"] == "BANK_ACCOUNT"
    assert extract_contexts(row["text"])[0].marked_text == "Email [ADDRESS], account [TARGET]"
    report = evaluate_policy([row], PolicyDetector())
    assert report["overall"]["exact_messages"] == 1
    assert report["overall"]["targets"] == 2
    for value in ("buyer", "example.com", "1234", "9012"):
        assert value not in json.dumps([examples, report])
