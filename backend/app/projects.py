import hashlib
import json
import re
from datetime import UTC

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from .auth import now


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    course_id: int = Field(gt=0, le=2**53 - 1)
    title: str = Field(min_length=1, max_length=160)
    initial_requirement: str = Field(default="", max_length=12000)

    @field_validator("title", mode="before")
    @classmethod
    def trim_title(cls, value):
        return value.strip() if isinstance(value, str) else value


def scope(user):
    return {"uid": user["id"], "role": user["role"]}


COURSE_ACCESS = """
    FROM courses c
    LEFT JOIN course_enrollments e ON e.course_id=c.id AND e.user_id=:uid AND e.active=1
    WHERE c.active=1 AND ((:role='TEACHER' AND c.teacher_id=:uid)
        OR (:role='STUDENT' AND e.user_id IS NOT NULL))
"""


def courses(conn, user):
    rows = conn.execute(text("""
        SELECT c.id,c.name,c.term,COALESCE(e.can_create,0) AS can_create
    """ + COURSE_ACCESS + " ORDER BY c.id"), scope(user)).mappings()
    return [{**row, "can_create": user["role"] == "STUDENT" and bool(row["can_create"])}
            for row in rows]


VISIBLE = """
    FROM projects p JOIN courses c ON c.id=p.course_id
    LEFT JOIN course_enrollments e ON e.course_id=c.id AND e.user_id=:uid AND e.active=1
    LEFT JOIN project_members m ON m.project_id=p.id AND m.user_id=:uid AND m.active=1
    WHERE c.active=1 AND ((:role='TEACHER' AND c.teacher_id=:uid)
        OR (:role='STUDENT' AND e.user_id IS NOT NULL AND m.user_id IS NOT NULL))
"""
FIELDS = """
    SELECT p.id,p.course_id,p.title,p.stage,p.stage_version,
        IF(:role='TEACHER','TEACHER',m.role) AS project_role
"""


def projects(conn, user, course_id):
    sql = FIELDS + VISIBLE
    if course_id is not None:
        sql += " AND p.course_id=:cid"
    return conn.execute(text(sql + " ORDER BY p.created_at DESC,p.id DESC"),
                        {**scope(user), "cid": course_id}).mappings().all()


def project(conn, user, pid, *, lock=False):
    sql = FIELDS + ",p.initial_requirement" + VISIBLE + " AND p.id=:pid"
    row = conn.execute(text(sql + (" FOR UPDATE" if lock else " FOR SHARE")),
                       {**scope(user), "pid": pid}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row


def members(conn, row):
    rows = conn.execute(text("""
        SELECT u.id,u.display_name,m.role,m.version FROM project_members m
        JOIN users u ON u.id=m.user_id AND u.active=1
        JOIN course_enrollments e ON e.user_id=u.id AND e.course_id=:cid AND e.active=1
        WHERE m.project_id=:pid AND m.active=1 ORDER BY m.role,m.user_id
    """), {"cid": row["course_id"], "pid": row["id"]}).mappings()
    return [{"id": m.id, "display_name": m.display_name, "role": m.role,
             "resource_etag": f'"member-{row.id}-{m.id}-{m.version}"'} for m in rows]


def detail(conn, row):
    logs = conn.execute(text("""
        SELECT action,created_at FROM collaboration_logs WHERE project_id=:pid
        ORDER BY created_at DESC,id DESC LIMIT 5
    """), {"pid": row.id}).mappings()
    return {**row, "members": members(conn, row),
            "actions": ["VIEW_MEMBERS"], "requirement_version": None,
            "activity": [{"action": log.action, "created_at": log.created_at.replace(tzinfo=UTC)}
                         for log in logs]}


def insert_project(conn, body, uid):
    values = {**body.model_dump(), "uid": uid, "now": now()}
    pid = conn.execute(text("""
        INSERT INTO projects (course_id,title,initial_requirement,created_at)
        VALUES (:course_id,:title,:initial_requirement,:now)
    """), values).lastrowid
    values["pid"] = pid
    conn.execute(text("""
        INSERT INTO project_members (project_id,user_id,role) VALUES (:pid,:uid,'LEADER')
    """), values)
    conn.execute(text("""
        INSERT INTO collaboration_logs
        (project_id,actor_type,actor_id,action,after_version,created_at)
        VALUES (:pid,'USER',:uid,'PROJECT_CREATED',1,:now)
    """), values)
    return pid


def create_project(conn, user, body: ProjectInput, key):
    if not key or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
        raise HTTPException(400, "INVALID_IDEMPOTENCY_KEY")
    params = {**scope(user), "cid": body.course_id, "key": key}
    # 资格行在查回执之前锁定，两个会话同时立项时第二个请求等前一个提交。
    course = conn.execute(text("SELECT e.can_create " + COURSE_ACCESS +
                               " AND c.id=:cid FOR UPDATE"), params).mappings().first()
    if not course:
        raise HTTPException(404, "NOT_FOUND")
    if user["role"] != "STUDENT" or not course.can_create:
        raise HTTPException(403, "CREATE_FORBIDDEN")
    digest = hashlib.sha256(json.dumps(["POST /api/projects", body.model_dump()],
                                       sort_keys=True).encode()).digest()
    receipt = conn.execute(text("""
        SELECT body_hash,project_id FROM command_receipts
        WHERE course_id=:cid AND actor_id=:uid AND action='CREATE_PROJECT' AND request_key=:key
    """), params).mappings().first()
    if receipt:
        project(conn, user, receipt.project_id, lock=True)
        if receipt.body_hash != digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return {"id": receipt.project_id}
    pid = insert_project(conn, body, user["id"])
    conn.execute(text("""
        INSERT INTO command_receipts (course_id,actor_id,action,request_key,body_hash,project_id)
        VALUES (:cid,:uid,'CREATE_PROJECT',:key,:digest,:pid)
    """), {**params, "digest": digest, "pid": pid})
    return {"id": pid}
