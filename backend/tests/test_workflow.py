"""Step 6: the ask -> review -> approve/reject workflow through the HTTP API, with fake AI and BigQuery."""
import json
import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.catalog import load_catalog
from app.config import Settings
from app.critic import Critic
from app.llm import SqlGenerator
from app.main import Services, create_app
from app.service import QueryService
from app.store import Store
from tests.test_llm import FakeOpenRouter, ok

P = "test-project.VoxQuery"
SA = "voxquery-reader@test-project.iam.gserviceaccount.com"
SECRET_RESULT = "Secret-Result-Value-42"   # appears only in query results
H = {"X-VoxQuery": "1"}


class FakeBQ:
    """Dry runs, the connection check and execution. Records every SQL it is given."""

    def __init__(self, *, identity=SA, write=False, bytes_estimate=1000, fail_execution=None):
        self.identity, self.write, self.bytes_estimate, self.fail_execution = identity, write, bytes_estimate, fail_execution
        self.executed, self.dry_runs = [], []

    def query(self, sql, job_config=None):
        if job_config is None:  # SELECT SESSION_USER()
            return SimpleNamespace(result=lambda: [SimpleNamespace(who=self.identity)])
        params = {p.name: p.value for p in job_config.query_parameters}
        if job_config.dry_run:
            self.dry_runs.append((sql, params))
            return SimpleNamespace(total_bytes_processed=self.bytes_estimate)
        self.executed.append((sql, params))
        return _Job(self.fail_execution)

    def test_iam_permissions(self, table, permissions):
        held = ["bigquery.tables.getData"] + (["bigquery.tables.updateData"] if self.write else [])
        return {"permissions": [p for p in permissions if p in held]}


class _Job:
    total_bytes_processed, total_bytes_billed, cache_hit, job_id = 2048, 10485760, False, "job_42"

    def __init__(self, fail):
        self.fail = fail

    def result(self, timeout, max_results):
        if self.fail:
            raise RuntimeError(self.fail)
        return _It([SimpleNamespace(values=lambda: (SECRET_RESULT, 7))])

    def cancel(self):
        pass


class _It:
    schema = [SimpleNamespace(name="city", field_type="STRING"), SimpleNamespace(name="n", field_type="INTEGER")]
    total_rows = 1

    def __init__(self, rows):
        self._rows = rows

    def __iter__(self):
        return iter(self._rows)


def build(tmp_path, llm_replies, *, critic_replies=None, bq=None, **settings_kw):
    settings = Settings(openrouter_models="m1", db_path=tmp_path / "audit.db", local_user="tester",
                        critic_enabled=critic_replies is not None, **settings_kw)
    catalog = load_catalog(settings)
    bq = bq or FakeBQ()
    llm = FakeOpenRouter(llm_replies)
    critic_llm = FakeOpenRouter(critic_replies or [])
    from app.bq import dry_run
    gen = SqlGenerator(settings, catalog, client=llm, dry_run=lambda g, p: dry_run(bq, g.physical_sql, p))
    critic = Critic(settings, catalog, client=critic_llm if critic_replies is not None else None)
    services = Services(settings, catalog)
    services.__dict__["bq"] = bq
    services.__dict__["queries"] = QueryService(settings, catalog, Store(settings.db_path), bq, gen, critic)
    client = TestClient(create_app(settings, services))
    return SimpleNamespace(client=client, bq=bq, llm=llm, critic_llm=critic_llm, settings=settings)


CITY_SQL = f"SELECT city, COUNT(*) AS n FROM `{P}.listings` GROUP BY city LIMIT 10"
CUSTOMER_SQL = f"SELECT customer_type, COUNT(*) AS n FROM `{P}.customers` WHERE customer_id = @id_1 GROUP BY 1 LIMIT 10"


