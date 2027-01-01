"""任务读取、责任转派、依赖判定和开始基线。"""
from fastapi import HTTPException, Request
from sqlalchemy import Connection, Engine, RowMapping, text

from app.common.commands import Command, condition, event
from app.modules.auth.service import transaction
from app.modules.collaboration import members
from app.modules.collaboration.schemas import Assignment, Start
from app.modules.projects.repository import members as projects_team
from app.modules.projects.repository import project
from app.modules.snapshots.bindings import Access, current, member_version


def load(conn: Connection, pid: int, tid: str, *, historical: bool = False) -> RowMapping:
    row = conn.execute(text("""
        SELECT * FROM tasks WHERE project_id=:p AND task_id=:t
            AND (:history OR plan_version=(SELECT MAX(version) FROM plan_versions WHERE project_id=:p))
            FOR SHARE
    """), {"p": pid, "t": tid, "history": historical}).mappings().first()
    if not row or row.task_id != tid:
        raise HTTPException(404, "NOT_FOUND")
    return row


def dependencies(conn: Connection, task: RowMapping) -> list[dict]:
    """软边并行须匹配本次派发确认的同一接口版本。提交仍要求所有前置完成。"""
    rows = conn.execute(text("""
        SELECT d.predecessor,d.kind,d.contract_ref,t.status,t.plan_version,v.contract_ref AS approved
        FROM task_dependencies d JOIN tasks t ON t.project_id=d.project_id AND t.task_id=d.predecessor
        JOIN plan_versions v ON v.project_id=d.project_id AND v.version=:v
        WHERE d.project_id=:p AND d.task_id=:t ORDER BY d.predecessor FOR SHARE
    """), {"p": task.project_id, "t": task.task_id, "v": task.plan_version}).mappings()
    result = []
    for row in rows:
        parallel = (row.kind == "SOFT" and row.contract_ref and row.contract_ref == row.approved
                    and task.plan_version == row.plan_version)
        result.append({"predecessor": row.predecessor, "kind": row.kind, "status": row.status,
                       "contract_ref": row.contract_ref, "blocks_submit": row.status != "DONE",
                       "blocks_start": row.status != "DONE" and not parallel})
    return result


def etag(task: RowMapping) -> str:
    return f'"task-{task.project_id}-{task.task_id}-{task.task_version}"'


def view(conn: Connection, task: RowMapping) -> dict:
    deps = dependencies(conn, task)
    checks = conn.execute(text("""
        SELECT item_id,check_id,check_text,contribution FROM task_requirements
            WHERE requirement_version=(SELECT MAX(version) FROM requirement_versions WHERE project_id=:p)
            AND project_id=:p AND task_id=:t ORDER BY check_id
    """), {"p": task.project_id, "t": task.task_id}).mappings()
    return {**{key: task[key] for key in ("task_id", "title", "status", "hours", "task_type",
                                         "assignee_id", "delivery", "task_version", "start_sha",
                                         "start_binding")},
            "due_at": task.due_at.isoformat() + "Z", "resource_etag": etag(task),
            "dependencies": deps, "checks": [dict(row) for row in checks],
            "start_blocked": any(d["blocks_start"] for d in deps),
            "submit_blocked": any(d["blocks_submit"] for d in deps)}


def development(p: RowMapping) -> None:
    if p.stage != "DEVELOPMENT":
        raise HTTPException(409, "DEVELOPMENT_REQUIRED")


