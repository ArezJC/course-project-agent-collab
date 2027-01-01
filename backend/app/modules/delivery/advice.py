"""冻结本次报告审查或私有整改所需的最小资料，逐次核对授权。"""
import json
from collections.abc import Callable
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import Field
from sqlalchemy import Connection, Engine, RowMapping, text

from app.agents import delivery
from app.agents.versions import freeze, pin
from app.common.clock import now
from app.common.commands import event
from app.common.idempotency import command_hash
from app.common.schemas import StrictModel
from app.integrations.llm import provider
from app.integrations.llm.metering import ModelStop
from app.integrations.rustfs import Storage
from app.modules.auth.service import transaction
from app.modules.collaboration import tasks
from app.modules.collaboration.schemas import Identifier
from app.modules.delivery import reports, review
from app.modules.documents.repository import publish_review
from app.modules.planning.schemas import TaskId
from app.modules.projects.repository import project

ROLES = {"REVIEW_REPORT": "quality_reviewer", "ASSIST": "dev_assistant"}


class Target(StrictModel):
    model: Literal["deepseek-flash"]
    task_id: TaskId
    task_version: Identifier
    submission_id: Identifier
    review_round: Identifier


class ReviewRequest(Target):
    action: Literal["REVIEW_REPORT"]


class HelpRequest(Target):
    action: Literal["ASSIST"]
    level: Literal["FULL"]
    check_id: str = Field(pattern=r"^T[1-9][0-9]{0,5}-C[1-9][0-9]{0,5}$")


def snapshot(conn: Connection, p: RowMapping, uid: int, body: dict) -> tuple[dict, RowMapping]:
    """服务端反查当前原件、派发版本和局部检查，拒绝旧轮次和替别人求助。"""
    help_requested = body["action"] == "ASSIST"
    task = tasks.load(conn, p.id, body["task_id"])
    row = review.find(conn, p.id, task.task_id)
    if (p.stage != "DEVELOPMENT" or p.project_role == "TEACHER" or task.assignee_id != uid
            or not row or row.actor_id != uid):
        raise HTTPException(403, "ASSIST_DENIED" if help_requested else "NOT_ASSIGNEE")
    if (task.task_type != "REPORT" or task.task_version != body["task_version"]
            or row.withdrawn or row.id != body["submission_id"] or row.round_no != body["review_round"]
            or row.format not in ("docx", "pdf")):
        if help_requested:
            raise HTTPException(403, "ASSIST_DENIED")
        raise HTTPException(409, "REVIEW_CHANGED")
    if help_requested:
        if (p.assistance_policy != "FULL" or task.status != "REJECTED" or row.verdict != "FAIL"
                or not row.teacher_id or task.task_version != row.active_version + 1):
            raise HTTPException(403, "ASSIST_DENIED")
    elif not review.is_current(task, row, row.id, row.round_no, "INCONCLUSIVE"):
        raise HTTPException(409, "REVIEW_CHANGED")
    evidence = json.loads(row.evidence)[0]
    if evidence.get("uncertain") or not evidence.get("locations") or row.attachments:
        raise HTTPException(409, "EVIDENCE_MISMATCH")
    records = conn.execute(text("""
        SELECT v.requirement_version,c.check_id,c.check_text,c.item_id,i.body AS criterion
        FROM plan_versions v JOIN task_requirements c
            ON c.project_id=v.project_id AND c.requirement_version=v.requirement_version
        JOIN requirement_items i ON i.project_id=c.project_id AND i.version=c.requirement_version
            AND i.item_id=c.item_id
        WHERE v.project_id=:p AND v.version=:v AND c.task_id=:t ORDER BY c.check_id
    """), {"p": p.id, "v": task.plan_version, "t": task.task_id}).mappings().all()
    if (not records or len(records) > 32 or
            [(r.check_id, r.item_id, r.check_text) for r in records] !=
            [(c["check_id"], c["item_id"], c["check_text"]) for c in evidence["checks"]]):
        raise HTTPException(409, "REVIEW_CHANGED")
    data = {"task_id": task.task_id, "report_version": row.version_no, "round": row.round_no}
    if help_requested:
        selected = next((r for r in records if r.check_id == body["check_id"]), None)
        prior = evidence.get("advice", {})
        finding = next((f for f in prior.get("findings", []) if f["check_id"] == body["check_id"]), None)
        if not selected or not finding:
            raise HTTPException(422, "INVALID_REVIEW")
        data.update(check=dict(selected), finding=finding)
    else:
        data.update(checks=[dict(r) for r in records], unit=evidence["unit"])
    versions = conn.execute(text("""
        SELECT m.version AS membership,e.version AS enrollment,c.policy_version
        FROM project_members m JOIN projects p ON p.id=m.project_id
        JOIN courses c ON c.id=p.course_id
        JOIN course_enrollments e ON e.course_id=c.id AND e.user_id=m.user_id
        WHERE m.project_id=:p AND m.user_id=:u AND m.active AND e.active FOR SHARE
    """), {"p": p.id, "u": uid}).mappings().one()
    return {"request": body, "data": data, "sha256": row.sha256,
            "membership": versions.membership, "enrollment": versions.enrollment,
            "policy": versions.policy_version if help_requested else None,
            "plan_version": task.plan_version, "stage_version": p.stage_version,
            "delivery": task.delivery, "locations": evidence["locations"],
            "review_run_id": evidence.get("advice", {}).get("run_id") if help_requested else None}, row


