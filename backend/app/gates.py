"""调用写操作前须在同一事务中锁定项目并复核当前组长。"""
import json

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text

from . import model_srs, srs
from .metering import ModelStop
from .auth import now


GATE = """
    SELECT id AS gate_id,run_id,gate_kind,draft_version,status,draft,review,feedback
    FROM workflow_gates WHERE project_id=:pid AND gate_kind='SRS'
"""


def for_run(conn, pid, rid):
    row = conn.execute(text(GATE + " AND run_id=:rid"), {"pid": pid, "rid": rid}).mappings().first()
    if row:
        return {**row, "draft": json.loads(row.draft), "review": json.loads(row.review)}


def pending(conn, project):
    if project.project_role not in ("LEADER", "TEACHER"):
        raise HTTPException(403, "LEADER_REQUIRED")
    row = conn.execute(text("""
        SELECT id AS gate_id,run_id,gate_kind,draft_version,status FROM workflow_gates
        WHERE project_id=:pid AND status='PENDING_CONFIRM'
    """), {"pid": project.id}).mappings().first()
    if not row:
        return []
    if project.project_role == "TEACHER":
        return [dict(row)]
    if row.gate_kind == "PLAN":
        gate = conn.execute(text("""
            SELECT id AS gate_id,run_id,gate_kind,draft_version,status,draft,review,feedback
            FROM workflow_gates WHERE project_id=:pid AND id=:gid
        """), {"pid": project.id, "gid": row.gate_id}).mappings().one()
        return [{**gate,
            "draft": json.loads(gate.draft), "review": json.loads(gate.review)}]
    return [for_run(conn, project.id, row.run_id)]


def check_target(conn, project, gid, version, previous):
    gate = conn.execute(text(GATE + " AND id=:gid FOR UPDATE"),
                        {"pid": project.id, "gid": gid}).mappings().first()
    if not gate:
        raise HTTPException(404, "NOT_FOUND")
    if (not previous or gate.run_id != previous.run_id or gate.draft_version != version
            or project.stage != "REQUIREMENT" or previous.status != "SUCCEEDED"):
        raise HTTPException(409, "DRAFT_VERSION_CONFLICT")
    return gate


def publish(conn, project, rid, result, prior=None, changes=None):
    if prior:
        draft = srs.Draft.model_validate(prior["draft"])
        version = prior["draft_version"] + 1
        feedback = prior["feedback"]
        if prior["status"] == "PENDING_CONFIRM":
            conn.execute(text("""
                UPDATE workflow_gates SET status='SUPERSEDED' WHERE project_id=:pid AND id=:gid
            """), {"pid": project.id, "gid": prior["gate_id"]})
    else:
        draft = srs.candidate(project, result)
        version, feedback = 1, None
    draft, evidence = srs.review(draft, version, changes, feedback)
    store(conn, project, rid, version, draft, evidence)


def store(conn, project, rid, version, draft, evidence):
    conn.execute(text("""
        INSERT INTO workflow_gates
            (project_id,run_id,gate_kind,draft_version,draft,review,status,created_at)
        VALUES (:pid,:rid,'SRS',:version,:draft,:review,'PENDING_CONFIRM',:now)
    """), {"pid": project.id, "rid": rid, "version": version, "draft": json.dumps(draft),
           "review": json.dumps(evidence), "now": now()})


def freeze(conn, gate, params, mode):
    try:
        draft = srs.Draft.model_validate_json(gate.draft)
        validate = model_srs.validate if mode == "REAL" else srs.validate_review
        validate(draft, gate.draft_version, json.loads(gate.review))
    except (ModelStop, ValidationError, KeyError, AttributeError, TypeError) as exc:
        raise HTTPException(409, "INCOMPLETE_DRAFT") from exc
    conn.execute(text("""
        INSERT INTO requirement_versions(project_id,version,gate_id,title,scope,confirmed_by,confirmed_at)
        VALUES (:pid,1,:gid,:title,:scope,:uid,:now)
    """), {**params, "title": draft.title, "scope": draft.scope})
    conn.execute(text("""
        INSERT INTO requirement_items(project_id,version,item_id,kind,body,related_ids)
        VALUES (:pid,1,:item,:kind,:body,:refs)
    """), [{**params, "item": i.id, "kind": i.kind, "body": i.text,
            "refs": json.dumps(i.related_ids)} for i in draft.items])
    conn.execute(text("""
        INSERT INTO documents(project_id,kind,version,markdown,created_at)
        VALUES (:pid,'SRS',1,:markdown,:now)
    """), {**params, "markdown": srs.markdown(draft, 1, mode)})
    conn.execute(text("""
        UPDATE projects SET stage='DESIGN_PLANNING',stage_version=stage_version+1 WHERE id=:pid
    """), params)


