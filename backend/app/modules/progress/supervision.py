"""按风险事实、课程周或验收轮次受理建议。规则与人工决定始终独立。"""
import json
from collections.abc import Callable
from typing import Literal

from fastapi import HTTPException, Request
from sqlalchemy import Connection, Engine, RowMapping, text

from app.agents.supervision import ROLES
from app.agents.versions import freeze, pin
from app.agents.workflow import fingerprint
from app.common.clock import now
from app.common.commands import Command
from app.common.schemas import StrictModel
from app.integrations.llm.provider import Provider
from app.integrations.rustfs import Storage
from app.modules.acceptance import evidence, service
from app.modules.auth.service import transaction
from app.modules.collaboration.schemas import Identifier
from app.modules.collaboration.tasks import dependencies, development
from app.modules.delivery.review import original
from app.modules.progress import inspections, weekly
from app.modules.projects.repository import project


class SupervisionRequest(StrictModel):
    action: Literal["EXPLAIN_RISKS", "WEEKLY_BRIEF"]
    model: Literal["deepseek-flash"]
    stage_version: Identifier


class AssessmentRequest(StrictModel):
    action: Literal["ASSESS_ACCEPTANCE"]
    model: Literal["deepseek-flash"]
    stage_version: Identifier
    acceptance_round_id: Identifier


def roles(action: str, material: dict) -> tuple[str, ...]:
    if action == "EXPLAIN_RISKS" and any(r["kind"] == "BLOCKED" for r in material["risks"]):
        return ROLES[action], "arch_planner"
    return (ROLES[action],)


def authorize(p: RowMapping, action: str) -> None:
    if action == "ASSESS_ACCEPTANCE" and p.project_role != "TEACHER":
        raise HTTPException(403, "TEACHER_REQUIRED")
    if p.project_role not in ("LEADER", "TEACHER"):
        raise HTTPException(403, "LEADER_REQUIRED")


def risk_basis(conn: Connection, pid: int) -> dict:
    """忽略巡检时间和无关任务。重算当前风险以防跨越期限或短暂读到旧巡检。"""
    at = now()
    tasks = {t.task_id: t for t in conn.execute(text("""
        SELECT * FROM tasks WHERE project_id=:p
            AND plan_version=(SELECT MAX(version) FROM plan_versions WHERE project_id=:p)
            ORDER BY task_id
    """), {"p": pid}).mappings()}
    current = {(r["task_id"], r["kind"]): r for r in inspections.risks(conn, pid)["risks"]}
    facts = []
    for task in tasks.values():
        deps = dependencies(conn, task)
        for kind, blocked in inspections.classify(task.status, task.due_at, at, deps).items():
            r = current.pop((task.task_id, kind), None)
            due = inspections.iso(task.due_at)
            if not r or r["facts"] != {"status": task.status, "due_at": due,
                                      "version": task.task_version, "assignee_id": task.assignee_id,
                                      "blocked_by": blocked}:
                raise HTTPException(409, "CONTEXT_CHANGED")
            facts.append({"risk_id": r["id"], "kind": kind, "task_id": task.task_id,
                          "status": task.status, "due_at": due, "version": task.task_version,
                          "blocked_by": [{"task_id": t, "status": tasks[t].status,
                                          "version": tasks[t].task_version,
                                          "due_at": inspections.iso(tasks[t].due_at)} for t in blocked]})
    if current:
        raise HTTPException(409, "CONTEXT_CHANGED")
    return {"plan_version": next(iter(tasks.values())).plan_version if tasks else None, "risks": facts}


def comparisons(base: dict, paths: dict) -> list[dict]:
    """只传必要检查项、提交与证据编号。源码、路径、原件和身份留在服务端。"""
    tasks = {t["task_id"]: t for t in base["tasks"]}
    rows = []
    for item in base["items"]:
        for tid in dict.fromkeys(c["task_id"] for c in item["checks"]):
            task = tasks[tid]
            rows.append({"item_id": item["item_id"], "task_id": tid,
                         "checks": [c["check_text"] for c in item["checks"] if c["task_id"] == tid],
                         "submission_id": task["submission_id"], "evidence_ids": task["evidence_ids"],
                         "difference": paths[tid] if task["task_type"] == "SOURCE" else "REPORT"})
    return rows


