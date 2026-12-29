"""Sign in with Google: sessions, owner vs visitor, privacy between users, daily limits, locked app files."""
import time

import pytest
from fastapi.testclient import TestClient

from app import main as main_module
from app.auth import AuthError, User, check_auth_settings, make_session, read_session
from app.config import Settings
from tests.test_llm import ok
from tests.test_workflow import CITY_SQL, H, build

CLIENT_ID = "123-abc.apps.googleusercontent.com"
OWNER = "owner@example.com"
SECRET = "s" * 40
PAD = "x" * 20
GOOGLE = dict(auth_mode="google", google_client_id=CLIENT_ID, owner_emails=OWNER, session_secret=SECRET,
              allowed_hosts="voxquery-demo.a.run.app", visitor_daily_questions=2, visitors_daily_total=3)


@pytest.fixture(autouse=True)
def fake_google(monkeypatch):
    """A token "tok:<email>" is valid; anything else is rejected, as Google's check would."""
    def verify(credential, client_id):
        assert client_id == CLIENT_ID
        if not credential.startswith("tok:"):
            raise AuthError("Google sign-in could not be verified")
        email = credential[4:].split("|")[0]
        return {"iss": "accounts.google.com", "aud": client_id, "email": email, "email_verified": True,
                "name": email.split("@")[0].title()}
    monkeypatch.setattr(main_module, "verify_google_token", verify)


def env_with(tmp_path, replies=10, **kw):
    env = build(tmp_path, [ok(CITY_SQL)] * replies, **{**GOOGLE, **kw})
    env.app = env.client.app
    return env


def signed_in(env, email):
    c = TestClient(env.app, base_url="https://testserver")
    r = c.post("/api/auth/login", json={"credential": f"tok:{email}|{PAD}"}, headers=H)
    assert r.status_code == 200, r.text
    return c


def anon(env):
    return TestClient(env.app, base_url="https://testserver", follow_redirects=False)


def ask(c, question="listings per city"):
    return c.post("/api/queries", json={"question": question}, headers=H)


def approve(c, req):
    return c.post(f"/api/queries/{req['id']}/approve", headers=H,
                  json={"sql": req["llm_sql"], "review_hash": req["review_hash"], "confirm_explanation": True})


# --------------------------------------------------------------------- locked by default
def test_everything_needs_sign_in_except_the_login_page(tmp_path):
    c = anon(env_with(tmp_path))
    for path in ("/api/queries", "/api/health", "/api/schema", "/api/schema/prompt", "/api/auth/me",
                 "/api/queries/abc", "/api/queries/abc/results.csv"):
        assert c.get(path).status_code == 401, path
    assert ask(c).status_code == 401
    # the app's own files are not sent before sign-in
    assert c.get("/assets/index-abc123.js").status_code == 401
    r = c.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    # the login page and what it needs are public
    assert c.get("/login").status_code == 200 and "Sign in" in c.get("/login").text
    assert c.get("/login.js").status_code == 200 and c.get("/login.css").status_code == 200
    assert c.get("/login/fonts/poppins-latin-600-normal.woff2").status_code == 200
    assert c.get("/login/fonts/..%2F..%2Fauth.py").status_code == 404
    assert c.get("/api/auth/config").json() == {"mode": "google", "client_id": CLIENT_ID,
                                                "visitor_daily_questions": 2}


def test_no_api_docs_are_published(tmp_path):
    c = signed_in(env_with(tmp_path), OWNER)
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(path).status_code in (401, 404), path


def test_a_bad_google_token_gets_no_session(tmp_path):
    c = anon(env_with(tmp_path))
    r = c.post("/api/auth/login", json={"credential": "forged-token-xxxxxxxxxxxxxx"}, headers=H)
    assert r.status_code == 401 and "vq_session" not in r.cookies
    assert c.get("/api/queries").status_code == 401


def test_login_sets_a_locked_down_cookie(tmp_path):
    c = anon(env_with(tmp_path))
    r = c.post("/api/auth/login", json={"credential": f"tok:{OWNER}|{PAD}"}, headers=H)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert "max-age=28800" in cookie


def test_login_needs_the_header_like_every_change(tmp_path):
    c = anon(env_with(tmp_path))
    assert c.post("/api/auth/login", json={"credential": f"tok:{OWNER}|{PAD}"}).status_code == 403


def test_owner_and_visitor_roles(tmp_path):
    env = env_with(tmp_path)
    assert signed_in(env, OWNER).get("/api/auth/me").json()["user"]["role"] == "owner"
    me = signed_in(env, "Recruiter@Example.com").get("/api/auth/me").json()
    assert me["user"] == {"email": "recruiter@example.com", "name": "Recruiter", "role": "visitor", "picture": ""}
    assert me["usage"] == {"used": 0, "limit": 2, "remaining": 2}


