"""VoxQuery HTTP API.

    GET  /api/health                     read-only connection report
    GET  /api/schema, /api/schema/prompt what the AI is allowed to know
    GET  /api/limits                     row / cost / retention limits the review screen shows
    POST /api/try                        what the guard / redactor does with some text (nothing sent, run or stored)
    POST /api/queries                    ask a question -> SQL for review (nothing runs)
    GET  /api/queries                    history (audit log)
    GET  /api/queries/{id}               one request
    POST /api/queries/{id}/check         guard + dry run of edited SQL (nothing runs)
    POST /api/queries/{id}/approve       the human approval: re-checks, runs, returns results
    POST /api/queries/{id}/reject        reject, optionally regenerate with your feedback
    POST /api/queries/{id}/clarify       answer the AI's clarifying question
    GET  /api/queries/{id}/results.csv   CSV of results you just ran (kept in memory briefly)

Local-only protection (there is no login until phase 2):
  - the server binds to 127.0.0.1 (see __main__.py)
  - Host must be localhost / 127.0.0.1 (blocks DNS-rebinding tricks)
  - state-changing requests need the header X-VoxQuery: 1 and, if sent, a localhost Origin.
    A web page on another site can't add that header without a CORS preflight, which we never
    allow, so it can't make your browser approve or run queries.
"""
from __future__ import annotations

import csv
import io
from functools import cached_property
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .bq import QueryResult, check_connection, get_client
from .catalog import Catalog, load_catalog
from .config import Settings, get_settings
from .critic import Critic
from .llm import SqlGenerator
from .redact import redact
from .service import QueryService, ServiceError
from .sql_guard import GuardError, check_sql
from .store import Store

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# Never returned by the API: real values behind @placeholders stay on the server.
PRIVATE_FIELDS = {"parameters"}
# /api/try treats text starting with one of these as SQL, anything else as a question.
SQL_STARTS = {"SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "MERGE", "DROP", "CREATE", "ALTER", "TRUNCATE",
              "GRANT", "REVOKE", "CALL", "EXPORT", "LOAD", "DECLARE", "BEGIN", "EXECUTE"}


# ------------------------------------------------------------------------------ wiring
class Services:
    """Built lazily so the app starts (and /api/schema works) even before keys/credentials exist."""

    def __init__(self, settings: Settings, catalog: Catalog):
        self.settings, self.catalog = settings, catalog

    @cached_property
    def bq(self):
        return get_client(self.settings)

    @cached_property
    def queries(self) -> QueryService:
        from .bq import dry_run

        bq = self.bq
        generator = SqlGenerator(self.settings, self.catalog,
                                 dry_run=lambda g, p: dry_run(bq, g.physical_sql, p))
        critic = Critic(self.settings, self.catalog)
        return QueryService(self.settings, self.catalog, Store(self.settings.db_path), bq, generator, critic)


# ----------------------------------------------------------------------------- bodies
class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    fresh: bool = False  # skip reuse of approved SQL; always ask the AI


class TryBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class CheckBody(BaseModel):
    sql: str = Field(min_length=1, max_length=20000)


class ApproveBody(BaseModel):
    sql: str = Field(min_length=1, max_length=20000)
    review_hash: str
    confirm_explanation: bool = False
    reason: str | None = Field(default=None, max_length=1000)