def receipt(rid: int, status: str) -> dict:
    return {"run_id": rid, "mode": "REAL", "status": status}


def submit(engine: Engine, request: Request, pid: int, command: ReviewRequest | HelpRequest,
           cfg: provider.Provider | None, storage: Storage | None, enqueue: Callable) -> dict:
    """读取原件期间不持锁。按轮次防重，发布前再校验作业依据。"""
    key = request.headers.get("idempotency-key")
    body = command.model_dump()
    digest = command_hash(key, pid, body)
    for publish in (False, True):
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid, lock=True)
            if (not cfg or not cfg.delivery_enabled or not cfg.allows(p)
                    or not storage or cfg.model != command.model):
                raise HTTPException(409, "MODEL_SCOPE")
            try:
                current, row = snapshot(conn, p, user.id, body)
            except HTTPException as exc:
                if command.action != "ASSIST" or exc.status_code != 403:
                    raise
                event(conn, user.id, "ASSIST_DENIED", pid=pid, task_id=command.task_id)
                break
            args = {"p": pid, "u": user.id, "a": command.action, "k": key, "role": ROLES[command.action]}
            previous = conn.execute(text("""
                SELECT id,body_hash,status,mode,actor_auth_version FROM agent_runs WHERE project_id=:p
                    AND actor_id=:u AND action=:a AND request_key=:k FOR UPDATE
            """), args).mappings().first()
            if previous:
                if command.action == "ASSIST" and previous.actor_auth_version != user.auth_version:
                    raise HTTPException(403, "ASSIST_DENIED")
                if previous.mode != "REAL" or previous.body_hash != digest:
                    raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
                return receipt(previous.id, previous.status)
            if command.action == "REVIEW_REPORT":
                existing = conn.scalar(text("""
                    SELECT id FROM agent_runs WHERE project_id=:p AND actor_id=:u AND action=:a
                        AND JSON_EXTRACT(result,'$.submission_id')=:sid
                        AND JSON_EXTRACT(result,'$.review_round')=:round
                        AND status IN ('QUEUED','RUNNING','SUCCEEDED') LIMIT 1
                """), {**args, "sid": row.id, "round": row.round_no})
                if existing:
                    raise HTTPException(409, "REVIEW_CHANGED")
            if publish:
                if current != frozen or user.id != uid:
                    raise HTTPException(409, "CONTEXT_CHANGED")
                revision = conn.scalar(text("""
                    SELECT COALESCE(MAX(input_revision),0)+1 FROM agent_runs
                    WHERE project_id=:p AND role_code=:role
                """), args)
                rid = conn.execute(text("""
                    INSERT INTO agent_runs(project_id,actor_id,role_code,action,mode,status,
                        input_revision,result,request_key,body_hash,created_at,role_versions)
                    VALUES (:p,:u,:role,:a,'REAL','QUEUED',:v,:r,:k,:h,:at,:roles)
                """), {**args, "v": revision, "r": json.dumps(body), "h": digest,
                       "at": now(), "roles": freeze(args["role"])}).lastrowid
                pin(conn, rid)
                enqueue(conn, cfg, p, rid, {"frozen": frozen, "material": material})
                return receipt(rid, "QUEUED")
            frozen, uid = current, user.id
        material = dict(frozen["data"])
        if command.action == "REVIEW_REPORT":
            try:
                parsed = reports.inspect_isolated(row.format, review.original(storage, row),
                                                  frozen["delivery"], excerpts=True)
            except reports.InvalidReport:
                raise HTTPException(409, "EVIDENCE_MISMATCH") from None
            if not parsed.get("snippets") or parsed["locations"] != frozen["locations"]:
                raise HTTPException(409, "EVIDENCE_MISMATCH")
            material["snippets"] = parsed["snippets"]
        try:
            provider.payload(cfg, delivery.REVIEW if command.action == "REVIEW_REPORT" else delivery.HELP,
                             material)
        except ModelStop as exc:
            raise HTTPException(422, str(exc)) from None
    raise HTTPException(403, "ASSIST_DENIED")


