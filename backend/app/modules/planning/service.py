"""演示规划。所有写入先锁项目，沿用需求运行及门禁的事务与回执。"""
import json
from datetime import date, datetime, time

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text

from app.agents import planning as model_plan
from app.agents.versions import freeze, pin
from app.common.clock import now
from app.common.idempotency import command_hash
from app.modules.planning import rules as planning
from app.modules.planning.repository import latest, source, team
from app.modules.planning.schemas import GeneratePlan, Plan
from app.modules.projects.repository import leader_project
from app.modules.requirements import repository as requirements


def view(conn, project) -> dict | None:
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
            SELECT id,kind FROM documents WHERE project_id=:p AND kind IN ('ARCHITECTURE','WBS') AND plan_version=(SELECT MAX(version) FROM plan_versions WHERE project_id=:p)
            ORDER BY id
        """), {"p": pid}).mappings().all()
        return {"published": current["result"]["draft"], "version": current["input_revision"],
                "documents": docs}


def audit(conn, params, action) -> None:
    conn.execute(text("""
        INSERT INTO collaboration_logs(project_id,actor_type,actor_id,action,after_version,created_at)
        VALUES (:pid,'USER',:uid,:event,:v,:now)
    """), {**params, "event": action})


def submit(conn, user, pid: int, body: GeneratePlan, key: str | None, cfg, enqueue) -> dict:
    """先锁项目并检查回执，再基于同一份需求和成员快照计算候选。"""
    project = leader_project(conn, user, pid, lock=True)
    digest = command_hash(key, pid, body.model_dump(exclude=set() if body.model else {"model"}))
    params = {"pid": pid, "uid": user["id"], "key": key, "now": now()}
    receipt = conn.execute(text("""
        SELECT id,body_hash,status,mode FROM agent_runs WHERE project_id=:pid AND actor_id=:uid
        AND action='GENERATE_PLAN' AND request_key=:key
    """), params).mappings().first()
    if receipt:
        if receipt.body_hash != digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return {"run_id": receipt.id, "mode": receipt.mode, "status": receipt.status}
    if project.stage != "DESIGN_PLANNING":
        raise HTTPException(409, "STAGE_CONFLICT")
    prior = latest(conn, pid)
    if body.context_run_id != (prior["run_id"] if prior else None):
        raise HTTPException(409, "RUN_CONFLICT")
    mode = "REAL" if body.model else "SAMPLE"
    if prior and (prior["status"] in ("RUNNING", "QUEUED") or
                  (not body.draft and prior["status"] != "FAILED")):
        raise HTTPException(409, "RUN_CONFLICT")
    if prior and prior["mode"] != mode:
        raise HTTPException(409, "MODEL_SCOPE")
    if body.model:
        srs = requirements.latest(conn, pid)
        if (not cfg or not cfg.planning_enabled or not cfg.allows(project) or body.model != cfg.model
                or not srs or srs.mode != "REAL"):
            raise HTTPException(409, "MODEL_SCOPE")
    v = prior["input_revision"] + 1 if prior else 1
    frozen = source(conn, pid, include_function=bool(body.model))
    people = team(conn, project)
    result = {"requirement_version": frozen["version"], "stage_version": project.stage_version,
              "team": people}
    status = "QUEUED"
    if not body.model:
        draft, proof, errors = planning.propose(frozen, people, params["now"].date(), v, body.draft)
        result.update(draft=draft.model_dump(), review=proof, errors=errors)
        status = "NEEDS_HUMAN" if errors else "SUCCEEDED"
    if prior and prior["gate_status"] == "PENDING_CONFIRM":
        conn.execute(text("""
            UPDATE workflow_gates SET status='SUPERSEDED' WHERE project_id=:pid AND id=:gid
        """), {"pid": pid, "gid": prior["gate_id"]})
    params.update(mode=mode, v=v, parent=body.context_run_id, answer="组长修订" if prior else None,
                  digest=digest, status=status, result=json.dumps(result, ensure_ascii=False))
    rid = conn.execute(text("""
        INSERT INTO agent_runs(project_id,actor_id,role_code,action,mode,status,input_revision,
            context_run_id,user_input,result,request_key,body_hash,created_at,role_versions)
        VALUES (:pid,:uid,'arch_planner','GENERATE_PLAN',:mode,:status,:v,:parent,
                :answer,:result,:key,:digest,:now,:roles)
    """), {**params, "roles": freeze("arch_planner", "req_analyst")}).lastrowid
    pin(conn, rid, body.context_run_id if prior and prior["status"] == "FAILED" and not body.draft else None)
    if body.model:
        enqueue(conn, cfg, project, rid, {"version": v, "source": frozen, "team": people,
                "today": params["now"].date().isoformat(), "edit": body.draft.model_dump() if body.draft else None,
                "feedback": prior["feedback"] if prior else None})
    elif status == "SUCCEEDED":
        conn.execute(text("""
            INSERT INTO workflow_gates(project_id,run_id,gate_kind,draft_version,draft,review,status,created_at)
            VALUES (:pid,:rid,'PLAN',:v,:draft,:review,'PENDING_CONFIRM',:now)
        """), {**params, "rid": rid, "draft": json.dumps(result["draft"]), "review": json.dumps(proof)})
    audit(conn, params, "PLAN_REVISED" if prior else "PLAN_CREATED")
    return {"run_id": rid, "mode": mode, "status": status}


def documents(plan, v) -> list[tuple[str, str]]:
    arch = f"# 架构设计 v{v}\n\n{plan.architecture}\n\n## {plan.contract_ref}\n\n{plan.interface}"
    lines = [f"# WBS v{v}", f"接口契约 {plan.contract_ref}"]
    for t in plan.tasks:
        owner = f"M{t.assignee_id}" if t.assignee_id else "待分配"
        lines += [f"## {t.id} {t.title}", f"{owner} · {t.hours} h · {t.due_at} UTC · {t.type} · {t.delivery}"]
        lines.extend(f"- {e.kind} {e.task_id} {e.contract_ref or ''}" for e in t.dependencies)
        lines.extend(f"- {c.item_id} / {c.id} {c.text} — {c.contribution}" for c in t.checks)
    return [("ARCHITECTURE", arch), ("WBS", "\n\n".join(lines))]


def dispatch(conn, project, gate, params) -> dict:
    """与门禁确认共用事务，复核证据后一次落库任务、依赖和文档。"""
    current = latest(conn, project.id)
    result = current["result"]
    frozen = source(conn, project.id, include_function=current["mode"] == "REAL")
    people = team(conn, project)
    v = gate.draft_version
    try:
        draft = Plan.model_validate_json(gate.draft)
        proof = json.loads(gate.review)
        rounds = proof["rounds"]
        before = Plan.model_validate(proof["before"])
        expected = [planning.review(before, frozen, v, 1)]
        if current["mode"] == "REAL":
            model_plan.validate(draft, frozen, v, proof)
            expected = rounds
        elif expected[0]["verdict"] == "REVISE":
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
