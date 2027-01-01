"""冻结证据、可重复的静态检查与按轮次授权的人工复核。"""
import hashlib
import io
import json
from datetime import timedelta
from typing import Literal
from zipfile import ZipFile

from fastapi import HTTPException, Request
from pydantic import Field
from sqlalchemy import Connection, Engine, RowMapping, text

from app.agents.versions import VERSIONS
from app.common.clock import now
from app.common.commands import Command, event
from app.common.schemas import StrictModel
from app.integrations.llm.provider import SENSITIVE
from app.integrations.rustfs import EvidenceMismatch, Storage, StorageError
from app.modules.auth.service import transaction
from app.modules.collaboration import tasks
from app.modules.collaboration.schemas import Identifier
from app.modules.delivery import reports
from app.modules.documents.repository import publish_review
from app.modules.projects.repository import project

SELECT = """
    SELECT s.*,COALESCE(s.reopened_version,s.task_version) AS active_version,
        a.id AS appeal_id,a.status AS appeal_status,a.reason AS appeal_reason,a.reply AS appeal_reply,
        a.sha256 AS appeal_digest,
        (SELECT JSON_ARRAYAGG(JSON_OBJECT('id',x.id,'key',x.object_key,'size',x.size_bytes,'digest',x.sha256))
         FROM appeals x WHERE x.project_id=s.project_id AND x.submission_id=s.id
         AND x.status='ACCEPTED' AND x.review_round<r.round_no) AS attachments,
        j.sha,j.binding_version,j.branch,r.round_no,r.verdict,r.evidence,r.reason,r.teacher_id
    FROM submissions s LEFT JOIN snapshot_jobs j ON j.id=s.job_id AND j.project_id=s.project_id
    JOIN review_rounds r ON r.project_id=s.project_id AND r.submission_id=s.id
    LEFT JOIN appeals a ON a.project_id=s.project_id AND a.submission_id=s.id AND a.review_round=r.round_no
    WHERE s.project_id=:p AND s.task_id=:t
"""


class Decision(StrictModel):
    review_round: Identifier
    decision: Literal["PASS", "FAIL", "RETRY"]
    reason: str = Field(min_length=1, max_length=500)
    evidence_ids: list[str] = Field(min_length=1, max_length=32)


def find(conn: Connection, pid: int, tid: str, sid: int | None = None) -> RowMapping | None:
    return conn.execute(text(SELECT + """
        AND (:sid IS NULL OR s.id=:sid) ORDER BY s.id DESC,r.round_no DESC LIMIT 1
    """), {"p": pid, "t": tid, "sid": sid}).mappings().first()


def public(row: RowMapping) -> dict:
    appeal = {"appeal_id": row.appeal_id, "status": row.appeal_status, "reason": row.appeal_reason,
              "reply": row.appeal_reply, "sha256": row.appeal_digest} if row.appeal_id else None
    return {"appeal": appeal, "submission_id": row.id, "artifact_id": row.id, "version_no": row.version_no,
            "actor_id": row.actor_id, "format": row.format, "sha256": row.sha256,
            "size_bytes": row.size_bytes, "sha": row.sha, "branch": row.branch,
            "binding_version": row.binding_version, "review_round": row.round_no,
            "review_status": row.verdict, "reason": row.reason, "teacher_id": row.teacher_id,
            "created_at": row.created_at.isoformat() + "Z", "withdrawn": bool(row.withdrawn),
            "comparison": json.loads(row.comparison) if row.comparison else None,
            "evidence": json.loads(row.evidence)}


def original(store: Storage, row: RowMapping) -> bytes:
    try:
        for item in json.loads(row.get("attachments") or "[]"):
            store.read(row.project_id, item["key"], item["size"], item["digest"])
        return store.read(row.project_id, row.object_key, row.size_bytes, row.sha256)
    except EvidenceMismatch:
        raise HTTPException(409, "EVIDENCE_MISMATCH") from None
    except StorageError:
        raise HTTPException(503, "UNAVAILABLE") from None


def manifest(raw: bytes) -> dict[str, str]:
    with ZipFile(io.BytesIO(raw)) as z:
        return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()}


def comparison(before: bytes | None, after: bytes, sha: str | None) -> dict:
    if before is None:
        return {"available": False, "base_sha": sha}
    old, new = manifest(before), manifest(after)
    return {"available": True, "base_sha": sha, "added": sorted(new.keys()-old.keys()),
            "removed": sorted(old.keys()-new.keys()),
            "modified": sorted(k for k in new.keys() & old.keys() if new[k] != old[k])}


