"""先核验管理面访问权，参数错误和不支持的动作也纳入拒绝审计。"""
import re

from fastapi import HTTPException, Request
from sqlalchemy import Engine

from app.agents.versions import VERSIONS
from app.modules.auth.service import identity

KINDS = {"users", "colleges", "majors", "classes", "agents", "health", "usage", "logs", "audit-events"}


def check(engine: Engine, request: Request) -> tuple[int, str] | None:
    parts = request.url.path.removeprefix("/api/admin/").split("/")
    state = request.state
    state.kind = parts[0] if parts[0] in KINDS else "unknown"
    target = parts[1] if len(parts) >= 2 else ""
    state.target = None
    if state.kind == "agents" and target in VERSIONS:
        state.target = target
    elif state.kind in {"users", "colleges", "majors", "classes"} and re.fullmatch("[0-9]{1,19}", target):
        state.target = target
    verb = {"POST": "CREATE", "PATCH": "UPDATE", "GET": "READ", "PUT": "GRANT"}.get(request.method, "DENY")
    state.action = "PUBLISH_AGENT" if state.kind == "agents" and verb == "CREATE" else verb+"_"+state.kind.upper()
    try:
        with engine.connect() as conn:
            user = identity(conn, request)
            state.actor = user.id
            if user.role != "ADMIN":
                return 403, "ADMIN_REQUIRED"
    except HTTPException:
        return 401, "LOGIN_REQUIRED"
    return None
