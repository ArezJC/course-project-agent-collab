"""团队变更均持有项目锁，保留历史作者和原始任务责任。"""
from fastapi import HTTPException, Request
from sqlalchemy import Connection, RowMapping, text

from app.common.clock import now
from app.common.commands import Command, condition, event
from app.integrations.llm import metering
from app.modules.collaboration.schemas import Transfer
from app.modules.projects import repository as projects
from app.modules.snapshots import bindings


def writable(project: RowMapping) -> None:
    if project.stage == "ARCHIVED":
        raise HTTPException(409, "ARCHIVED")


def eligible(conn: Connection, course: int, uid: int, demo: bool) -> RowMapping:
    member = conn.execute(text("""
        SELECT u.id,u.weekly_hours,u.skills FROM users u JOIN course_enrollments e ON e.user_id=u.id
        WHERE u.id=:u AND u.active=1 AND u.demo=:demo AND u.role='STUDENT'
        AND e.course_id=:c AND e.active=1 FOR SHARE
    """), {"u": uid, "c": course, "demo": demo}).mappings().first()
    if not member:
        raise HTTPException(404, "NOT_FOUND")
    return member


def membership(conn: Connection, pid: int, uid: int) -> RowMapping | None:
    return conn.execute(text("""
        SELECT * FROM project_members WHERE project_id=:p AND user_id=:u FOR UPDATE
    """), {"p": pid, "u": uid}).mappings().first()


def cancel(conn: Connection, pid: int, uid: int, actor: int) -> None:
    """撤销未接受交接、旧绑定和运行，已确认成果与待决稿保持原样。"""
    args = {"p": pid, "u": uid, "t": now()}
    changed = conn.execute(text("""
        UPDATE leadership_transfers SET status='CANCELLED',decided_at=:t
        WHERE pending_slot=:p AND (previous_id=:u OR target_id=:u)
    """), args)
    if changed.rowcount:
        event(conn, actor, "TRANSFER_CANCELLED", pid=pid, user_id=uid)
    conn.execute(text("DELETE FROM repository_grants WHERE project_id=:p AND actor_id=:u"), args)
    row = bindings.current(conn, pid)
    if row and not row.revoked and row.actor_id == uid:
        bindings.change(conn, pid, uid, row.repository, row.default_branch, platform=row.platform, revoke=True)
        event(conn, actor, "BINDING_REVOKED", pid=pid, user_id=uid, version=row.version)
    for run_id in conn.scalars(text("""
        SELECT id FROM agent_runs WHERE project_id=:p AND actor_id=:u
        AND mode='REAL' AND status IN ('RUNNING','QUEUED') FOR UPDATE
    """), args).all():
        metering.fail(conn, run_id, "CONTEXT_CHANGED")
        event(conn, actor, "RUN_CANCELLED", pid=pid, run_id=run_id)


def remove(conn: Connection, pid: int, uid: int, actor: int) -> None:
    cancel(conn, pid, uid, actor)
    conn.execute(text("""
        UPDATE project_members SET active=0,version=version+1 WHERE project_id=:p AND user_id=:u
    """), {"p": pid, "u": uid})
    event(conn, actor, "MEMBER_REMOVED", pid=pid, user_id=uid)


def edit(conn: Connection, request: Request, user: RowMapping, pid: int, uid: int,
         *, add: bool) -> None:
    p = projects.leader_project(conn, user, pid, lock=True)
    writable(p)
    person = eligible(conn, p.course_id, uid, request.app.state.settings.demo)
    old = membership(conn, pid, uid)
    exists = old is not None and old.active
    condition(request, f'"member-{pid}-{uid}-{old.version}"' if exists else None)
    if add:
        if exists:
            raise HTTPException(409, "NO_CHANGE")
        params = {"p": pid, "u": uid, "h": person.weekly_hours, "s": person.skills}
        conn.execute(text("""
            INSERT INTO project_members(project_id,user_id,role,weekly_hours,skills)
            VALUES (:p,:u,'MEMBER',:h,:s)
            ON DUPLICATE KEY UPDATE active=1,role='MEMBER',version=version+1,weekly_hours=:h,skills=:s
        """), params)
        event(conn, user.id, "MEMBER_ADDED", pid=pid, user_id=uid)
    else:
        if not exists or old.role == "LEADER":
            raise HTTPException(409, "TRANSFER_REQUIRED")
        if conn.scalar(text("""
            SELECT COUNT(*) FROM tasks WHERE project_id=:p
            AND plan_version=(SELECT MAX(version) FROM plan_versions WHERE project_id=:p)
            AND assignee_id=:u AND status<>'DONE'
        """), {"p": pid, "u": uid}):
            raise HTTPException(409, "TASKS_REMAIN")
        remove(conn, pid, uid, user.id)


