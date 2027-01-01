"""演示验证作业。领取及提交各自使用短事务，所有远端 I/O 在事务外。"""
import tempfile
from datetime import timedelta
from pathlib import Path
from time import monotonic

from fastapi import HTTPException
from pydantic import Field, field_validator
from sqlalchemy import Connection, Engine, RowMapping, text

from app.common.clock import now
from app.common.idempotency import command_hash
from app.common.schemas import StrictModel
from app.integrations.github import Moved, RemoteError, valid_branch
from app.integrations.rustfs import StorageError
from app.modules.projects.repository import leader_project
from app.modules.snapshots import archive, bindings
from app.modules.snapshots.bindings import Access

LEASE = timedelta(seconds=100)


class Capture(StrictModel):
    binding_version: int = Field(gt=0)
    branch: str
    sha: str = Field(pattern="^[0-9a-f]{40}$")

    @field_validator("branch")
    @classmethod
    def branch_name(cls, value: str) -> str:
        if not valid_branch(value):
            raise ValueError("不支持该分支名")
        return value


def active(conn: Connection, pid: int, uid: int, access: Access) -> RowMapping:
    binding = bindings.current(conn, pid)
    if not binding or binding.revoked or binding.actor_id != uid:
        raise HTTPException(409, "BINDING_CHANGED")
    access.check(pid, uid, binding.repository, binding.platform)
    return binding


def enqueue(conn: Connection, project: RowMapping, uid: int, access: Access,
            body: Capture, key: str | None) -> tuple[int, bool]:
    """在已锁定的项目下复用同一命令回执，禁止并行抢占。"""
    pid = project.id
    digest = command_hash(key, body.model_dump())
    args = {"p": pid, "u": uid, "k": key}
    prev = conn.execute(text("""
        SELECT id,body_hash FROM snapshot_jobs
        WHERE task_id IS NULL AND acceptance_hash IS NULL AND project_id=:p AND actor_id=:u AND request_key=:k FOR UPDATE
    """), args).mappings().first()
    if prev:
        if prev.body_hash != digest:
            raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
        return prev.id, False
    if active(conn, pid, uid, access).version != body.binding_version:
        raise HTTPException(409, "BINDING_CHANGED")
    if conn.scalar(text("SELECT id FROM snapshot_jobs WHERE active_slot=:p FOR UPDATE"), args):
        raise HTTPException(409, "CAPTURE_IN_PROGRESS")
    job = conn.execute(text("""
        INSERT INTO snapshot_jobs(project_id,actor_id,binding_version,stage_version,member_version,
            branch,sha,request_key,body_hash,created_at,status,lease_until)
        VALUES (:p,:u,:binding_version,:stage,:member,:branch,:sha,:k,:digest,:t,'QUEUED',:until)
    """), {**args, **body.model_dump(), "digest": digest, "stage": project.stage_version,
           "member": bindings.member_version(conn, pid, uid), "t": now(), "until": now() + LEASE})
    return job.lastrowid, True


def expire(engine: Engine) -> None:
    """单机验证不自动重试。超时释放槽位，由组长重新确认。"""
    with engine.begin() as conn:
        conn.execute(text("""
            UPDATE snapshot_jobs SET status='FAILED',error_code='TIMEOUT'
            WHERE (active_slot IS NOT NULL OR active_task IS NOT NULL) AND lease_until<=:t
        """), {"t": now()})


def invalid(conn: Connection, job: RowMapping, access: Access) -> str | None:
    user = conn.execute(text("""
        SELECT id,role FROM users WHERE id=:u AND active=1 AND demo=1 FOR SHARE
    """), {"u": job.actor_id}).mappings().first()
    if not user:
        return "ACCESS_REVOKED"
    pid = job.project_id
    try:
        project = leader_project(conn, user, pid, lock=True)
        if bindings.member_version(conn, pid, user.id) != job.member_version:
            return "ACCESS_REVOKED"
        if (project.stage == "ARCHIVED" or project.stage_version != job.stage_version
                or active(conn, pid, user.id, access).version != job.binding_version):
            return "BINDING_CHANGED"
    except HTTPException:
        return "ACCESS_REVOKED"
    return None


