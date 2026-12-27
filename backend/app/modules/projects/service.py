"""在调用方的同一事务内执行立项或组装项目详情。"""
import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import text

from app.common.idempotency import validate_key
from app.integrations.llm.provider import Provider
from app.modules.courses.repository import COURSE_ACCESS, scope
from app.modules.documents.repository import documents
from app.modules.planning import service as plan_service
from app.modules.projects import repository as projects
from app.modules.projects.schemas import ProjectInput
from app.modules.requirements import repository as requirements


def create_project(conn, user, body: ProjectInput, key: str | None) -> dict[str, int]:
    validate_key(key)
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
        projects.project(conn, user, receipt.project_id, lock=True)
        if receipt.body_hash != digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return {"id": receipt.project_id}
    pid = projects.insert_project(conn, body, user["id"])
    conn.execute(text("""
        INSERT INTO command_receipts (course_id,actor_id,action,request_key,body_hash,project_id)
        VALUES (:cid,:uid,'CREATE_PROJECT',:key,:digest,:pid)
    """), {**params, "digest": digest, "pid": pid})
    return {"id": pid}


def overview(conn, user, project_id: int, demo: bool, cfg: Provider | None) -> dict:
    row = projects.project(conn, user, project_id)
    data = projects.detail(conn, row)
    if demo and row.project_role == "TEACHER" and row.stage == "REQUIREMENT":
        data["actions"].append("VIEW_GATE_SUMMARY")
    if demo and row.stage != "REQUIREMENT":
        docs = [d for d in documents(conn, project_id) if d.kind == "SRS"]
        if docs:
            data["requirement_version"] = docs[0].version
            data["requirement_document_id"] = docs[0].id
            data["planning"] = plan_service.view(conn, row)
            if row.stage == "DESIGN_PLANNING" and row.project_role == "LEADER":
                data["actions"].append("GENERATE_PLAN")
    if demo and row.project_role == "LEADER" and row.stage == "REQUIREMENT":
        current = requirements.latest(conn, project_id)
        if cfg and cfg.allows(row) and (not current or current.mode == "REAL"):
            data["requirement_model"] = cfg.model
        data["requirement_run_id"] = current.run_id if current else None
        data["actions"].append("GENERATE_SRS")
    return data
