"""Audit log in Firestore, for Cloud Run (its disk is wiped on every restart).

Same methods and the same promises as store.Store (SQLite), so the rest of the app doesn't know which
one it has:
  - SQL and metadata only, never query results
  - update(..., expect_status=...) is atomic: the write carries a precondition on the document's
    last update time, so two approvals at once can't both win
  - one document per request, named by its id, in the collection FIRESTORE_COLLECTION

Queries filter on one field at a time and sort in Python, so Firestore needs no composite indexes
(nothing to create or keep in sync). The amounts are tiny: today's requests, one person's requests,
or one question's earlier versions.
"""
from __future__ import annotations

from google.api_core import exceptions as gexc

from .store import _decode, _encode, columns, now

DECIDED = ("executed", "failed", "rejected")


def _filter(field: str, op: str, value):
    from google.cloud.firestore_v1.base_query import FieldFilter
    return FieldFilter(field, op, value)


class FirestoreStore:
    def __init__(self, client, collection: str = "query_requests"):
        self.client = client
        self.col = client.collection(collection)
        self._blank = columns()

    def _read(self, data: dict) -> dict:
        """A stored request with every field present, exactly as SQLite returns it.
        Firestore leaves out fields that were never set; the screen expects them (empty lists, nulls)."""
        row = _decode(dict(data))
        for k, empty in self._blank.items():
            if row.get(k) is None:
                row[k] = type(empty)() if empty is not None else None  # a fresh [] / {}, never shared
        return row

    # ------------------------------------------------------------------ one request
    def insert(self, record: dict) -> None:
        record = {**record, "created_at": record.get("created_at") or now(), "updated_at": now()}
        self.col.document(record["id"]).create(_encode(record))  # fails if the id already exists

    def get(self, request_id: str) -> dict | None:
        snap = self.col.document(request_id).get()
        return self._read(snap.to_dict()) if snap.exists else None

    def update(self, request_id: str, fields: dict, *, expect_status: str | None = None) -> bool:
        ref = self.col.document(request_id)
        row = _encode({**fields, "updated_at": now()})
        if expect_status is None:
            try:
                ref.update(row)
                return True
            except gexc.NotFound:
                return False
        snap = ref.get()
        if not snap.exists or snap.to_dict().get("status") != expect_status:
            return False
        try:  # only if nobody changed it since we read it: makes approval single-use
            ref.update(row, option=self.client.write_option(last_update_time=snap.update_time))
            return True
        except (gexc.FailedPrecondition, gexc.Aborted, gexc.NotFound):
            return False

    # ------------------------------------------------------------------ queries
    def _where(self, field: str, op: str, value) -> list[dict]:
        return [self._read(s.to_dict()) for s in self.col.where(filter=_filter(field, op, value)).stream()]

    @staticmethod
    def _newest_first(rows: list[dict], key=lambda r: r.get("created_at") or "") -> list[dict]:
        return sorted(rows, key=key, reverse=True)

    def latest_verdict(self, cache_key: str) -> dict | None:
        rows = [r for r in self._where("cache_key", "==", cache_key) if r.get("status") in DECIDED]
        rows = self._newest_first(rows, key=lambda r: r.get("reviewed_at") or r.get("created_at") or "")
        return rows[0] if rows else None

    def list(self, limit: int = 50, requested_by: str | None = None) -> list[dict]:
        if requested_by is not None:
            return self._newest_first(self._where("requested_by", "==", requested_by))[:limit]
        from google.cloud.firestore import Query
        snaps = self.col.order_by("created_at", direction=Query.DESCENDING).limit(limit).stream()
        return [self._read(s.to_dict()) for s in snaps]

    def count_ai_requests(self, since: str, *, requested_by: str | None = None,
                          exclude: set[str] | frozenset[str] = frozenset()) -> int:
        n = 0
        for r in self._where("created_at", ">=", since):
            if (r.get("model") or "") == "reused":
                continue
            if requested_by is not None and r.get("requested_by") != requested_by:
                continue
            if r.get("requested_by") in exclude:
                continue
            n += 1
        return n

    # ------------------------------------------------------------------ housekeeping
    def delete_older_than(self, cutoff: str, *, keep: set[str] | frozenset[str]) -> int:
        old = [r["id"] for r in self._where("created_at", "<", cutoff) if r.get("requested_by") not in keep]
        for start in range(0, len(old), 400):  # Firestore batches hold up to 500 writes
            batch = self.client.batch()
            for rid in old[start:start + 400]:
                batch.delete(self.col.document(rid))
            batch.commit()
        return len(old)

    def close_answered_clarifications(self) -> None:
        for r in self._where("status", "==", "needs_clarification"):
            if self._where("parent_id", "==", r["id"]):
                self.update(r["id"], {"status": "answered"}, expect_status="needs_clarification")

    def backfill_cache_keys(self, key_fn) -> None:
        """Nothing to do: every request stored here was written with its cache key."""
