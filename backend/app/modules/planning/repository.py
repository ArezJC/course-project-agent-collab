"""在调用方的项目事务中读取需求基线、成员容量和规划运行。"""
import json

from fastapi import HTTPException
from sqlalchemy import text

from app.modules.planning.rules import fingerprint
from app.modules.projects.repository import origin
from app.modules.requirements.rules import verify_origin


def source(conn, pid, *, include_function: bool = False) -> dict:
    header = conn.execute(text("""
        SELECT version,title,scope FROM requirement_versions
        WHERE project_id=:pid ORDER BY version DESC LIMIT 1 FOR SHARE
    """), {"pid": pid}).mappings().first()
    if not header:
        raise HTTPException(409, "SRS_REQUIRED")
    rows = conn.execute(text("""
        SELECT item_id,kind,body,related_ids FROM requirement_items
        WHERE project_id=:pid AND version=:v ORDER BY LENGTH(item_id),item_id FOR SHARE
    """), {"pid": pid, "v": header.version}).mappings().all()
    criteria = {r.item_id: r.body for r in rows if r.kind == "ACCEPTANCE"}
    if len(criteria) > 512:
        raise HTTPException(422, "INPUT_LIMIT")
    if not criteria:
        raise HTTPException(409, "SRS_REQUIRED")
    baseline = origin(conn, pid)
    verify_origin(baseline, header.title, header.scope, criteria)
    functional = {r.item_id: r.body for r in rows if r.kind == "FUNCTIONAL"}
    return {**header, **({"functional": functional} if include_function else {}),
            "criteria": criteria, **({"deadline": baseline["deadline"]} if baseline else {}),
            "constraint": "；".join(r.body for r in rows if r.kind == "CONSTRAINT"),
            "items_hash": fingerprint([dict(r) for r in rows])}


def team(conn, project) -> list[dict]:
    rows = conn.execute(text("""
        SELECT m.user_id AS id,m.weekly_hours AS capacity,m.skills,m.version
        FROM project_members m JOIN users u ON u.id=m.user_id
        JOIN course_enrollments e ON e.user_id=m.user_id AND e.course_id=:cid
        WHERE m.project_id=:pid AND m.active=1 AND u.active=1 AND u.role='STUDENT' AND e.active=1
        ORDER BY m.user_id FOR SHARE
    """), {"cid": project.course_id, "pid": project.id}).mappings()
    return [{**r, "skills": json.loads(r.skills or "[]")} for r in rows]


def latest(conn, pid, rid=None) -> dict | None:
    row = conn.execute(text("""
        SELECT a.id AS run_id,a.mode,a.status,a.input_revision,a.result,g.id AS gate_id,
               g.status AS gate_status,g.feedback
        FROM agent_runs a LEFT JOIN workflow_gates g ON g.run_id=a.id AND g.project_id=a.project_id
        WHERE a.project_id=:pid AND a.role_code='arch_planner' AND a.action='GENERATE_PLAN'
          AND (:rid IS NULL OR a.id=:rid)
        ORDER BY a.input_revision DESC LIMIT 1
    """), {"pid": pid, "rid": rid}).mappings().first()
    if row:
        return {**row, "result": json.loads(row.result)}
