"""由部署者限定仓库、项目和组长。关联短时有效，版本单调递增。"""
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Literal, Protocol
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import Field
from sqlalchemy import Connection, RowMapping, text

from app.common.clock import now
from app.common.schemas import StrictModel
from app.integrations.github import RemoteError
from app.integrations.rustfs import Storage
from app.modules.projects.repository import leader_project
from app.modules.snapshots.hooks import Hook


class Source(Protocol):
    @property
    def repository(self) -> str: ...
    def refs(self) -> tuple[str, dict[str, str]]: ...
    def fetch(self, cwd: Path, branch: str, sha: str, deadline: float) -> None: ...


@dataclass(frozen=True)
class Access:
    project: int
    actor: int
    source: Source
    storage: Storage
    hook: Hook | None = None

    @property
    def platform(self) -> str:
        return getattr(self.source, "platform", "GITHUB")

    def check(self, pid: int, uid: int, repository: str, platform: str) -> None:
        if platform != self.platform:
            raise HTTPException(403, "REPOSITORY_DENIED")
        if (pid, uid, repository) != (self.project, self.actor, self.source.repository):
            raise HTTPException(403, "REPOSITORY_DENIED")

    def refs(self) -> tuple[str, dict[str, str]]:
        try:
            return self.source.refs()
        except RemoteError:
            raise HTTPException(503, "REMOTE_UNAVAILABLE") from None


class Target(StrictModel):
    platform: Literal["GITHUB", "GITEE"]
    repository: str = Field(min_length=3, max_length=140)


class Bind(Target):
    authorization_id: str = Field(pattern="^[a-f0-9]{32}$")


def member_version(conn: Connection, pid: int, uid: int) -> int:
    return conn.execute(text("""
        SELECT version FROM project_members WHERE project_id=:p AND user_id=:u FOR SHARE
    """), {"p": pid, "u": uid}).scalar_one()


def editable(conn: Connection, user: RowMapping, pid: int) -> RowMapping:
    project = leader_project(conn, user, pid, lock=True)
    if project.stage == "ARCHIVED":
        raise HTTPException(409, "ARCHIVED")
    return project


def current(conn: Connection, pid: int) -> RowMapping | None:
    return conn.execute(text("""
        SELECT * FROM repository_bindings WHERE project_id=:p ORDER BY version DESC LIMIT 1 FOR SHARE
    """), {"p": pid}).mappings().first()


def etag(row: RowMapping) -> str:
    return f'"repository-{row.project_id}-{row.version}"'


def precondition(request: Request, row: RowMapping | None) -> None:
    create = not row or row.revoked
    header, other = ("if-none-match", "if-match") if create else ("if-match", "if-none-match")
    if header not in request.headers and other not in request.headers:
        raise HTTPException(428, "PRECONDITION_REQUIRED")
    if (other in request.headers or request.headers.getlist(header) !=
            (["*"] if create else [etag(row)])):
        raise HTTPException(412, "VERSION_CONFLICT")


def authorize(conn: Connection, pid: int, uid: int, target: Target) -> str:
    code = uuid4().hex
    conn.execute(text("DELETE FROM repository_grants WHERE project_id=:p"), {"p": pid})
    conn.execute(text("""
        INSERT INTO repository_grants
        (project_id,actor_id,request_id,repository,platform,expires_at,member_version)
        VALUES (:p,:u,:code,:repo,:platform,:expiry,:member)
    """), {"p": pid, "u": uid, "code": code, "repo": target.repository, "platform": target.platform,
           "expiry": now() + timedelta(minutes=5), "member": member_version(conn, pid, uid)})
    return code


def check_grant(conn: Connection, pid: int, uid: int, body: Bind) -> None:
    row = conn.execute(text("""
        SELECT * FROM repository_grants WHERE project_id=:p AND actor_id=:u
        AND request_id=:code AND expires_at>:t FOR UPDATE
    """), {"p": pid, "u": uid, "code": body.authorization_id, "t": now()}).mappings().first()
    if (not row or row.repository != body.repository or row.platform != body.platform
            or row.member_version != member_version(conn, pid, uid)):
        raise HTTPException(403, "REPOSITORY_DENIED")


def log(conn: Connection, pid: int, uid: int, action: str, version: int) -> None:
    conn.execute(text("""
        INSERT INTO collaboration_logs(project_id,actor_type,actor_id,action,after_version,created_at)
        VALUES (:p,'USER',:u,:action,:v,:t)
    """), {"p": pid, "u": uid, "action": action, "v": version, "t": now()})


def change(conn: Connection, pid: int, uid: int, repo: str, branch: str, *, platform: str, revoke: bool) -> None:
    """调用者已锁定项目并检查 HTTP 版本。未完成的旧作业不可发布。"""
    previous = current(conn, pid)
    version = previous.version + 1 if previous else 1
    conn.execute(text("""
        INSERT INTO repository_bindings
        (project_id,version,actor_id,repository,platform,default_branch,revoked,created_at)
        VALUES (:p,:v,:u,:repo,:platform,:branch,:revoked,:t)
    """), {"p": pid, "v": version, "u": uid, "repo": repo,
           "platform": platform, "branch": branch, "revoked": revoke, "t": now()})
    conn.execute(text("DELETE FROM repository_grants WHERE project_id=:p"), {"p": pid})
    conn.execute(text("""
        UPDATE snapshot_jobs SET status='STALE',error_code='BINDING_CHANGED' WHERE project_id=:p AND status IN ('QUEUED','RUNNING')
    """), {"p": pid})
    log(conn, pid, uid, "REPOSITORY_REVOKED" if revoke else "REPOSITORY_BOUND", version)
