"""集成取件复用领取租约，但不生成验证快照或任务提交。"""
import tempfile
from pathlib import Path
from time import monotonic

from fastapi import HTTPException
from sqlalchemy import Engine, RowMapping, text

from app.common.clock import now
from app.integrations.github import Moved, RemoteError
from app.integrations.rustfs import StorageError
from app.modules.acceptance import evidence, service
from app.modules.planning.rules import fingerprint
from app.modules.snapshots import archive, jobs
from app.modules.snapshots.bindings import Access


def head(access: Access, job: RowMapping) -> None:
    default, refs = access.source.refs()
    if default != job.branch or refs.get(default) != job.sha:
        raise Moved


def process(engine: Engine, access: Access, jid: int) -> None:
    with engine.connect() as conn:
        job = conn.execute(text("""
            SELECT * FROM snapshot_jobs WHERE id=:j AND acceptance_hash IS NOT NULL
        """), {"j": jid}).mappings().one()
    if not jobs.tick(engine, access, job):
        return
    error = None
    pid = job.project_id
    try:
        with engine.connect() as conn:
            baseline, files = evidence.freeze(conn, pid)
        if fingerprint(baseline) != job.acceptance_hash:
            raise HTTPException(409, "TASK_STATE")
        deadline = monotonic() + 55
        head(access, job)
        with tempfile.TemporaryDirectory() as tmp:
            access.source.fetch(Path(tmp), job.branch, job.sha, deadline)
            data = archive.build(Path(tmp), job.sha, deadline)
        paths = evidence.verify(access.storage, files, baseline, data)
        stored = access.storage.write(pid, data)
        head(access, job)
    except Moved:
        error = "HEAD_MOVED"
    except (OSError, RemoteError):
        error = "REMOTE_UNAVAILABLE"
    except archive.UnsafeTree:
        error = "UNSAFE_TREE"
    except StorageError:
        error = "STORAGE_FAILED"
    except HTTPException as exc:
        error = exc.detail
    with engine.begin() as conn:
        error = jobs.invalid(conn, job, access) or error
        current = conn.execute(text("SELECT * FROM snapshot_jobs WHERE id=:j FOR UPDATE"),
                               {"j": jid}).mappings().one()
        if (current.status != "RUNNING" or current.attempt_no != job.attempt_no + 1
                or current.lease_until <= now()):
            return
        if not error:
            try:
                if evidence.freeze(conn, pid)[0] != baseline:
                    error = "TASK_STATE"
            except HTTPException:
                error = "TASK_STATE"
        if error:
            jobs.finish(conn, current, error)
            return
        service.publish(conn, pid, job.actor_id, job.stage_version, baseline, job, stored, paths)
        conn.execute(text("UPDATE snapshot_jobs SET status='SUCCEEDED' WHERE id=:j"), {"j": jid})
