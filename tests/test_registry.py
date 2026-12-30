import json

import pytest
from jsonschema import Draft202012Validator

from app.detectors.presidio import CustomPresidioDetector, PolicyDetector
from app.models.entity import Entity
from app.policy import DEFAULT_POLICY, PrivacyPolicy
from app.registry import REGISTRY, EntityRegistry, EntitySpec
from app.services.detector import detect_entities, resolve_overlaps
from app.services.redactor import redact, redact_entities
from evaluation.__main__ import evaluate_policy
from evaluation.evaluator import evaluate
from tools.annotate import annotation_config, check_record
from tools.sync_schemas import CONTEXT, MESSAGE, dataset_schema


def test_single_registration_reaches_detection_schema_redaction_presidio_and_metrics():
    def find_ticket(normalized):
        start = normalized.find("T-23")
        return [] if start < 0 else [Entity("TICKET", start, start + 4)]

    registry = REGISTRY.register(EntitySpec("TICKET", 25, find_ticket))
    policy = PrivacyPolicy(registry=registry)
    text = "📦 T-२३"
    row = {
        "id": "MSG_555", "template_id": "ticket", "languages": ["hi-Deva"], "text": text,
        "entities": [{"type": "TICKET", "start": 2, "end": 6}],
        "expected_redacted_text": "📦 [TICKET]",
    }
    Draft202012Validator(dataset_schema(MESSAGE, registry)).validate(row)
    assert "TICKET" not in REGISTRY
    assert detect_entities(text, policy=policy) == [Entity("TICKET", 2, 6)]
    assert redact(text, policy=policy).redacted_text == row["expected_redacted_text"]
    assert redact(text).redacted_text == text
    custom = CustomPresidioDetector(policy=policy)
    assert custom(text) == [Entity("TICKET", 2, 6)]
    scores = evaluate([row], custom, policy=policy)["overall"]
    assert scores["entities"]["TICKET"]["f1"] == 1


def test_manual_labels_can_gain_a_finder_without_redefining_metadata():
    manual = REGISTRY.register(EntitySpec("TICKET", 5))
    registry = manual.with_detector("TICKET", lambda text: [Entity("TICKET", 0, len(text))])
    assert redact("123456", policy=PrivacyPolicy(registry=registry)).redacted_text == "[TICKET]"
    assert manual["TICKET"].finder is None
    with pytest.raises(ValueError, match="Invalid span"):
        manual.with_detector("TICKET", lambda _: [Entity("PAN", 0, 1)])["TICKET"].find("x")


def test_catalog_schema_and_editor_stay_in_sync():
    for path in (MESSAGE, CONTEXT):
        assert dataset_schema(path) == json.loads(path.read_text(encoding="utf-8"))
    config = annotation_config()
    assert config["labels"] == list(REGISTRY)
    assert config["masks"] == DEFAULT_POLICY.masks
    assert config["manual"] == []
    assert config["masks"]["CREDIT_CARD"] == "[CREDIT_CARD]"
    assert config["masks"]["OTP"] == "[OTP]"
    assert {s.label for s in REGISTRY.detectors}.isdisjoint(config["manual"])
    assert config["masks"]["EMAIL"] == "[EMAIL]"
    assert config["masks"]["BANK_ACCOUNT"] == "[BANK_ACCOUNT]"
    assert config["masks"]["PASSPORT"] == "[PASSPORT]"
    assert config["masks"]["VOTER_ID"] == "[VOTER_ID]"
    assert config["masks"]["GSTIN"] == "[GSTIN]" and "IFSC" not in config["masks"]
    assert set(REGISTRY.context_labels) == {"PHONE", "ORDER_ID", "TRANSACTION_ID", "BANK_ACCOUNT", "OTP"}


def test_manual_annotations_are_scored_even_when_the_otp_cue_is_missing():
    row = {
        "id": "MSG_555", "template_id": "manual", "languages": ["en-Latn"],
        "text": "1234", "entities": [{"type": "OTP", "start": 0, "end": 4}],
        "expected_redacted_text": "[OTP]",
    }
    check_record(row)
    assert evaluate([row], detect_entities)["overall"]["entities"]["OTP"]["fn"] == 1
    with pytest.raises(ValueError):
        check_record(dict(row, expected_redacted_text="1234"))


