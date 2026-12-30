"""Step 17 synthetic checks. Keep benchmark data independent of these cases."""

import pytest

from app.detectors.presidio import CustomPresidioDetector, PolicyDetector
from app.detectors.regex.gstin import detect_gstin, has_valid_gstin_checksum
from app.detectors.regex.ifsc import detect_ifsc
from app.detectors.regex.pan import detect_pan
from app.models.entity import Entity
from app.policy import PrivacyPolicy
from app.services.detector import detect_entities
from app.services.redactor import redact
from evaluation.__main__ import evaluate_policy


@pytest.mark.parametrize("value", [
    "27ABCPX1234D1ZW", "38abcpx1234dazk", "01ABCPX1234D9Z2", "97ABCCX1234DZZI",
    "२७ＡＢＣＰＸ१२३४Ｄ१Ｚｗ", "১৯ABCPX১২৩৪D১ZT",
])
def test_gstin_has_one_original_span_and_no_nested_pan(value):
    prefix = "🧾 मेरा GSTIN "
    text = prefix + value + "।"
    assert has_valid_gstin_checksum(value)
    assert detect_gstin(text) == [Entity("GSTIN", len(prefix), len(prefix) + 15)]
    assert detect_pan(text) == []
    assert redact(text).redacted_text == prefix + "[GSTIN]।"


def test_wrong_check_character_does_not_expose_pan():
    value = "27ABCPX1234D1ZX"
    assert not has_valid_gstin_checksum(value)
    assert redact(value).redacted_text == "[GSTIN]"
    assert not has_valid_gstin_checksum("GSTIN 27ABCPX1234D1ZW")


@pytest.mark.parametrize("text", [
    "00ABCPX1234D1ZW", "39ABCPX1234D1ZW", "27ABCDE1234D1ZW", "27ABCPX0000D1ZW",
    "27ABCPX1234D0ZW", "27ABCPX1234D1YW", "27ABCPX1234D1Z", "27ABCPX1234D1ZW2",
    "X27ABCPX1234D1ZW", "27ABCPX1234D1ZW@demo", "27ABCPX1234D1ZW@example.com",
])
def test_reject_malformed_or_embedded_gstin(text):
    assert detect_gstin(text) == []
    assert not has_valid_gstin_checksum(text)


@pytest.mark.parametrize("value", [
    "DEMO0123456", "demo0ab1234", "ＤＥＭＯ０ＡＢ१२३४", "DEMO০১২৩৪৫৬", "Demo૦ABCDYZ",
])
def test_ifsc_preserves_original_case_and_script_by_default(value):
    prefix = "🏦 माझा IFSC ("
    text = prefix + value + ")"
    assert detect_ifsc(text) == [Entity("IFSC", len(prefix), len(prefix) + 11)]
    assert redact(text).redacted_text == text
    assert redact(text, policy=PrivacyPolicy.from_profile("strict")).redacted_text == prefix + "[IFSC])"


@pytest.mark.parametrize("text", [
    "DEMOО123456", "DEMOO123456", "DEM10123456", "DEMO1123456", "DEMO012345",
    "DEMO01234567", "XDEMO0123456", "DEMO012-456", "DEMO0123456@example.com",
    "Order ORD-784239", "UTR 123456789012",
])
def test_reject_non_ifsc_tokens(text):
    assert detect_ifsc(text) == []


@pytest.mark.parametrize("profile", ["payments", "strict"])
def test_registry_presidio_and_policy_agree(profile):
    policy = PrivacyPolicy.from_profile(profile)
    text = "२७ABCPX१२३४D१ZW, DEMO০AB১২৩৪, ABCPX1234D, 27ABCPX1234D1ZW"
    spans = detect_entities(text, policy=policy)
    assert [e.type for e in spans] == ["GSTIN", "IFSC", "PAN", "GSTIN"]
    assert CustomPresidioDetector(policy=policy)(text) == spans
    decisions = PolicyDetector(policy).decisions(text)
    assert [d.entity for d in decisions] == spans
    result = redact(text, policy=policy)
    assert result.counts["GSTIN"] == 2 and result.counts["PAN"] == 1
    if profile == "payments":
        assert decisions[1].action == "PRESERVE"
        assert result.redacted_text == "[GSTIN], DEMO০AB১২৩৪, [PAN], [GSTIN]"
        assert "IFSC" not in result.counts
    else:
        assert decisions[1].action == "REDACT"
        assert result.redacted_text == "[GSTIN], [IFSC], [PAN], [GSTIN]"
        assert result.counts["IFSC"] == 1


def test_custom_actions_and_upi_priority():
    policy = PrivacyPolicy(actions={"GSTIN": "PRESERVE", "IFSC": "REDACT"})
    text = "27ABCPX1234D1ZW, DEMO0123456, DEMO0123456.shop@demo, 27ABCPX1234D1ZW@demo"
    assert redact(text, policy=policy).redacted_text == "27ABCPX1234D1ZW, [IFSC], [UPI], [UPI]"


def test_benchmark_counts_only_required_masks():
    row = {
        "id": "MSG_901", "template_id": "business", "languages": ["en-Latn"],
        "text": "27ABCPX1234D1ZW DEMO0123456",
        "entities": [
            {"type": "GSTIN", "start": 0, "end": 15},
            {"type": "IFSC", "start": 16, "end": 27},
        ],
        "expected_redacted_text": "[GSTIN] DEMO0123456",
    }
    payments = evaluate_policy([row], PolicyDetector())["overall"]
    strict = evaluate_policy([row], PolicyDetector(PrivacyPolicy.from_profile("strict")))["overall"]
    assert payments["exact_messages"] == strict["exact_messages"] == 1
    assert payments["targets"] == 1 and strict["targets"] == 2
    assert "IFSC" not in payments["entities"]
    assert payments["entities"]["GSTIN"]["tp"] == strict["entities"]["IFSC"]["tp"] == 1
