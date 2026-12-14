import json

import pytest

from app.catalog import load_catalog
from app.config import Settings
from app.critic import Critic, rule_checks
from tests.test_llm import FakeOpenRouter

P = "test-project.VoxQuery"


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


def messages(ws):
    return [w.message for w in ws]


def test_rule_mixed_prices():
    ws = rule_checks(f"SELECT price, monthly_rent FROM `{P}.listings` WHERE listing_type = 'sale' LIMIT 5")
    assert any("both sale price and monthly rent" in m for m in messages(ws))


def test_rule_average_price_without_listing_type():
    ws = rule_checks(f"SELECT city, AVG(price) AS p FROM `{P}.listings` GROUP BY city LIMIT 5")
    assert [w.severity for w in ws] == ["high"]
    assert rule_checks(f"SELECT city, AVG(price) AS p FROM `{P}.listings` WHERE listing_type = 'sale' GROUP BY city LIMIT 5") == []


def test_rule_duplicate_rows_from_one_to_many_join():
    dup = (f"SELECT l.property_id, a.name FROM `{P}.listings` l JOIN `{P}.nearby_amenities` a "
           f"ON a.property_id = l.property_id WHERE a.amenity_type = 'school' LIMIT 5")
    assert any("may appear several times" in m for m in messages(rule_checks(dup)))
    grouped = (f"SELECT l.property_id, MIN(a.distance_km) AS d FROM `{P}.listings` l JOIN `{P}.nearby_amenities` a "
               f"ON a.property_id = l.property_id GROUP BY l.property_id LIMIT 5")
    assert rule_checks(grouped) == []


def test_examples_raise_no_rule_warnings(catalog):
    for ex in catalog.examples:
        assert rule_checks(ex.sql) == [], ex.question


def test_ai_critic_warnings_and_what_it_sees(catalog):
    fake = FakeOpenRouter([json.dumps({"warnings": [
        {"severity": "high", "message": "Counts cancelled visits in the no-show rate."},
        {"severity": "bogus", "message": "Odd severity becomes medium."},
        {"severity": "low", "message": ""},
    ]})])
    critic = Critic(Settings(openrouter_models="m"), catalog, client=fake)
    ws = critic.review(redacted_question="no-show share for @id_1", sql=f"SELECT 1 AS x FROM `{P}.site_visits` LIMIT 1",
                       explanation="e", assumptions=["a1"])
    assert [(w.source, w.severity) for w in ws] == [("critic", "high"), ("critic", "medium")]
    sent = json.dumps(fake.requests)
    assert "@id_1" in sent and "joseph_carter" not in sent and "user_utterance" not in sent


def test_ai_critic_failure_is_a_soft_warning(catalog):
    critic = Critic(Settings(openrouter_models="m"), catalog, client=FakeOpenRouter([503]))
    ws = critic.review(redacted_question="q", sql=f"SELECT 1 AS x FROM `{P}.builders` LIMIT 1",
                       explanation="e", assumptions=[])
    assert len(ws) == 1 and ws[0].severity == "low" and "critic unavailable" in ws[0].message


def test_critic_can_be_disabled(catalog):
    critic = Critic(Settings(critic_enabled=False), catalog)
    assert critic.client is None
    assert critic.review(redacted_question="q", sql=f"SELECT 1 AS x FROM `{P}.builders` LIMIT 1",
                         explanation="e", assumptions=[]) == []