def pending(conn: Connection, pid: int) -> RowMapping | None:
    return conn.execute(text("""
        SELECT id,previous_id,target_id FROM leadership_transfers WHERE pending_slot=:p
    """), {"p": pid}).mappings().first()


def promote(conn: Connection, pid: int, actor: int, previous: int | None, target: int,
            transfer: int) -> None:
    """先降后升，事务内满足唯一活动组长约束。"""
    if previous:
        cancel(conn, pid, previous, actor)
        conn.execute(text("""
            UPDATE project_members SET role='MEMBER',version=version+1
            WHERE project_id=:p AND user_id=:u
        """), {"p": pid, "u": previous})
    conn.execute(text("""
        UPDATE project_members SET role='LEADER',version=version+1 WHERE project_id=:p AND user_id=:u
    """), {"p": pid, "u": target})
    event(conn, actor, "LEADER_CHANGED", pid=pid, previous_id=previous,
          target_id=target, transfer_id=transfer)


def transfer(conn: Connection, request: Request, user: RowMapping, pid: int, body: Transfer) -> dict:
    p = projects.project(conn, user, pid, lock=True)
    emergency = p.project_role == "TEACHER"
    if not emergency and p.project_role != "LEADER":
        raise HTTPException(403, "LEADER_REQUIRED")
    cmd = Command.of(request, user.id, f"transfer/{pid}", body.model_dump())
    if result := cmd.replay(conn):
        return result
    writable(p)
    if bool(body.reason) != emergency:
        raise HTTPException(422, "INVALID_INPUT")
    eligible(conn, p.course_id, body.target_id, request.app.state.settings.demo)
    member = membership(conn, pid, body.target_id)
    if not member or not member.active or member.role != "MEMBER":
        raise HTTPException(409, "INVALID_MEMBER")
    previous = conn.scalar(text("""
        SELECT user_id FROM project_members WHERE leader_slot=:p FOR UPDATE
    """), {"p": pid})
    if pending(conn, pid):
        if not emergency:
            raise HTTPException(409, "TRANSFER_PENDING")
        conn.execute(text("""
            UPDATE leadership_transfers SET status='CANCELLED',decided_at=:t WHERE pending_slot=:p
        """), {"p": pid, "t": now()})
        event(conn, user.id, "TRANSFER_CANCELLED", pid=pid)
    state = "EMERGENCY" if emergency else "PENDING"
    tid = conn.execute(text("""
        INSERT INTO leadership_transfers(project_id,previous_id,target_id,actor_id,status,
            reason,created_at,decided_at) VALUES (:p,:old,:target_id,:u,:s,:reason,:t,:decided)
    """), {"p": pid, "old": previous, "u": user.id, "s": state, **body.model_dump(),
           "t": now(), "decided": now() if emergency else None}).lastrowid
    event(conn, user.id, "EMERGENCY_TRANSFER" if emergency else "TRANSFER_REQUESTED",
          pid=pid, transfer_id=tid, target_id=body.target_id, reason=body.reason)
    if emergency:
        promote(conn, pid, user.id, previous, body.target_id, tid)
    return cmd.save(conn, {"id": tid, "status": state})


def accept(conn: Connection, request: Request, user: RowMapping, pid: int, tid: int) -> dict:
    p = projects.project(conn, user, pid, lock=True)
    row = conn.execute(text("""
        SELECT * FROM leadership_transfers WHERE project_id=:p AND id=:id AND target_id=:uid FOR UPDATE
    """), {"p": pid, "id": tid, "uid": user.id}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    cmd = Command.of(request, user.id, f"accept/{pid}/{tid}", {})
    if result := cmd.replay(conn):
        return result
    writable(p)
    if row.status != "PENDING" or p.project_role != "MEMBER":
        raise HTTPException(409, "TRANSFER_CHANGED")
    eligible(conn, p.course_id, row.previous_id, request.app.state.settings.demo)
    previous = membership(conn, pid, row.previous_id)
    if not previous or not previous.active or previous.role != "LEADER":
        raise HTTPException(409, "TRANSFER_CHANGED")
    conn.execute(text("""
        UPDATE leadership_transfers SET status='ACCEPTED',decided_at=:t WHERE id=:id
    """), {"id": tid, "t": now()})
    promote(conn, pid, user.id, row.previous_id, user.id, tid)
    return cmd.save(conn, {"id": tid, "status": "ACCEPTED"})
