"""仅用于演示的需求追问、样例复核和版本化裁决。"""
import hashlib
import json
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from . import gates, model_runs, projects, provider, srs
from .auth import now


class GenerateSRS(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    model: Literal["deepseek-flash"] | None = None
    action: Literal["GENERATE_SRS"]
    context_run_id: int | None = Field(default=None, gt=0, le=2**53 - 1)
    user_input: str | None = Field(default=None, min_length=1, max_length=4000)

    @model_validator(mode="after")
    def check_pair(self):
        if (self.context_run_id is None) != (self.user_input is None):
            raise ValueError("补答必须同时提供前序运行和回答")
        return self


def leader_project(conn, user, pid, *, lock=False):
    row = projects.project(conn, user, pid, lock=lock)
    if row.project_role != "LEADER":
        raise HTTPException(403, "LEADER_REQUIRED")
    return row


RUN_SCOPE = """
    FROM agent_runs WHERE project_id=:pid AND role_code='req_analyst'
    AND action IN ('GENERATE_SRS','REVISE_SRS') AND mode IN ('SAMPLE','REAL')
"""
SELECT_RUN = "SELECT id AS run_id,mode,status,input_revision,context_run_id,result " + RUN_SCOPE


def latest(conn, pid):
    return conn.execute(text(SELECT_RUN + " ORDER BY input_revision DESC LIMIT 1"),
                        {"pid": pid}).mappings().first()


def read_run(conn, user, pid, run_id):
    leader_project(conn, user, pid)
    run = conn.execute(text(SELECT_RUN + " AND id=:rid"),
                       {"pid": pid, "rid": run_id}).mappings().first()
    if not run:
        raise HTTPException(404, "NOT_FOUND")
    info = model_runs.details(conn, run_id) if run.mode == "REAL" else {}
    return {**run, **info, "result": json.loads(run.result), "gate": gates.for_run(conn, pid, run_id)}


def question_result(project, previous, answer, real):
    if previous:
        result = json.loads(previous.result)
        question = result["missing_questions"].pop(0)
        if result.pop("dispute", None) and answer == "重新尝试":
            raise HTTPException(422, "CLARIFICATION_REQUIRED")
        result["answers"].append({"question": question, "answer": answer})
        return result

    if real:
        return {"missing_questions": [], "answers": []}
    source = project.initial_requirement.strip()
    questions = []
    if not source:
        questions.append("谁会使用这个项目？请描述他们最需要完成的一件事。")
    if "预约" in project.title + source:
        questions.append("多人同时预约同一时段时，如何确定成功者？其他人会收到什么提示？")
    else:
        questions.append("两人同时修改同一条记录时，系统应保留哪次操作？如何告知另一人？")
    questions.append("请给出一个可验收的例子，说明用户执行什么操作，应看到什么结果。")
    return {"missing_questions": questions, "answers": []}


def command_hash(key, *parts):
    if not key or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key):
        raise HTTPException(400, "INVALID_IDEMPOTENCY_KEY")
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).digest()


def decide(conn, user, pid, gid, body, key):
    project = leader_project(conn, user, pid, lock=True)
    digest = command_hash(key, pid, "SRS_DECISION", gid, body.model_dump())
    previous = latest(conn, pid)
    if previous and previous.mode == "REAL" and body.feedback:
        check_material([body.feedback], 1800)
    return gates.decide(conn, project, user, gid, body, key, digest, previous)


def check_material(values, max_bytes):
    if any(provider.SENSITIVE.search(value) for value in values):
        raise HTTPException(422, "SENSITIVE_INPUT")
    if sum(len(value.encode()) for value in values) > max_bytes:
        raise HTTPException(422, "INPUT_LIMIT")


