"""The orchestrator: small model sorts the question, small or large model writes the SQL, bad SQL moves up."""
import json

import pytest

from app.catalog import load_catalog
from app.config import Settings
from app.critic import Critic
from app.llm import LLMError, SqlGenerator
from app.store import Store
from tests.test_llm import FakeOpenRouter, ok
from tests.test_workflow import CITY_SQL, approve, ask, build

BAD = ok("SELECT * FROM listings")
GOOD = ok(CITY_SQL)
HIGH = json.dumps({"warnings": [{"severity": "high", "message": "Counts rented flats too."}]})
FINE = json.dumps({"warnings": []})


def size(s, reason="one count"):
    return json.dumps({"size": s, "reason": reason})


@pytest.fixture(scope="module")
def catalog():
    return load_catalog(Settings())


def make(catalog, replies, **kw):
    fake = FakeOpenRouter(replies)
    kw = {"openrouter_small_models": "small", "openrouter_models": "large", **kw}
    return SqlGenerator(Settings(**kw), catalog, client=fake), fake


def used(fake):
    return [r["model"] for r in fake.requests]


def test_simple_question_goes_to_the_small_model(catalog):
    gen, fake = make(catalog, [size("small"), GOOD])
    g = gen.generate("listings per city")
    assert used(fake) == ["small", "small"] and g.model == "small"
    assert g.route.to_dict() == {"size": "small", "reason": "one count", "escalated": None}


def test_hard_question_goes_to_the_large_model(catalog):
    gen, fake = make(catalog, [size("large", "compares growth"), GOOD])
    assert gen.generate("fastest growing localities").model == "large" and used(fake) == ["small", "large"]


def test_orchestrator_sees_only_the_redacted_question(catalog):
    gen, fake = make(catalog, [size("small"), GOOD])
    gen.generate("visits by CUS00123")
    sent = json.dumps(fake.requests[0]["messages"])
    assert "CUS00123" not in sent and "@id_1" in sent and "test-project" not in sent
    assert "CUS00123" not in json.dumps(fake.requests) and fake.requests[0]["timeout"] == 8
    assert all(r["extra_body"]["provider"]["data_collection"] == "deny" for r in fake.requests)


@pytest.mark.parametrize("reply", [429, "no idea", '{"size": "medium"}', '{"size": null}', "", "[1]"])
def test_orchestrator_failure_means_large(catalog, reply):
    gen, fake = make(catalog, [reply, GOOD])
    g = gen.generate("listings per city")
    assert g.model == "large" and g.route.size == "large"


def test_rejected_small_sql_moves_up(catalog):
    gen, fake = make(catalog, [size("small"), BAD, GOOD])
    g = gen.generate("listings per city")
    assert used(fake) == ["small", "small", "large"] and g.model == "large" and g.route.escalated


def test_not_called_escalated_when_the_small_model_fixed_it(catalog):
    gen, fake = make(catalog, [size("small"), BAD, 429, GOOD])
    g = gen.generate("listings per city")
    assert used(fake) == ["small", "small", "large", "small"] and g.route.escalated is None


def test_each_size_backs_up_the_other(catalog):
    gen, _ = make(catalog, [size("small"), 429, GOOD])
    assert gen.generate("listings per city").model == "large"
    gen, _ = make(catalog, [size("large"), 429, GOOD])
    assert gen.generate("listings per city").model == "small"


def test_auth_error_is_reported(catalog):
    gen, _ = make(catalog, [401, 401])
    with pytest.raises(LLMError, match="401"):
        gen.generate("listings per city")


def test_off_or_explicit_model_skips_the_orchestrator(catalog):
    gen, fake = make(catalog, [GOOD], openrouter_small_models="")
    assert gen.generate("listings per city").route is None and used(fake) == ["large"]
    gen, fake = make(catalog, [GOOD])
    assert gen.generate("listings per city", model="x").route is None and used(fake) == ["x"]


def test_rewrite_after_rejection_goes_straight_to_large(catalog):
    gen, fake = make(catalog, [GOOD])
    gen.generate("listings per city", previous_sql=CITY_SQL, reviewer_feedback="only sale")
    assert used(fake) == ["large"]


# ------------------------------------------------------------------ through the API
def test_high_warning_moves_up_and_is_recorded(tmp_path):
    better = ok(CITY_SQL.replace("GROUP BY", "WHERE listing_type = 'sale' GROUP BY"))
    env = build(tmp_path, [size("small"), GOOD, better], critic_replies=[HIGH, FINE], openrouter_small_models="small")
    req = ask(env)
    assert used(env.llm) == ["small", "small", "m1"] and req["model"] == "m1" and "sale" in req["llm_sql"]
    assert req["route"]["size"] == "small" and "looked wrong" in req["route"]["escalated"]
    assert req["warnings"] == [] and req["attempts"] == 2 and env.bq.executed == []  # still needs a person
    assert approve(env, req).status_code == 200


def test_keeps_the_warned_sql_when_no_large_model_answers(tmp_path):
    env = build(tmp_path, [size("small"), GOOD, 429, 429], critic_replies=[HIGH], openrouter_small_models="small")
    req = ask(env)
    assert req["status"] == "pending_review" and req["model"] == "small"
    assert req["warnings"][0]["severity"] == "high" and req["route"]["escalated"] is None


def test_large_sql_with_a_high_warning_is_not_rewritten(tmp_path):
    env = build(tmp_path, [size("large"), GOOD], critic_replies=[HIGH], openrouter_small_models="small")
    assert ask(env)["model"] == "m1" and len(env.llm.requests) == 2


def test_route_is_null_when_off_and_added_to_old_databases(tmp_path):
    import sqlite3
    env = build(tmp_path, [GOOD])
    assert ask(env)["route"] is None
    with sqlite3.connect(env.settings.db_path) as c:
        c.execute("ALTER TABLE query_requests DROP COLUMN route")
    assert Store(env.settings.db_path).list()[0]["route"] is None