def test_logout_ends_the_session(tmp_path):
    c = signed_in(env_with(tmp_path), OWNER)
    assert c.post("/api/auth/logout", headers=H).status_code == 200
    assert c.get("/api/queries").status_code == 401


# --------------------------------------------------------------------------- sessions
def test_session_cookie_cant_be_forged_edited_or_reused_after_expiry():
    owners = frozenset({OWNER})
    token = make_session(User("v@example.com", "V", "visitor"), SECRET, 60)
    assert read_session(token, SECRET, owners).email == "v@example.com"
    assert read_session(token, "another-secret" * 4, owners) is None           # signed with a different key
    body, sig = token.split(".")
    forged = make_session(User(OWNER, "O", "owner"), SECRET, 60).split(".")[0] + "." + sig
    assert read_session(forged, SECRET, owners) is None                         # someone else's body
    assert read_session(body + ".", SECRET, owners) is None
    assert read_session("garbage", SECRET, owners) is None and read_session(None, SECRET, owners) is None
    assert read_session(token, SECRET, owners, now=time.time() + 61) is None    # expired


def test_role_comes_from_config_not_the_cookie():
    token = make_session(User(OWNER, "O", "owner"), SECRET, 60)
    assert read_session(token, SECRET, frozenset({OWNER})).role == "owner"
    assert read_session(token, SECRET, frozenset()).role == "visitor"  # removed from OWNER_EMAILS: at once


# ------------------------------------------------------------------- privacy between users
def test_visitors_see_only_their_own_requests(tmp_path):
    env = env_with(tmp_path)
    alice, bob, owner = signed_in(env, "alice@example.com"), signed_in(env, "bob@example.com"), signed_in(env, OWNER)
    req = ask(alice).json()
    assert req["requested_by"] == "alice@example.com"
    assert [r["id"] for r in alice.get("/api/queries").json()] == [req["id"]]
    assert bob.get("/api/queries").json() == []
    for r in (bob.get(f"/api/queries/{req['id']}"), approve(bob, req),
              bob.post(f"/api/queries/{req['id']}/check", json={"sql": CITY_SQL}, headers=H),
              bob.post(f"/api/queries/{req['id']}/reject", json={"reason": "no"}, headers=H),
              bob.get(f"/api/queries/{req['id']}/results.csv")):
        assert r.status_code == 404
    assert [r["id"] for r in owner.get("/api/queries").json()] == [req["id"]]  # the owner sees everything


def test_the_approver_recorded_is_the_signed_in_person(tmp_path):
    env = env_with(tmp_path)
    alice = signed_in(env, "alice@example.com")
    req = ask(alice).json()
    r = approve(alice, req)
    assert r.status_code == 200 and r.json()["request"]["reviewer"] == "alice@example.com"
    assert alice.get(f"/api/queries/{req['id']}/results.csv").status_code == 200


# ----------------------------------------------------------------------------- limits
def test_a_visitor_gets_a_daily_number_of_questions(tmp_path):
    env = env_with(tmp_path)
    v = signed_in(env, "v@example.com")
    assert ask(v, "q one").status_code == 200 and ask(v, "q two").status_code == 200
    r = ask(v, "q three")
    assert r.status_code == 429 and "today's 2 questions" in r.json()["detail"]
    assert v.get("/api/auth/me").json()["usage"]["remaining"] == 0
    assert ask(signed_in(env, OWNER), "owner question").status_code == 200  # the owner isn't affected


def test_all_visitors_together_have_a_daily_total(tmp_path):
    env = env_with(tmp_path)
    a, b = signed_in(env, "a@example.com"), signed_in(env, "b@example.com")
    assert ask(a, "a1").status_code == 200 and ask(a, "a2").status_code == 200
    assert ask(b, "b1").status_code == 200
    r = ask(signed_in(env, "c@example.com"), "c1")
    assert r.status_code == 429 and "visitors" in r.json()["detail"]
    assert ask(signed_in(env, OWNER), "still fine").status_code == 200


def test_regenerate_and_clarify_count_but_a_plain_reject_does_not(tmp_path):
    env = env_with(tmp_path)
    v = signed_in(env, "v@example.com")
    first = ask(v, "q one").json()
    assert v.post(f"/api/queries/{first['id']}/reject", json={"reason": "wrong"}, headers=H).status_code == 200
    assert v.get("/api/auth/me").json()["usage"]["used"] == 1
    second = ask(v, "q two").json()
    r = v.post(f"/api/queries/{second['id']}/reject", json={"reason": "again", "regenerate": True}, headers=H)
    assert r.status_code == 429
    assert v.get(f"/api/queries/{second['id']}").json()["status"] == "pending_review"  # not rejected either


