import json

import pytest

from app.detectors.context_rules import Evidence, classify_message
from app.detectors.presidio import ContextualDetector
from app.services.redactor import redact, redact_entities
from evaluation.context import evaluate_context
from evaluation.report import context_section


@pytest.fixture(scope="module")
def detect():
    return ContextualDetector()


@pytest.mark.parametrize(
    "message, expected, direction",
    [
        ("Order no. 9876543210", "ORDER_ID", "left"),
        ("ＭＹ ＯＲＤＥＲ ＩＤ is ９８７６５４３２１０", "ORDER_ID", "left"),
        ("9876543210 mera order id hai", "ORDER_ID", "right"),
        ("9876543210 हा ऑर्डर क्रमांक आहे", "ORDER_ID", "right"),
        ("ऑर्डर नंबर ९८७६५४३२१०", "ORDER_ID", "left"),
        ("ஆர்டர் எண் ௯௮௭௬௫௪௩௨௧௦", "ORDER_ID", "left"),
        ("ઓર્ડર નંબર ૯૮૭૬૫૪૩૨૧૦", "ORDER_ID", "left"),
        ("অর্ডার নম্বর ৯৮৭৬৫৪৩২১০", "ORDER_ID", "left"),
        ("please CALL ME ON 9876543210", "PHONE", "left"),
        ("९८७६५४३२१० पर दो बार फ़ोन किया", "PHONE", "right"),
        ("৯৮৭৬৫৪৩২১০ নম্বরে বার্তা আসেনি", "PHONE", "right"),
        ("મોબાઇલ ૯૮૭૬૫૪૩૨૧૦", "PHONE", "left"),
        ("மொபைல் 9876543210", "PHONE", "left"),
        ("व्यवहार क्रमांक ०८४१९५३७०६२१", "TRANSACTION_ID", "left"),
        ("UTR 084195370621", "TRANSACTION_ID", "left"),
        ("9876543210 is my transaction id", "TRANSACTION_ID", "right"),
    ],
)
def test_context_uses_words_from_both_sides_and_native_scripts(message, expected, direction):
    (result,) = classify_message(message)
    assert result.predicted_label == expected
    assert result.evidence[0].direction == direction


def test_repeated_digits_have_separate_explanations_and_masks(detect):
    message = "📦 Order ९८७६५४३२१०, call ९८७६५४३२१०."
    order, phone = classify_message(message)
    assert (order.start, order.end, phone.start, phone.end) == (8, 18, 25, 35)
    assert order.evidence == (Evidence("ORDER_ID", "order", "left", 0),)
    assert phone.evidence == (Evidence("PHONE", "call", "left", 0),)
    assert redact_entities(message, detect(message)).redacted_text == "📦 Order ९८७६५४३२१०, call [PHONE]."
    assert redact(message).counts["PHONE"] == 2


def test_phone_verb_after_target_and_intervening_word_count():
    (prediction,) = classify_message("9876543210 par call karo")
    assert prediction.evidence == (Evidence("PHONE", "call karo", "right", 1),)


@pytest.mark.parametrize("prefix", ["Check", "Number", "preorder", "Order pending for", "ऑर्डरमध्ये"])
def test_weak_or_partial_cues_abstain_and_keep_base_mask(detect, prefix):
    message = f"{prefix} 9876543210"
    (result,) = classify_message(message)
    assert result.predicted_label == "UNKNOWN" and result.reason == "no_cue"
    assert redact_entities(message, detect(message)).counts["PHONE"] == 1


def test_conflicting_cues_keep_mask(detect):
    text = "Order 9876543210 par call karo"
    (prediction,) = classify_message(text)
    assert (prediction.predicted_label, prediction.reason) == ("UNKNOWN", "conflict")
    assert {cue.direction for cue in prediction.evidence} == {"left", "right"}
    assert redact_entities(text, detect(text)).redacted_text == "Order [PHONE] par call karo"


def test_stop_at_neighboring_number_even_without_punctuation(detect):
    text = "Call 9876543210 regarding order 8765432109"
    assert [r.predicted_label for r in classify_message(text)] == ["PHONE", "ORDER_ID"]
    assert redact_entities(text, detect(text)).redacted_text == "Call [PHONE] regarding order 8765432109"


def test_preserve_references_but_never_override_upi_or_formatted_phone(detect):
    text = "Order +91 98765-43210, order 9876543210@demo, UTR 9876543210"
    result = redact_entities(text, detect(text))
    assert result.redacted_text == "Order [PHONE], order [UPI], UTR 9876543210"


def test_classification_metrics_separate_abstentions_from_correct_masks():
    rows = [
        {"id": "MSG_001", "text": "Order 9876543210",
         "entities": [{"type": "PHONE", "start": 6, "end": 16}]},
        {"id": "MSG_002", "text": "Check 9876543210",
         "entities": [{"type": "PHONE", "start": 6, "end": 16}]},
        {"id": "MSG_003", "text": "UTR 123456789012",
         "entities": [{"type": "TRANSACTION_ID", "start": 4, "end": 16}]},
        {"id": "MSG_004", "text": "Unknown 9876543210",
         "entities": [{"type": "ORDER_ID", "start": 8, "end": 17}]},
    ]
    metrics = evaluate_context(rows)
    assert metrics["coverage"] == metrics["accuracy_when_decided"] == 0.5
    assert metrics["unknown"] == metrics["missed"] == metrics["unmatched"] == 1
    for output in (json.dumps(metrics), context_section(metrics)):
        assert "9876543210" not in output and "123456789012" not in output
        assert "Check" not in output
    assert evaluate_context([])["coverage"] is None
