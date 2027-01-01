"""申诉补证单独冻结，教师受理后重走原件检查。"""
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import Field
from sqlalchemy import Engine, text

from app.common.clock import now
from app.common.commands import Command, event
from app.common.schemas import StrictModel
from app.integrations.llm.provider import SENSITIVE
from app.integrations.rustfs import Storage, StorageError
from app.modules.auth.service import transaction
from app.modules.collaboration import tasks
from app.modules.collaboration.schemas import Identifier, Reason
from app.modules.delivery import review, source
from app.modules.projects.repository import project


class Appeal(StrictModel):
    task_version: Identifier
    review_round: Identifier
    reason: Reason
    evidence: str = Field(min_length=1, max_length=8000)


class Reply(StrictModel):
    decision: Literal["ACCEPT", "REJECT"]
    reason: Reason


def create_router(engine: Engine, store: Storage) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{pid}/tasks/{tid}/submissions/{sid}/appeals")

    @router.post("", status_code=201)
    def submit(request: Request, pid: int, tid: str, sid: int, body: Appeal):
        raw = body.evidence.encode()
        for publish in (False, True):
            with transaction(engine, request, write=True) as (conn, user):
                p = project(conn, user, pid, lock=True)
                task = tasks.load(conn, pid, tid)
                source.owner(p, task, user.id)
                row = review.find(conn, pid, tid, sid)
                if not row or row.actor_id != user.id:
                    raise HTTPException(404, "NOT_FOUND")
                cmd = Command.of(request, user.id, f"appeal/{pid}", [tid, sid, body.model_dump()])
                if result := cmd.replay(conn):
                    return result
                tasks.development(p)
                if SENSITIVE.search(body.reason) or SENSITIVE.search(body.evidence):
                    raise HTTPException(422, "SENSITIVE_INPUT")
                args = {"p": pid, "s": sid, "r": body.review_round, "v": body.task_version,
                        "u": user.id, "why": body.reason, "at": now()}
                if (task.status != "REJECTED" or task.task_version != body.task_version
                        or review.find(conn, pid, tid).id != sid or row.withdrawn or row.verdict != "FAIL"
                        or row.active_version+1 != body.task_version or row.round_no != body.review_round
                        or conn.scalar(text("""SELECT id FROM appeals WHERE project_id=:p
                            AND submission_id=:s AND review_round=:r"""), args)):
                    raise HTTPException(409, "REVIEW_CHANGED")
                if publish:
                    key, size, digest = stored
                    aid = conn.execute(text("""
                        INSERT INTO appeals(project_id,submission_id,review_round,task_version,actor_id,
                            reason,created_at,object_key,size_bytes,sha256,status)
                        VALUES (:p,:s,:r,:v,:u,:why,:at,:k,:n,:h,'PENDING')
                    """), {**args, "k": key, "n": size, "h": digest}).lastrowid
                    event(conn, user.id, "APPEALED", pid=pid, task_id=tid, submission_id=sid, appeal_id=aid)
                    return cmd.save(conn, {"appeal_id": aid, "status": "PENDING"})
            try:
                stored = store.write(pid, raw)
            except StorageError:
                raise HTTPException(503, "UNAVAILABLE") from None

    @router.get("/{aid}/evidence")
    def evidence(request: Request, pid: int, tid: str, sid: int, aid: int):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            if not review.find(conn, pid, tid, sid):
                raise HTTPException(404, "NOT_FOUND")
            row = conn.execute(text("""
                SELECT * FROM appeals WHERE project_id=:p AND submission_id=:s AND id=:a
            """), {"p": pid, "s": sid, "a": aid}).mappings().first()
            if not row:
                raise HTTPException(404, "NOT_FOUND")
        data = review.original(store, row)
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
        return Response(data, media_type="text/plain", headers={
            "Content-Disposition": f'attachment; filename="appeal-{aid}.txt"',
            "X-Content-Type-Options": "nosniff", "X-Content-SHA256": row.sha256})

    @router.post("/{aid}/decision")
    def decide(request: Request, pid: int, tid: str, sid: int, aid: int, body: Reply,
               background: BackgroundTasks):
        accept = body.decision == "ACCEPT"
        for publish in (False, True):
            with transaction(engine, request, write=True) as (conn, user):
                p = project(conn, user, pid, lock=True)
                if p.project_role != "TEACHER":
                    raise HTTPException(403, "TEACHER_REQUIRED")
                task = tasks.load(conn, pid, tid)
                cmd = Command.of(request, user.id, f"appeal-reply/{pid}", [tid, sid, aid, body.model_dump()])
                if result := cmd.replay(conn):
                    return result
                tasks.development(p)
                if SENSITIVE.search(body.reason):
                    raise HTTPException(422, "SENSITIVE_INPUT")
                args = {"p": pid, "s": sid, "t": tid, "a": aid, "u": user.id, "at": now(),
                        "why": body.reason, "status": "ACCEPTED" if accept else "REJECTED"}
                appeal = conn.execute(text("""
                    SELECT * FROM appeals WHERE id=:a AND project_id=:p AND submission_id=:s FOR UPDATE
                """), args).mappings().first()
                row = review.find(conn, pid, tid)
                if (not appeal or appeal.status != "PENDING" or not row or row.id != sid or row.withdrawn
                        or row.verdict != "FAIL" or row.round_no != appeal.review_round
                        or task.status != "REJECTED" or task.assignee_id != appeal.actor_id
                        or task.task_version != appeal.task_version):
                    raise HTTPException(409, "REVIEW_CHANGED")
                if publish or not accept:
                    conn.execute(text("""
                        UPDATE appeals SET status=:status,decided_at=:at,decided_by=:u,reply=:why WHERE id=:a
                    """), args)
                    if accept:
                        args.update(n=row.round_no+1, v=task.task_version+1)
                        conn.execute(text("""
                            UPDATE tasks SET task_version=:v,status='PENDING_REVIEW'
                            WHERE project_id=:p AND task_id=:t
                        """), args)
                        conn.execute(text("UPDATE submissions SET reopened_version=:v WHERE id=:s"), args)
                        conn.execute(text("""
                            INSERT INTO review_rounds(project_id,submission_id,round_no,verdict,evidence,reason,created_at)
                            VALUES (:p,:s,:n,'QUEUED','[]','申诉受理，重新核验原件',:at)
                        """), args)
                        background.add_task(review.evaluate, engine, store, pid, tid, sid, args["n"])
                    event(conn, user.id, "APPEAL_"+args["status"], pid=pid, task_id=tid,
                          submission_id=sid, appeal_id=aid, review_round=args.get("n", row.round_no))
                    return cmd.save(conn, {"appeal_id": aid, "status": args["status"]})
            review.original(store, row)
            review.original(store, appeal)
    return router
