"""负责人选版与正式取件。按任务串行，远端读写不占数据库事务。"""
import tempfile
from pathlib import Path
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, field_validator
from sqlalchemy import Connection, Engine, RowMapping, text

from app.common.clock import now
from app.common.commands import Command
from app.common.schemas import StrictModel
from app.integrations.github import Moved, RemoteError, valid_branch
from app.integrations.rustfs import StorageError
from app.modules.collaboration import tasks
from app.modules.collaboration.schemas import Identifier
from app.modules.delivery import review
from app.modules.projects.repository import members, project
from app.modules.snapshots import archive, bindings, jobs
from app.modules.snapshots.bindings import Access


class Selection(StrictModel):
    task_version: Identifier
    repo_binding_version: Identifier
    branch: str
    expected_sha: str = Field(pattern="^[0-9a-f]{40}$")

    @field_validator("branch")
    @classmethod
    def valid(cls, value: str) -> str:
        if not valid_branch(value):
            raise ValueError("分支名无效")
        return value


def owner(p: RowMapping, task: RowMapping, uid: int) -> None:
    if p.project_role not in ("LEADER", "MEMBER") or task.assignee_id != uid:
        raise HTTPException(403, "NOT_ASSIGNEE")


def ready(conn: Connection, p: RowMapping, task: RowMapping, version: int, kind: str) -> None:
    tasks.development(p)
    if (task.task_type != kind or task.task_version != version
            or task.status not in ("IN_PROGRESS", "REJECTED")):
        raise HTTPException(409, "TASK_STATE")
    if any(d["blocks_submit"] for d in tasks.dependencies(conn, task)):
        raise HTTPException(409, "TASK_BLOCKED")


def binding(conn: Connection, p: RowMapping, access: Access | None) -> int:
    b = bindings.current(conn, p.id)
    if not access or not b or b.revoked or not any(
        m["id"] == b.actor_id and m["role"] == "LEADER" for m in members(conn, p)
    ):
        raise HTTPException(409, "BINDING_CHANGED")
    access.check(p.id, b.actor_id, b.repository, b.platform)
    return b.version


def enqueue(conn: Connection, p: RowMapping, task: RowMapping, uid: int, access: Access | None,
            body: Selection, cmd: Command) -> dict:
    ready(conn, p, task, body.task_version, "SOURCE")
    if binding(conn, p, access) != body.repo_binding_version:
        raise HTTPException(409, "BINDING_CHANGED")
    args = {"p": p.id, "tid": task.task_id}
    if conn.scalar(text("""
        SELECT id FROM snapshot_jobs WHERE project_id=:p AND active_task=:tid FOR UPDATE
    """), args):
        raise HTTPException(409, "CAPTURE_IN_PROGRESS")
    job = conn.execute(text("""
        INSERT INTO snapshot_jobs(project_id,actor_id,binding_version,stage_version,member_version,
            branch,sha,request_key,body_hash,created_at,status,lease_until,task_id,task_version)
        VALUES (:p,:u,:repo_binding_version,:stage,:member,:branch,:expected_sha,:k,:h,:t,
                'QUEUED',:until,:tid,:task_version)
    """), {**args, **body.model_dump(), "u": uid, "stage": p.stage_version,
           "member": bindings.member_version(conn, p.id, uid), "t": now(), "until": now()+jobs.LEASE,
           "h": cmd.digest, "k": uuid4().hex})
    return cmd.save(conn, {"job_id": job.lastrowid})


def validate(conn: Connection, job: RowMapping, access: Access) -> RowMapping:
    user = conn.execute(text("""
        SELECT id,role FROM users WHERE id=:u AND active=1 AND demo=1 FOR SHARE
    """), {"u": job.actor_id}).mappings().first()
    if not user:
        raise HTTPException(403, "ACCESS_REVOKED")
    p = project(conn, user, job.project_id, lock=True)
    task = tasks.load(conn, p.id, job.task_id)
    owner(p, task, user.id)
    if bindings.member_version(conn, p.id, user.id) != job.member_version:
        raise HTTPException(403, "ACCESS_REVOKED")
    ready(conn, p, task, job.task_version, "SOURCE")
    if p.stage_version != job.stage_version or binding(conn, p, access) != job.binding_version:
        raise HTTPException(409, "BINDING_CHANGED")
    return task


def baseline(access: Access, job: RowMapping, task: RowMapping, previous: RowMapping | None,
             deadline: float) -> tuple[bytes | None, str | None]:
    """跨绑定禁止比较。基线缺失时仍独立检查本次全部必交项。"""
    sha = None
    try:
        if previous and previous.binding_version == job.binding_version:
            sha = previous.sha
            return review.original(access.storage, previous), sha
        fetch = getattr(access.source, "fetch_base", None)
        if task.start_binding == job.binding_version:
            sha = task.start_sha
            if sha and fetch:
                with tempfile.TemporaryDirectory() as tmp:
                    fetch(Path(tmp), sha, deadline)
                    return archive.build(Path(tmp), sha, deadline), sha
    except (RemoteError, OSError, archive.UnsafeTree, HTTPException):
        pass
    return None, sha


def process(engine: Engine, access: Access, jid: int) -> None:
    """领取代次、租约和任务版本同时有效才允许发布。"""
    with engine.connect() as conn:
        job = conn.execute(text("SELECT * FROM snapshot_jobs WHERE id=:j AND task_id IS NOT NULL"),
                           {"j": jid}).mappings().first()
    if not job:
        return
    pid, tid = job.project_id, job.task_id
    error = evidence = diff = None
    for publish in (False, True):
        with engine.begin() as conn:
            try:
                task = validate(conn, job, access)
            except HTTPException as exc:
                error = exc.detail if exc.status_code == 409 else "ACCESS_REVOKED"
            current = conn.execute(text("SELECT * FROM snapshot_jobs WHERE id=:j FOR UPDATE"),
                                   {"j": jid}).mappings().one()
            if (current.status != ("RUNNING" if publish else "QUEUED")
                    or current.attempt_no != job.attempt_no + int(publish) or current.lease_until <= now()):
                return
            if error:
                jobs.finish(conn, current, error)
                return
            if publish:
                assert evidence
                sid = review.record(conn, task, job.actor_id, evidence, "zip", job_id=jid, diff=diff)
                conn.execute(text("UPDATE snapshot_jobs SET status='SUCCEEDED' WHERE id=:j"), {"j": jid})
                break
            previous = review.find(conn, pid, tid)
            conn.execute(text("""
                UPDATE snapshot_jobs SET status='RUNNING',attempt_no=attempt_no+1,lease_until=:t WHERE id=:j
            """), {"j": jid, "t": now()+jobs.LEASE})
        try:
            deadline = monotonic()+55
            jobs.verify_head(access, job)
            with tempfile.TemporaryDirectory() as tmp:
                access.source.fetch(Path(tmp), job.branch, job.sha, deadline)
                data = archive.build(Path(tmp), job.sha, deadline)
            before, sha = baseline(access, job, task, previous, deadline)
            diff = review.comparison(before, data, sha)
            evidence = access.storage.write(pid, data)
            jobs.verify_head(access, job)
        except Moved:
            error = "HEAD_MOVED"
        except (OSError, RemoteError):
            error = "REMOTE_UNAVAILABLE"
        except archive.UnsafeTree:
            error = "UNSAFE_TREE"
        except StorageError:
            error = "STORAGE_FAILED"
    review.evaluate(engine, access.storage, pid, tid, sid, 1)
