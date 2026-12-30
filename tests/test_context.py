import json

import pytest

from app.preprocessing.context import extract_contexts
from tools import build_context_dataset as builder


def test_same_digits_have_different_contexts_and_original_offsets():
    text = "📦 Order ९८७६५४३२१०, call ९८७६५४३२१०."
    first, second = extract_contexts(text)
    assert [(c.start, c.end) for c in (first, second)] == [(8, 18), (25, 35)]
    assert first.marked_text == "📦 Order [TARGET], call [OTHER_NUMBER]."
    assert second.marked_text == "📦 Order [OTHER_NUMBER], call [TARGET]."
    assert first.left == "📦 Order"
    assert second.right == "."


@pytest.mark.parametrize(
    "left,number,right",
    [
        ("मेरा नंबर", "＋९१ ९८७६५‑४३२१०", "है।"),
        ("मला", "७८९०१ २३४५६", "वर फोन करा."),
        ("આ નંબર", "૯૮૭૬૫૪૩૨૧૦", "છે."),
        ("আমার", "৮৪১০৩ ৬২৭৯৫", "নম্বরে পাঠান।"),
        ("ஆர்டர்", "௯௮௭௬௫௪௩௨௧௦", "நிலுவையில் உள்ளது."),
        ("Mera order no.", "ORD-784239", "pending hai"),
        ("UTR ref.", "०८४१९५३७०६२१", "pending"),
    ],
)
def test_unicode_context_and_offsets(left, number, right):
    text = f"{left} {number} {right}"
    (item,) = extract_contexts(text)
    assert text[item.start:item.end] == number
    assert (item.left, item.right) == (left, right)
    assert item.marked_text == f"{left} [TARGET] {right}"


def test_addresses_and_small_numbers_never_become_features_in_plaintext():
    text = "₹500 buyer@example.com ९८७६५४३२१०.shop＠demo shop@unknown call 9876543210"
    (item,) = extract_contexts(text)
    assert item.marked_text == "₹[NUM] [ADDRESS] [ADDRESS] [ADDRESS] call [TARGET]"
    assert text[item.start:item.end] == "9876543210"
    assert extract_contexts("UPI 9876543210@demo, ₹500") == []


def test_boundaries_keep_other_sentences_out_and_preserve_indic_marks():
    text = "Order 9876543210. पैसे आले। कृपया आता 8765432109 वर फोन करा! UTR 123456789012"
    order, phone, transaction = extract_contexts(text)
    assert order.marked_text == "Order [TARGET]."
    assert phone.marked_text == "कृपया आता [TARGET] वर फोन करा!"
    assert transaction.marked_text == "UTR [TARGET]"
    (short,) = extract_contexts("एक दो तीन ९८७६५४३२१० चार पाँच छह", window=2)
    assert (short.left, short.right) == ("दो तीन", "चार पाँच")


def test_only_one_target_marker_even_when_message_contains_markers():
    (item,) = extract_contexts("［ＴＡＲＧＥＴ］ call 9876543210 [OTHER_NUMBER]")
    assert item.marked_text == "[LITERAL] call [TARGET] [LITERAL]"


@pytest.mark.parametrize("window", [0, -1, 1.5, True])
def test_invalid_window(window):
    with pytest.raises(ValueError, match="positive integer"):
        extract_contexts("Call 9876543210", window=window)


def record():
    return {
        "id": "MSG_123", "languages": ["en-Latn"], "template_id": "duplicate_digits",
        "text": "Order 9876543210, call 9876543210",
        "entities": [
            {"type": "ORDER_ID", "start": 6, "end": 16},
            {"type": "PHONE", "start": 23, "end": 33},
        ],
    }


def test_labels_do_not_influence_features_or_masking():
    row = record()
    examples, review = builder.build_examples([row])
    assert not review
    assert [e["label"] for e in examples] == ["ORDER_ID", "PHONE"]
    row["entities"][0]["type"] = "TRANSACTION_ID"
    changed, _ = builder.build_examples([row])
    assert changed[0]["label"] == "TRANSACTION_ID"
    assert [e["features"] for e in changed] == [e["features"] for e in examples]


def test_unmatched_candidates_and_annotations_are_flagged_without_guessing_labels():
    row = record()
    row["entities"][0]["end"] -= 1
    examples, review = builder.build_examples([row])
    assert len(examples) == 1
    assert review == [
        "MSG_123 [6, 16) unmatched candidate",
        "MSG_123 [6, 15) missed annotation",
    ]


def test_export_only_uses_development_and_is_reproducible(tmp_path, monkeypatch):
    schema = (builder.DIRECTORY / "schema.json").read_bytes()
    (tmp_path / "schema.json").write_bytes(schema)
    monkeypatch.setattr(builder, "DIRECTORY", tmp_path)
    monkeypatch.setattr(builder, "load_datasets", lambda: {
        "development": [record()], "evaluation": [dict(record(), id="MSG_999")],
    })
    builder.main()
    output = tmp_path / "development.jsonl"
    original = output.read_text(encoding="utf-8")
    builder.main()
    assert output.read_text(encoding="utf-8") == original
    assert "MSG_999" not in original and "9876543210" not in original
    for line in original.splitlines():
        example = json.loads(line)
        assert example["split"] == "development"
        assert set(example["features"]) == {"left", "right", "marked_text"}
