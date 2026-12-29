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

    GET  /api/auth/config                login mode and Google client ID (public)
    POST /api/auth/login                 exchange a Google ID token for a session cookie (public)
    POST /api/auth/logout                end the session (public)
    GET  /api/auth/me                    who you are and how many questions you have left today

Protection:
  - AUTH_MODE=local (default): no login, so the server only runs on 127.0.0.1 (see __main__.py)
  - AUTH_MODE=google: Sign in with Google (see auth.py). Every /api route except the auth ones needs a
    session, and so do the app's own files: before sign-in a browser only gets the small login page.
    Visitors see only their own requests and have a daily limit of AI questions.
  - Host must be one we serve (localhost, or ALLOWED_HOSTS): blocks DNS-rebinding tricks
  - state-changing requests need the header X-VoxQuery: 1 and, if sent, an Origin we serve.
    A web page on another site can't add that header without a CORS preflight, which we never
    allow, so it can't make your browser approve or run queries.
  - security headers on every response (CSP, no framing, no sniffing, HSTS when signed-in mode)
"""
from __future__ import annotations

import csv
import io
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .auth import (COOKIE, AuthError, LimitReached, Quota, User, check_auth_settings, local_user,
                   make_session, read_session, user_from_claims, verify_google_token)
from .bq import QueryResult, check_connection, get_client
from .catalog import Catalog, load_catalog
from .config import Settings, get_settings
from .critic import Critic
from .llm import SqlGenerator
from .redact import redact
from .service import QueryService, ServiceError
from .sql_guard import GuardError, check_sql
from .store import make_store

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
LOGIN_DIR = Path(__file__).resolve().parent / "login"
# Reachable without signing in: the login page and the routes it calls.
PUBLIC_PATHS = {"/login", "/login.js", "/login.css", "/api/auth/config", "/api/auth/login", "/api/auth/logout"}
CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://accounts.google.com/gsi/client",
    "style-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/style",
    "frame-src https://accounts.google.com/gsi/",
    "connect-src 'self' https://accounts.google.com/gsi/",
    "img-src 'self' data: https://*.googleusercontent.com",
    "font-src 'self' data:",
    "object-src 'none'", "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'",
])
LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]", "testserver"}
LOOPBACK_IPS = {"127.0.0.1", "[::1]"}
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
    def quota(self) -> Quota:
        return Quota(self.settings, self.queries.store)

    @cached_property
    def queries(self) -> QueryService:
        from .bq import dry_run

        bq = self.bq
        generator = SqlGenerator(self.settings, self.catalog,
                                 dry_run=lambda g, p: dry_run(bq, g.physical_sql, p))
        critic = Critic(self.settings, self.catalog)
        return QueryService(self.settings, self.catalog, make_store(self.settings), bq, generator, critic)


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


class LoginBody(BaseModel):
    credential: str = Field(min_length=20, max_length=5000)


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
    check_auth_settings(settings)
    google = settings.auth_mode == "google"
    hosts = LOCAL_HOSTS | settings.hosts if google else LOCAL_HOSTS
    app = FastAPI(title="VoxQuery", version="0.7.0", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.services = services

    def session_user(request: Request) -> User | None:
        if not google:
            return local_user(settings)
        return read_session(request.cookies.get(COOKIE), settings.session_secret, settings.owners)

    @app.middleware("http")
    async def guard_requests(request: Request, call_next):
        if _hostname(request.headers.get("host")) not in hosts:
            return JSONResponse({"detail": "VoxQuery doesn't serve this host name"}, status_code=403)
        if google and request.method in SAFE_METHODS and _hostname(request.headers.get("host")) in LOOPBACK_IPS:
            # Google sign-in only accepts origins registered by name, and never an IP: use localhost.
            port = request.url.port
            target = f"http://localhost{f':{port}' if port else ''}{request.url.path}"
            return RedirectResponse(target + (f"?{request.url.query}" if request.url.query else ""), status_code=307)
        if request.method not in SAFE_METHODS:
            if request.headers.get("x-voxquery") != "1":
                return JSONResponse({"detail": "missing X-VoxQuery header"}, status_code=403)
            origin = request.headers.get("origin")
            if origin and _hostname(origin.split("://", 1)[-1]) not in hosts:
                return JSONResponse({"detail": "cross-site request refused"}, status_code=403)
        path = request.url.path
        user = session_user(request)
        request.state.user = user
        if user is None and path not in PUBLIC_PATHS and not path.startswith("/login/fonts/"):
            if path.startswith("/api/") or "." in path.rsplit("/", 1)[-1]:
                return JSONResponse({"detail": "sign in first"}, status_code=401)
            return RedirectResponse("/login", status_code=303)  # the app itself: show the login page
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("Content-Security-Policy", CSP)
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=(), payment=()")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin-allow-popups")  # Google's sign-in popup
        if google and settings.cookie_secure:
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.url.path.startswith("/api/") or request.url.path == "/login":
            h.setdefault("Cache-Control", "no-store")
        return response

    def me(request: Request) -> User:
        return request.state.user

    def mine(request: Request, request_id: str) -> dict:
        """The request, if this person may see it: owners see all, visitors only their own."""
        rec = services.queries._get(request_id)
        user = me(request)
        if not user.is_owner and rec["requested_by"] != user.email:
            raise ServiceError(404, "request not found")
        return rec

    @contextmanager
    def ai_call(request: Request):
        if not google:
            yield
            return
        with services.quota.reserve(me(request)):
            yield

    @app.exception_handler(LimitReached)
    async def limit_reached(_: Request, e: LimitReached):
        return JSONResponse({"detail": e.message}, status_code=429)

    # --- login
    @app.get("/login", include_in_schema=False)
    def login_page(request: Request) -> Response:
        if not google or request.state.user is not None:
            return RedirectResponse("/", status_code=303)
        return FileResponse(LOGIN_DIR / "login.html", media_type="text/html")

    @app.get("/login.js", include_in_schema=False)
    def login_js() -> Response:
        return FileResponse(LOGIN_DIR / "login.js", media_type="text/javascript")

    @app.get("/login.css", include_in_schema=False)
    def login_css() -> Response:
        return FileResponse(LOGIN_DIR / "login.css", media_type="text/css")

    login_fonts = {p.name: p for p in (LOGIN_DIR / "fonts").glob("*.woff2")}

    @app.get("/login/fonts/{name}", include_in_schema=False)
    def login_font(name: str) -> Response:
        if name not in login_fonts:  # only the files that are there: no path tricks
            return JSONResponse({"detail": "not found"}, status_code=404)
        return FileResponse(login_fonts[name], media_type="font/woff2",
                            headers={"Cache-Control": "public, max-age=31536000, immutable"})

    @app.get("/api/auth/config")
    def auth_config() -> dict:
        return {"mode": settings.auth_mode, "client_id": settings.google_client_id if google else None,
                "visitor_daily_questions": settings.visitor_daily_questions}

    @app.post("/api/auth/login")
    def login(body: LoginBody) -> Response:
        if not google:
            return JSONResponse({"detail": "sign-in is off (AUTH_MODE=local)"}, status_code=400)
        try:
            user = user_from_claims(verify_google_token(body.credential, settings.google_client_id),
                                    settings.owners)
        except AuthError as e:
            return JSONResponse({"detail": str(e)}, status_code=401)
        response = JSONResponse({"user": user.to_dict()})
        response.set_cookie(COOKIE, make_session(user, settings.session_secret, settings.session_ttl_s),
                            max_age=settings.session_ttl_s, httponly=True, secure=settings.cookie_secure,
                            samesite="lax", path="/")
        return response

    @app.post("/api/auth/logout")
    def logout() -> Response:
        response = JSONResponse({"ok": True})
        response.delete_cookie(COOKIE, path="/", httponly=True, secure=settings.cookie_secure, samesite="lax")
        return response

    @app.get("/api/auth/me")
    def whoami(request: Request) -> dict:
        user = me(request)
        usage = services.quota.usage(user) if google else None
        return {"mode": settings.auth_mode, "user": user.to_dict(), "usage": usage}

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
    def ask(request: Request, body: AskBody) -> dict:
        with ai_call(request):
            return public(services.queries.ask(body.question, fresh=body.fresh, user=me(request).email))

    @app.get("/api/queries")
    def history(request: Request, limit: int = 50) -> list[dict]:
        user = me(request)
        return [public(r) for r in services.queries.store.list(
            min(max(limit, 1), 500), requested_by=None if user.is_owner else user.email)]

    @app.get("/api/queries/{request_id}")
    def get_one(request: Request, request_id: str) -> dict:
        return public(mine(request, request_id))

    @app.post("/api/queries/{request_id}/check")
    def check(request: Request, request_id: str, body: CheckBody) -> dict:
        mine(request, request_id)
        r = services.queries.check(request_id, body.sql)
        return {"ok": True, "sql": r.sql, "tables": r.tables, "sensitive_tables": r.sensitive_tables,
                "notes": r.notes, "estimated_bytes": r.estimated_bytes}

    @app.post("/api/queries/{request_id}/approve")
    def approve(request: Request, request_id: str, body: ApproveBody) -> dict:
        mine(request, request_id)
        rec, result = services.queries.approve(request_id, sql=body.sql, review_hash=body.review_hash,
                                               confirm_explanation=body.confirm_explanation, reason=body.reason,
                                               user=me(request).email)
        return {"request": public(rec), "results": results_json(result)}

    @app.post("/api/queries/{request_id}/reject")
    def reject(request: Request, request_id: str, body: RejectBody) -> dict:
        mine(request, request_id)
        if not body.regenerate:
            rec, new = services.queries.reject(request_id, reason=body.reason, user=me(request).email)
            return {"request": public(rec), "regenerated": public(new)}
        with ai_call(request):
            rec, new = services.queries.reject(request_id, reason=body.reason, regenerate=True,
                                               user=me(request).email)
        return {"request": public(rec), "regenerated": public(new)}

    @app.post("/api/queries/{request_id}/clarify")
    def clarify(request: Request, request_id: str, body: ClarifyBody) -> dict:
        mine(request, request_id)
        with ai_call(request):
            return public(services.queries.clarify(request_id, body.answer, user=me(request).email))

    @app.get("/api/queries/{request_id}/results.csv")
    def results_csv(request: Request, request_id: str) -> Response:
        mine(request, request_id)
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