def ask(env, question="listings per city"):
    r = env.client.post("/api/queries", json={"question": question}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def approve(env, req, **kw):
    body = {"sql": req["llm_sql"], "review_hash": req["review_hash"], "confirm_explanation": True, **kw}
    return env.client.post(f"/api/queries/{req['id']}/approve", json=body, headers=H)


# ------------------------------------------------------------------------------ ask
def test_ask_returns_sql_for_review_and_runs_nothing(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    req = ask(env)
    assert req["status"] == "pending_review" and req["review_hash"] and req["llm_sql"].startswith("SELECT")
    assert req["tables_used"] == ["listings"] and req["requested_by"] == "tester"
    assert env.bq.executed == []  # nothing ran


def test_parameter_values_stay_on_the_server(tmp_path):
    env = build(tmp_path, [ok(CUSTOMER_SQL)])
    req = ask(env, "customer type of CUS00123")
    assert "parameters" not in req and req["parameter_names"] == ["id_1"]
    assert req["redacted_question"] == "customer type of @id_1"
    assert "CUS00123" not in json.dumps(env.llm.requests)
    assert "CUS00123" not in json.dumps(env.client.get(f"/api/queries/{req['id']}").json()["redacted_question"])


def test_clarification_flow(tmp_path):
    env = build(tmp_path, [json.dumps({"status": "clarify", "clarifying_question": "Which city?"}), ok(CITY_SQL)])
    req = ask(env, "cheap flats near metro")
    assert req["status"] == "needs_clarification" and req["clarifying_question"] == "Which city?"
    r = env.client.post(f"/api/queries/{req['id']}/clarify", json={"answer": "Pune"}, headers=H).json()
    assert r["status"] == "pending_review" and r["parent_id"] == req["id"]
    assert "Pune" in env.llm.requests[1]["messages"][1]["content"]
    # the question that was answered is closed, not left "needs your answer"
    first = env.client.get(f"/api/queries/{req['id']}").json()
    assert first["status"] == "answered" and first["review_reason"] == "Pune" and first["reviewer"] == "tester"
    again = env.client.post(f"/api/queries/{req['id']}/clarify", json={"answer": "Mumbai"}, headers=H)
    assert again.status_code == 409 and len(env.llm.requests) == 2  # answering twice asks nothing


def test_clarifications_answered_before_the_fix_are_closed_on_start(tmp_path):
    env = build(tmp_path, [json.dumps({"status": "clarify", "clarifying_question": "Which city?"}), ok(CITY_SQL),
                           json.dumps({"status": "clarify", "clarifying_question": "Which year?"})])
    req = ask(env, "cheap flats near metro")
    env.client.post(f"/api/queries/{req['id']}/clarify", json={"answer": "Pune"}, headers=H)
    open_one = ask(env, "sales trend")
    with sqlite3.connect(env.settings.db_path) as c:  # how old versions left it
        c.execute("UPDATE query_requests SET status = 'needs_clarification' WHERE id = ?", (req["id"],))
    Store(env.settings.db_path).close_answered_clarifications()
    statuses = {r["id"]: r["status"] for r in Store(env.settings.db_path).list()}
    assert statuses[req["id"]] == "answered" and statuses[open_one["id"]] == "needs_clarification"


def test_generation_failure_is_recorded(tmp_path):
    env = build(tmp_path, [503])
    req = ask(env)
    assert req["status"] == "generation_failed" and "503" in req["error"]


# -------------------------------------------------------------------------- approve
def test_approve_runs_exactly_the_reviewed_sql_once(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    req = ask(env)
    r = approve(env, req)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["results"]["rows"] == [[SECRET_RESULT, 7]]
    rec = body["request"]
    assert rec["status"] == "executed" and rec["reviewer"] == "tester" and rec["edited"] is False
    assert rec["final_sql_hash"] == req["review_hash"] and rec["job_id"] == "job_42"
    assert len(env.bq.executed) == 1 and "joseph_carter_listings" in env.bq.executed[0][0]
    # single use: a second approval (replay) is refused and nothing else runs
    assert approve(env, req).status_code == 409
    assert len(env.bq.executed) == 1


def test_results_never_reach_the_audit_log_or_the_ai(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)], critic_replies=[json.dumps({"warnings": []})])
    approve(env, ask(env))
    dump = "\n".join(str(row) for row in sqlite3.connect(env.settings.db_path).execute("SELECT * FROM query_requests"))
    assert SECRET_RESULT not in dump
    assert SECRET_RESULT not in json.dumps(env.llm.requests) + json.dumps(env.critic_llm.requests)


def test_approve_requires_the_reviewed_version(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    req = ask(env)
    r = approve(env, {**req, "review_hash": "0" * 64})
    assert r.status_code == 409 and "not the version you reviewed" in r.json()["detail"]
    assert env.bq.executed == []


def test_approve_requires_confirming_the_explanation(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    req = ask(env)
    assert approve(env, req, confirm_explanation=False).status_code == 400
    assert env.bq.executed == []


def test_sensitive_tables_need_a_reason(tmp_path):
    env = build(tmp_path, [ok(CUSTOMER_SQL)])
    req = ask(env, "customer type of CUS00123")
    r = approve(env, req)
    assert r.status_code == 400 and "reason is required" in r.json()["detail"]
    r = approve(env, req, reason="checking a support case")
    assert r.status_code == 200
    assert r.json()["request"]["review_reason"] == "checking a support case"
    # the redacted value is bound as a parameter at run time
    assert env.bq.executed[0][1] == {"id_1": "CUS00123"} and "CUS00123" not in env.bq.executed[0][0]


def test_edited_sql_is_rechecked_by_the_guard(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    req = ask(env)
    bad = f"SELECT user_utterance FROM `{P}.agent_conversation_logs` LIMIT 5"
    r = approve(env, {**req, "llm_sql": bad}, reason="x")
    assert r.status_code == 400 and any("user_utterance" in p for p in r.json()["problems"])
    assert env.client.get(f"/api/queries/{req['id']}").json()["status"] == "pending_review"
    assert env.bq.executed == []

    edited = f"SELECT city FROM `{P}.listings`"  # no LIMIT: the guard adds one
    r = approve(env, {**req, "llm_sql": edited})
    rec = r.json()["request"]
    assert rec["edited"] is True and rec["final_sql_hash"] != req["review_hash"]
    assert "LIMIT 100" in rec["final_sql"] and "LIMIT 100" in env.bq.executed[0][0]


def test_check_endpoint_runs_nothing(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    req = ask(env)
    r = env.client.post(f"/api/queries/{req['id']}/check", json={"sql": f"SELECT city FROM `{P}.listings`"}, headers=H)
    assert r.status_code == 200 and r.json()["notes"] == ["LIMIT 100 added"] and env.bq.executed == []
    r = env.client.post(f"/api/queries/{req['id']}/check", json={"sql": "DROP TABLE x"}, headers=H)
    assert r.status_code == 400


def test_refuses_to_run_without_a_read_only_connection(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)], bq=FakeBQ(identity="owner@gmail.com", write=True))
    r = approve(env, ask(env))
    assert r.status_code == 503 and "not connected read-only" in r.json()["detail"]
    assert env.bq.executed == []


def test_bytes_cap_checked_before_running(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)], bq=FakeBQ(bytes_estimate=10**9), max_bytes_billed=10**6)
    # the generator's own dry run passes (it doesn't apply the cap); approval does
    r = approve(env, ask(env))
    assert r.status_code == 400 and "over the" in r.json()["detail"]
    assert env.bq.executed == []


def test_execution_failure_is_recorded_for_the_human_only(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)], bq=FakeBQ(fail_execution="400 POST https://x: Bad value 'CUS00123'"))
    r = approve(env, ask(env)).json()
    assert r["results"] is None and r["request"]["status"] == "failed"
    assert "Bad value" in r["request"]["error"]
    assert len(env.llm.requests) == 1  # the error was not sent to the AI