@pytest.mark.parametrize("spec", [
    EntitySpec("PHONE", 2), EntitySpec("BAD NAME", 2), EntitySpec("BAD", -1),
    EntitySpec("BAD", 1, presidio_name="UPI_ID"), EntitySpec("BAD", 1, default_action="IGNORE"),
])
def test_invalid_registrations_fail(spec):
    with pytest.raises(ValueError):
        REGISTRY.register(spec)


def test_preserved_label_cannot_hide_lower_priority_sensitive_match():
    spans = [Entity("IFSC", 0, 12), Entity("PHONE", 1, 11)]
    assert resolve_overlaps(spans) == [Entity("PHONE", 0, 12)]
    assert resolve_overlaps(reversed(spans)) == [Entity("PHONE", 0, 12)]
    assert resolve_overlaps(spans, policy=PrivacyPolicy.from_profile("strict")) == [spans[0]]
    with pytest.raises(ValueError):
        CustomPresidioDetector(policy=PrivacyPolicy(registry=EntityRegistry()))


@pytest.mark.parametrize("actions", [
    {"UPI": "PRESERVE"}, {"PHONE": "PRESERVE"}, {"AADHAAR": "PRESERVE"}, {"PAN": "PRESERVE"},
    {"EMAIL": "PRESERVE"}, {"BANK_ACCOUNT": "PRESERVE"},
    {"PASSPORT": "PRESERVE"}, {"VOTER_ID": "PRESERVE"},
    {"CREDIT_CARD": "PRESERVE"}, {"OTP": "PRESERVE"},
    {"XYZ": "REDACT"}, {"IFSC": "MAYBE"}, [],
])
def test_invalid_or_unsafe_policy_fails(actions):
    with pytest.raises(ValueError):
        PrivacyPolicy(actions=actions)


def test_profile_loading_and_override_isolation(tmp_path):
    path = tmp_path / "example.json"
    path.write_text('{"demo":{"min_lead":44,"actions":{"GSTIN":"PRESERVE"}},"bad":{"typo":1}}')
    custom = PrivacyPolicy.from_profile("demo", path=path)
    assert custom.min_lead == 44
    assert custom.action_for("GSTIN") == "PRESERVE"
    assert DEFAULT_POLICY.action_for("GSTIN") == "REDACT"
    with pytest.raises(TypeError):
        custom.actions["GSTIN"] = "REDACT"
    for missing in ("bad", "absent", "../demo"):
        with pytest.raises(ValueError):
            PrivacyPolicy.from_profile(missing, path=path)


def test_profiles_change_reference_masks_without_changing_labels():
    text = "Order 9876543210, UTR 123456789012"
    strict = PrivacyPolicy.from_profile("strict")
    payments = PrivacyPolicy.from_profile("payments")
    assert redact(text, policy=payments).redacted_text == text
    assert redact(text, policy=strict).redacted_text == "Order [ORDER_ID], UTR [TRANSACTION_ID]"
    labels = [Entity("IFSC", 0, 4)]
    assert redact_entities("demo", labels, policy=strict).redacted_text == "[IFSC]"
    assert redact_entities("demo", labels, policy=payments).redacted_text == "demo"
    row = {
        "id": "MSG_222", "template_id": "refs", "languages": ["en-Latn"], "text": text,
        "entities": [{"type": "ORDER_ID", "start": 6, "end": 16},
                     {"type": "TRANSACTION_ID", "start": 22, "end": 34}],
        "expected_redacted_text": text,
    }
    scores = evaluate_policy([row], PolicyDetector(strict))["overall"]
    assert scores["exact_messages"] == 1 and scores["targets"] == 2
    assert scores["masked_order_rate"] == 1 and scores["order_id_error_rate"] == 0
    assert row["expected_redacted_text"] == text
