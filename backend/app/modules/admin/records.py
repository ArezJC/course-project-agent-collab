"""平台回执与审计。对象编号来自已验证路由或数据库，不采集请求正文。"""
import logging
from datetime import datetime
from uuid import uuid4

from fastapi import HTTPException, Request
from sqlalchemy import Connection, Engine, text

from app.common.clock import now
from app.common.idempotency import command_hash

log = logging.getLogger("uvicorn.error")


def audit(conn: Connection, rid: str, actor: int | None, action: str, kind: str,
          target: str | int | None, result: str, code: str,
          before: int | None = None, after: int | None = None) -> None:
    conn.execute(text("""
        INSERT INTO admin_audit_events(occurred_at,actor_id,action,target_type,target_id,
            request_id,result,reason_code,before_version,after_version)
        VALUES (:at,:actor,:action,:kind,:target,:rid,:result,:code,:before,:after)
    """), {"at": now(), "actor": actor, "action": action, "kind": kind, "target": target,
           "rid": rid, "result": result, "code": code, "before": before, "after": after})


def fault(engine: Engine, component: str, code: str, rid: str | None = None) -> None:
    """故障存储异常时仅向服务日志报告请求编号。"""
    rid = rid or uuid4().hex
    try:
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO system_faults(occurred_at,request_id,component,level,error_code)
                VALUES (:at,:rid,:component,'ERROR',:code)
            """), {"at": now(), "rid": rid, "component": component, "code": code})
    except Exception:
        log.error("request=%s fault_store_unavailable", rid)


def rejected(engine: Engine, request: Request, status: int) -> bool:
    """业务回滚后单独记录拒绝，包括鉴权及参数校验失败。"""
    state = request.state
    code = getattr(state, "error_code", "REQUEST_FAILED")
    try:
        with engine.begin() as conn:
            audit(conn, state.rid, getattr(state, "actor", None), state.action, state.kind,
                  state.target, "FAILED" if status >= 500 else "DENIED", code,
                  getattr(state, "before", None))
        return True
    except Exception:
        fault(engine, "AUDIT", "AUDIT_UNAVAILABLE", state.rid)
        return False


def succeeded(conn: Connection, request: Request, target: int | str, version: int) -> None:
    state = request.state
    audit(conn, state.rid, state.actor, state.action, state.kind, target, "SUCCESS",
          "APPLIED", getattr(state, "before", None), version)
    if request.method == "POST":
        conn.execute(text("""
            INSERT INTO admin_command_receipts(actor_id,action,request_key,body_hash,target_id,version)
            VALUES (:actor,:action,:key,:digest,:target,:v)
        """), {**state.receipt, "target": target, "v": version})


def replay(conn: Connection, request: Request, body: dict):
    """写事务已锁定管理员。摘要包含目标、全部版本条件及规范化内容。"""
    state = request.state
    keys = request.headers.getlist("idempotency-key")
    if len(keys) != 1:
        raise HTTPException(400, "INVALID_IDEMPOTENCY_KEY")
    digest = command_hash(keys[0], state.action, state.target, request.headers.getlist("if-match"),
                          request.headers.getlist("if-none-match"), body)
    state.receipt = {"key": keys[0], "action": state.action, "actor": state.actor, "digest": digest}
    row = conn.execute(text("""
        SELECT body_hash,target_id,version FROM admin_command_receipts
        WHERE actor_id=:actor AND action=:action AND request_key=:key FOR UPDATE
    """), state.receipt).mappings().first()
    if row and row.body_hash != digest:
        raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
    return row


def page(rows, limit: int, field: str = "id") -> dict:
    items = [dict(row) for row in rows]
    for item in items:
        for key, value in item.items():
            if isinstance(value, datetime):
                item[key] = value.isoformat() + "Z"
    return {"items": items[:limit], "next_cursor": items[limit-1][field] if len(items) > limit else None}
