"""项目可见性、成员及立项所需的数据操作。"""
import json
from datetime import UTC

from fastapi import HTTPException
from sqlalchemy import RowMapping, text

from app.common.clock import now
from app.modules.courses.repository import scope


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


def project(conn, user, pid, *, lock=False) -> RowMapping:
    sql = FIELDS + ",p.initial_requirement,c.policy AS assistance_policy" + VISIBLE + " AND p.id=:pid"
    row = conn.execute(text(sql + (" FOR UPDATE" if lock else " FOR SHARE")),
                       {**scope(user), "pid": pid}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row


def members(conn, row) -> list[dict]:
    rows = conn.execute(text("""
        SELECT u.id,u.display_name,m.role,m.version FROM project_members m
        JOIN users u ON u.id=m.user_id AND u.active=1
        JOIN course_enrollments e ON e.user_id=u.id AND e.course_id=:cid AND e.active=1
        WHERE m.project_id=:pid AND m.active=1 ORDER BY m.role,m.user_id
    """), {"cid": row["course_id"], "pid": row["id"]}).mappings()
    return [{"id": m.id, "display_name": m.display_name, "role": m.role,
             "resource_etag": f'"member-{row.id}-{m.id}-{m.version}"'} for m in rows]


# 旧版把失败重发也记为补答。按同项目的唯一需求修订号和前序状态还原，不读取问题或回答。
LOG_SELECT = """
    SELECT l.id,l.actor_id,l.after_version,l.created_at,
        CASE WHEN l.action='REQUIREMENT_ANSWERED' AND EXISTS (
            SELECT 1 FROM agent_runs r JOIN agent_runs prev
                ON prev.project_id=r.project_id AND prev.id=r.context_run_id
            WHERE r.project_id=l.project_id AND r.actor_id=l.actor_id AND r.role_code='req_analyst'
                AND r.input_revision=l.after_version AND r.action='GENERATE_SRS' AND r.mode='REAL'
                AND prev.status='FAILED'
        ) THEN 'REQUIREMENT_RETRIED' ELSE l.action END AS action
    FROM collaboration_logs l WHERE l.project_id=:pid
"""


def origin(conn, pid: int) -> dict | None:
    """只取立项时的约束，绝不拼接其他提案或教师意见。"""
    row = conn.execute(text("""
        SELECT topic_id,proposal_id,version,snapshot FROM project_origins WHERE project_id=:p
    """), {"p": pid}).mappings().first()
    if row:
        return {"kind": "TOPIC" if row.topic_id else "PROPOSAL",
                "id": row.topic_id or row.proposal_id, "version": row.version, **json.loads(row.snapshot)}
    return None


def detail(conn, row) -> dict:
    logs = conn.execute(text(LOG_SELECT + " ORDER BY l.created_at DESC,l.id DESC LIMIT 5"),
                        {"pid": row.id}).mappings()
    return {**row, "origin": origin(conn, row.id), "members": members(conn, row),
            "actions": ["VIEW_MEMBERS"], "requirement_version": None,
            "activity": [{"action": log.action, "created_at": log.created_at.replace(tzinfo=UTC)}
                         for log in logs]}


def insert_project(conn, body, uid) -> int:
    values = {**body.model_dump(), "uid": uid, "now": now()}
    pid = conn.execute(text("""
        INSERT INTO projects (course_id,title,initial_requirement,created_at)
        VALUES (:course_id,:title,:initial_requirement,:now)
    """), values).lastrowid
    values["pid"] = pid
    conn.execute(text("""
        INSERT INTO project_members (project_id,user_id,role,weekly_hours,skills)
        SELECT :pid,id,'LEADER',weekly_hours,skills FROM users WHERE id=:uid
    """), values)
    conn.execute(text("""
        INSERT INTO collaboration_logs
        (project_id,actor_type,actor_id,action,after_version,created_at)
        VALUES (:pid,'USER',:uid,'PROJECT_CREATED',1,:now)
    """), values)
    return pid


def leader_project(conn, user, pid, *, lock=False) -> RowMapping:
    row = project(conn, user, pid, lock=lock)
    if row.project_role != "LEADER":
        raise HTTPException(403, "LEADER_REQUIRED")
    return row
