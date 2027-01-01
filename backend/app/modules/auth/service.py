"""账户凭据复核与浏览器会话。"""
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from fastapi import HTTPException, Request, Response
from sqlalchemy import Connection, Engine, RowMapping, text

from app.common.clock import now
from app.core.security import csrf, fingerprint, password_hash
from app.modules.auth.repository import account
from app.modules.auth.schemas import Login

COOKIE = "cpac_session"
SESSION_TTL = timedelta(hours=8)


def verify_password(user, password) -> None:
    stored = user["password_hash"] if user else None
    actual = password_hash(password, stored.split(":")[1] if stored else None)
    if not stored or not secrets.compare_digest(actual, stored):
        raise HTTPException(401, "INVALID_LOGIN")


def public_session(user, token, demo) -> dict:
    profile = {k: user[k] for k in ("id", "username", "display_name", "role")}
    profile["can_create_course"] = user["role"] == "TEACHER" and bool(user["can_create_course"])
    return {"user": profile, "csrf_token": csrf(token), "demo": demo}


def token_of(request: Request) -> str:
    return request.cookies.get(COOKIE, "")


def revoke(conn: Connection, request: Request) -> None:
    conn.execute(text("DELETE FROM browser_sessions WHERE token_hash=:token"),
                 {"token": fingerprint(token_of(request))})


def start_session(conn: Connection, request: Request, response: Response, user, demo: bool) -> dict:
    revoke(conn, request)
    conn.execute(text("DELETE FROM browser_sessions WHERE expires_at<=:now LIMIT 100"), {"now": now()})
    token = secrets.token_urlsafe(32)
    conn.execute(text("""
        INSERT INTO browser_sessions (token_hash,user_id,expires_at) VALUES (:token,:uid,:expires)
    """), {"token": fingerprint(token), "uid": user["id"], "expires": now() + SESSION_TTL})
    response.set_cookie(COOKIE, token, max_age=int(SESSION_TTL.total_seconds()),
                        secure=not demo, httponly=True, samesite="strict", path="/api")
    return public_session(user, token, demo)


def identity(conn: Connection, request: Request, *, write: bool = False) -> RowMapping:
    token = token_of(request)
    sql = """
        SELECT u.id,u.username,u.display_name,u.role,u.auth_version,u.can_create_course FROM browser_sessions s
        JOIN users u ON u.id=s.user_id WHERE s.token_hash=:token AND s.expires_at>:now
        AND u.active=1 AND u.credential_ready=1 AND u.demo=:demo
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


def login(engine: Engine, body: Login, request: Request, response: Response, demo: bool) -> dict:
    """计算密码散列时不持有连接，写入会话前再核对账号。"""
    with engine.connect() as conn:
        user = account(conn, body.username, demo)
    verify_password(user, body.password)
    with engine.begin() as conn:
        current = account(conn, body.username, demo, lock=True)
        if not current or current != user:
            raise HTTPException(401, "INVALID_LOGIN")
        return start_session(conn, request, response, current, demo)


@contextmanager
def transaction(
    engine: Engine, request: Request, *, write: bool = False,
) -> Iterator[tuple[Connection, RowMapping]]:
    """在同一连接和事务中核验会话、执行操作，异常时由引擎回滚。"""
    with engine.begin() as conn:
        yield conn, identity(conn, request, write=write)


def demo_login(engine: Engine, username: str, request: Request, response: Response) -> dict:
    """仅由演示模式注册的入口调用。"""
    with engine.begin() as conn:
        user = account(conn, username, True, lock=True)
        if not user:
            raise HTTPException(404, "NOT_FOUND")
        return start_session(conn, request, response, user, True)
