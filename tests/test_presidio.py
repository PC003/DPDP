import json
import sys

import pytest

from app.detectors.presidio import CustomPresidioDetector, PresidioDetector
from app.models.entity import Entity
from app.services.redactor import redact_entities
from evaluation import __main__ as cli


@pytest.fixture(scope="module")
def detect():
    return PresidioDetector()


@pytest.fixture(scope="module")
def custom():
    return CustomPresidioDetector()


def test_original_offsets_across_scripts_and_multiple_matches(detect):
    text = "📱 +91 98765 43210, फिर ९८७६५४३२१०"
    spans = detect(text)
    assert spans == [Entity("PHONE", 2, 17), Entity("PHONE", 23, 33)]
    assert redact_entities(text, spans).redacted_text == "📱 [PHONE], फिर [PHONE]"


def test_phone_recognizer_does_not_relabel_emails_or_upi(detect):
    assert detect("buyer@example.com or rani@demo") == []


def test_custom_recognizers_are_independently_selectable(custom, detect):
    assert set(detect.analyzer.get_supported_entities()) == {"PHONE_NUMBER"}
    assert set(custom.analyzer.get_supported_entities()) == {
        "PHONE_NUMBER", "UPI_ID", "IN_AADHAAR", "IN_PAN", "IN_GSTIN", "IN_IFSC",
        "EMAIL_ADDRESS", "IN_BANK_ACCOUNT", "IN_PASSPORT", "IN_VOTER", "CREDIT_CARD", "OTP",
    }
    text = "📱 कॉल ＋९१ ९८७६५‑४३२१०, UPI ｒａｖｉ．７＠ＤＥＭＯ।"
    for label, expected in [
        ("PHONE_NUMBER", "＋९१ ९८७६५‑४३२१०"),
        ("UPI_ID", "ｒａｖｉ．７＠ＤＥＭＯ"),
    ]:
        matches = custom.analyzer.analyze(text=text, language="en", entities=[label])
        assert [(m.entity_type, text[m.start:m.end]) for m in matches] == [(label, expected)]
    spans = custom(text)
    assert spans == [Entity("PHONE", 6, 21), Entity("UPI", 27, 38)]
    result = redact_entities(text, spans)
    assert result.redacted_text == "📱 कॉल [PHONE], UPI [UPI]।"
    assert result.total == 2 and result.counts["PHONE"] == result.counts["UPI"] == 1


@pytest.mark.parametrize("digits", ["९८७६५४३२१०", "৯৮৭৬৫৪৩২১০", "૯૮૭૬૫૪૩૨૧૦", "９８７６５４３２１０"])
def test_numeric_upi_and_phone_in_different_scripts(custom, digits):
    text = f"{digits}＠demo, call {digits}"
    assert custom(text) == [Entity("UPI", 0, 15), Entity("PHONE", 22, 32)]


@pytest.mark.parametrize("address", ["९८७६५४३२१०.shop＠demo", "+91 9876543210.shop@demo"])
def test_custom_merges_nested_and_partial_overlaps(custom, address):
    text = f"{address}, 9876543210"
    assert redact_entities(text, custom(text)).redacted_text == "[UPI], [PHONE]"


def test_custom_handles_are_local_and_do_not_change_email_detection(custom):
    text = "seller@DEMO, seller@Trial, seller@demo.com, buyer@example.com"
    restricted = CustomPresidioDetector(allowed_handles={"TRIAL"})
    emails = [Entity("EMAIL", 27, 42), Entity("EMAIL", 44, 61)]
    assert restricted(text) == [Entity("UPI", 13, 25), *emails]
    assert custom(text) == [Entity("UPI", 0, 11), *emails]
    assert CustomPresidioDetector(allowed_handles=set())(text) == emails


@pytest.mark.parametrize("text", ["", "UTR ०८४१९५३७०६२१", "ORD9876543210", "उदा. buyer@@demo"])
def test_custom_rejects_invalid_candidates(custom, text):
    assert custom(text) == []


def test_compare_same_messages_and_count_partial_mask_as_exposure(tmp_path, monkeypatch):
    row = {
        "id": "MSG_001", "template_id": "numeric_upi", "languages": ["en-Latn"],
        "text": "refund 9876543210@demo",
        "entities": [{"type": "UPI", "start": 7, "end": 22}],
        "expected_redacted_text": "refund [UPI]",
    }
    monkeypatch.setattr(cli, "load_datasets", lambda: {"development": [row]})
    monkeypatch.setattr(sys, "argv", ["evaluation", "--detector", "all", "--output-dir", str(tmp_path)])
    cli.main()

    results = json.loads((tmp_path / "comparison-development.json").read_text())["detectors"]
    assert results["Regex V1"]["overall"]["exact_messages"] == 1
    assert results["Presidio Custom"]["overall"] == results["Regex V1"]["overall"]
    assert results["Presidio"]["extra_phone_ids"] == ["MSG_001"]
    scores = results["Presidio"]["overall"]
    assert scores["entities"]["PHONE"]["fp"] == 1
    assert scores["entities"]["UPI"]["fn"] == 1
    assert scores["entities"]["UPI"]["precision"] is None
    assert scores["exposed_targets"] == 1
    assert scores["exposed_characters"] == len("@demo")
    html = (tmp_path / "comparison-development.html").read_text()
    for report in results.values():
        assert report["details"] in html
        assert (tmp_path / report["details"]).is_file()
    for path in tmp_path.iterdir():
        assert "9876543210" not in path.read_text()
