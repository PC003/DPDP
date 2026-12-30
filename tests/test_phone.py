import pytest

from app.detectors.regex.phone import detect_phone
from app.models.entity import Entity


@pytest.mark.parametrize(
    "number",
    [
        "9876543210",
        "87654 32109",
        "76543-21098",
        "+916543210987",
        "+91 98765 43210",
        "+91-98765-43210",
        "(+91) 98765-43210",
        "(+91)9876543210",
        "९८७६५ ४३२१०",
        "৮৪১০৩ ৬২৭৯৫",
        "૯૧૮૨૫ ૪૭૦૬૩",
        "＋९१\u00a0９८७६५‑৪৩২১০",
    ],
)
def test_full_number_and_prefix_have_original_offsets(number):
    prefix = "📱 मुझे कॉल करें: "
    message = f"{prefix}{number}।"
    assert detect_phone(message) == [Entity("PHONE", len(prefix), len(prefix + number))]


@pytest.mark.parametrize(
    "message",
    [
        "",
        "₹500",
        "987654321",
        "5123456789",
        "19876543210",
        "98765432101",
        "UTR ९८७६५४३२१०९८",
        "ORD9876543210",
        "9876543210ABC",
        "9876543210@demo",
        "９８７６５４３２１０＠demo",
        "user@9876543210",
        "98765\n43210",
    ],
)
def test_rejects_non_phone_tokens(message):
    assert detect_phone(message) == []


def test_repeated_numbers_keep_distinct_spans_in_reading_order():
    message = "9876543210, ९८७६५४३२१०, 9876543210"
    assert detect_phone(message) == [
        Entity("PHONE", 0, 10),
        Entity("PHONE", 12, 22),
        Entity("PHONE", 24, 34),
    ]


def test_numeric_upi_and_callback_number_in_same_message():
    text = "UPI 9876543210@demo, call (+91) 98765 43210."
    matches = detect_phone(text)
    assert [text[item.start:item.end] for item in matches] == ["(+91) 98765 43210"]
