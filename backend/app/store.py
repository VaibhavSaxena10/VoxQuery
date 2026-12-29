"""Audit log: every question, the AI's SQL, what the human approved or rejected, and how it ran.

Stores SQL and metadata only. Query results are never written here.
One row per request; status moves forward only:

    needs_clarification -> answered (the answer starts a new request, whose parent_id points back)
    generation_failed | pending_review -> rejected
                                              pending_review -> executing -> executed | failed
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

JSON_FIELDS = {"parameters", "llm_errors", "assumptions", "tables_used", "sensitive_tables",
               "guard_notes", "warnings", "route", "trace"}
BOOL_FIELDS = {"edited"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS query_requests (
    id                  TEXT PRIMARY KEY,
    parent_id           TEXT,             -- set when regenerated after a rejection / clarification
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    requested_by        TEXT NOT NULL,
    question            TEXT NOT NULL,    -- as typed (stays local)
    redacted_question   TEXT,             -- what the AI saw
    parameters          TEXT NOT NULL DEFAULT '{}',  -- placeholder -> value (stays local)
    status              TEXT NOT NULL,
    model               TEXT,
    attempts            INTEGER,
    latency_ms          INTEGER,
    llm_errors          TEXT NOT NULL DEFAULT '[]',
    llm_sql             TEXT,             -- the AI's SQL after the guard (what the reviewer saw)
    review_hash         TEXT,             -- sha256 of llm_sql: proves which version was reviewed
    explanation         TEXT,
    assumptions         TEXT NOT NULL DEFAULT '[]',
    clarifying_question TEXT,
    tables_used         TEXT NOT NULL DEFAULT '[]',
    sensitive_tables    TEXT NOT NULL DEFAULT '[]',
    guard_notes         TEXT NOT NULL DEFAULT '[]',
    estimated_bytes     INTEGER,
    warnings            TEXT NOT NULL DEFAULT '[]',  -- rule + AI critic warnings
    final_sql           TEXT,             -- exactly what ran (after the guard re-check)
    final_sql_hash      TEXT,
    edited              INTEGER,          -- 1 if the reviewer changed the SQL
    reviewer            TEXT,
    reviewed_at         TEXT,
    review_reason       TEXT,             -- why (required for sensitive tables) / rejection reason
    bytes_processed     INTEGER,
    bytes_billed        INTEGER,
    row_count           INTEGER,
    total_rows          INTEGER,
    job_id              TEXT,
    duration_ms         INTEGER,
    error               TEXT,             -- generation or execution error, for the human
    cache_key           TEXT,             -- sha256 of the normalised redacted question (SQL reuse)
    reused_from         TEXT              -- id of the approved request whose SQL was reused (no AI call)
    route               TEXT              -- orchestrator: size chosen, why, and whether it moved up
    trace               TEXT              -- one entry per AI call and check: time, tokens, cost (see trace.py)
);
CREATE INDEX IF NOT EXISTS ix_requests_created ON query_requests (created_at);
"""
# Columns added after the first release: added to existing databases on start-up.
MIGRATIONS = {"cache_key": "TEXT", "reused_from": "TEXT", "route": "TEXT", "trace": "TEXT"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        with self._conn() as c:
            c.executescript(SCHEMA)
            have = {r[1] for r in c.execute("PRAGMA table_info(query_requests)")}
            for col, kind in MIGRATIONS.items():
                if col not in have:
                    c.execute(f"ALTER TABLE query_requests ADD COLUMN {col} {kind}")
            c.execute("CREATE INDEX IF NOT EXISTS ix_requests_cache ON query_requests (cache_key, created_at)")

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def insert(self, record: dict) -> None:
        record = {**record, "created_at": record.get("created_at") or now(), "updated_at": now()}
        row = _encode(record)
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        with self._conn() as c:
            c.execute(f"INSERT INTO query_requests ({cols}) VALUES ({marks})", list(row.values()))

    def get(self, request_id: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM query_requests WHERE id = ?", (request_id,)).fetchone()
        return _decode(dict(row)) if row else None

    def update(self, request_id: str, fields: dict, *, expect_status: str | None = None) -> bool:
        """Atomic: with expect_status, the update only happens if the row is still in that status.
        This is what makes approval single-use (two concurrent approvals: exactly one wins)."""
        row = _encode({**fields, "updated_at": now()})
        sets = ", ".join(f"{k} = ?" for k in row)
        sql = f"UPDATE query_requests SET {sets} WHERE id = ?"
        args = [*row.values(), request_id]
        if expect_status is not None:
            sql += " AND status = ?"
            args.append(expect_status)
        with self._conn() as c:
            return c.execute(sql, args).rowcount == 1

    def latest_verdict(self, cache_key: str) -> dict | None:
        """The most recent request for this question that a human decided on and that finished:
        executed (approved and ran), failed (approved, then failed to run) or rejected."""
        with self._conn() as c:
            row = c.execute(
                "SELECT * FROM query_requests WHERE cache_key = ? AND status IN ('executed', 'failed', 'rejected') "
                "ORDER BY COALESCE(reviewed_at, created_at) DESC, rowid DESC LIMIT 1", (cache_key,)).fetchone()
        return _decode(dict(row)) if row else None

    def delete_older_than(self, cutoff: str, *, keep: set[str] | frozenset[str]) -> int:
        """Delete requests created before `cutoff` (ISO time), except those by people in `keep`."""
        sql = "DELETE FROM query_requests WHERE created_at < ?"
        args: list = [cutoff]
        if keep:
            sql += f" AND requested_by NOT IN ({', '.join('?' for _ in keep)})"
            args.extend(sorted(keep))
        with self._conn() as c:
            return c.execute(sql, args).rowcount

    def close_answered_clarifications(self) -> None:
        """Requests answered before "answered" existed: still marked needs_clarification, but a follow-up
        request (parent_id) already carries the answer."""
        with self._conn() as c:
            c.execute("UPDATE query_requests SET status = 'answered' WHERE status = 'needs_clarification' "
                      "AND id IN (SELECT parent_id FROM query_requests WHERE parent_id IS NOT NULL)")

    def backfill_cache_keys(self, key_fn) -> None:
        """Give requests made before SQL reuse existed their cache key (from the redacted question)."""
        with self._conn() as c:
            rows = c.execute("SELECT id, redacted_question FROM query_requests "
                             "WHERE cache_key IS NULL AND redacted_question IS NOT NULL").fetchall()
            c.executemany("UPDATE query_requests SET cache_key = ? WHERE id = ?",
                          [(key_fn(r["redacted_question"]), r["id"]) for r in rows])

    def list(self, limit: int = 50, requested_by: str | None = None) -> list[dict]:
        """Newest first. With requested_by, only that person's requests (visitors see only their own)."""
        where, args = ("WHERE requested_by = ? ", [requested_by]) if requested_by is not None else ("", [])
        with self._conn() as c:
            rows = c.execute(f"SELECT * FROM query_requests {where}ORDER BY created_at DESC, rowid DESC LIMIT ?",
                             (*args, limit)).fetchall()
        return [_decode(dict(r)) for r in rows]

    def count_ai_requests(self, since: str, *, requested_by: str | None = None,
                          exclude: set[str] | frozenset[str] = frozenset()) -> int:
        """Requests since `since` (ISO time) that called the AI: everything except reused approved SQL.
        With requested_by, only that person's; exclude leaves people out (owners, for the visitors' total)."""
        sql = "SELECT COUNT(*) FROM query_requests WHERE created_at >= ? AND COALESCE(model, '') != 'reused'"
        args: list = [since]
        if requested_by is not None:
            sql += " AND requested_by = ?"
            args.append(requested_by)
        if exclude:
            sql += f" AND requested_by NOT IN ({', '.join('?' for _ in exclude)})"
            args.extend(sorted(exclude))
        with self._conn() as c:
            return c.execute(sql, args).fetchone()[0]


def make_store(settings):
    """The audit log the settings ask for: SQLite (default) or Firestore."""
    if settings.store_backend == "sqlite":
        return Store(settings.db_path)
    if settings.store_backend == "firestore":
        from google.cloud import firestore

        from .bq import get_credentials
        from .firestore_store import FirestoreStore
        creds = get_credentials(settings, scopes=["https://www.googleapis.com/auth/datastore"])
        client = firestore.Client(project=settings.gcp_project, database=settings.firestore_database,
                                  credentials=creds)
        return FirestoreStore(client, settings.firestore_collection)
    raise RuntimeError(f"STORE_BACKEND must be 'sqlite' or 'firestore', not {settings.store_backend!r}")


def columns() -> dict[str, object]:
    """Every field a stored request has, with the value an unset one reads as (what SQLite returns).
    Other stores fill missing fields from this, so every record has the same shape for the screen."""
    c = sqlite3.connect(":memory:")
    try:
        c.executescript(SCHEMA)
        have = {r[1] for r in c.execute("PRAGMA table_info(query_requests)")}
        for col, kind in MIGRATIONS.items():
            if col not in have:
                c.execute(f"ALTER TABLE query_requests ADD COLUMN {col} {kind}")
        info = c.execute("PRAGMA table_info(query_requests)").fetchall()  # (cid, name, type, notnull, default, pk)
    finally:
        c.close()
    out: dict[str, object] = {}
    for _, name, _, _, default, _ in info:
        if default is None or name not in JSON_FIELDS:
            out[name] = None
        else:  # e.g. tables_used DEFAULT '[]'
            out[name] = json.loads(default.strip("'"))
    return out


def _encode(record: dict) -> dict:
    out = {}
    for k, v in record.items():
        if k in JSON_FIELDS:
            v = json.dumps(v if v is not None else ({} if k == "parameters" else []))
        elif k in BOOL_FIELDS and v is not None:
            v = int(bool(v))
        out[k] = v
    return out


def _decode(row: dict) -> dict:
    for k in JSON_FIELDS:
        if row.get(k) is not None:
            row[k] = json.loads(row[k])
    for k in BOOL_FIELDS:
        if row.get(k) is not None:
            row[k] = bool(row[k])
    return row