def snapshot(conn: Connection, p: RowMapping, body: dict) -> tuple[dict, tuple | None]:
    """受理、发送、恢复和发布前重建同一份依据。"""
    action = body["action"]
    authorize(p, action)
    if p.stage_version != body["stage_version"]:
        raise HTTPException(409, "STAGE_CHANGED")
    if action == "ASSESS_ACCEPTANCE":
        row = service.load(conn, p.id, body["acceptance_round_id"])
        if p.stage != "QA_ACCEPTANCE" or row.decision or row.stage_version != p.stage_version:
            raise HTTPException(409, "STAGE_CHANGED")
        base, files = evidence.freeze(conn, p.id)
        baseline = json.loads(row.baseline)
        integration = baseline.pop("integration")
        if base != baseline:
            raise HTTPException(409, "EVIDENCE_MISMATCH")
        paths = integration["paths"] if integration else {}
        return {"baseline": fingerprint(json.loads(row.baseline)), "material": {
            "comparisons": comparisons(base, paths)}}, (row, files, base, paths)
    development(p)
    data = risk_basis(conn, p.id)
    if action == "EXPLAIN_RISKS":
        return {"material": data}, None
    zone = conn.scalar(text("SELECT time_zone FROM courses WHERE id=:c"), {"c": p.course_id})
    at = now()
    week, start = weekly.period(at, zone)
    args = {"p": p.id, "week": week, "start": start, "at": at}
    result, srs, plan = weekly.snapshot(conn, args, zone)
    result.pop("at")
    return {"week": result, "srs": srs, "plan": plan,
            "material": {**data, "period": week, "done": result["done"], "pending": result["pending"]}}, None


def submit(engine: Engine, request: Request, pid: int, command: SupervisionRequest | AssessmentRequest,
           cfg: Provider | None, storage: Storage | None, enqueue: Callable) -> dict:
    """同一组事实仅受理一次。验收原件在两次鉴权之间、项目锁外读取。"""
    body, action = command.model_dump(), command.action
    checked = None
    for _ in range(2):
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid, lock=True)
            authorize(p, action)
            if not cfg or not cfg.supervision_enabled or not cfg.allows(p) or cfg.model != command.model:
                raise HTTPException(409, "MODEL_SCOPE")
            cmd = Command.of(request, user.id, f"weekly/{pid}" if action == "WEEKLY_BRIEF"
                             else f"{action}/{pid}", body)
            if replay := cmd.replay(conn):
                return replay
            if action != "ASSESS_ACCEPTANCE":
                development(p)
                inspections.scan(conn, pid, now())
            frozen, verify = snapshot(conn, p, body)
            if action == "EXPLAIN_RISKS" and not frozen["material"]["risks"]:
                # 保留巡检刚关闭的风险期。先退出事务再返回无风险，不创建空运行。
                break
            signature = fingerprint([body, frozen])
            result = {**body, "signature": signature}
            args = {"p": pid, "a": action, "h": signature, "role": ROLES[action]}
            if action == "WEEKLY_BRIEF":
                result["period"] = args["week"] = frozen["week"]["period"]
                prior = conn.execute(text("""
                    SELECT d.run_id,r.mode FROM documents d JOIN agent_runs r ON r.id=d.run_id
                    WHERE d.project_id=:p AND d.kind='WEEKLY' AND d.source_ref=:week
                """), args).mappings().first()
                if prior:
                    if prior.mode != "REAL":
                        raise HTTPException(409, "WEEKLY_EXISTS")
                    return cmd.save(conn, {"run_id": prior.run_id, "mode": "REAL", "status": "SUCCEEDED"})
            existing = conn.execute(text("""
                SELECT id,status FROM agent_runs WHERE project_id=:p AND action=:a AND mode='REAL'
                AND (JSON_UNQUOTE(result->'$.signature')=:h OR (action='WEEKLY_BRIEF'
                    AND status IN ('RUNNING','QUEUED') AND JSON_UNQUOTE(result->'$.period')=:period))
                ORDER BY id DESC LIMIT 1
            """), {**args, "period": result.get("period")}).mappings().first()
            if existing:
                return cmd.save(conn, {"run_id": existing.id, "mode": "REAL", "status": existing.status})
            if not verify or checked:
                if verify and checked != (user.id, signature):
                    raise HTTPException(409, "CONTEXT_CHANGED")
                revision = conn.scalar(text("""
                    SELECT COALESCE(MAX(input_revision),0)+1 FROM agent_runs
                    WHERE project_id=:p AND role_code=:role
                """), args)
                rid = conn.execute(text("""
                    INSERT INTO agent_runs(project_id,actor_id,role_code,action,mode,status,
                        input_revision,result,request_key,body_hash,created_at,role_versions)
                    VALUES (:p,:u,:role,:a,'REAL','QUEUED',:v,:r,:k,:digest,:at,:roles)
                """), {**args, "u": user.id, "v": revision, "r": json.dumps(result), "k": cmd.key,
                       "digest": cmd.digest, "at": now(), "roles": freeze(*roles(action, frozen["material"]))}).lastrowid
                pin(conn, rid)
                enqueue(conn, cfg, p, rid, {"request": body, "frozen": frozen})
                return cmd.save(conn, {"run_id": rid, "mode": "REAL", "status": "QUEUED"})
            checked = (user.id, signature)
        row, files, base, paths = verify
        if not storage:
            raise HTTPException(409, "EVIDENCE_MISMATCH")
        raw = original(storage, row) if row.job_id else None
        if evidence.verify(storage, files, base, raw) != paths:
            raise HTTPException(409, "EVIDENCE_MISMATCH")
    else:
        raise HTTPException(409, "CONTEXT_CHANGED")
    raise HTTPException(409, "NO_RISKS")


