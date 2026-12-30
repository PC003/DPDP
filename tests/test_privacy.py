import json
import sys
from dataclasses import asdict

import pytest

from app.detectors.presidio import ContextualDetector, PolicyDetector
from app.models.entity import Entity
from app.services.privacy import PrivacyPolicy, Scores, decide_masks
from app.services.redactor import redact_entities
from evaluation import __main__ as cli
from evaluation.evaluator import evaluate


@pytest.fixture(scope="module")
def detector():
    return PolicyDetector()


@pytest.mark.parametrize("bad", [-1, 101, True, 0.8, None])
def test_thresholds_are_bounded_integer_points(bad):
    with pytest.raises(ValueError):
        PrivacyPolicy(min_reference=bad)
    with pytest.raises(ValueError):
        PrivacyPolicy(min_lead=bad)


@pytest.mark.parametrize(
    "text, scores, reason",
    [
        ("Check 9876543210", Scores(40, 0, 0), "no_cue"),
        ("Call 9876543210", Scores(75, 0, 0), "phone_cue"),
        ("Call 9876543210 par call karo", Scores(75, 0, 0), "phone_cue"),
        ("९८७६५४३२१० पर दो बार फ़ोन किया।", Scores(60, 0, 0), "phone_cue"),
        ("Call (+91) 98765-43210", Scores(95, 0, 0), "formatted_phone"),
        ("Order is 9876543210", Scores(40, 70, 0), "weak_reference"),
        ("Order 9876543210 par call karo", Scores(70, 80, 0), "conflict"),
        ("Order 9876543210 is the UTR", Scores(40, 80, 95), "conflict"),
    ],
)
def test_phone_scores_and_fallback_reasons(detector, text, scores, reason):
    (d,) = detector.decisions(text)
    assert d.scores == scores
    assert (d.action, d.reason) == ("REDACT", reason)


@pytest.mark.parametrize(
    "text, scores",
    [
        ("ऑर्डर ९८७६५४३२१०", Scores(40, 80, 0)),
        ("ஆர்டர் எண் ௯௮௭௬௫௪௩௨௧௦", Scores(40, 95, 0)),
        ("Order ID is 9876543210", Scores(40, 85, 0)),
        ("UTR 9876543210", Scores(40, 0, 95)),
        ("9876543210 is my transaction id", Scores(40, 0, 95)),
    ],
)
def test_references_can_be_preserved(detector, text, scores):
    (d,) = detector.decisions(text)
    assert d.scores == scores
    assert (d.action, d.reason) == ("PRESERVE", "strong_reference")
    assert detector(text) == []


def test_both_thresholds_are_inclusive_and_independent():
    text = "Order 9876543210"
    assert PolicyDetector(PrivacyPolicy(80, 40))(text) == []
    assert PolicyDetector(PrivacyPolicy(81, 40)).decisions(text)[0].reason == "weak_reference"
    assert PolicyDetector(PrivacyPolicy(80, 41)).decisions(text)[0].reason == "small_lead"


def test_low_thresholds_cannot_bypass_hard_rules():
    detect = PolicyDetector(PrivacyPolicy(0, 0))
    text = "Order 9876543210@demo, order ＋９１ ９８７６５‑４３２１０, check 8765432109, call order 7654321098"
    assert [d.reason for d in detect.decisions(text)] == [
        "upi", "formatted_phone", "no_cue", "conflict"
    ]
    result = redact_entities(text, detect(text))
    assert result.total == 4 and result.counts["PHONE"] == 3 and result.counts["UPI"] == 1


def test_mismatched_positions_never_remove_a_mask():
    text = "Order 123456789012"
    (d,) = decide_masks(text, [Entity("PHONE", 6, 16)], PrivacyPolicy())
    assert (d.action, d.reason) == ("REDACT", "missing_context")


@pytest.mark.parametrize("neighbor", [
    "call (+91) 98765-43210", "call ৯৮৭৬৫৪৩২১০", "check 9876543210", "pay ９８７６５４３２１０＠demo",
])
@pytest.mark.parametrize("reverse", [True, False])
def test_repeated_sensitive_value_is_masked_in_either_order(detector, neighbor, reverse):
    parts = ["Order ९८७६५४३२१०", neighbor]
    text = ", ".join(reversed(parts) if reverse else parts)
    decisions = detector.decisions(text)
    assert all(d.action == "REDACT" for d in decisions)
    assert sum(d.reason == "repeated_sensitive_value" for d in decisions) == 1
    assert "९८७६५४३२१०" not in redact_entities(text, detector(text)).redacted_text
    assert "९८७६५४३२१०" not in json.dumps([asdict(d) for d in decisions], ensure_ascii=False)


def test_no_cross_request_state_or_unrelated_suppression(detector):
    detector("Call 9876543210")
    text = "Order 9876543210, call 8765432109, pay test@demo"
    result = redact_entities(text, detector(text))
    assert result.redacted_text == "Order 9876543210, call [PHONE], pay [UPI]"
    assert detector("No numbers") == []


def test_policy_report_and_copy_metric(tmp_path, monkeypatch):
    row = {
        "id": "MSG_123", "template_id": "collision", "languages": ["en-Latn"],
        "text": "Order 9876543210, call ९८७६५४३२१०",
        "entities": [
            {"type": "ORDER_ID", "start": 6, "end": 16},
            {"type": "PHONE", "start": 23, "end": 33},
        ],
        "expected_redacted_text": "Order 9876543210, call [PHONE]",
    }
    baseline = evaluate([row], ContextualDetector())["overall"]
    assert baseline["visible_phone_copies"] == 1 and baseline["exposed_targets"] == 0
    monkeypatch.setattr(cli, "load_datasets", lambda: {"development": [row]})
    monkeypatch.setattr(sys, "argv", [
        "evaluation", "--detector", "policy", "--min-lead", "40", "--output-dir", str(tmp_path)
    ])
    cli.main()
    report = json.loads((tmp_path / "policy-development.json").read_text())
    assert report["policy"]["thresholds"] == {"min_reference": 80, "min_lead": 40}
    assert report["overall"]["phone_copies"] == 1
    assert report["overall"]["visible_phone_copies"] == 0
    assert report["overall"]["masked_orders"] == 1
    assert report["overall"]["exposed_targets"] == 0
    for path in tmp_path.iterdir():
        content = path.read_text()
        assert "repeated_sensitive_value" in content
        assert "9876543210" not in content and "९८७६५४३२१०" not in content
