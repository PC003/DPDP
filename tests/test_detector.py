from itertools import permutations

from app.models.entity import Entity
from app.services.detector import detect_entities, resolve_overlaps


def test_no_candidates():
    assert detect_entities("") == []
    assert detect_entities("Payment pending. Contact support.") == []


def test_email_with_trailing_sentence_punctuation():
    assert detect_entities("Payment pending. Contact buyer@example.com.") == [Entity("EMAIL", 25, 42)]


def test_nested_phone_and_separate_callback_after_emoji():
    text = "📱 ९८७६५४३२१०.shop＠demo, call ७८९०१२३४५६"
    entities = detect_entities(text)
    assert entities == [Entity("UPI", 2, 22), Entity("PHONE", 29, 39)]
    assert [text[item.start:item.end] for item in entities] == [
        "९८७६५४३२१०.shop＠demo",
        "७८९०१२३४५६",
    ]


def test_partial_overlap_includes_country_prefix_and_whole_upi_address():
    text = "+91 9876543210.shop@demo"
    assert detect_entities(text) == [Entity("UPI", 0, len(text))]


def test_repeated_values_are_distinct_and_sorted_by_position():
    text = "shop@demo, 9876543210, shop@demo"
    assert detect_entities(text) == [
        Entity("UPI", 0, 9),
        Entity("PHONE", 11, 21),
        Entity("UPI", 23, 32),
    ]


def test_custom_handles_reach_the_upi_detector():
    text = "shop@trial, shop@demo, 9876543210"
    entities = detect_entities(text, allowed_handles={"TRIAL"})
    assert entities == [Entity("UPI", 0, 10), Entity("PHONE", 23, 33)]


def test_adjacent_spans_stay_separate_and_duplicates_collapse():
    phone = Entity("PHONE", 0, 10)
    upi = Entity("UPI", 10, 24)
    assert resolve_overlaps([upi, phone, phone]) == [phone, upi]


def test_equal_spans_use_label_priority_in_either_order():
    phone = Entity("PHONE", 0, 10)
    upi = Entity("UPI", 0, 10)
    assert resolve_overlaps([phone, upi]) == [upi]
    assert resolve_overlaps([upi, phone]) == [upi]


def test_chain_of_overlaps_covers_every_character_in_any_input_order():
    candidates = [Entity("PHONE", 0, 10), Entity("UPI", 7, 18), Entity("PHONE", 16, 26)]
    for order in permutations(candidates):
        assert resolve_overlaps(order) == [Entity("UPI", 0, 26)]