def publish(conn: Connection, job: RowMapping, context: dict, output: dict) -> None:
    frozen = context["frozen"]
    result = {**json.loads(job.result), **output}
    if job.action == "WEEKLY_BRIEF":
        at = now()
        result.update(frozen["week"], at=inspections.iso(at))
        lines = weekly.render(result, real=True) + ["## 督导意见", output["summary"], output["next_steps"]]
        result["document_id"] = conn.execute(text("""
            INSERT INTO documents(project_id,kind,version,plan_version,markdown,created_at,
                source_ref,revision,issuer_id,run_id)
            VALUES (:p,'WEEKLY',:srs,:plan,:md,:at,:week,:rev,:u,:r)
        """), {"p": job.project_id, "srs": frozen["srs"], "plan": frozen["plan"], "at": at,
               "week": result["period"], "rev": job.input_revision, "u": job.actor_id,
               "r": job.run_id, "md": "\n\n".join(lines)+"\n"}).lastrowid
    elif job.action == "ASSESS_ACCEPTANCE":
        for item, ref in zip(result["findings"], frozen["material"]["comparisons"], strict=True):
            item.update(submission_id=ref["submission_id"], evidence_ids=ref["evidence_ids"])
    else:
        result["facts"] = frozen["material"]
    conn.execute(text("UPDATE agent_runs SET status='SUCCEEDED',result=:data WHERE id=:r"),
                 {"r": job.run_id, "data": json.dumps(result)})


def read(conn: Connection, user: RowMapping, pid: int, rid: int) -> dict | None:
    row = conn.execute(text("""
        SELECT id,action,status,result FROM agent_runs WHERE project_id=:p AND id=:r AND mode='REAL'
        AND action IN ('ASSESS_ACCEPTANCE','EXPLAIN_RISKS','WEEKLY_BRIEF')
    """), {"p": pid, "r": rid}).mappings().first()
    if not row:
        return None
    p = project(conn, user, pid)
    if row.action != "WEEKLY_BRIEF":
        authorize(p, row.action)
    result = json.loads(row.result)
    return {"run_id": rid, "action": row.action, "mode": "REAL", "status": row.status,
            "document_id": result.get("document_id"), "result": result}


def latest(conn: Connection, p: RowMapping, rid: int | None = None) -> dict | None:
    """教师可回看对应轮次，督导只显示仍适用于当前风险的解释。"""
    if rid is not None:
        if p.project_role != "TEACHER":
            return None
        action = "ASSESS_ACCEPTANCE"
    else:
        if p.project_role not in ("TEACHER", "LEADER") or p.stage != "DEVELOPMENT":
            return None
        action = "EXPLAIN_RISKS"
    row = conn.execute(text("""
        SELECT id,result FROM agent_runs WHERE project_id=:p AND mode='REAL' AND action=:a
        AND status='SUCCEEDED' AND (:r IS NULL OR JSON_EXTRACT(result,'$.acceptance_round_id')=:r)
        ORDER BY id DESC LIMIT 1
    """), {"p": p.id, "a": action, "r": rid}).mappings().first()
    if not row:
        return None
    result = json.loads(row.result)
    if rid is None:
        try:
            if result["stage_version"] != p.stage_version or result["facts"] != risk_basis(conn, p.id):
                return None
        except HTTPException:
            return None
    return {"run_id": row.id, **result}