def record(conn: Connection, task: RowMapping, uid: int, evidence: tuple[str, int, str],
           fmt: str, *, job_id: int | None = None, diff: dict | None = None) -> int:
    """调用者锁定项目并复核任务。交付、审查与事件一并提交。"""
    pid, tid = task.project_id, task.task_id
    previous = find(conn, pid, tid)
    number = previous.version_no + 1 if previous else 1
    key, size, digest = evidence
    args = {"p": pid, "t": tid, "v": task.task_version + 1, "u": uid, "n": number,
            "j": job_id, "key": key, "fmt": fmt, "size": size, "h": digest, "now": now(),
            "diff": json.dumps(diff) if diff else None}
    if previous:
        conn.execute(text("""
            UPDATE appeals SET status='SUPERSEDED' WHERE project_id=:p AND submission_id=:sid AND status='PENDING'
        """), {"p": pid, "sid": previous.id})
    sid = conn.execute(text("""
        INSERT INTO submissions(project_id,task_id,version_no,actor_id,task_version,job_id,
            format,object_key,size_bytes,sha256,created_at,comparison)
        VALUES (:p,:t,:n,:u,:v,:j,:fmt,:key,:size,:h,:now,:diff)
    """), args).lastrowid
    conn.execute(text("""
        UPDATE tasks SET status='PENDING_REVIEW',task_version=:v WHERE project_id=:p AND task_id=:t
    """), args)
    conn.execute(text("""
        INSERT INTO review_rounds(project_id,submission_id,round_no,verdict,evidence,reason,created_at)
        VALUES (:p,:sid,1,'QUEUED','[]','等待规则检查',:now)
    """), {**args, "sid": sid})
    event(conn, uid, "SUBMITTED", pid=pid, task_id=tid, submission_id=sid, version_no=number)
    return sid


def assess(row: RowMapping, delivery: str, raw: bytes) -> tuple[str, str, dict]:
    """仅确定性的缺失触发退回，语义判断交任课教师。"""
    evidence = {"id": f"E{row.id}", "sha256": row.sha256}
    if row.format == "zip":
        evidence.update(path=delivery, sha=row.sha)
        with ZipFile(io.BytesIO(raw)) as z:
            if delivery not in z.namelist():
                return "FAIL", "未找到约定交付路径", evidence
            lines = z.read(delivery).splitlines()
            evidence["lines"] = [1, len(lines)] if lines else []
            if not any(line.strip() for line in lines):
                return "FAIL", "约定文件为空", evidence
    else:
        parsed = reports.inspect_isolated(row.format, raw, delivery)
        evidence.update(parsed)
        if parsed["uncertain"]:
            return "INCONCLUSIVE", "无法可靠定位章节，请核查原件", evidence
        if parsed["missing"]:
            return "FAIL", "缺少约定章节：" + "、".join(parsed["missing"])[:460], evidence
    return "INCONCLUSIVE", "材料已定位，需人工核验局部检查项", evidence


def transition(conn: Connection, row: RowMapping, result: str, reason: str, evidence: list,
               teacher: int | None = None) -> None:
    args = {"p": row.project_id, "t": row.task_id, "id": row.id, "r": row.round_no,
            "result": result, "e": json.dumps(evidence), "reason": reason, "u": teacher, "now": now()}
    conn.execute(text("""
        UPDATE review_rounds SET verdict=:result,evidence=:e,reason=:reason,teacher_id=:u,
            decided_at=:now WHERE project_id=:p AND submission_id=:id AND round_no=:r
    """), args)
    if result in ("PASS", "FAIL"):
        conn.execute(text("""
            UPDATE tasks SET status=:s,task_version=task_version+1 WHERE project_id=:p AND task_id=:t
        """), {**args, "s": "DONE" if result == "PASS" else "REJECTED"})
    doc = publish_review(conn, row, result, reason, evidence, teacher, args["now"])
    task = tasks.load(conn, row.project_id, row.task_id)
    event(conn, teacher or row.actor_id, "TEACHER_REVIEW" if teacher else "RULE_REVIEW",
          pid=row.project_id, task_id=row.task_id, submission_id=row.id, review_round=row.round_no,
          occurred_at=args["now"], document_id=doc, rule_version=VERSIONS["quality_reviewer"],
          assignee_id=row.actor_id, version=task.task_version,
          decided_at=args["now"].isoformat() + "Z",
          due_at=task.due_at.isoformat() + "Z" if task.due_at else None,
          verdict=result, evidence_ids=[e["id"] for e in evidence])


def is_current(task: RowMapping, row: RowMapping | None, sid: int, number: int, verdict: str) -> bool:
    return bool(row and row.id == sid and not row.withdrawn and row.round_no == number
                and row.verdict == verdict and task.status == "PENDING_REVIEW"
                and row.active_version == task.task_version and task.assignee_id == row.actor_id)