class RejectBody(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    regenerate: bool = False


class ClarifyBody(BaseModel):
    answer: str = Field(min_length=1, max_length=1000)


def _hostname(value: str | None) -> str:
    """'127.0.0.1:8000' -> '127.0.0.1', '[::1]:8000' -> '[::1]', 'localhost' -> 'localhost'."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        return value.split("]", 1)[0] + "]"
    return value.rsplit(":", 1)[0] if ":" in value else value


def public(rec: dict | None) -> dict | None:
    if rec is None:
        return None
    out = {k: v for k, v in rec.items() if k not in PRIVATE_FIELDS}
    out["parameter_names"] = sorted(rec.get("parameters") or {})
    return out


def results_json(r: QueryResult | None) -> dict | None:
    if r is None:
        return None
    return {"columns": r.columns, "rows": r.rows, "row_count": r.row_count, "total_rows": r.total_rows,
            "truncated": r.truncated, "bytes_processed": r.bytes_processed, "bytes_billed": r.bytes_billed,
            "cache_hit": r.cache_hit, "job_id": r.job_id, "duration_ms": r.duration_ms}


# -------------------------------------------------------------------------------- app
def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or get_settings()
    services = services or Services(settings, load_catalog(settings))  # catalog errors fail at startup
    catalog = services.catalog
    app = FastAPI(title="VoxQuery", version="0.6.0")
    app.state.services = services

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        if _hostname(request.headers.get("host")) not in LOCAL_HOSTS:
            return JSONResponse({"detail": "VoxQuery only accepts requests to localhost"}, status_code=403)
        if request.method not in SAFE_METHODS:
            if request.headers.get("x-voxquery") != "1":
                return JSONResponse({"detail": "missing X-VoxQuery header"}, status_code=403)
            origin = request.headers.get("origin")
            if origin and _hostname(origin.split("://", 1)[-1]) not in LOCAL_HOSTS:
                return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(ServiceError)
    async def service_error(_: Request, e: ServiceError):
        return JSONResponse({"detail": e.message, "problems": e.problems}, status_code=e.status)

    # --- catalog / health
    @app.get("/api/health")
    def health() -> dict:
        return check_connection(settings, catalog.physical_id("listings"), services.bq).to_dict()

    @app.get("/api/schema")
    def schema() -> dict:
        return catalog.to_public_dict()

    @app.get("/api/schema/prompt", response_class=PlainTextResponse)
    def schema_prompt() -> str:
        return catalog.to_prompt()

    @app.get("/api/limits")
    def limits() -> dict:
        return {"max_bytes_billed": settings.max_bytes_billed, "max_rows": settings.max_rows,
                "default_limit": settings.default_limit, "results_ttl_s": settings.results_ttl_s}

    @app.post("/api/try")
    def try_it(body: TryBody) -> dict:
        """The real guard and redactor on any text. No AI call, no BigQuery, nothing stored."""
        text = body.text.strip()
        if text.split(None, 1)[0:1] and text.split(None, 1)[0].rstrip(";").upper() in SQL_STARTS:
            try:
                r = check_sql(text, catalog, default_limit=settings.default_limit, max_rows=settings.max_rows)
            except GuardError as e:
                return {"kind": "sql", "ok": False, "problems": e.problems, "notes": []}
            return {"kind": "sql", "ok": True, "problems": [], "notes": r.notes}
        red = redact(text)
        return {"kind": "question", "redacted": red.text, "hidden": len(red.values)}

    # --- workflow
    @app.post("/api/queries")
    def ask(body: AskBody) -> dict:
        return public(services.queries.ask(body.question, fresh=body.fresh))

    @app.get("/api/queries")
    def history(limit: int = 50) -> list[dict]:
        return [public(r) for r in services.queries.store.list(min(max(limit, 1), 500))]

    @app.get("/api/queries/{request_id}")
    def get_one(request_id: str) -> dict:
        return public(services.queries._get(request_id))

    @app.post("/api/queries/{request_id}/check")
    def check(request_id: str, body: CheckBody) -> dict:
        r = services.queries.check(request_id, body.sql)
        return {"ok": True, "sql": r.sql, "tables": r.tables, "sensitive_tables": r.sensitive_tables,
                "notes": r.notes, "estimated_bytes": r.estimated_bytes}

    @app.post("/api/queries/{request_id}/approve")
    def approve(request_id: str, body: ApproveBody) -> dict:
        rec, result = services.queries.approve(request_id, sql=body.sql, review_hash=body.review_hash,
                                               confirm_explanation=body.confirm_explanation, reason=body.reason)
        return {"request": public(rec), "results": results_json(result)}

    @app.post("/api/queries/{request_id}/reject")
    def reject(request_id: str, body: RejectBody) -> dict:
        rec, new = services.queries.reject(request_id, reason=body.reason, regenerate=body.regenerate)
        return {"request": public(rec), "regenerated": public(new)}

    @app.post("/api/queries/{request_id}/clarify")
    def clarify(request_id: str, body: ClarifyBody) -> dict:
        return public(services.queries.clarify(request_id, body.answer))

    @app.get("/api/queries/{request_id}/results.csv")
    def results_csv(request_id: str) -> Response:
        services.queries._get(request_id)
        r = services.queries.results.get(request_id)
        if r is None:
            return JSONResponse({"detail": "results are no longer in memory; run the query again"}, status_code=410)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([c["name"] for c in r.columns])
        w.writerows(r.rows)
        return Response("﻿" + buf.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="voxquery-{request_id[:8]}.csv"'})

    # --- the review screen (built with `npm run build` in frontend/); API routes above take priority
    if FRONTEND_DIST.is_dir():
        app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")

    return app


app = create_app()