def submit(conn, user, pid, body: GenerateSRS | srs.Revision, key, gid=None, cfg=None):
    project = leader_project(conn, user, pid, lock=True)
    editing = isinstance(body, srs.Revision)
    action = "REVISE_SRS" if editing else "GENERATE_SRS"
    data = body.model_dump() if body.model else body.model_dump(exclude={"model"})
    digest = command_hash(key, pid, action, gid, data) if editing else command_hash(key, pid, data)
    params = {"pid": pid, "uid": user["id"], "key": key, "action": action}
    receipt = conn.execute(text("""
        SELECT id AS run_id,mode,status,body_hash FROM agent_runs
        WHERE project_id=:pid AND actor_id=:uid AND action=:action AND request_key=:key
    """), params).mappings().first()
    if receipt:
        if receipt.body_hash != digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return {"run_id": receipt.run_id, "mode": receipt.mode, "status": receipt.status}

    if project.stage != "REQUIREMENT":
        raise HTTPException(409, "STAGE_CONFLICT")
    previous = latest(conn, pid)
    real = body.model is not None
    mode = "REAL" if real else "SAMPLE"
    if (previous and previous.mode != mode) or (real and (
            not cfg or not cfg.allows(project) or cfg.model != body.model)):
        raise HTTPException(409, "MODEL_SCOPE")
    if real:
        if editing:
            check_material(body.changes.values(), 4500)
        elif body.user_input:
            check_material([body.user_input], 1800)
    prior = changes = None
    if editing:
        target = gates.check_target(conn, project, gid, body.draft_version, previous)
        if target.status not in ("PENDING_CONFIRM", "REJECTED"):
            raise HTTPException(409, "DRAFT_VERSION_CONFLICT")
        prior = gates.for_run(conn, pid, previous.run_id)
        changes = body.changes
        answer = "修订 " + ", ".join(sorted(changes))
        result = json.loads(previous.result)
    else:
        answer = body.user_input
        if body.context_run_id is not None and not conn.scalar(
            text("SELECT id " + RUN_SCOPE + " AND id=:rid"),
            {"pid": pid, "rid": body.context_run_id},
        ):
            raise HTTPException(404, "NOT_FOUND")
        if (previous.run_id if previous else None) != body.context_run_id:
            raise HTTPException(409, "RUN_CONFLICT")
        if not previous or previous.status == "NEEDS_HUMAN":
            result = question_result(project, previous, answer, real)
        elif real and previous.status == "FAILED" and answer == "重新尝试":
            result = json.loads(previous.result)
        elif previous.status == "SUCCEEDED":
            prior = gates.for_run(conn, pid, previous.run_id)
            if prior and prior["status"] != "REJECTED":
                raise HTTPException(409, "RUN_CONFLICT")
            # 兼容 0002 已答完但尚无门禁的样例。补充内容给出 A2 的具体观察条件。
            changes = {"A2": answer}
            result = json.loads(previous.result)
        else:
            raise HTTPException(409, "RUN_CONFLICT")
    status = "NEEDS_HUMAN" if result["missing_questions"] else "SUCCEEDED"
    if real and status == "SUCCEEDED":
        status = "QUEUED"
    params.update(mode=mode, revision=previous.input_revision + 1 if previous else 1,
                  parent=previous.run_id if previous else None, answer=answer, status=status,
                  digest=digest, result=json.dumps(result, ensure_ascii=False), now=now())
    rid = conn.execute(text("""
        INSERT INTO agent_runs
        (project_id,actor_id,role_code,action,mode,status,input_revision,context_run_id,
         user_input,result,request_key,body_hash,created_at)
        VALUES (:pid,:uid,'req_analyst',:action,:mode,:status,:revision,:parent,
                :answer,:result,:key,:digest,:now)
    """), params).lastrowid
    if real:
        model_runs.enqueue(conn, cfg, project, rid, previous, prior, changes, result)
    elif status == "SUCCEEDED":
        gates.publish(conn, project, rid, result, prior, changes)
    event = "REQUIREMENT_ANSWERED" if previous else "REQUIREMENT_STARTED"
    conn.execute(text("""
        INSERT INTO collaboration_logs
        (project_id,actor_type,actor_id,action,after_version,created_at)
        VALUES (:pid,'USER',:uid,:event,:revision,:now)
    """), {**params, "event": "SRS_REVISED" if changes else event})
    return {"run_id": rid, "mode": mode, "status": status}
