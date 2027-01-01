"""项目锁内冻结轮次，教师逐项确认后发布验收报告。"""
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import Connection, RowMapping, text

from app.common.clock import now
from app.common.commands import event
from app.common.schemas import StrictModel
from app.integrations.llm.provider import SENSITIVE
from app.modules.collaboration.schemas import Identifier, Reason
from app.modules.snapshots.jobs import Capture


class StartQA(StrictModel):
    stage_version: Identifier
    integration: Capture | None = None


class Experiment(StrictModel):
    target: Reason
    version: str = Field(pattern="^[0-9a-f]{40}$")
    steps: Reason
    result: Reason


class Evaluation(StrictModel):
    item_id: Reason
    confirmed: bool
    comment: Reason
    test: Experiment | None = None


class Decision(StrictModel):
    stage_version: Identifier
    decision: Literal["ARCHIVE", "RETURN_FOR_REWORK"]
    reason: Reason
    evaluations: list[Evaluation] = Field(min_length=1, max_length=512)
    rework: list[Reason] = Field(default_factory=list, max_length=512)


def publish(conn: Connection, pid: int, uid: int, version: int, baseline: dict,
            job: RowMapping | None = None, stored: tuple[str, int, str] | None = None,
            paths: dict | None = None) -> dict:
    key, size, digest = stored or (None, None, None)
    integration = None
    if job:
        integration = {"job_id": job.id, "branch": job.branch, "sha": job.sha,
                       "binding_version": job.binding_version, "size_bytes": size,
                       "sha256": digest, "paths": paths}
    at = now()
    rid = conn.execute(text("""
        INSERT INTO acceptance_rounds(project_id,stage_version,initiated_by,created_at,baseline,
            job_id,object_key,size_bytes,sha256) VALUES (:p,:v,:u,:at,:b,:j,:k,:n,:h)
    """), {"p": pid, "v": version+1, "u": uid, "at": at, "j": job.id if job else None,
           "k": key, "n": size, "h": digest,
           "b": json.dumps({**baseline, "integration": integration}, ensure_ascii=False)}).lastrowid
    conn.execute(text("""
        UPDATE projects SET stage='QA_ACCEPTANCE',stage_version=stage_version+1 WHERE id=:p
    """), {"p": pid})
    event(conn, uid, "START_QA", pid=pid, acceptance_round_id=rid, occurred_at=at)
    return {"acceptance_round_id": rid, "stage_version": version+1}


