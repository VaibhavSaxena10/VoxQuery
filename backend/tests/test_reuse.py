"""Reusing approved SQL for repeated questions: no AI call, still needs approval, never reuses results."""
import sqlite3

import pytest

from app.reuse import cache_key, normalise
from app.store import SCHEMA, Store
from tests.test_llm import ok
from tests.test_workflow import CITY_SQL, CUSTOMER_SQL, H, FakeBQ, approve, ask, build


# --------------------------------------------------------------------------- matching
@pytest.mark.parametrize("a, b", [
    ("Listings per city", "  listings per CITY?  "),
    ("3bhk flats in Pune", "3 BHK flats in pune."),
    ("budget 1.5 crore in Pune", "Budget 1.5 crore in Pune!"),
    ("कितने लोगों ने पुणे में प्रॉपर्टी बुक की", "कितने लोगों ने  पुणे में प्रॉपर्टी बुक की?"),
])
def test_same_question_same_key(a, b):
    assert cache_key(a) == cache_key(b)


@pytest.mark.parametrize("a, b", [
    ("flats under 1.5 crore", "flats under 15 crore"),
    ("2 BHK in Pune", "3 BHK in Pune"),
    ("visits for @id_1", "visits for @id_2"),
])
def test_different_question_different_key(a, b):
    assert cache_key(a) != cache_key(b)


def test_placeholders_survive_normalising():
    assert normalise("Visits for @id_1?") == "visits for @id_1"


# --------------------------------------------------------------------------- workflow
def test_repeat_of_an_approved_question_reuses_its_sql_without_the_ai(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    first = ask(env, "Listings per city")
    approve(env, first)
    again = ask(env, "listings per city?")
    assert len(env.llm.requests) == 1                      # no second AI call
    assert again["status"] == "pending_review" and again["reused_from"] == first["id"]
    assert again["model"] == "reused" and again["llm_sql"] == first["llm_sql"]
    assert again["explanation"] == first["explanation"]
    assert len(env.bq.executed) == 1                       # nothing ran: it still waits for approval
    r = approve(env, again)
    assert r.status_code == 200 and len(env.bq.executed) == 2


def test_reuse_binds_the_new_value_for_a_different_id(tmp_path):
    env = build(tmp_path, [ok(CUSTOMER_SQL)])
    approve(env, ask(env, "customer type of CUS00123"), reason="support case")
    again = ask(env, "customer type of CUS00456")
    assert again["reused_from"] and len(env.llm.requests) == 1
    approve(env, again, reason="support case")
    assert env.bq.executed[-1][1] == {"id_1": "CUS00456"}
    assert "CUS00456" not in env.bq.executed[-1][0]       # bound, not pasted into the SQL


def test_only_approved_sql_that_ran_is_reused(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL)])
    ask(env, "listings per city")                          # never approved
    second = ask(env, "listings per city")
    assert second["reused_from"] is None and len(env.llm.requests) == 2


def test_failed_run_is_not_reused(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL)], bq=FakeBQ(fail_execution="400 POST https://x: boom"))
    approve(env, ask(env, "listings per city"))
    assert ask(env, "listings per city")["reused_from"] is None


def test_rejecting_reused_sql_stops_further_reuse(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL)])
    approve(env, ask(env, "listings per city"))
    reused = ask(env, "listings per city")
    env.client.post(f"/api/queries/{reused['id']}/reject", json={"reason": "wrong grouping"}, headers=H)
    nxt = ask(env, "listings per city")
    assert nxt["reused_from"] is None and len(env.llm.requests) == 2


def test_fresh_asks_the_ai_even_when_approved_sql_exists(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL)])
    approve(env, ask(env, "listings per city"))
    r = env.client.post("/api/queries", json={"question": "listings per city", "fresh": True}, headers=H).json()
    assert r["reused_from"] is None and len(env.llm.requests) == 2


def test_regenerate_after_rejection_always_asks_the_ai(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL), ok(CITY_SQL)])
    approve(env, ask(env, "listings per city"))
    reused = ask(env, "listings per city")
    r = env.client.post(f"/api/queries/{reused['id']}/reject",
                        json={"reason": "only available ones", "regenerate": True}, headers=H).json()
    assert r["regenerated"]["reused_from"] is None and len(env.llm.requests) == 2


def test_reuse_can_be_switched_off(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL)], reuse_approved_sql=False)
    approve(env, ask(env, "listings per city"))
    assert ask(env, "listings per city")["reused_from"] is None


def test_sql_that_no_longer_passes_the_guard_is_not_reused(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL)])
    first = ask(env, "listings per city")
    approve(env, first)
    # e.g. the catalog changed since: simulate by corrupting the stored approved SQL
    db = sqlite3.connect(env.settings.db_path)
    db.execute("UPDATE query_requests SET final_sql = 'SELECT user_utterance FROM x' WHERE id = ?", (first["id"],))
    db.commit()
    assert ask(env, "listings per city")["reused_from"] is None


# ---------------------------------------------------------------------------- storage
def test_existing_database_gets_the_new_columns_and_keys(tmp_path):
    path = tmp_path / "old.db"
    # the schema as it was before SQL reuse: without the two new columns
    lines = [ln for ln in SCHEMA.splitlines() if "cache_key" not in ln and "reused_from" not in ln]
    old_schema = "\n".join(ln.replace("error               TEXT,", "error               TEXT") for ln in lines)
    with sqlite3.connect(path) as c:
        c.executescript(old_schema)
        c.execute("INSERT INTO query_requests (id, created_at, updated_at, requested_by, question, "
                  "redacted_question, status) VALUES ('a', 't', 't', 'u', 'q', 'Listings per city', 'executed')")
    assert "cache_key" not in {r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(query_requests)")}
    store = Store(path)
    store.backfill_cache_keys(cache_key)
    assert store.get("a")["cache_key"] == cache_key("listings per city")
