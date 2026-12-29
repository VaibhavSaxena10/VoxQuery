"""The audit log's promises, checked on both backends: SQLite (laptop) and Firestore (Cloud Run).

Firestore is replaced by a small in-memory fake that behaves like it for the calls the store makes,
including the precondition that makes approval single-use. Every test runs on both stores.
"""
import itertools
import operator
from datetime import datetime, timezone

import pytest
from google.api_core import exceptions as gexc

from app.firestore_store import FirestoreStore
from app.store import Store, make_store


# ------------------------------------------------------------------------- fake Firestore
class _Snap:
    def __init__(self, data, update_time):
        self.exists = data is not None
        self._data = dict(data) if data is not None else None
        self.update_time = update_time

    def to_dict(self):
        return dict(self._data) if self._data is not None else None


class _Doc:
    def __init__(self, col, doc_id):
        self.col, self.id = col, doc_id

    def create(self, data):
        if self.id in self.col.docs:
            raise gexc.Conflict("already exists")
        self.col.write(self.id, dict(data))

    def get(self):
        data = self.col.docs.get(self.id)
        return _Snap(data, self.col.times.get(self.id))

    def update(self, data, option=None):
        if self.id not in self.col.docs:
            raise gexc.NotFound("no document")
        if option is not None and option != self.col.times[self.id]:
            raise gexc.FailedPrecondition("changed since read")
        self.col.write(self.id, {**self.col.docs[self.id], **data})


OPS = {"==": operator.eq, ">=": operator.ge, "<": operator.lt, ">": operator.gt, "<=": operator.le}


class _Query:
    def __init__(self, col, rows):
        self.col, self.rows = col, rows

    def where(self, filter):  # noqa: A002 - Firestore's own argument name
        op = OPS[filter.op_string]
        keep = [(i, d) for i, d in self.rows if filter.field_path in d and d[filter.field_path] is not None
                and op(d[filter.field_path], filter.value)]
        return _Query(self.col, keep)

    def order_by(self, field, direction="ASCENDING"):
        rows = sorted(self.rows, key=lambda r: r[1].get(field) or "", reverse=direction == "DESCENDING")
        return _Query(self.col, rows)

    def limit(self, n):
        return _Query(self.col, self.rows[:n])

    def stream(self):
        return [_Snap(d, self.col.times[i]) for i, d in self.rows]


class _Collection(_Query):
    def __init__(self):
        self.docs, self.times, self._clock = {}, {}, itertools.count(1)

    @property
    def rows(self):
        return list(self.docs.items())

    @rows.setter
    def rows(self, _):
        pass

    col = property(lambda self: self)

    def write(self, doc_id, data):
        self.docs[doc_id] = data
        self.times[doc_id] = next(self._clock)

    def document(self, doc_id):
        return _Doc(self, doc_id)


class _Batch:
    def __init__(self):
        self.refs = []

    def delete(self, ref):
        self.refs.append(ref)

    def commit(self):
        for ref in self.refs:
            ref.col.docs.pop(ref.id, None)


class FakeFirestore:
    def __init__(self):
        self.cols = {}

    def collection(self, name):
        return self.cols.setdefault(name, _Collection())

    def write_option(self, last_update_time):
        return last_update_time

    def batch(self):
        return _Batch()


# ----------------------------------------------------------------------------- fixtures
@pytest.fixture(params=["sqlite", "firestore"])
def store(request, tmp_path):
    if request.param == "sqlite":
        return Store(tmp_path / "audit.db")
    return FirestoreStore(FakeFirestore())


def rec(rid, **kw):
    base = {"id": rid, "requested_by": "owner@example.com", "question": f"question {rid}", "status": "pending_review",
            "parameters": {"id_1": "CUS00123"}, "assumptions": ["sale only"], "warnings": [], "trace": []}
    return {**base, **kw}


# -------------------------------------------------------------------------------- tests
def test_insert_get_round_trip_keeps_types(store):
    store.insert(rec("a", edited=True, route={"size": "small"}))
    got = store.get("a")
    assert got["question"] == "question a" and got["parameters"] == {"id_1": "CUS00123"}
    assert got["assumptions"] == ["sale only"] and got["route"] == {"size": "small"} and got["edited"] is True
    assert got["created_at"] and got["updated_at"]
    assert store.get("missing") is None


def test_approval_is_single_use(store):
    store.insert(rec("a"))
    assert store.update("a", {"status": "executing", "reviewer": "me"}, expect_status="pending_review") is True
    assert store.update("a", {"status": "executing", "reviewer": "them"}, expect_status="pending_review") is False
    assert store.get("a")["reviewer"] == "me"
    assert store.update("missing", {"status": "x"}, expect_status="pending_review") is False


def test_firestore_refuses_a_write_if_the_request_changed_after_it_was_read():
    store = FirestoreStore(FakeFirestore())
    store.insert(rec("a"))
    snap = store.col.document("a").get()
    store.col.document("a").update({"note": "someone else got there first"})
    with pytest.raises(gexc.FailedPrecondition):
        store.col.document("a").update({"status": "executing"}, option=snap.update_time)


