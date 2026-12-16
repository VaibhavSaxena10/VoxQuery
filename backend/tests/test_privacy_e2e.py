"""Step 8: end-to-end privacy test.

One session through the real HTTP API (fake AI, fake BigQuery) that plants a marker value everywhere data
could leak from: query results, a BigQuery dry-run error, an execution error, PII typed into a question,
into reviewer feedback and into a clarification answer. Afterwards, NOTHING sent to the SQL writer or the
critic may contain any marker, and the audit log may not contain any result value.
"""
import json
import sqlite3

from tests.test_llm import ok
from tests.test_workflow import (CITY_SQL, CUSTOMER_SQL, H, SECRET_RESULT, FakeBQ, _Job, approve, ask,
                                 build)

EMAIL, PHONE, CUSTOMER = "priya.sharma@example.com", "98765 43210", "CUS00777"
FEEDBACK_ID, FEEDBACK_PHONE = "LST00999", "+91 91234 56780"
CLARIFY_EMAIL = "ops.lead@corp.example.in"
DRYRUN_MARKER = "DryRun-Quoted-Value-31"
EXEC_MARKER = "Exec-Quoted-Value-58"

MARKERS = [EMAIL, PHONE, CUSTOMER, FEEDBACK_ID, FEEDBACK_PHONE, CLARIFY_EMAIL, DRYRUN_MARKER, EXEC_MARKER,
           SECRET_RESULT]


class LeakyBQ(FakeBQ):
    """FakeBQ whose first dry run fails, and whose second execution fails, quoting data values."""

    def __init__(self):
        super().__init__()
        self.dry_failed = False
        self.executions = 0

    def query(self, sql, job_config=None):
        if job_config is not None and job_config.dry_run and not self.dry_failed:
            self.dry_failed = True
            raise RuntimeError(f"400 POST https://bq: No matching signature for operator = "
                               f"for value '{DRYRUN_MARKER}' at [3:7]")
        if job_config is not None and not job_config.dry_run:
            self.executions += 1
            if self.executions == 2:
                self.executed.append((sql, {}))
                return _Job(f"400 POST https://bq: Bad double value: '{EXEC_MARKER}'")
        return super().query(sql, job_config)


def test_no_data_or_pii_ever_reaches_the_ai(tmp_path):
    clarify = json.dumps({"status": "clarify", "clarifying_question": "Which city?"})
    env = build(
        tmp_path,
        [ok(CUSTOMER_SQL),      # 1. writes SQL for a question full of PII; BigQuery's dry run rejects it
         ok(CUSTOMER_SQL),      # 2. repair round (sees the cleaned error only)
         ok(CITY_SQL),          # 3. second question
         ok(CITY_SQL),          # 4. regenerated after rejection with feedback
         clarify,               # 5. vague question
         ok(CITY_SQL)],         # 6. after the clarification answer
        critic_replies=[json.dumps({"warnings": []})] * 10,
        bq=LeakyBQ(),
    )

    # 1-2: PII in the question; dry-run error quoting a value; then approve -> results with SECRET_RESULT
    req = ask(env, f"visits booked by {EMAIL}, phone {PHONE}, customer {CUSTOMER}")
    assert req["status"] == "pending_review", req
    first = env.llm.requests[0]["messages"][-1]["content"]
    assert "@email_1" in first and "@phone_1" in first and "@id_1" in first
    r = approve(env, req, reason="support case").json()
    assert r["results"]["rows"][0][0] == SECRET_RESULT            # the human does see the data...
    assert env.bq.executed[0][1]["id_1"] == CUSTOMER               # ...and the value is bound, not pasted

    # 3-4: reject with feedback that mentions an ID and a phone number seen in results
    req2 = ask(env, "listings per city")
    r = env.client.post(f"/api/queries/{req2['id']}/reject", headers=H,
                        json={"reason": f"wrong rows, e.g. {FEEDBACK_ID}, owner {FEEDBACK_PHONE}",
                              "regenerate": True}).json()
    regenerated = r["regenerated"]
    assert regenerated["status"] == "pending_review"

    # the regenerated query fails at execution with a value in the error: shown to the human only
    r = approve(env, regenerated).json()
    assert r["request"]["status"] == "failed" and EXEC_MARKER in r["request"]["error"]

    # 5-6: clarification answered with an email address
    req3 = ask(env, "cheap flats near metro")
    assert req3["status"] == "needs_clarification"
    r = env.client.post(f"/api/queries/{req3['id']}/clarify", headers=H,
                        json={"answer": f"Pune, and send it to {CLARIFY_EMAIL}"}).json()
    assert r["status"] == "pending_review"

    # an edited SQL check and the CSV download are human-only paths; exercise them too
    env.client.post(f"/api/queries/{r['id']}/check", json={"sql": CITY_SQL}, headers=H)
    env.client.get(f"/api/queries/{req['id']}/results.csv")

    # ---------------------------------------------------------------------- the checks
    assert len(env.llm.requests) == 6 and env.critic_llm.requests, "every AI path was exercised"
    sent_to_ai = json.dumps(env.llm.requests) + json.dumps(env.critic_llm.requests)
    leaked = [m for m in MARKERS if m in sent_to_ai]
    assert not leaked, f"sent to the AI: {leaked}"
    # the AI did get the cleaned dry-run error (so it could repair), with the value blanked out
    assert "No matching signature" in json.dumps(env.llm.requests[1])

    # every message is the catalog prompt, a (redacted) question / feedback / clarification, or the
    # model's own earlier reply: no role carries anything else
    for request in env.llm.requests + env.critic_llm.requests:
        assert {m["role"] for m in request["messages"]} <= {"system", "user", "assistant"}

    # the audit log keeps SQL and metadata, never result values
    db = sqlite3.connect(env.settings.db_path)
    audit = "\n".join(str(row) for row in db.execute("SELECT * FROM query_requests"))
    assert SECRET_RESULT not in audit