def test_reused_approved_sql_is_free(tmp_path):
    env = env_with(tmp_path)
    owner = signed_in(env, OWNER)
    assert approve(owner, ask(owner, "listings per city").json()).status_code == 200
    v = signed_in(env, "v@example.com")
    for _ in range(3):  # more than the visitor's limit of 2
        r = ask(v, "Listings per city?")
        assert r.status_code == 200 and r.json()["model"] == "reused"
    assert v.get("/api/auth/me").json()["usage"]["used"] == 0


# ------------------------------------------------------------------------ hosts, headers
def test_only_the_configured_host_names_are_served(tmp_path):
    env = env_with(tmp_path)
    assert anon(env).get("/api/auth/config", headers={"host": "voxquery-demo.a.run.app"}).status_code == 200
    assert anon(env).get("/api/auth/config", headers={"host": "evil.example"}).status_code == 403
    r = anon(env).post("/api/auth/login", json={"credential": f"tok:{OWNER}|{PAD}"},
                       headers={**H, "origin": "https://evil.example"})
    assert r.status_code == 403


def test_security_headers(tmp_path):
    r = anon(env_with(tmp_path)).get("/login")
    h = r.headers
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert "https://accounts.google.com/gsi/client" in h["content-security-policy"]
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"
    assert h["strict-transport-security"].startswith("max-age=")
    assert h["cache-control"] == "no-store"
    assert anon(env_with(tmp_path)).get("/api/queries").headers["x-frame-options"] == "DENY"  # on 401s too


# --------------------------------------------------------------------------- settings
@pytest.mark.parametrize("missing", ["google_client_id", "owner_emails", "session_secret", "allowed_hosts"])
def test_google_mode_refuses_to_start_half_configured(missing):
    s = Settings(**{**GOOGLE, missing: ""})
    with pytest.raises(RuntimeError, match="AUTH_MODE=google needs"):
        check_auth_settings(s)


def test_short_session_secret_and_unknown_mode_are_refused():
    with pytest.raises(RuntimeError, match="SESSION_SECRET"):
        check_auth_settings(Settings(**{**GOOGLE, "session_secret": "short"}))
    with pytest.raises(RuntimeError, match="AUTH_MODE must be"):
        check_auth_settings(Settings(auth_mode="none"))


def test_local_mode_needs_no_sign_in(tmp_path):
    env = build(tmp_path, [ok(CITY_SQL)])
    c = TestClient(env.client.app, follow_redirects=False)
    assert c.get("/api/auth/me").json()["user"]["email"] == "tester"
    assert c.get("/login").headers["location"] == "/"
    assert c.post("/api/auth/login", json={"credential": f"tok:{OWNER}|{PAD}"}, headers=H).status_code == 400


def test_signed_in_mode_moves_127_0_0_1_to_localhost(tmp_path):
    c = anon(env_with(tmp_path))
    r = c.get("/login?x=1", headers={"host": "127.0.0.1:8000"})
    assert r.status_code == 307 and r.headers["location"] == "http://localhost:8000/login?x=1"
    assert c.get("/login", headers={"host": "localhost:8000"}).status_code == 200


def test_visitor_history_is_deleted_after_30_days_but_the_owners_is_kept(tmp_path):
    import sqlite3
    env = env_with(tmp_path, visitor_daily_questions=5, visitors_daily_total=10)
    owner, v = signed_in(env, OWNER), signed_in(env, "v@example.com")
    old_owner, old_visitor = ask(owner, "owner q").json(), ask(v, "visitor q").json()
    fresh_visitor = ask(v, "recent q").json()
    with sqlite3.connect(env.settings.db_path) as c:
        c.execute("UPDATE query_requests SET created_at = '2020-01-01T00:00:00+00:00' WHERE id IN (?, ?)",
                  (old_owner["id"], old_visitor["id"]))
    assert env.app.state.services.queries.purge_old_history() == 1
    left = {r["id"] for r in owner.get("/api/queries").json()}
    assert left == {old_owner["id"], fresh_visitor["id"]}


def test_history_limit_can_be_turned_off(tmp_path):
    env = env_with(tmp_path, visitor_history_days=0)
    ask(signed_in(env, "v@example.com"))
    assert env.app.state.services.queries.purge_old_history() == 0


def test_secrets_ignore_a_trailing_line_break():
    s = Settings(openrouter_api_key="sk-or-v1-abc\r\n", session_secret=" " + SECRET + "\n")
    assert s.openrouter_api_key == "sk-or-v1-abc" and s.session_secret == SECRET
