import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

COOKIE = "cpac_session"
SESSION_TTL = timedelta(hours=8)


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                            n=2**15, r=8, p=3, maxmem=64 * 1024**2)
    return f"scrypt:{salt}:{digest.hex()}"


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def fingerprint(token):
    return hashlib.sha256(token.encode()).digest()


def csrf(token):
    return hmac.digest(token.encode(), b"cpac-csrf", "sha256").hex()


def account(conn, username, demo):
    return conn.execute(text("""
        SELECT id,username,display_name,role,password_hash FROM users
        WHERE username=:username AND active=1 AND demo=:demo
    """), {"username": username, "demo": demo}).mappings().first()


def verify_password(user, password):
    stored = user["password_hash"] if user else None
    actual = password_hash(password, stored.split(":")[1] if stored else None)
    if not stored or not secrets.compare_digest(actual, stored):
        raise HTTPException(401, "INVALID_LOGIN")


def public_session(user, token, demo):
    return {"user": {k: user[k] for k in ("id", "username", "display_name", "role")},
            "csrf_token": csrf(token), "demo": demo}


def token_of(request):
    return request.cookies.get(COOKIE, "")


def revoke(conn, request):
    conn.execute(text("DELETE FROM browser_sessions WHERE token_hash=:token"),
                 {"token": fingerprint(token_of(request))})


def start_session(conn, request, response, user, demo):
    revoke(conn, request)
    conn.execute(text("DELETE FROM browser_sessions WHERE expires_at<=:now LIMIT 100"), {"now": now()})
    token = secrets.token_urlsafe(32)
    conn.execute(text("""
        INSERT INTO browser_sessions (token_hash,user_id,expires_at) VALUES (:token,:uid,:expires)
    """), {"token": fingerprint(token), "uid": user["id"], "expires": now() + SESSION_TTL})
    response.set_cookie(COOKIE, token, max_age=int(SESSION_TTL.total_seconds()),
                        secure=not demo, httponly=True, samesite="strict", path="/api")
    return public_session(user, token, demo)


def identity(conn, request: Request, *, write=False):
    token = token_of(request)
    sql = """
        SELECT u.id,u.username,u.display_name,u.role FROM browser_sessions s
        JOIN users u ON u.id=s.user_id WHERE s.token_hash=:token AND s.expires_at>:now
        AND u.active=1 AND u.demo=:demo
    """
    user = conn.execute(text(sql + (" FOR UPDATE" if write else "")), {
        "token": fingerprint(token), "now": now(), "demo": request.app.state.settings.demo
    }).mappings().first()
    if not user:
        raise HTTPException(401, "LOGIN_REQUIRED")
    if write and not secrets.compare_digest(
        request.headers.get("X-CSRF-Token", "").encode(), csrf(token).encode()
    ):
        raise HTTPException(403, "CSRF_FAILED")
    return user