def assign(conn: Connection, request: Request, p: RowMapping, uid: int, tid: str,
           body: Assignment) -> None:
    development(p)
    task = load(conn, p.id, tid)
    if p.project_role != "LEADER":
        # 教师仅在没有有效组长或原负责人已撤权时应急转派。
        team = projects_team(conn, p)
        if (p.project_role != "TEACHER" or
                (any(m["role"] == "LEADER" for m in team) and
                 (not task.assignee_id or any(m["id"] == task.assignee_id for m in team)))):
            raise HTTPException(403, "LEADER_REQUIRED")
    condition(request, etag(task))
    pending = task.status == "PENDING_REVIEW"
    if pending != body.withdraw or task.status not in ("TODO", "IN_PROGRESS", "REJECTED", "PENDING_REVIEW"):
        raise HTTPException(409, "TASK_STATE")
    if body.assignee_id == task.assignee_id:
        raise HTTPException(409, "NO_CHANGE")
    if body.assignee_id:
        members.eligible(conn, p.course_id, body.assignee_id, request.app.state.settings.demo)
        new = members.membership(conn, p.id, body.assignee_id)
        if not new or not new.active:
            raise HTTPException(409, "INVALID_MEMBER")
    if pending:
        args = {"p": p.id, "t": tid, "v": task.task_version}
        sid = conn.scalar(text("""
            SELECT id FROM submissions WHERE project_id=:p AND task_id=:t AND COALESCE(reopened_version,task_version)=:v
            AND withdrawn=0 FOR UPDATE
        """), args)
        if not sid:
            raise HTTPException(409, "TASK_STATE")
        conn.execute(text("UPDATE submissions SET withdrawn=1 WHERE id=:id"), {"id": sid})
        event(conn, uid, "SUBMISSION_WITHDRAWN", pid=p.id, task_id=tid, submission_id=sid)
    conn.execute(text("""
        UPDATE appeals a JOIN submissions s ON s.id=a.submission_id
        SET a.status='SUPERSEDED' WHERE s.project_id=:p AND s.task_id=:t AND a.status='PENDING'
    """), {"p": p.id, "t": tid})
    status = "TODO" if pending or task.status == "IN_PROGRESS" else task.status
    conn.execute(text("""
        UPDATE tasks SET assignee_id=:a,status=:s,task_version=task_version+1,
            start_sha=NULL,start_binding=NULL WHERE project_id=:p AND task_id=:t
    """), {"p": p.id, "t": tid, "s": status, "a": body.assignee_id})
    event(conn, uid, "ASSIGNEE_CHANGED", pid=p.id, task_id=tid, previous_id=task.assignee_id,
          previous_status=task.status, status=status, hours=task.hours, version=task.task_version+1,
          previous_sha=task.start_sha, emergency=p.project_role == "TEACHER", **body.model_dump())


def start(engine: Engine, request: Request, pid: int, tid: str, body: Start,
          access: Access | None) -> dict:
    """SOURCE 先读取默认分支，再进事务检查同一成员、阶段、任务、依赖和绑定。"""
    snapshot = None
    sha = branch = None
    while True:
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid, lock=True)
            if p.project_role not in ("LEADER", "MEMBER"):
                raise HTTPException(403, "STUDENT_REQUIRED")
            task = load(conn, pid, tid)
            if task.assignee_id not in (None, user.id):
                raise HTTPException(403, "NOT_ASSIGNEE")
            cmd = Command.of(request, user.id, f"start/{pid}/{tid}", body.model_dump())
            if result := cmd.replay(conn):
                if task.assignee_id != user.id or result["task_version"] != task.task_version:
                    raise HTTPException(409, "TASK_STATE")
                return result
            development(p)
            if task.task_version != body.task_version or task.status != "TODO":
                raise HTTPException(409, "TASK_STATE")
            if any(dep["blocks_start"] for dep in dependencies(conn, task)):
                raise HTTPException(409, "TASK_BLOCKED")
            version = None
            if task.task_type == "SOURCE":
                binding = current(conn, pid)
                if (not access or not binding or binding.revoked or access.project != pid
                        or access.platform != binding.platform
                        or access.actor != binding.actor_id or access.source.repository != binding.repository
                        or not any(m["id"] == binding.actor_id and m["role"] == "LEADER"
                                   for m in projects_team(conn, p))):
                    raise HTTPException(409, "BINDING_CHANGED")
                version = binding.version
                context = (version, p.stage_version, user.id, member_version(conn, pid, user.id))
                if snapshot and snapshot != context:
                    raise HTTPException(409, "TASK_STATE")
                snapshot = context
            if task.task_type == "REPORT" or sha:
                conn.execute(text("""
                    UPDATE tasks SET assignee_id=:u,status='IN_PROGRESS',task_version=task_version+1,
                        start_sha=:sha,start_binding=:v WHERE project_id=:p AND task_id=:t
                """), {"p": pid, "t": tid, "u": user.id, "sha": sha, "v": version})
                event(conn, user.id, "TASK_STARTED", pid=pid, task_id=tid, previous_id=task.assignee_id,
                      assignee_id=user.id, version=task.task_version+1, hours=task.hours,
                      start_sha=sha, binding_version=version, branch=branch)
                return cmd.save(conn, {"task_version": task.task_version+1, "start_sha": sha})
        if not access:
            raise HTTPException(409, "BINDING_CHANGED")
        branch, heads = access.refs()
        sha = heads.get(branch)
        if not sha:
            raise HTTPException(503, "REMOTE_UNAVAILABLE")
