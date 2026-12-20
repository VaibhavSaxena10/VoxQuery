import pytest

from app.redact import redact


@pytest.mark.parametrize("text, expected_text, expected_values", [
    ("documents pending for customer CUS00123", "documents pending for customer @id_1", {"id_1": "CUS00123"}),
    ("visits of a.b+x@mail.co.in and CUS00123", "visits of @email_1 and @id_1",
     {"email_1": "a.b+x@mail.co.in", "id_1": "CUS00123"}),
    ("call +91 98765 43210 or 9876543210", "call @phone_1 or @phone_2",
     {"phone_1": "+919876543210", "phone_2": "9876543210"}),
    ("compare LST-0042 with LST-0042 and P52100012345", "compare @id_1 with @id_1 and @id_2",
     {"id_1": "LST-0042", "id_2": "P52100012345"}),
])
def test_identifiers_are_replaced(text, expected_text, expected_values):
    r = redact(text)
    assert r.text == expected_text
    assert r.values == expected_values


@pytest.mark.parametrize("text", [
    "3 BHK flats under 1.5 crore within 1 km of metro",
    "2BHK for rent under 30000 in October 2026",
    "error rate of re-agent-v2.4.0 vs v2.3.1",
    "price above 15000000 and pincode 560103",
    "top 10 localities by yoy growth in Q3",
])
def test_ordinary_numbers_are_kept(text):
    r = redact(text)
    assert r.text == text and not r.values


# Voice input: speech-to-text tends to write "CUS 00123" with a space.
def test_spoken_ids_with_a_space_are_replaced_and_rejoined():
    r = redact("documents pending for customer CUS 00123")
    assert r.text == "documents pending for customer @id_1"
    assert r.values == {"id_1": "CUS00123"}  # bound as the real ID, without the space


@pytest.mark.parametrize("text", [
    "flats under 30000 a month",
    "budget INR 5000000 in Pune",
    "BHK 3 or more, at least SQFT 1200",
    "Show 2 BHK flats in Pune AND 1500 sqft",
])
def test_spoken_id_rule_keeps_ordinary_numbers(text):
    r = redact(text)
    assert r.text == text and not r.values
