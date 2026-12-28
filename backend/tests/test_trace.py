"""The timeline of a request: every AI call and check, with metadata only."""
import json
import sqlite3
from types import SimpleNamespace

from app.store import Store
from tests.test_llm import ok
from tests.test_workflow import CITY_SQL, CUSTOMER_SQL, SECRET_RESULT, approve, ask, build

FINE = json.dumps({"warnings": []})


def jobs(req):
    return [(e["job"], e["ok"]) for e in req["trace"]]


def test_every_call_and_check_is_listed_in_order(tmp_path):
    env = build(tmp_path, [ok("SELECT * FROM listings"), ok(CITY_SQL)], critic_replies=[FINE])
    req = ask(env)
    assert jobs(req) == [("write", True), ("guard", False), ("write", True), ("guard", True), ("dry_run", True), ("review", True)]
    assert req["trace"][0]["model"] == "m1" and all(e["ms"] >= 0 for e in req["trace"])
    assert "SELECT *" in req["trace"][1]["note"]
    done = approve(env, req).json()["request"]
    assert jobs(done)[-1] == ("recheck", True) and len(done["trace"]) == 7


def test_orchestrator_and_failures_are_listed(tmp_path):
    route = json.dumps({"size": "small", "reason": "one count"})
    env = build(tmp_path, [route, 429, ok(CITY_SQL)], openrouter_small_models="small")
    assert jobs(ask(env))[:3] == [("route", True), ("write", False), ("write", True)]
    env = build(tmp_path, [503])
    req = ask(env, "something else")
    assert req["status"] == "generation_failed" and req["trace"][0]["note"].startswith("HTTP 503")


def test_reuse_lists_checks_but_no_ai_call(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    approve(env, ask(env))
    assert jobs(ask(env)) == [("guard", True), ("dry_run", True)]


def test_tokens_and_cost(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    create = env.llm.chat.completions.create

    def with_usage(**kw):
        r = create(**kw)
        r.usage = SimpleNamespace(prompt_tokens=5000, completion_tokens=300, cost=0.0021)
        return r
    env.llm.chat.completions.create = with_usage
    e = ask(env)["trace"][0]
    assert (e["tokens_in"], e["tokens_out"], e["cost"]) == (5000, 300, 0.0021)


def test_trace_holds_no_values_or_results(tmp_path):
    env = build(tmp_path, [ok("SELECT nope FROM customers"), ok(CUSTOMER_SQL)])
    req = ask(env, "customer type of CUS00123")
    done = approve(env, req, reason="check").json()["request"]
    assert "CUS00123" not in json.dumps(done["trace"]) and SECRET_RESULT not in json.dumps(done["trace"])


def test_old_databases_get_the_column(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    ask(env)
    with sqlite3.connect(env.settings.db_path) as c:
        c.execute("ALTER TABLE query_requests DROP COLUMN trace")
    assert Store(env.settings.db_path).list()[0]["trace"] is None