def decide(conn, project, user, gid, body, key, digest, previous):
    params = {"pid": project.id, "gid": gid, "uid": user["id"], "key": key, "now": now()}
    receipt = conn.execute(text("""
        SELECT decision_result,decision_hash FROM workflow_gates
        WHERE project_id=:pid AND decided_by=:uid AND decision_key=:key
    """), params).mappings().first()
    if receipt:
        if receipt.decision_hash != digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return json.loads(receipt.decision_result)

    from . import plan_service
    gate = conn.execute(text("""
        SELECT id,run_id,draft_version,status,draft,review FROM workflow_gates
        WHERE project_id=:pid AND id=:gid AND gate_kind='PLAN' FOR UPDATE
    """), params).mappings().first()
    is_plan = gate is not None
    if is_plan:
        current = plan_service.latest(conn, project.id)
        if (project.stage != "DESIGN_PLANNING" or gate.draft_version != body.draft_version
                or not current or current["run_id"] != gate.run_id or current["status"] != "SUCCEEDED"
                or current["input_revision"] != gate.draft_version):
            raise HTTPException(409, "DRAFT_VERSION_CONFLICT")
    else:
        gate = check_target(conn, project, gid, body.draft_version, previous)
    if gate.status != "PENDING_CONFIRM":
        raise HTTPException(409, "DRAFT_VERSION_CONFLICT")
    accept = body.decision == "ACCEPT"
    extra = {}
    if accept and is_plan:
        extra = plan_service.dispatch(conn, project, gate, params)
    elif accept:
        freeze(conn, gate, params, previous.mode)
    target = "DEVELOPMENT" if is_plan else "DESIGN_PLANNING"
    result = {**extra, "gate_id": gid, "draft_version": gate.draft_version, "decision": body.decision,
              "stage": target if accept else project.stage,
              "stage_version": project.stage_version + int(accept)}
    conn.execute(text("""
        UPDATE workflow_gates SET status=:status,decided_at=:now,decided_by=:uid,feedback=:feedback,
            decision_key=:key,decision_hash=:digest,decision_result=:result
        WHERE project_id=:pid AND id=:gid
    """), {**params, "status": "ACCEPTED" if accept else "REJECTED",
           "feedback": body.feedback, "digest": digest, "result": json.dumps(result)})
    conn.execute(text("""
        INSERT INTO collaboration_logs(project_id,actor_type,actor_id,action,after_version,created_at)
        VALUES (:pid,'USER',:uid,:event,:version,:now)
    """), {**params, "event": ("PLAN" if is_plan else "SRS") + ("_ACCEPTED" if accept else "_REJECTED"),
           "version": gate.draft_version})
    return result


def documents(conn, pid, doc_id=None):
    sql = """
        SELECT d.id,d.kind,COALESCE(d.plan_version,d.version) AS version,v.title FROM documents d
        JOIN requirement_versions v ON v.project_id=d.project_id AND v.version=d.version
        WHERE d.project_id=:pid AND d.kind IN ('SRS','ARCHITECTURE','WBS')
    """
    if doc_id is None:
        return conn.execute(text(sql + " ORDER BY d.version DESC"), {"pid": pid}).mappings().all()
    row = conn.execute(text("""
        SELECT d.id,d.kind,COALESCE(d.plan_version,d.version) AS version,d.markdown,v.title FROM documents d
        JOIN requirement_versions v ON v.project_id=d.project_id AND v.version=d.version
        WHERE d.project_id=:pid AND d.id=:did AND d.kind IN ('SRS','ARCHITECTURE','WBS')
    """), {"pid": pid, "did": doc_id}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row
