"""在调用者的鉴权事务内核对资源条件、写回幂等结果和审计事件。"""
import json
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException, Request
from sqlalchemy import Connection, text

from app.common.clock import now
from app.common.idempotency import command_hash


def condition(request: Request, etag: str | None) -> None:
    """存量资源强匹配，首次创建要求星号，拒绝重复和混用的条件头。"""
    names = ("if-match", "if-none-match") if etag else ("if-none-match", "if-match")
    if not any(name in request.headers for name in names):
        raise HTTPException(428, "PRECONDITION_REQUIRED")
    if names[1] in request.headers or request.headers.getlist(names[0]) != [etag or "*"]:
        raise HTTPException(412, "VERSION_CONFLICT")


@dataclass(frozen=True)
class Command:
    uid: int
    operation: str
    key: str | None
    digest: bytes

    @classmethod
    def of(cls, request: Request, uid: int, operation: str, body: object) -> "Command":
        key = request.headers.get("idempotency-key")
        return cls(uid, operation, key, command_hash(key, operation, body))

    def replay(self, conn: Connection) -> dict | None:
        row = conn.execute(text("""
            SELECT body_hash,result FROM team_receipts
            WHERE actor_id=:uid AND operation=:operation AND request_key=:key FOR UPDATE
        """), vars(self)).mappings().first()
        if row and row.body_hash != self.digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return json.loads(row.result) if row else None

    def save(self, conn: Connection, result: dict) -> dict:
        conn.execute(text("""
            INSERT INTO team_receipts(actor_id,operation,request_key,body_hash,result)
            VALUES (:uid,:operation,:key,:digest,:result)
        """), {**vars(self), "result": json.dumps(result)})
        return result


def event(conn: Connection, uid: int, action: str, *, pid: int | None = None,
          cid: int | None = None, occurred_at: datetime | None = None, **detail: object) -> None:
    """事件与变更在同一事务中提交，仅记录调用方选定的业务字段。"""
    conn.execute(text("""
        INSERT INTO team_events(actor_id,course_id,project_id,action,detail,created_at)
        VALUES (:u,:c,:p,:a,:d,:t)
    """), {"u": uid, "c": cid, "p": pid, "a": action,
           "d": json.dumps(detail, ensure_ascii=False), "t": occurred_at or now()})
