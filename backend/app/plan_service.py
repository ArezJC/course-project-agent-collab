"""演示规划。所有写入先锁项目，沿用需求运行及门禁的事务与回执。"""
import json
from datetime import date, datetime, time

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text

from . import planning, requirements
from .auth import now


def source(conn, pid):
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
    return {**header, "criteria": criteria,
            "constraint": "；".join(r.body for r in rows if r.kind == "CONSTRAINT"),
            "items_hash": planning.fingerprint([dict(r) for r in rows])}


def team(conn, project):
    rows = conn.execute(text("""
        SELECT m.user_id AS id,m.weekly_hours AS capacity,m.skills,m.version
        FROM project_members m JOIN users u ON u.id=m.user_id
        JOIN course_enrollments e ON e.user_id=m.user_id AND e.course_id=:cid
        WHERE m.project_id=:pid AND m.active=1 AND u.active=1 AND u.role='STUDENT' AND e.active=1
        ORDER BY m.user_id FOR SHARE
    """), {"cid": project.course_id, "pid": project.id}).mappings()
    return [{**r, "skills": json.loads(r.skills or "[]")} for r in rows]


def latest(conn, pid, rid=None):
    row = conn.execute(text("""
        SELECT a.id AS run_id,a.status,a.input_revision,a.result,g.id AS gate_id,
               g.status AS gate_status,g.feedback
        FROM agent_runs a LEFT JOIN workflow_gates g ON g.run_id=a.id AND g.project_id=a.project_id
        WHERE a.project_id=:pid AND a.role_code='arch_planner' AND a.action='GENERATE_PLAN'
          AND (:rid IS NULL OR a.id=:rid)
        ORDER BY a.input_revision DESC LIMIT 1
    """), {"pid": pid, "rid": rid}).mappings().first()
    if row:
        return {**row, "result": json.loads(row.result)}


def view(conn, project):
    pid = project.id
    current = latest(conn, pid)
    if project.stage == "DESIGN_PLANNING":
        if project.project_role == "LEADER":
            return {"run": current, "team": team(conn, project), "criteria": source(conn, pid)["criteria"]}
        if project.project_role == "TEACHER" and current and current["gate_status"] == "PENDING_CONFIRM":
            return {"pending_version": current["input_revision"]}
        return None
    if current and current["gate_status"] == "ACCEPTED":
        docs = conn.execute(text("""
            SELECT id,kind FROM documents WHERE project_id=:p AND kind IN ('ARCHITECTURE','WBS')
            ORDER BY id
        """), {"p": pid}).mappings().all()
        return {"published": current["result"]["draft"], "version": current["input_revision"],
                "documents": docs}


def audit(conn, params, action):
    conn.execute(text("""
        INSERT INTO collaboration_logs(project_id,actor_type,actor_id,action,after_version,created_at)
        VALUES (:pid,'USER',:uid,:event,:v,:now)
    """), {**params, "event": action})


def submit(conn, user, pid, body, key):
    project = requirements.leader_project(conn, user, pid, lock=True)
    digest = requirements.command_hash(key, pid, body.model_dump())
    params = {"pid": pid, "uid": user["id"], "key": key, "now": now()}
    receipt = conn.execute(text("""
        SELECT id,body_hash,status FROM agent_runs WHERE project_id=:pid AND actor_id=:uid
        AND action='GENERATE_PLAN' AND request_key=:key
    """), params).mappings().first()
    if receipt:
        if receipt.body_hash != digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return {"run_id": receipt.id, "mode": "SAMPLE", "status": receipt.status}
    if project.stage != "DESIGN_PLANNING":
        raise HTTPException(409, "STAGE_CONFLICT")
    prior = latest(conn, pid)
    if body.context_run_id != (prior["run_id"] if prior else None):
        raise HTTPException(409, "RUN_CONFLICT")
    v = prior["input_revision"] + 1 if prior else 1
    frozen = source(conn, pid)
    people = team(conn, project)
    draft, proof, errors = planning.propose(frozen, people, params["now"].date(), v, body.draft)
    if prior and prior["gate_status"] == "PENDING_CONFIRM":
        conn.execute(text("""
            UPDATE workflow_gates SET status='SUPERSEDED' WHERE project_id=:pid AND id=:gid
        """), {"pid": pid, "gid": prior["gate_id"]})
    status = "NEEDS_HUMAN" if errors else "SUCCEEDED"
    result = {"draft": draft.model_dump(), "review": proof, "errors": errors,
              "requirement_version": frozen["version"], "stage_version": project.stage_version,
              "team": people}
    params.update(v=v, parent=body.context_run_id, answer="组长修订" if prior else None,
                  digest=digest, status=status, result=json.dumps(result, ensure_ascii=False))
    rid = conn.execute(text("""
        INSERT INTO agent_runs(project_id,actor_id,role_code,action,mode,status,input_revision,
            context_run_id,user_input,result,request_key,body_hash,created_at)
        VALUES (:pid,:uid,'arch_planner','GENERATE_PLAN','SAMPLE',:status,:v,:parent,
                :answer,:result,:key,:digest,:now)
    """), params).lastrowid
    if not errors:
        conn.execute(text("""
            INSERT INTO workflow_gates(project_id,run_id,gate_kind,draft_version,draft,review,status,created_at)
            VALUES (:pid,:rid,'PLAN',:v,:draft,:review,'PENDING_CONFIRM',:now)
        """), {**params, "rid": rid, "draft": json.dumps(result["draft"]), "review": json.dumps(proof)})
    audit(conn, params, "PLAN_REVISED" if prior else "PLAN_CREATED")
    return {"run_id": rid, "mode": "SAMPLE", "status": status}