def publish(conn: Connection, job: RowMapping, context: dict, output: dict) -> None:
    """质量意见附在当轮证据上，教师仍独占语义裁决。私人建议只留在本人运行内。"""
    frozen = context["frozen"]
    result = dict(frozen["request"])
    if job.action == "REVIEW_REPORT":
        row = review.find(conn, job.project_id, result["task_id"])
        evidence = json.loads(row.evidence)
        advice = {"run_id": job.run_id, **output}
        for finding in advice["findings"]:
            finding["position"] = frozen["locations"][finding["section"]]
        evidence[0]["advice"] = advice
        conn.execute(text("""
            UPDATE review_rounds SET evidence=:e WHERE project_id=:p AND submission_id=:s
                AND round_no=:r AND verdict='INCONCLUSIVE'
        """), {"e": json.dumps(evidence), "p": job.project_id, "s": row.id, "r": row.round_no})
        publish_review(conn, row, row.verdict, row.reason, evidence, None, now(), job.run_id)
    else:
        event(conn, job.actor_id, "ASSIST_READY", pid=job.project_id,
              task_id=result["task_id"], run_id=job.run_id)
    result["output"] = output
    conn.execute(text("UPDATE agent_runs SET status='SUCCEEDED',result=:r WHERE id=:id"),
                 {"r": json.dumps(result), "id": job.run_id})


def read(conn: Connection, user: RowMapping, pid: int, rid: int, *, deliver: bool = True) -> dict | None:
    """事件流只读状态。只有仍获准的本人读到成功建议才登记交付。"""
    row = conn.execute(text("""
        SELECT r.actor_id,r.actor_auth_version,r.action,r.status,r.result,j.context FROM agent_runs r
        JOIN model_jobs j ON j.run_id=r.id WHERE r.project_id=:p AND r.id=:id
        AND r.mode='REAL' AND r.action IN ('REVIEW_REPORT','ASSIST')
    """), {"p": pid, "id": rid}).mappings().first()
    if not row:
        return None
    p = project(conn, user, pid, lock=True)
    if user.id != row.actor_id:
        raise HTTPException(404, "NOT_FOUND")
    info = receipt(rid, row.status)
    if row.action == "ASSIST":
        if row.actor_auth_version != user.auth_version:
            raise HTTPException(403, "ASSIST_DENIED")
        context = json.loads(row.context)
        frozen = context["frozen"]
        fresh, _ = snapshot(conn, p, user.id, frozen["request"])
        if fresh != frozen:
            raise HTTPException(403, "ASSIST_DENIED")
        info["level"] = "FULL"
        if deliver and row.status == "SUCCEEDED":
            if not conn.scalar(text("""
                SELECT id FROM team_events WHERE project_id=:p AND action='ASSIST_DELIVERED'
                AND JSON_EXTRACT(detail,'$.run_id')=:r LIMIT 1
            """), {"p": pid, "r": rid}):
                event(conn, user.id, "ASSIST_DELIVERED", pid=pid,
                      task_id=frozen["request"]["task_id"], run_id=rid)
    result = json.loads(row.result)
    return {**info, "action": row.action, "result": result.get("output") if deliver else None}
