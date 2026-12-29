"""Login: Sign in with Google, a signed session cookie, owner vs visitor, and daily AI limits.

  - The browser gets a Google ID token from Google's button and posts it once to /api/auth/login.
    We verify it here (Google's signature, our client ID, issuer, expiry, verified email), then set our
    own short-lived session cookie: HttpOnly (scripts can't read it), Secure, SameSite=Lax, signed with
    HMAC-SHA256 so it can't be forged or edited.
  - The role is worked out from OWNER_EMAILS on every request, never stored in the cookie, so removing
    someone from the list takes effect at once. Everyone else who signs in is a visitor.
  - Daily limits count requests that called the AI (reused approved SQL is free). Requests still being
    written count too, so several tabs at once can't slip past the limit.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

from .config import Settings
from .store import Store

COOKIE = "vq_session"
GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


class AuthError(Exception):
    pass


class LimitReached(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class User:
    email: str
    name: str
    role: str  # "owner" | "visitor"
    picture: str = ""

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"

    def to_dict(self) -> dict:
        return {"email": self.email, "name": self.name, "role": self.role, "picture": self.picture}


def check_auth_settings(s: Settings) -> None:
    """Refuse to start with a login setup that would be unsafe or can't work."""
    if s.auth_mode not in ("local", "google"):
        raise RuntimeError(f"AUTH_MODE must be 'local' or 'google', not {s.auth_mode!r}")
    if s.auth_mode == "local":
        return
    problems = []
    if not s.google_client_id.endswith(".apps.googleusercontent.com"):
        problems.append("GOOGLE_CLIENT_ID (an OAuth client ID ending in .apps.googleusercontent.com)")
    if not s.owners:
        problems.append("OWNER_EMAILS (your Google email)")
    if len(s.session_secret) < 32:
        problems.append("SESSION_SECRET (at least 32 random characters)")
    if not s.hosts:
        problems.append("ALLOWED_HOSTS (the host name the app is served on)")
    if problems:
        raise RuntimeError("AUTH_MODE=google needs: " + "; ".join(problems))


# --------------------------------------------------------------------------- Google
def verify_google_token(credential: str, client_id: str) -> dict:
    """The claims of a Google ID token, or AuthError. Checks signature, audience, issuer, expiry."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    try:
        info = id_token.verify_oauth2_token(credential, google_requests.Request(), client_id,
                                            clock_skew_in_seconds=10)
    except Exception as e:  # noqa: BLE001 - any failure means "not signed in"
        raise AuthError("Google sign-in could not be verified") from e
    if info.get("iss") not in GOOGLE_ISSUERS or info.get("aud") != client_id:
        raise AuthError("Google sign-in was for a different app")
    if not info.get("email") or info.get("email_verified") is not True:
        raise AuthError("your Google account's email isn't verified")
    return info


def user_from_claims(info: dict, owners: frozenset[str]) -> User:
    email = str(info["email"]).strip().lower()
    return User(email=email, name=str(info.get("name") or email.split("@")[0])[:80],
                role="owner" if email in owners else "visitor", picture=str(info.get("picture") or "")[:500])


# -------------------------------------------------------------------------- session
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(body: str, secret: str) -> str:
    return _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())


def make_session(user: User, secret: str, ttl_s: int, now: float | None = None) -> str:
    payload = {"e": user.email, "n": user.name, "p": user.picture, "x": int((now or time.time()) + ttl_s)}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return f"{body}.{_sign(body, secret)}"


def read_session(token: str | None, secret: str, owners: frozenset[str], now: float | None = None) -> User | None:
    """The signed-in user, or None for a missing, forged, edited or expired cookie."""
    if not token or "." not in token or not secret:
        return None
    body, sig = token.split(".", 1)
    if not hmac.compare_digest(sig, _sign(body, secret)):
        return None
    try:
        p = json.loads(_unb64(body))
        email, expires = str(p["e"]), int(p["x"])
    except (ValueError, KeyError, TypeError):
        return None
    if expires < (now or time.time()):
        return None
    return User(email=email, name=str(p.get("n") or ""), role="owner" if email in owners else "visitor",
                picture=str(p.get("p") or ""))


def local_user(s: Settings) -> User:
    return User(email=s.local_user, name="You", role="owner")


# ---------------------------------------------------------------------------- limits
def day_start(now: datetime | None = None) -> str:
    """Midnight UTC today, in the same format as the audit log's created_at."""
    d = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")


class Quota:
    """Daily AI calls per person and for all visitors together. One app instance (Cloud Run max 1)."""

    def __init__(self, settings: Settings, store: Store):
        self.settings, self.store = settings, store
        self._lock = threading.Lock()
        self._in_flight: Counter[str] = Counter()

    def _limit(self, user: User) -> int:
        return self.settings.owner_daily_questions if user.is_owner else self.settings.visitor_daily_questions

    def _counts(self, user: User) -> tuple[int, int]:
        since = day_start()
        mine = self.store.count_ai_requests(since, requested_by=user.email) + self._in_flight[user.email]
        owners = self.settings.owners | {self.settings.local_user}
        visitors = self.store.count_ai_requests(since, exclude=owners) + sum(
            n for e, n in self._in_flight.items() if e not in owners)
        return mine, visitors

    def usage(self, user: User) -> dict:
        with self._lock:
            mine, visitors = self._counts(user)
        limit = self._limit(user)
        out = {"used": mine, "limit": limit, "remaining": max(limit - mine, 0)}
        if not user.is_owner:
            out["remaining"] = min(out["remaining"], max(self.settings.visitors_daily_total - visitors, 0))
        return out

    @contextmanager
    def reserve(self, user: User):
        """Hold one AI call for this user while it runs; LimitReached if they're out for today."""
        with self._lock:
            mine, visitors = self._counts(user)
            if mine >= self._limit(user):
                raise LimitReached(f"You've used today's {self._limit(user)} questions. "
                                   "The limit resets at midnight UTC.")
            if not user.is_owner and visitors >= self.settings.visitors_daily_total:
                raise LimitReached("Today's questions for visitors are used up. Please try again tomorrow.")
            self._in_flight[user.email] += 1
        try:
            yield
        finally:
            with self._lock:
                self._in_flight[user.email] -= 1
                if self._in_flight[user.email] <= 0:
                    del self._in_flight[user.email]
