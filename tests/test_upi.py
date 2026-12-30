import pytest

from app.detectors.regex.phone import detect_phone
from app.detectors.regex.upi import detect_upi
from app.models.entity import Entity


@pytest.mark.parametrize(
    "address",
    [
        "shop@demo",
        "tanu.02@DEMO",
        "school-fee@demo",
        "tea_stall.4@demo",
        "8613524079@demo",
        "shop૭@demo",
        "ｒａｖｉ．７＠ＤＥＭＯ",
        "shop‑३@demo",
        "৮৪১০৩৬২৭৯৫@demo",
        "sample@okaxis",
        "sample@okhdfcbank",
        "sample@okicici",
        "sample@OKSBI",
        "sample@upi",
        "sample@ybl",
        "sample@ibl",
        "sample@axl",
        "sample@paytm",
        "sample@ptaxis",
        "sample@pthdfc",
        "sample@ptsbi",
        "sample@ptyes",
    ],
)
def test_full_address_uses_original_offsets(address):
    prefix = "📱 माझा UPI पत्ता ("
    text = f"{prefix}{address}) आहे."
    assert detect_upi(text) == [Entity("UPI", len(prefix), len(prefix + address))]


@pytest.mark.parametrize(
    "text",
    [
        "",
        "buyer@example.com",
        "buyer.name+refund@demo.com",
        "buyer@demo.co.in",
        "buyer@DEMO．com",
        "buyer@okaxis-bank.in",
        "buyer@demo_bank",
        "buyer@demo2",
        "buyer@unknown",
        "buyer@123",
        "buyer@@demo",
        "buyer@demo@demo",
        "buyer..name@demo",
        "buyer+name@demo",
        "buyer @demo",
        "buyer@ demo",
        "@demo",
        "buyer@",
    ],
)
def test_rejects_emails_unknown_handles_and_malformed_tokens(text):
    assert detect_upi(text) == []


def test_sentence_punctuation_and_domains_in_one_message():
    text = "Email ravi@demo.com. UPI ravi@demo. दूसरा nina@DEMO। फिर ravi@demo!"
    matches = detect_upi(text)
    assert [text[match.start:match.end] for match in matches] == [
        "ravi@demo", "nina@DEMO", "ravi@demo"
    ]
    assert matches[0].start == text.index("ravi@demo. दूसरा")
    assert matches[-1].start == text.rindex("ravi@demo")


def test_custom_allowlist_replaces_defaults_and_matches_case_insensitively():
    text = "shop@demo, shop@Trial7"
    assert detect_upi(text, allowed_handles={"TRIAL7"}) == [Entity("UPI", 11, 22)]
    assert detect_upi(text, allowed_handles=set()) == []


def test_numeric_upi_and_separate_callback_have_distinct_spans():
    text = "९८७६५४३२१०＠demo, call 9876543210"
    assert detect_upi(text) == [Entity("UPI", 0, 15)]
    assert detect_phone(text) == [Entity("PHONE", 22, 32)]