def finish(conn: Connection, job: RowMapping, error: str | None,
           evidence: tuple[str, int, str] | None = None) -> None:
    status = "STALE" if error in ("HEAD_MOVED", "BINDING_CHANGED", "TASK_STATE", "TASK_BLOCKED", "DEVELOPMENT_REQUIRED") else "FAILED"
    if not error and evidence:
        key, size, digest = evidence
        conn.execute(text("""
            INSERT INTO verification_snapshots(project_id,job_id,object_key,size_bytes,sha256,created_at)
            VALUES (:p,:j,:key,:n,:digest,:t)
        """), {"p": job.project_id, "j": job.id, "key": key,
               "n": size, "digest": digest, "t": now()})
        bindings.log(conn, job.project_id, job.actor_id, "SNAPSHOT_VERIFIED", job.binding_version)
        status = "SUCCEEDED"
    conn.execute(text("""
        UPDATE snapshot_jobs SET status=:s,error_code=:e WHERE id=:j
    """), {"j": job.id, "s": status, "e": error})


def tick(engine: Engine, access: Access, job: RowMapping, *, publish: bool = False,
         error: str | None = None, evidence: tuple[str, int, str] | None = None) -> bool:
    """领取与发布按相同顺序锁定，禁止已过期或换代的执行者发布。"""
    with engine.begin() as conn:
        reason = invalid(conn, job, access)
        current = conn.execute(text("SELECT * FROM snapshot_jobs WHERE id=:j FOR UPDATE"),
                               {"j": job.id}).mappings().one()
        expected = "RUNNING" if publish else "QUEUED"
        if (current.status != expected or current.attempt_no != job.attempt_no + int(publish)
                or current.lease_until <= now()):
            return False
        if publish or reason:
            finish(conn, current, reason or error, evidence)
            return False
        conn.execute(text("""
            UPDATE snapshot_jobs SET status='RUNNING',attempt_no=attempt_no+1,lease_until=:until
            WHERE id=:j
        """), {"j": job.id, "until": now() + LEASE})
        return True


def verify_head(access: Access, job: RowMapping) -> None:
    if access.source.refs()[1].get(job.branch) != job.sha:
        raise Moved


def process(engine: Engine, access: Access, jid: int) -> None:
    """读完后销毁裸仓，再复验远端和本地权限。失败只记录固定错误码。"""
    with engine.connect() as conn:
        job = conn.execute(text("SELECT * FROM snapshot_jobs WHERE id=:j"),
                           {"j": jid}).mappings().one()
    if job.task_id or job.acceptance_hash or not tick(engine, access, job):
        return
    error = evidence = None
    try:
        deadline = monotonic() + 55
        verify_head(access, job)
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            access.source.fetch(cwd, job.branch, job.sha, deadline)
            data = archive.build(cwd, job.sha, deadline)
        evidence = access.storage.write(job.project_id, data)
        verify_head(access, job)
    except Moved:
        error = "HEAD_MOVED"
    except (OSError, RemoteError):
        error = "REMOTE_UNAVAILABLE"
    except archive.UnsafeTree:
        error = "UNSAFE_TREE"
    except StorageError:
        error = "STORAGE_FAILED"
    tick(engine, access, job, publish=True, error=error, evidence=evidence)


SELECT = """
    SELECT j.id AS job_id,j.binding_version,j.branch,j.sha,j.status,j.error_code,
           COALESCE(s.sha256,a.sha256) AS sha256,COALESCE(s.size_bytes,a.size_bytes) AS size_bytes,
           a.id AS acceptance_round_id,j.task_id,d.id AS submission_id FROM snapshot_jobs j LEFT JOIN verification_snapshots s
           ON j.project_id=s.project_id AND j.id=s.job_id LEFT JOIN submissions d ON d.job_id=j.id
           LEFT JOIN acceptance_rounds a ON j.id=a.job_id AND j.project_id=a.project_id WHERE j.project_id=:p
"""


def listing(conn: Connection, pid: int) -> list[dict]:
    return [dict(row) for row in conn.execute(
        text(SELECT + " AND j.task_id IS NULL AND j.acceptance_hash IS NULL ORDER BY j.id DESC LIMIT 20"), {"p": pid}).mappings()]