def documents(plan, v):
    arch = f"# 架构设计 v{v}\n\n{plan.architecture}\n\n## {plan.contract_ref}\n\n{plan.interface}"
    lines = [f"# WBS v{v}", f"接口契约 {plan.contract_ref}"]
    for t in plan.tasks:
        owner = f"M{t.assignee_id}" if t.assignee_id else "待分配"
        lines += [f"## {t.id} {t.title}", f"{owner} · {t.hours} h · {t.due_at} UTC · {t.type} · {t.delivery}"]
        lines.extend(f"- {e.kind} {e.task_id} {e.contract_ref or ''}" for e in t.dependencies)
        lines.extend(f"- {c.item_id} / {c.id} {c.text} — {c.contribution}" for c in t.checks)
    return [("ARCHITECTURE", arch), ("WBS", "\n\n".join(lines))]


def dispatch(conn, project, gate, params):
    current = latest(conn, project.id)
    result = current["result"]
    frozen = source(conn, project.id)
    people = team(conn, project)
    v = gate.draft_version
    try:
        draft = planning.Plan.model_validate_json(gate.draft)
        proof = json.loads(gate.review)
        rounds = proof["rounds"]
        before = planning.Plan.model_validate(proof["before"])
        expected = [planning.review(before, frozen, v, 1)]
        if expected[0]["verdict"] == "REVISE":
            expected.append(planning.review(draft, frozen, v, 2))
        elif draft != before:
            raise ValueError
        if (not frozen["criteria"] or frozen["version"] != result["requirement_version"]
                or result["stage_version"] != project.stage_version
                or result["draft"] != draft.model_dump() or result["review"] != proof
                or rounds != expected or rounds[-1]["verdict"] != "AGREE" or result["errors"]):
            raise ValueError
    except (ValidationError, KeyError, ValueError, TypeError, IndexError) as exc:
        raise HTTPException(409, "INCOMPLETE_DRAFT") from exc
    if people != result["team"] or planning.issues(draft, frozen, people, params["now"].date()):
        raise HTTPException(409, "PLAN_CHANGED")
    base = {**params, "v": v, "srs": frozen["version"], "ref": draft.contract_ref}
    conn.execute(text("""
        INSERT INTO plan_versions(project_id,version,requirement_version,gate_id,contract_ref,confirmed_at)
        VALUES (:pid,:v,:srs,:gid,:ref,:now)
    """), base)
    conn.execute(text("""
        INSERT INTO tasks(project_id,task_id,plan_version,title,task_type,delivery,hours,assignee_id,due_at,baseline)
        VALUES (:pid,:id,:v,:title,:type,:delivery,:hours,:assignee_id,:due,:baseline)
    """), [{**base, **t.model_dump(), "due": datetime.combine(date.fromisoformat(t.due_at), time(23,59,59)),
            "baseline": t.model_dump_json()} for t in draft.tasks])
    edges = [{**base, "tid": t.id, **e.model_dump()} for t in draft.tasks for e in t.dependencies]
    if edges:
        conn.execute(text("""
            INSERT INTO task_dependencies(project_id,task_id,predecessor,kind,contract_ref)
            VALUES (:pid,:tid,:task_id,:kind,:contract_ref)
        """), edges)
    conn.execute(text("""
        INSERT INTO task_requirements(project_id,task_id,requirement_version,item_id,check_id,check_text,contribution)
        VALUES (:pid,:tid,:srs,:item_id,:id,:text,:contribution)
    """), [{**base, "tid": t.id, **c.model_dump()} for t in draft.tasks for c in t.checks])
    conn.execute(text("""
        INSERT INTO documents(project_id,kind,version,plan_version,markdown,created_at) VALUES (:pid,:kind,:srs,:v,:md,:now)
    """), [{**base, "kind": kind, "md": md} for kind, md in documents(draft, v)])
    conn.execute(text("""
        UPDATE projects SET stage='DEVELOPMENT',stage_version=stage_version+1 WHERE id=:pid
    """), base)
    return {"plan_version": v, "task_count": len(draft.tasks)}
