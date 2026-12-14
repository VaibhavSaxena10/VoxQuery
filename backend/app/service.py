"""The VoxQuery workflow, independent of HTTP: ask -> (check) -> approve | reject.

Approval rules (the human layer):
  - the request must still be pending_review, and approval is single-use (atomic status change)
  - review_hash must match: the reviewer approves the version they actually saw, not a newer one
  - the reviewer must confirm the explanation matches their question
  - queries touching sensitive (customer) tables need a stated reason
  - whatever SQL is approved (edited or not) is re-checked by the guard and dry-run before running;
    final_sql_hash records exactly what ran
  - the reviewer identity comes from server config, never from the request
Results are returned to the caller and kept briefly in memory for CSV export; never in the audit log,
never sent to the LLM.
"""
from __future__ import annotations

import hashlib
import threading
import time
import uuid
from dataclasses import dataclass

from google.cloud import bigquery

from .bq import QueryError, QueryResult, check_connection, dry_run, execute, first_line
from .catalog import Catalog
from .config import Settings
from .critic import Critic
from .llm import LLMError, SqlGenerator
from .sql_guard import GuardError, GuardResult, check_sql
from .store import Store, now

CONNECTION_CHECK_TTL_S = 600


class ServiceError(Exception):
    def __init__(self, status: int, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.status, self.message, self.problems = status, message, problems or []


def sql_hash(sql: str) -> str:
    return hashlib.sha256(sql.strip().encode("utf-8")).hexdigest()


@dataclass
class CheckResult:
    sql: str
    tables: list[str]
    sensitive_tables: list[str]
    notes: list[str]
    estimated_bytes: int


class ResultsCache:
    """Short-lived, in-memory only. Lets the reviewer download a CSV of what they just ran."""

    def __init__(self, ttl_s: int, max_items: int = 50):
        self.ttl_s, self.max_items = ttl_s, max_items
        self._items: dict[str, tuple[float, QueryResult]] = {}
        self._lock = threading.Lock()

    def put(self, key: str, result: QueryResult) -> None:
        with self._lock:
            self._items[key] = (time.monotonic(), result)
            while len(self._items) > self.max_items:
                self._items.pop(next(iter(self._items)))

    def get(self, key: str) -> QueryResult | None:
        with self._lock:
            item = self._items.get(key)
            if item and time.monotonic() - item[0] < self.ttl_s:
                return item[1]
            self._items.pop(key, None)
            return None


class QueryService:
    def __init__(self, settings: Settings, catalog: Catalog, store: Store, bq: bigquery.Client,
                 generator: SqlGenerator, critic: Critic):
        self.settings, self.catalog, self.store, self.bq = settings, catalog, store, bq
        self.generator, self.critic = generator, critic
        self.results = ResultsCache(settings.results_ttl_s)
        self._connection_ok_at = 0.0

    # ------------------------------------------------------------------------------- ask
    def ask(self, question: str, *, parent_id: str | None = None, previous_sql: str | None = None,
            feedback: str | None = None) -> dict:
        question = question.strip()
        if not question:
            raise ServiceError(400, "question is empty")
        rec: dict = {"id": uuid.uuid4().hex, "parent_id": parent_id, "requested_by": self.settings.local_user,
                     "question": question}
        try:
            g = self.generator.generate(question, previous_sql=previous_sql, reviewer_feedback=feedback)
        except LLMError as e:
            rec.update(status="generation_failed", error=str(e)[:1000])
            self.store.insert(rec)
            return self.store.get(rec["id"])

        a = g.answer
        rec.update(redacted_question=g.redacted_question, parameters=g.parameters, model=g.model,
                   attempts=g.attempts, latency_ms=g.latency_ms, llm_errors=g.errors,
                   assumptions=a.assumptions)
        if a.status == "clarify":
            rec.update(status="needs_clarification", clarifying_question=a.clarifying_question)
        else:
            gr = g.guard
            warnings = self.critic.review(redacted_question=g.redacted_question, sql=gr.sql,
                                          explanation=a.explanation, assumptions=a.assumptions)
            rec.update(status="pending_review", llm_sql=gr.sql, review_hash=sql_hash(gr.sql),
                       explanation=a.explanation, tables_used=gr.tables, sensitive_tables=gr.sensitive_tables,
                       guard_notes=gr.notes, estimated_bytes=g.estimated_bytes,
                       warnings=[w.model_dump() for w in warnings])
        self.store.insert(rec)
        return self.store.get(rec["id"])

    # ----------------------------------------------------------------------------- check
    def check(self, request_id: str, sql: str) -> CheckResult:
        """Guard + dry run of SQL the reviewer is editing. Runs nothing, changes nothing."""
        rec = self._get(request_id)
        gr = self._guard(sql, rec)
        return CheckResult(gr.sql, gr.tables, gr.sensitive_tables, gr.notes, self._dry_run(gr, rec))

    # --------------------------------------------------------------------------- approve
    def approve(self, request_id: str, *, sql: str, review_hash: str, confirm_explanation: bool,
                reason: str | None = None) -> tuple[dict, QueryResult | None]:
        rec = self._get(request_id)
        if rec["status"] != "pending_review":
            raise ServiceError(409, f"request is {rec['status']}, not pending_review")
        if review_hash != rec["review_hash"]:
            raise ServiceError(409, "this is not the version you reviewed; reload the request")
        if not confirm_explanation:
            raise ServiceError(400, "confirm that the explanation matches your question before approving")
        self._require_read_only_connection()

        gr = self._guard(sql, rec)
        if gr.sensitive_tables and not (reason or "").strip():
            raise ServiceError(400, f"a reason is required for queries on {', '.join(gr.sensitive_tables)}")
        self._dry_run(gr, rec)  # fails fast with a clear error before anything is marked approved

        claimed = self.store.update(request_id, {
            "status": "executing", "final_sql": gr.sql, "final_sql_hash": sql_hash(gr.sql),
            "edited": sql_hash(gr.sql) != rec["review_hash"], "reviewer": self.settings.local_user,
            "reviewed_at": now(), "review_reason": (reason or "").strip() or None,
            "tables_used": gr.tables, "sensitive_tables": gr.sensitive_tables,
        }, expect_status="pending_review")
        if not claimed:
            raise ServiceError(409, "this request was already approved or rejected")

        try:
            result = execute(self.bq, gr.physical_sql, rec["parameters"],
                             max_bytes_billed=self.settings.max_bytes_billed,
                             max_rows=self.settings.max_rows, timeout_s=self.settings.query_timeout_s)
        except QueryError as e:
            self.store.update(request_id, {"status": "failed", "error": str(e)[:1000]})
            return self.store.get(request_id), None

        self.store.update(request_id, {
            "status": "executed", "bytes_processed": result.bytes_processed, "bytes_billed": result.bytes_billed,
            "row_count": result.row_count, "total_rows": result.total_rows, "job_id": result.job_id,
            "duration_ms": result.duration_ms,
        })
        self.results.put(request_id, result)
        return self.store.get(request_id), result

    # ---------------------------------------------------------------------------- reject
    def reject(self, request_id: str, *, reason: str, regenerate: bool = False) -> tuple[dict, dict | None]:
        """Reject the SQL. With regenerate, the reason is sent (redacted) to the AI as feedback."""
        rec = self._get(request_id)
        if not reason.strip():
            raise ServiceError(400, "give a reason for rejecting")
        ok = self.store.update(request_id, {"status": "rejected", "reviewer": self.settings.local_user,
                                            "reviewed_at": now(), "review_reason": reason.strip()},
                               expect_status="pending_review")
        if not ok:
            raise ServiceError(409, f"request is {rec['status']}, not pending_review")
        new = None
        if regenerate:
            new = self.ask(rec["question"], parent_id=request_id, previous_sql=rec["llm_sql"], feedback=reason)
        return self.store.get(request_id), new

    def clarify(self, request_id: str, answer: str) -> dict:
        """Answer the AI's clarifying question: asks again with the original question plus the answer."""
        rec = self._get(request_id)
        if rec["status"] != "needs_clarification":
            raise ServiceError(409, f"request is {rec['status']}, not needs_clarification")
        if not answer.strip():
            raise ServiceError(400, "answer is empty")
        return self.ask(f"{rec['question']}\n(Clarification: {rec['clarifying_question']} -> {answer.strip()})",
                        parent_id=request_id)

    # --------------------------------------------------------------------------- helpers
    def _get(self, request_id: str) -> dict:
        rec = self.store.get(request_id)
        if rec is None:
            raise ServiceError(404, "no such request")
        return rec

    def _guard(self, sql: str, rec: dict) -> GuardResult:
        try:
            return check_sql(sql, self.catalog, allowed_parameters=set(rec.get("parameters") or {}),
                             default_limit=self.settings.default_limit, max_rows=self.settings.max_rows)
        except GuardError as e:
            raise ServiceError(400, "blocked by the SQL guard", e.problems) from e

    def _dry_run(self, gr: GuardResult, rec: dict) -> int:
        try:
            est = dry_run(self.bq, gr.physical_sql, rec.get("parameters") or {})
        except Exception as e:  # noqa: BLE001 - shown to the human only
            raise ServiceError(400, f"BigQuery rejected the SQL: {first_line(str(e))[:300]}") from e
        if est > self.settings.max_bytes_billed:
            raise ServiceError(400, f"query would scan {est / 1e6:.1f} MB, over the "
                                    f"{self.settings.max_bytes_billed / 1e6:.0f} MB limit")
        return est

    def _require_read_only_connection(self) -> None:
        if time.monotonic() - self._connection_ok_at < CONNECTION_CHECK_TTL_S:
            return
        report = check_connection(self.settings, self.catalog.physical_id("listings"), self.bq)
        if not report.ok:
            raise ServiceError(503, "not connected read-only: " + "; ".join(report.problems))
        self._connection_ok_at = time.monotonic()