def test_list_newest_first_and_per_person(store):
    store.insert(rec("a", created_at="2026-12-01T10:00:00+00:00"))
    store.insert(rec("b", created_at="2026-12-02T10:00:00+00:00", requested_by="v@example.com"))
    store.insert(rec("c", created_at="2026-12-03T10:00:00+00:00"))
    assert [r["id"] for r in store.list()] == ["c", "b", "a"]
    assert [r["id"] for r in store.list(limit=2)] == ["c", "b"]
    assert [r["id"] for r in store.list(requested_by="v@example.com")] == ["b"]
    assert store.list(requested_by="nobody@example.com") == []


def test_latest_verdict_only_counts_decided_requests(store):
    store.insert(rec("old", cache_key="k", status="executed", reviewed_at="2026-12-01T10:00:00+00:00"))
    store.insert(rec("new", cache_key="k", status="rejected", reviewed_at="2026-12-02T10:00:00+00:00"))
    store.insert(rec("open", cache_key="k", status="pending_review"))
    assert store.latest_verdict("k")["id"] == "new"
    assert store.latest_verdict("other") is None


def test_counting_ai_requests_for_the_daily_limit(store):
    day = "2026-12-29T00:00:00+00:00"
    store.insert(rec("y", created_at="2026-12-28T23:00:00+00:00", requested_by="v@example.com"))
    store.insert(rec("t1", created_at="2026-12-29T01:00:00+00:00", requested_by="v@example.com"))
    store.insert(rec("t2", created_at="2026-12-29T02:00:00+00:00", requested_by="v@example.com", model="reused"))
    store.insert(rec("t3", created_at="2026-12-29T03:00:00+00:00", requested_by="w@example.com"))
    store.insert(rec("t4", created_at="2026-12-29T04:00:00+00:00"))  # the owner
    assert store.count_ai_requests(day, requested_by="v@example.com") == 1  # yesterday and reused don't count
    assert store.count_ai_requests(day, exclude={"owner@example.com"}) == 2
    assert store.count_ai_requests(day) == 3


def test_old_visitor_history_is_deleted_owner_history_kept(store):
    store.insert(rec("owner-old", created_at="2020-01-01T00:00:00+00:00"))
    store.insert(rec("visitor-old", created_at="2020-01-01T00:00:00+00:00", requested_by="v@example.com"))
    store.insert(rec("visitor-new", created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                     requested_by="v@example.com"))
    assert store.delete_older_than("2026-01-01T00:00:00+00:00", keep={"owner@example.com"}) == 1
    assert {r["id"] for r in store.list()} == {"owner-old", "visitor-new"}


def test_answered_clarifications_are_closed(store):
    store.insert(rec("q", status="needs_clarification"))
    store.insert(rec("child", parent_id="q"))
    store.insert(rec("open", status="needs_clarification"))
    store.close_answered_clarifications()
    assert store.get("q")["status"] == "answered" and store.get("open")["status"] == "needs_clarification"


def test_results_are_never_a_field(store):
    store.insert(rec("a", row_count=3))
    assert not {"rows", "results", "columns"} & set(store.get("a"))


def test_store_backend_setting():
    from app.config import Settings
    with pytest.raises(RuntimeError, match="STORE_BACKEND"):
        make_store(Settings(store_backend="mysql"))


def test_the_whole_workflow_runs_on_firestore(tmp_path):
    from tests.test_llm import ok
    from tests.test_workflow import CITY_SQL, H, approve, ask, build
    env = build(tmp_path, [ok(CITY_SQL)])
    fs = FirestoreStore(FakeFirestore())
    env.client.app.state.services.queries.store = fs
    req = ask(env)
    assert fs.get(req["id"])["status"] == "pending_review"
    r = approve(env, req)
    assert r.status_code == 200 and r.json()["request"]["status"] == "executed"
    assert approve(env, req).status_code == 409  # single use, on Firestore too
    assert [x["id"] for x in env.client.get("/api/queries").json()] == [req["id"]]
    stored = fs.col.docs[req["id"]]
    assert "Secret-Result-Value-42" not in str(stored)  # results never reach the audit log
    assert env.client.get(f"/api/queries/{req['id']}/results.csv", headers=H).status_code == 200


def test_every_record_has_the_same_fields_on_both_stores(tmp_path):
    """A request that failed early has few fields set. The screen reads all of them (e.g. tables_used.length),
    so Firestore must return the same full shape as SQLite: empty lists and nulls, never missing keys."""
    sparse = {"id": "f", "requested_by": "v@example.com", "question": "q", "status": "failed", "error": "HTTP 400"}
    sq, fs = Store(tmp_path / "a.db"), FirestoreStore(FakeFirestore())
    sq.insert(dict(sparse)); fs.insert(dict(sparse))
    a, b = sq.get("f"), fs.get("f")
    assert set(a) == set(b)
    assert {k: (type(v).__name__, v if v in ([], {}, None) else "set") for k, v in a.items() if k not in ("created_at", "updated_at")} == \
           {k: (type(v).__name__, v if v in ([], {}, None) else "set") for k, v in b.items() if k not in ("created_at", "updated_at")}
    assert b["tables_used"] == [] and b["sensitive_tables"] == [] and b["reused_from"] is None
    assert fs.list()[0]["tables_used"] == []