# --------------------------------------------------------------------------- reject
def test_reject_and_regenerate_with_redacted_feedback(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(f"SELECT city FROM `{P}.listings` WHERE status = 'available' LIMIT 10")])
    req = ask(env)
    r = env.client.post(f"/api/queries/{req['id']}/reject",
                        json={"reason": "only available ones, e.g. like LST00042", "regenerate": True}, headers=H).json()
    assert r["request"]["status"] == "rejected" and r["request"]["review_reason"].startswith("only available")
    new = r["regenerated"]
    assert new["status"] == "pending_review" and new["parent_id"] == req["id"]
    second = env.llm.requests[1]["messages"][1]["content"]
    assert "Your previous SQL" in second and "@id_1" in second and "LST00042" not in second
    # a rejected request can't be approved afterwards
    assert approve(env, req).status_code == 409


def test_reject_needs_a_reason(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    req = ask(env)
    r = env.client.post(f"/api/queries/{req['id']}/reject", json={"reason": " "}, headers=H)
    assert r.status_code == 400


# ------------------------------------------------------------------- history & CSV
def test_history_and_csv(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL), ok(CITY_SQL)])
    first, second = ask(env), ask(env)
    approve(env, first)
    hist = env.client.get("/api/queries").json()
    assert [h["id"] for h in hist] == [second["id"], first["id"]]
    assert all("parameters" not in h for h in hist)
    csv_resp = env.client.get(f"/api/queries/{first['id']}/results.csv")
    assert csv_resp.status_code == 200 and SECRET_RESULT in csv_resp.text and csv_resp.text.startswith("﻿city,n")
    assert env.client.get(f"/api/queries/{second['id']}/results.csv").status_code == 410
    assert env.client.get("/api/queries/nope").status_code == 404


# ------------------------------------------------------------------ local-only guard
def test_state_changes_need_the_custom_header(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    assert env.client.post("/api/queries", json={"question": "x"}).status_code == 403
    assert env.client.get("/api/queries").status_code == 200  # reads don't need it


def test_cross_site_origin_refused(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    r = env.client.post("/api/queries", json={"question": "x"}, headers={**H, "Origin": "https://evil.example"})
    assert r.status_code == 403
    r = env.client.post("/api/queries", json={"question": "x"}, headers={**H, "Origin": "null"})
    assert r.status_code == 403


def test_non_local_host_refused(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    assert env.client.get("/api/schema", headers={"Host": "attacker.example"}).status_code == 403
    assert env.client.get("/api/schema", headers={"Host": "127.0.0.1:8000"}).status_code == 200
