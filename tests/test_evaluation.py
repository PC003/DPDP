import json

import pytest

from app.models.entity import Entity
from app.services.detector import detect_entities
from evaluation.evaluator import evaluate
from evaluation.report import render_html


def phone_row():
    return {
        "id": "MSG_001",
        "template_id": "call",
        "languages": ["hi-Latn", "en-Latn"],
        "text": "📱 ९८७६५४३२१० pe call karo",
        "entities": [{"type": "PHONE", "start": 2, "end": 12}],
        "expected_redacted_text": "📱 [PHONE] pe call karo",
    }


def test_unicode_end_to_end_and_code_mixed_grouping():
    first = phone_row()
    second = dict(first, id="MSG_002", languages=["en-Latn", "hi-Latn"])
    report = evaluate([first, second], detect_entities)
    assert report["overall"]["exact_messages"] == 2
    assert report["overall"]["micro"]["f1"] == 1
    assert report["languages"] == {"en-Latn + hi-Latn": report["overall"]}
    assert report["errors"] == []
    assert report["multilingual_families"] == {}


@pytest.mark.parametrize(
    "prediction, exposed, excess",
    [
        ([], 10, 0),
        ([Entity("PHONE", 2, 10)], 2, 0),
        ([Entity("PHONE", 2, 14)], 0, 2),
        ([Entity("UPI", 2, 12)], 0, 0),
        ([Entity("PHONE", 2, 7), Entity("PHONE", 7, 12)], 0, 0),
    ],
)
def test_exact_span_errors_are_distinct_from_character_coverage(prediction, exposed, excess):
    report = evaluate([phone_row()], lambda text: prediction)
    scores = report["overall"]
    assert scores["micro"]["fn"] == 1
    assert scores["micro"]["fp"] == len(prediction)
    assert scores["exact_match_rate"] == 0
    assert scores["leakage_rate"] == int(exposed > 0)
    assert scores["over_redaction_rate"] == int(excess > 0)
    assert scores["exposed_characters"] == exposed
    assert scores["extra_masked_characters"] == excess
    assert report["errors"][0]["missed"] == phone_row()["entities"]


def test_reference_and_message_denominators_and_private_reports():
    order = {
        "id": "MSG_003",
        "template_id": "order",
        "languages": ["en-Latn"],
        "text": "Order 9876543210",
        "entities": [{"type": "ORDER_ID", "start": 6, "end": 16}],
        "expected_redacted_text": "Order 9876543210",
    }
    mixed = dict(
        order, id="MSG_004", template_id="order_and_phone",
        text="Order ORD-37, call 9876543210",
        entities=[
            {"type": "ORDER_ID", "start": 6, "end": 12},
            {"type": "PHONE", "start": 19, "end": 29},
        ],
        expected_redacted_text="Order ORD-37, call [PHONE]",
    )
    report = evaluate([order, mixed], detect_entities)
    overall = report["overall"]
    assert overall["order_only_error_rate"] == 1
    assert overall["order_id_error_rate"] == 0.5
    assert overall["entities"]["UPI"]["f1"] is None
    assert overall["micro"]["precision"] == 0.5
    assert overall["micro"]["recall"] == 1
    assert overall["micro"]["f1"] == pytest.approx(2 / 3)
    assert report["errors"][0]["preserved_labels_hit"] == ["ORDER_ID"]
    for output in (json.dumps(report), render_html(dict(report, detector="Test", split="test"))):
        assert "MSG_003" in output
        assert "9876543210" not in output
        assert "ORD-37" not in output


def test_shared_scenarios_keep_distinct_outcomes():
    english = dict(
        phone_row(), id="MSG_002", languages=["en-Latn"],
        text="📱 9876543210", expected_redacted_text="📱 [PHONE]",
    )
    report = evaluate([phone_row(), english], lambda s: detect_entities(s) if "call" in s else [])
    assert [case["exact"] for case in report["multilingual_families"]["call"]] == [True, False]


@pytest.mark.parametrize("order_id", ["ORD-784239", "6948132075"])
def test_same_order_format_across_english_and_tamil(order_id):
    # Cross the two formats in the double_charge scenario to isolate the language.
    english = f"I paid twice for order {order_id}. Which debit will be reversed?"
    tamil = f"ஆர்டர் {order_id} க்கு இருமுறை பணம் செலுத்தினேன். எந்தத் தொகை திரும்ப வரும்?"
    assert [e.type for e in detect_entities(english)] == [e.type for e in detect_entities(tamil)]


def test_no_targets_does_not_imply_perfect_recall():
    row = dict(phone_row(), text="Refund?", entities=[], expected_redacted_text="Refund?")
    scores = evaluate([row], detect_entities)["overall"]
    assert scores["exact_match_rate"] == 1
    assert scores["leakage_rate"] is None
    assert scores["micro"]["recall"] is None
    assert scores["order_only_error_rate"] is None


def test_empty_split_is_rejected():
    with pytest.raises(ValueError, match="no messages"):
        evaluate([], detect_entities)
