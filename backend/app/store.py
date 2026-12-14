"""Audit log: every question, the AI's SQL, what the human approved or rejected, and how it ran.

Stores SQL and metadata only. Query results are never written here.
One row per request; status moves forward only:

    needs_clarification | generation_failed | pending_review -> rejected
                                              pending_review -> executing -> executed | failed
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

JSON_FIELDS = {"parameters", "llm_errors", "assumptions", "tables_used", "sensitive_tables",
               "guard_notes", "warnings"}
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
    error               TEXT              -- generation or execution error, for the human
);
CREATE INDEX IF NOT EXISTS ix_requests_created ON query_requests (created_at);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        with self._conn() as c:
            c.executescript(SCHEMA)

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

    def list(self, limit: int = 50) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM query_requests ORDER BY created_at DESC, rowid DESC LIMIT ?",
                             (limit,)).fetchall()
        return [_decode(dict(r)) for r in rows]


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
