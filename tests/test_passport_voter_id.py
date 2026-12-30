"""Synthetic document numbers for the Step 19 rules and their integrations."""

import json

import pytest

from app.detectors.presidio import CustomPresidioDetector, PolicyDetector
from app.detectors.regex.passport import detect_passport
from app.detectors.regex.voter_id import detect_voter_id
from app.models.entity import Entity
from app.policy import PrivacyPolicy
from app.services.detector import detect_entities
from app.services.redactor import redact
from evaluation.__main__ import evaluate_policy
from tools.annotate import check_record


@pytest.mark.parametrize(("cue", "value"), [
    ("", "P0123456"), ("", "ab123450"), ("", "Ｐ１２３４５６７"),
    ("Passport No.", "p12 34567"), ("e-passport:", "ＡＢ‑१२३४५६"),
    ("पासपोर्ट नंबर", "A\u00a0१२३४५६७"), ("पारपत्र क्रमांक", "q-१२३४५६७"),
    ("পাসপোর্ট নম্বর", "AB ১২৩৪৫৬"), ("પાસપોર્ટ નંબર", "P-૧૨૩૪૫૬૭"),
    ("கடவுச்சீட்டு எண்", "A ௧௨௩௪௫௬௭"),
])
def test_passport_formats_keep_original_positions(cue, value):
    prefix = f"🛂 {cue} "
    text = prefix + value + "।"
    assert detect_passport(text) == [Entity("PASSPORT", len(prefix), len(prefix + value))]
    assert detect_voter_id(text) == []
    assert redact(text).redacted_text == prefix + "[PASSPORT]।"


@pytest.mark.parametrize(("cue", "value"), [
    ("", "ABC0123456"), ("", "abc1234567"), ("", "ＸＹＺ１２３４５６７"),
    ("EPIC No.", "ABC 1234567"), ("Voter ID:", "ABC-123-4567"),
    ("वोटर आईडी", "ABC‑१२३४५६७"), ("मतदाता पहचान पत्र", "ABC १२३४५६७"),
    ("मतदार ओळखपत्र", "ＡＢＣ-१२३४५६७"), ("ভোটার আইডি", "abc ১২৩৪৫৬৭"),
    ("મતદાર ઓળખપત્ર", "ABC-૧૨૩૪૫૬૭"), ("வாக்காளர் அடையாள அட்டை", "ABC ௧௨௩௪௫௬௭"),
])
def test_epic_formats_keep_original_positions(cue, value):
    prefix = f"🗳️ {cue} "
    text = prefix + value + "."
    assert detect_voter_id(text) == [Entity("VOTER_ID", len(prefix), len(prefix + value))]
    assert detect_passport(text) == []
    assert redact(text).redacted_text == prefix + "[VOTER_ID]."


@pytest.mark.parametrize("text", [
    "A123456", "A12345678", "AB1234567", "ABC123456", "ABC12345678", "ABCD1234567",
    "ABC1234567X", "P1234567_1", "XABC1234567", "K1234567", "1234567",
    "Order ORD-1234567", "ORD1234567", "TXN1234567", "UTR1234567", "REF1234567",
    "ID123456", "ID 123456", "Passport No 123456", "ORD-P1234567", "ORD-ABC1234567",
    "UTR 1234567", "OTP 1234567", "A 1234567", "ABC 1234567",
    "Passport pending. A-1234567", "Voter ID\nABC-1234567", "Passport ABC-1234567",
    "abc1234567@demo", "P1234567@example.com", "name@AB123456",
])
def test_reject_malformed_reference_and_address_tokens(text):
    assert detect_passport(text) == detect_voter_id(text) == []


def test_only_the_occurrence_with_a_document_cue_overrides_a_reference_prefix():
    text = "ORD1234567, EPIC ORD1234567, ORD1234567, Passport ID123456"
    assert redact(text).redacted_text == "ORD1234567, EPIC [VOTER_ID], ORD1234567, Passport [PASSPORT]"


@pytest.mark.parametrize("profile", ["payments", "strict"])
def test_registry_presidio_and_both_policies(profile):
    policy = PrivacyPolicy.from_profile(profile)
    text = "P1234567, ABC१२३४५६७, AB123456, P1234567.shop@demo, ABC1234567.name@example.com"
    spans = detect_entities(text, policy=policy)
    assert [e.type for e in spans] == ["PASSPORT", "VOTER_ID", "PASSPORT", "UPI", "EMAIL"]
    assert CustomPresidioDetector(policy=policy)(text) == PolicyDetector(policy)(text) == spans
    result = redact(text, policy=policy)
    assert result.redacted_text == "[PASSPORT], [VOTER_ID], [PASSPORT], [UPI], [EMAIL]"
    assert result.counts["PASSPORT"] == 2 and result.counts["VOTER_ID"] == 1
    assert result.total == 5


def test_evaluation_masks_documents_without_exposing_values_or_masking_an_order():
    row = {
        "id": "MSG_903", "template_id": "documents", "languages": ["en-Latn"],
        "text": "P1234567 ABC7654321 Order ORD-1234567",
        "entities": [
            {"type": "PASSPORT", "start": 0, "end": 8},
            {"type": "VOTER_ID", "start": 9, "end": 19},
            {"type": "ORDER_ID", "start": 26, "end": 37},
        ],
        "expected_redacted_text": "[PASSPORT] [VOTER_ID] Order ORD-1234567",
    }
    check_record(row)
    report = evaluate_policy([row], PolicyDetector())
    scores = report["overall"]
    assert scores["exact_messages"] == 1 and scores["masked_orders"] == 0
    assert scores["entities"]["PASSPORT"]["tp"] == scores["entities"]["VOTER_ID"]["tp"] == 1
    assert all(value not in json.dumps(report) for value in ("P1234567", "ABC7654321"))
