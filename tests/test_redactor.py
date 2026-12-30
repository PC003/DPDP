import json
from pathlib import Path

import pytest

from app.models.entity import Entity
from app.policy import DEFAULT_POLICY
from app.services.redactor import redact, redact_entities


def expected_counts(**counts):
    masked_labels = [
        spec.label for spec in DEFAULT_POLICY.registry.detectors
        if DEFAULT_POLICY.action_for(spec.label) == "REDACT"
    ]
    return dict.fromkeys(masked_labels, 0) | counts


def test_mixed_script_message_preserves_original_spacing_amount_and_punctuation():
    text = "📱 माझे ₹५००  अडकले.\nＵＰＩ ｒａｖｉ．７＠ＤＥＭＯ, फोन (+९१) ९८७६५‑४३२१०।"
    result = redact(text)
    assert result.redacted_text == "📱 माझे ₹५००  अडकले.\nＵＰＩ [UPI], फोन [PHONE]।"
    assert result.counts == expected_counts(PHONE=1, UPI=1)
    assert result.total == 2


def test_overlap_is_counted_once_and_repeated_values_are_counted_per_occurrence():
    text = "+91 9876543210.shop@demo, call 9876543210 or 9876543210"
    result = redact(text)
    assert result.redacted_text == "[UPI], call [PHONE] or [PHONE]"
    assert result.counts == expected_counts(PHONE=2, UPI=1)
    assert result.total == 3


@pytest.mark.parametrize("text", ["", "₹२०० pending", "[PHONE] and [UPI]", "buyer@unknown"])
def test_no_detections_preserve_text_and_count_zero(text):
    result = redact(text)
    assert result.redacted_text == text
    assert result.counts == expected_counts(PHONE=0, UPI=0)
    assert result.total == 0


def test_custom_handle_policy_is_forwarded():
    result = redact("a@trial and b@demo", allowed_handles={"trial"})
    assert result.redacted_text == "[UPI] and b@demo"
    assert result.counts == expected_counts(PHONE=0, UPI=1)


def test_same_digits_in_two_roles_are_replaced_only_at_the_labeled_position():
    text = "Order 9876543210, call 9876543210"
    entities = [Entity("ORDER_ID", 6, 16), Entity("PHONE", 23, 33)]
    result = redact_entities(text, entities)
    assert result.redacted_text == "Order 9876543210, call [PHONE]"
    assert result.counts == expected_counts(PHONE=1, UPI=0)


def test_adjacent_spans_cover_both_ends():
    text = "9876543210a@demo"
    result = redact_entities(text, [Entity("PHONE", 0, 10), Entity("UPI", 10, 16)])
    assert result.redacted_text == "[PHONE][UPI]"


@pytest.mark.parametrize(
    "entities",
    [
        [Entity("PHONE", -1, 3)],
        [Entity("UPI", 1, 1)],
        [Entity("PHONE", 0, 7)],
        [Entity("PHONE", 0, 2.5)],
        [Entity("PHONE", 0, 4), Entity("UPI", 3, 6)],
        [Entity("UPI", 4, 6), Entity("PHONE", 0, 2)],
        [Entity("UNKNOWN", 0, 2)],
    ],
)
def test_invalid_annotations_raise_instead_of_producing_partial_output(entities):
    with pytest.raises(ValueError):
        redact_entities("abcdef", entities)


def test_reference_annotations_reproduce_expected_messages():
    path = Path(__file__).resolve().parents[1] / "datasets" / "development.jsonl"
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        entities = [Entity(**item) for item in row["entities"]]
        result = redact_entities(row["text"], entities)
        assert result.redacted_text == row["expected_redacted_text"], row["id"]
        for label in expected_counts():
            assert result.counts[label] == sum(e.type == label for e in entities), row["id"]
