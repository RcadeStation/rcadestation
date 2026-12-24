from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Request, Response

from . import db
from .config import SESSION_DAYS

COOKIE = "rcade_session"
_ph = PasswordHasher()
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{2,32}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def clean_email(email: str | None, required: bool = False) -> str | None:
    email = (email or "").strip().lower()
    if not email:
        if required:
            raise HTTPException(400, "Enter your email address")
        return None
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise HTTPException(400, "That email address doesn't look right")
    return email


def hash_pw(pw: str) -> str:
    return _ph.hash(pw)


def check_pw(h: str, pw: str) -> bool:
    try:
        return _ph.verify(h, pw)
    except VerificationError:
        return False
    except Exception:
        return False


def validate(username: str, password: str):
    if not USERNAME_RE.match(username or ""):
        raise HTTPException(400, "Username must be 2-32 letters, numbers, dot, dash or underscore")
    if len(password or "") < 6:
        raise HTTPException(400, "Password must be at least 6 characters")


def create_user(username: str, password: str, is_admin: bool = False, email: str | None = None) -> int:
    validate(username, password)
    if db.q1("SELECT 1 FROM users WHERE username=?", (username,)):
        raise HTTPException(409, "That username is taken")
    if email and db.q1("SELECT 1 FROM users WHERE email=? COLLATE NOCASE", (email,)):
        raise HTTPException(409, "An account with that email already exists. Try signing in.")
    cur = db.run("INSERT INTO users(username, password_hash, is_admin, email, created_at) VALUES(?,?,?,?,?)",
                 (username, hash_pw(password), int(is_admin), email, int(time.time())))
    return cur.lastrowid


def token_key(tok: str) -> str:
    """Sessions are stored by a hash of their token, so a copy of the database
    holds no usable sign-ins."""
    return hashlib.sha256(tok.encode()).hexdigest()


def start_session(resp: Response, request: Request, user_id: int):
    tok = secrets.token_urlsafe(32)
    now = int(time.time())
    db.run("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)",
           (token_key(tok), user_id, now, now + SESSION_DAYS * 86400))
    secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(COOKIE, tok, max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=secure, path="/")


def end_session(resp: Response, request: Request):
    tok = request.cookies.get(COOKIE)
    if tok:
        db.run("DELETE FROM sessions WHERE token=?", (token_key(tok),))
    resp.delete_cookie(COOKIE, path="/")


DESKTOP_DAYS = 365


def bearer(request: Request) -> str | None:
    """The desktop app signs its requests with a token of its own (desktop_token)."""
    h = request.headers.get("authorization") or ""
    return h[7:].strip() or None if h[:7].lower() == "bearer " else None


def desktop_token(user_id: int) -> str:
    """A sign-in for the desktop app: a session like the browser's, kept a year,
    that the app sends as a Bearer token. Signing out everywhere ends it too."""
    tok = secrets.token_urlsafe(32)
    now = int(time.time())
    db.run("INSERT INTO sessions(token,user_id,created_at,expires_at) VALUES(?,?,?,?)",
           (token_key(tok), user_id, now, now + DESKTOP_DAYS * 86400))
    return tok


def current_user(request: Request) -> dict | None:
    return user_for_token(request.cookies.get(COOKIE) or bearer(request))


def user_for_token(tok: str | None) -> dict | None:
    """The account a session token (cookie or Bearer) belongs to."""
    if not tok:
        return None
    if tok.startswith("bt."):           # the boot test browser: read-only, not an account
        from .boottest import session_user
        return session_user(tok)
    u = db.q1("SELECT u.id, u.username, u.is_admin, u.rank, u.prefs, u.ra_username, u.avatar FROM sessions s JOIN users u ON u.id=s.user_id"
              " WHERE s.token=? AND s.expires_at>?", (token_key(tok), int(time.time())))
    return u


def require_user(request: Request) -> dict:
    u = current_user(request)
    if not u:
        raise HTTPException(401, "Sign in required")
    return u


def require_admin(user: dict = Depends(require_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(403, "Admins only")
    return user


# ---------------------------------------------------------------- sign-in throttling
# Failed sign-ins per client address and per account name: after a few
# misses, each further try waits longer (up to 15 minutes), so passwords
# can't be guessed at speed. A success clears the account's count.
_fails: dict[str, list[float]] = {}
_fails_lock = threading.Lock()
WINDOW = 15 * 60
FREE_TRIES = 5


def client_ip(request: Request) -> str:
    # behind a tunnel/proxy the real address is in these headers
    return (request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else "?"))


def check_throttle(*keys: str):
    now = time.time()
    with _fails_lock:
        for k in keys:
            recent = [t for t in _fails.get(k, []) if now - t < WINDOW]
            _fails[k] = recent
            if len(recent) >= FREE_TRIES:
                wait = min(WINDOW, 2 ** (len(recent) - FREE_TRIES) * 15)
                if now - recent[-1] < wait:
                    raise HTTPException(429, f"Too many sign-in attempts. Try again in {int(wait - (now - recent[-1])) + 1} seconds.")


# new accounts from one address (open sign-up on a public server: a script can't make thousands)
SIGNUPS_PER_HOUR = 5
_signups: dict[str, list[float]] = {}


def signup_allowed(ip: str):
    now = time.time()
    with _fails_lock:
        recent = [t for t in _signups.get(ip, []) if now - t < 3600]
        _signups[ip] = recent
        if len(recent) >= SIGNUPS_PER_HOUR:
            raise HTTPException(429, "Too many new accounts from this network. Try again in an hour.")


def note_signup(ip: str):
    with _fails_lock:
        _signups.setdefault(ip, []).append(time.time())


def note_failure(*keys: str):
    with _fails_lock:
        for k in keys:
            _fails.setdefault(k, []).append(time.time())
        if len(_fails) > 10000:          # don't grow without bound
            for k in list(_fails)[:5000]:
                _fails.pop(k, None)


def clear_failures(key: str):
    with _fails_lock:
        _fails.pop(key, None)