def load(conn: Connection, pid: int, rid: int) -> RowMapping:
    row = conn.execute(text("""
        SELECT * FROM acceptance_rounds WHERE project_id=:p AND id=:r
    """), {"p": pid, "r": rid}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row


def detail(row: RowMapping) -> dict:
    baseline = json.loads(row.baseline)
    assessment = json.loads(row.assessment) if row.assessment else None
    confirmed = {e["item_id"] for e in assessment["evaluations"] if e["confirmed"]} if assessment else set()
    gaps = [i["item_id"] for i in baseline["items"] if i["item_id"] not in confirmed]
    return {**baseline, "acceptance_round_id": row.id, "stage_version": row.stage_version,
            "initiated_by": row.initiated_by, "created_at": row.created_at.isoformat()+"Z",
            "decision": row.decision, "assessment": assessment, "decided_by": row.decided_by,
            "document_id": row.document_id, "decided_at": row.decided_at.isoformat()+"Z" if row.decided_at else None,
            "coverage": {"confirmed": len(confirmed), "total": len(baseline["items"]), "gaps": gaps}}


def validate(body: Decision, base: dict) -> None:
    if SENSITIVE.search(body.model_dump_json()):
        raise HTTPException(422, "SENSITIVE_INPUT")
    ids = {item["item_id"] for item in base["items"]}
    if len(body.evaluations) != len(ids) or {e.item_id for e in body.evaluations} != ids:
        raise HTTPException(409, "INVALID_COVERAGE")
    integration = base["integration"]
    for e in body.evaluations:
        item = next(i for i in base["items"] if i["item_id"] == e.item_id)
        if e.confirmed and integration:
            if any(integration["paths"].get(c["task_id"]) == "MISSING" for c in item["checks"]):
                raise HTTPException(409, "MISSING_DELIVERY")
            if not e.test or e.test.version != integration["sha"]:
                raise HTTPException(409, "TEST_EVIDENCE_REQUIRED")
    selected = set(body.rework)
    if body.decision == "ARCHIVE":
        if selected or not ids or not all(e.confirmed for e in body.evaluations):
            raise HTTPException(409, "INVALID_COVERAGE")
    elif (not selected or len(selected) != len(body.rework)
          or not selected <= {t["task_id"] for t in base["tasks"]}
          or any(d["kind"] == "HARD" and d["predecessor"] in selected
                 and d["task_id"] not in selected for d in base["dependencies"])):
        raise HTTPException(409, "REWORK_SCOPE")


def decide(conn: Connection, row: RowMapping, uid: int, body: Decision) -> dict:
    pid, rid, at = row.project_id, row.id, now()
    base = json.loads(row.baseline)
    stage = "ARCHIVED" if body.decision == "ARCHIVE" else "DEVELOPMENT"
    for tid in body.rework:
        conn.execute(text("""
            UPDATE tasks SET status='REJECTED',task_version=task_version+1
            WHERE project_id=:p AND task_id=:t
        """), {"p": pid, "t": tid})
        event(conn, uid, "TASK_REOPENED", pid=pid, task_id=tid, acceptance_round_id=rid, occurred_at=at)
    args = {"p": pid, "r": rid, "u": uid, "d": body.decision, "at": at,
            "srs": base["requirement_version"], "plan": base["plan_version"],
            "a": body.model_dump_json(), "stage": stage}
    lines = [f"# 项目验收 #{rid}", f"教师 #{uid} · {body.decision} · {body.reason}",
             f"需求 v{args['srs']} · 计划 v{args['plan']}",
             f"确认 {sum(e.confirmed for e in body.evaluations)}/{len(body.evaluations)}"]
    if course := base.get("origin"):
        lines.append(f"选题 {course['kind']} {course['id']} v{course['version']} · 截止 {course['deadline']}")
    if base["integration"]:
        lines.append(f"集成 SHA {base['integration']['sha']}")
    for t in base["tasks"]:
        lines.append(f"- {t['task_id']} v{t['task_version']} · 提交 #{t['submission_id']} · {t['sha256']}")
    for e in body.evaluations:
        item = next(i for i in base["items"] if i["item_id"] == e.item_id)
        lines.append(f"## {e.item_id} · {'通过' if e.confirmed else '未通过'}\n\n{e.comment}")
        lines.append(item["text"])
        lines.extend(f"- {c['check_id']} · {c['contribution']}" for c in item["checks"])
        if e.test:
            lines.append(f"{e.test.target} · {e.test.version}\n\n{e.test.steps}\n\n{e.test.result}")
    if body.rework:
        lines.append("整改任务 " + "、".join(body.rework))
    did = conn.execute(text("""
        INSERT INTO documents(project_id,kind,version,plan_version,markdown,created_at,source_ref,revision,issuer_id)
        SELECT :p,'ACCEPTANCE',:srs,:plan,:md,:at,CONCAT('acceptance/',:r),COUNT(*),:u
        FROM acceptance_rounds WHERE project_id=:p
    """), {**args, "md": "\n\n".join(lines)+"\n"}).lastrowid
    conn.execute(text("""
        UPDATE acceptance_rounds SET decision=:d,assessment=:a,decided_by=:u,decided_at=:at,
            document_id=:doc WHERE project_id=:p AND id=:r
    """), {**args, "doc": did})
    conn.execute(text("UPDATE projects SET stage=:stage,stage_version=stage_version+1 WHERE id=:p"), args)
    event(conn, uid, body.decision, pid=pid, acceptance_round_id=rid, document_id=did, occurred_at=at)
    return {"acceptance_round_id": rid, "stage": stage, "stage_version": row.stage_version+1, "document_id": did}
