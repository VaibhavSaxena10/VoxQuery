import pytest

from app.amounts import amounts, missing_from_sql
from app.catalog import load_catalog
from app.config import Settings
from app.critic import Critic
from app.prompts import build_messages
from app.redact import redact

HINDI = "पुणे में डेढ़ करोड़ से कम के 3 BHK फ्लैट"


@pytest.mark.parametrize("text, value", [
    ("डेढ़ करोड़", 15_000_000), ("डे\u095d करो\u095c", 15_000_000), ("ढाई लाख", 250_000), ("साढ़े तीन करोड़", 35_000_000),
    ("सवा दो करोड़", 22_500_000), ("पौने दो करोड़", 17_500_000), ("सवा लाख", 125_000), ("पचास हज़ार", 50_000),
    ("८० लाख", 8_000_000), ("dedh crore", 15_000_000), ("Saadhe teen lakh", 350_000), ("dhai karod", 25_000_000),
    ("1.5 crore", 15_000_000), ("80 lakhs", 8_000_000), ("2cr", 20_000_000), ("1,250 thousand", 1_250_000),
    ("डेढ़ सौ", 150), ("two crore", 20_000_000),
])
def test_amounts(text, value):
    assert [v for _, v in amounts(f"flats under {text} in Pune")] == [value]


@pytest.mark.parametrize("text", ["3 BHK in Pune", "prices in crore", "करोड़ों के घर", "CUS00123", "@id_1 lakhan", "crime scores", "within 1 km"])
def test_no_amount(text):
    assert amounts(text) == []


def test_two_amounts_in_order():
    assert [v for _, v in amounts("80 लाख से डेढ़ करोड़ के बीच")] == [8_000_000, 15_000_000]


def test_prompt_states_the_amount():
    catalog = load_catalog(Settings())
    assert "= 15000000" in build_messages(catalog, redact(HINDI))[1]["content"]
    assert "Amounts" not in build_messages(catalog, redact("listings per city"))[1]["content"]


def test_wrong_amount_in_sql_is_a_high_warning():
    sql = "SELECT property_id FROM `test-project.VoxQuery.listings` WHERE listing_type = 'sale' AND price < {} LIMIT 100"
    for good in ("15000000", "1.5 * 10000000", "(1.5 * 10000000)"):
        assert missing_from_sql(HINDI, sql.format(good)) == []
    critic = Critic(Settings(critic_enabled=False), load_catalog(Settings()))
    review = lambda n: critic.review(redacted_question=HINDI, sql=sql.format(n), explanation="", assumptions=[])
    assert review("15000000") == []
    (w,) = review("20000000")
    assert w.severity == "high" and w.source == "rule" and "1,50,00,000" in w.message