def evaluate(engine: Engine, store: Storage, pid: int, tid: str, sid: int, number: int) -> None:
    """审查始终重新读取冻结对象。撤回或过期轮次无法改写新提交。"""
    with engine.connect() as conn:
        row = find(conn, pid, tid)
        task = tasks.load(conn, pid, tid)
        if not row or not is_current(task, row, sid, number, "QUEUED"):
            return
        checks = conn.execute(text("""
            SELECT check_id,item_id,check_text FROM task_requirements
            WHERE requirement_version=(SELECT MAX(version) FROM requirement_versions WHERE project_id=:p)
            AND project_id=:p AND task_id=:t ORDER BY check_id
        """), {"p": pid, "t": tid}).mappings().all()
    try:
        raw = original(store, row)
        result, reason, item = assess(row, task.delivery, raw)
    except (HTTPException, reports.InvalidReport):
        result, reason = "INCONCLUSIVE", "证据不可解析或不可用，请复查原件"
        item = {"id": f"E{sid}", "sha256": row.sha256, "uncertain": True}
    with engine.begin() as conn:
        actor = conn.execute(text("""
            SELECT id,role FROM users WHERE id=:u AND role='STUDENT' AND active AND demo FOR SHARE
        """), {"u": row.actor_id}).mappings().first()
        if not actor:
            return
        try:
            p = project(conn, actor, pid, lock=True)
        except HTTPException:
            return
        current = find(conn, pid, tid)
        if (not current or p.stage != "DEVELOPMENT"
                or not is_current(tasks.load(conn, pid, tid), current, sid, number, "QUEUED")):
            return
        # 静态证据能证明文件和章节是否存在，无法证明运行时语义。
        item["rule"] = reason
        item["checks"] = [{**check, "observation": "UNKNOWN"} for check in checks]
        evidence = [item]
        for attachment in sorted(json.loads(current.attachments or "[]"), key=lambda x: x["id"]):
            evidence.append({"id": f"AP{attachment['id']}", "sha256": attachment["digest"],
                             "rule": "申诉补证，需人工核验", "checks": []})
        transition(conn, current, result, reason, evidence)


def recover(engine: Engine, store: Storage) -> None:
    """恢复因进程中断未完成的轮次。重复执行仍须在发布时核对当轮。"""
    with engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT s.project_id,s.task_id,s.id,r.round_no FROM review_rounds r
            JOIN submissions s ON s.project_id=r.project_id AND s.id=r.submission_id
            JOIN tasks t ON t.project_id=s.project_id AND t.task_id=s.task_id
            JOIN project_members m ON m.project_id=s.project_id AND m.user_id=s.actor_id
            WHERE r.verdict='QUEUED' AND r.created_at<:limit AND NOT s.withdrawn AND m.active
              AND t.status='PENDING_REVIEW' AND t.task_version=COALESCE(s.reopened_version,s.task_version)
            ORDER BY r.created_at LIMIT 5
        """), {"limit": now()-timedelta(minutes=2)}).all()
    for pid, tid, sid, number in rows:
        evaluate(engine, store, pid, tid, sid, number)


def decide(engine: Engine, store: Storage, request: Request, pid: int, tid: str,
           sid: int, body: Decision) -> tuple[dict, bool]:
    """先核验证据与权限，事务外重读原件，随后重新锁定当轮。"""
    for publish in (False, True):
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid, lock=True)
            if p.project_role != "TEACHER":
                raise HTTPException(403, "TEACHER_REQUIRED")
            if SENSITIVE.search(body.reason):
                raise HTTPException(422, "SENSITIVE_INPUT")
            task = tasks.load(conn, pid, tid)
            row = find(conn, pid, tid)
            if not find(conn, pid, tid, sid):
                raise HTTPException(404, "NOT_FOUND")
            cmd = Command.of(request, user.id, f"review/{pid}",
                             [tid, sid, body.model_dump()])
            if replay := cmd.replay(conn):
                return replay, False
            tasks.development(p)
            if not row or not is_current(task, row, sid, body.review_round, "INCONCLUSIVE"):
                raise HTTPException(409, "REVIEW_CHANGED")
            evidence = json.loads(row.evidence)
            if set(body.evidence_ids) != {e["id"] for e in evidence}:
                raise HTTPException(422, "INVALID_INPUT")
            if publish:
                retry = body.decision == "RETRY"
                number = row.round_no + int(retry)
                if retry:
                    conn.execute(text("""
                        INSERT INTO review_rounds(project_id,submission_id,round_no,verdict,
                            evidence,reason,created_at) VALUES (:p,:id,:n,'QUEUED','[]','等待重新核验',:t)
                    """), {"p": pid, "id": sid, "n": number, "t": now()})
                    event(conn, user.id, "REVIEW_RETRY", pid=pid, task_id=tid, submission_id=sid,
                          review_round=number, reason=body.reason, evidence_ids=body.evidence_ids)
                else:
                    transition(conn, row, body.decision, body.reason, evidence, user.id)
                return cmd.save(conn, {"submission_id": sid, "review_round": number,
                                       "review_status": "QUEUED" if retry else body.decision}), retry
        original(store, row)
    raise RuntimeError("审查轮次异常")
