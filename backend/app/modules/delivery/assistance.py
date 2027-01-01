"""任务级本地辅助。脚手架只使用固定模板，禁止自动执行或代提交。"""
import json
from typing import Literal

from fastapi import HTTPException, Request
from sqlalchemy import Connection, Engine, text

from app.agents.versions import freeze, pin
from app.common.clock import now
from app.common.commands import event
from app.common.idempotency import command_hash
from app.common.schemas import StrictModel
from app.modules.auth.service import transaction
from app.modules.collaboration import tasks
from app.modules.collaboration.schemas import Identifier
from app.modules.planning.schemas import TaskId
from app.modules.projects.repository import project
from app.modules.snapshots.bindings import member_version


class Assistance(StrictModel):
    action: Literal["ASSIST"]
    task_id: TaskId
    task_version: Identifier
    level: Literal["SCAFFOLD_ONLY", "FULL"]


def context(conn: Connection, p, uid: int, body: Assistance) -> dict | None:
    task = tasks.load(conn, p.id, body.task_id)
    policy = conn.execute(text("""
        SELECT policy,policy_version FROM courses WHERE id=:id FOR SHARE
    """), {"id": p.course_id}).mappings().one()
    if (p.stage != "DEVELOPMENT" or task.assignee_id != uid or p.project_role == "TEACHER"
            or task.status not in ("IN_PROGRESS", "REJECTED") or task.task_version != body.task_version
            or policy.policy not in (body.level, "FULL")):
        return None
    prior = None
    if task.status == "REJECTED" and body.level == "FULL":
        prior = conn.scalar(text("""
            SELECT r.reason FROM submissions s JOIN review_rounds r
            ON r.project_id=s.project_id AND r.submission_id=s.id
            WHERE s.project_id=:p AND s.task_id=:t AND r.verdict='FAIL' AND s.withdrawn=0
            ORDER BY s.id DESC,r.round_no DESC LIMIT 1
        """), {"p": p.id, "t": task.task_id})
    return {"delivery": task.delivery, "prior": prior, "policy_version": policy.policy_version, "stage_version": p.stage_version,
            "member_version": member_version(conn, p.id, uid), "type": task.task_type,
            **body.model_dump()}


def render(ctx: dict) -> dict:
    """本地样例依据已经确认的交付类型给出参考，不读取学生提交或报告正文。"""
    report = ctx["type"] == "REPORT"
    suffix = "report" if report else ctx["delivery"].rsplit(".", 1)[-1].lower()
    scaffold, sample = {
        "report": ("报告/\n  证据/\n  测试记录/", "逐节记录版本、环境、操作、预期与实际，引用对应的证据编号。"),
        "sql": ("db/\n  schema.sql\n  tests/", "预约冲突可用 UNIQUE (device_id, slot_id) 约束。并发插入时单独处理重复键。"),
        "py": ("def submit(request):\n    pass", "先校验请求。在同一事务中写入预约，冲突时回滚并返回 409。"),
        "vue": ("src/\n  components/\n  tests/", "提交期间禁用按钮，收到 409 时保留输入并刷新时段，结束后恢复按钮。"),
    }.get(suffix, ("src/\ntests/", "分离输入校验、业务处理和错误处理，明确各步骤的返回值。"))
    if ctx["level"] == "SCAFFOLD_ONLY":
        return {"reference": scaffold, "explanation": "仅提供结构。", "verification": "按任务检查项补充内容。"}
    issue = "请先整改上一轮问题：" + ctx["prior"] if ctx["prior"] else "根据实际需求调整该样例。"
    return {"reference": sample, "explanation": f"{ctx['task_id']} · {ctx['delivery']}。{issue}",
            "verification": "分别记录成功、失败和边界用例，对照本任务验收项复查。"}


def submit(engine: Engine, request: Request, pid: int, body: Assistance) -> dict:
    """首次核权后释放事务，发布前重新读取策略和责任。拒绝只保存事件。"""
    key = request.headers.get("idempotency-key")
    digest = command_hash(key, pid, body.model_dump())
    for publish in (False, True):
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid, lock=True)
            fresh = context(conn, p, user.id, body)
            if not fresh or (publish and (uid != user.id or ctx != fresh)):
                event(conn, user.id, "ASSIST_DENIED", pid=pid, task_id=body.task_id)
                break
            args = {"p": pid, "u": user.id, "k": key}
            old = conn.execute(text("""
                SELECT id,body_hash,result,actor_auth_version FROM agent_runs WHERE project_id=:p AND actor_id=:u
                    AND action='ASSIST' AND request_key=:k FOR UPDATE
            """), args).mappings().first()
            if old:
                if old.actor_auth_version != user.auth_version:
                    raise HTTPException(403, "ASSIST_DENIED")
                if old.body_hash != digest:
                    raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
                if json.loads(old.result)["context"] != fresh:
                    raise HTTPException(403, "ASSIST_DENIED")
                return receipt(old.id)
            if publish:
                rev = conn.scalar(text("""
                    SELECT COALESCE(MAX(input_revision),0)+1 FROM agent_runs
                    WHERE project_id=:p AND role_code='dev_assistant'
                """), args)
                rid = conn.execute(text("""
                    INSERT INTO agent_runs(project_id,actor_id,role_code,action,mode,status,
                        input_revision,result,request_key,body_hash,created_at,role_versions)
                    VALUES (:p,:u,'dev_assistant','ASSIST','SAMPLE','SUCCEEDED',:rev,:r,:k,:h,:t,:roles)
                """), {**args, "roles": freeze("dev_assistant"), "rev": rev,
                       "r": json.dumps({"context": fresh, "output": output}), "h": digest, "t": now()}).lastrowid
                pin(conn, rid)
                event(conn, user.id, "ASSIST_READY", pid=pid, task_id=body.task_id, run_id=rid)
                return receipt(rid)
            uid, ctx = user.id, fresh
        output = render(ctx)
    raise HTTPException(403, "ASSIST_DENIED")


def receipt(rid: int) -> dict:
    return {"run_id": rid, "mode": "SAMPLE", "status": "SUCCEEDED"}


def read(conn: Connection, user, pid: int, rid: int, *, deliver: bool = True) -> dict | None:
    row = conn.execute(text("""
        SELECT actor_id,actor_auth_version,result FROM agent_runs WHERE project_id=:p AND id=:r AND action='ASSIST' AND mode='SAMPLE'
    """), {"p": pid, "r": rid}).mappings().first()
    if not row:
        return None
    p = project(conn, user, pid, lock=True)
    if row.actor_id != user.id:
        raise HTTPException(404, "NOT_FOUND")
    if row.actor_auth_version != user.auth_version:
        raise HTTPException(403, "ASSIST_DENIED")
    material = json.loads(row.result)
    ctx = material["context"]
    body = Assistance.model_validate({key: ctx[key] for key in Assistance.model_fields})
    if context(conn, p, user.id, body) != ctx:
        raise HTTPException(403, "ASSIST_DENIED")
    if not deliver:
        return receipt(rid)
    params = {"p": pid, "r": rid}
    if not conn.scalar(text("""
        SELECT id FROM team_events WHERE project_id=:p AND action='ASSIST_DELIVERED'
            AND JSON_EXTRACT(detail,'$.run_id')=:r LIMIT 1
    """), params):
        event(conn, user.id, "ASSIST_DELIVERED", pid=pid, task_id=body.task_id, run_id=rid)
    return {**receipt(rid), "action": "ASSIST", "level": body.level, "result": material["output"]}
