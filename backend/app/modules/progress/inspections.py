"""以项目锁串行化规则扫描。只在风险事实变化时调用本地督导。"""
import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import Connection, Engine, text

from app.agents.versions import freeze
from app.common.clock import now
from app.modules.collaboration.tasks import dependencies

log = logging.getLogger("uvicorn.error")
INTERVAL = timedelta(minutes=30)
CURRENT = """
    SELECT r.id,r.task_id,r.kind,r.opened_at,e.created_at,e.facts,e.advice,e.role_versions
    FROM risk_periods r JOIN risk_events e ON e.project_id=r.project_id AND e.risk_id=r.id
    WHERE r.project_id=:p AND r.closed_at IS NULL
    AND e.id=(SELECT MAX(id) FROM risk_events WHERE project_id=r.project_id AND risk_id=r.id)
    ORDER BY r.task_id,r.kind
"""


def iso(value: datetime | None) -> str | None:
    return value.isoformat() + "Z" if value else None


def risks(conn: Connection, pid: int) -> dict:
    state = conn.execute(text("SELECT * FROM inspections WHERE project_id=:p"),
                         {"p": pid}).mappings().first()
    rows = conn.execute(text(CURRENT), {"p": pid}).mappings()
    return {"checked_at": iso(state.checked_at) if state else None,
            "failed_at": iso(state.failed_at) if state else None,
            "risks": [{**row, "facts": json.loads(row.facts), "opened_at": iso(row.opened_at),
                       "created_at": iso(row.created_at), "role_versions": json.loads(row.role_versions)}
                      for row in rows]}


def classify(status: str, due: datetime | None, at: datetime, deps: list[dict]) -> dict[str, list]:
    """仅判断当前可执行动作的前置。已确认软边允许先开始。"""
    result = {}
    if status == "DONE":
        return result
    if due and due < at:
        result["OVERDUE"] = []
    elif due and status == "TODO" and due - at <= timedelta(days=1):
        result["DUE"] = []
    if status in ("TODO", "IN_PROGRESS", "REJECTED"):
        field = "blocks_start" if status == "TODO" else "blocks_submit"
        blocked = sorted(d["predecessor"] for d in deps if d[field])
        if blocked:
            result["BLOCKED"] = blocked
    return result


def consult(blocked: list[str]) -> str:
    """规划样例只接收阻塞编号，不能持有数据库或执行改派。"""
    refs = "、".join(blocked[:8])
    if len(blocked) > 8:
        refs += f" 等 {len(blocked)} 项"
    return f"请组长协调前置任务 {refs} 的负责人，核对完成时间后再推进。"


def explain(kind: str, facts: dict) -> str:
    """本地进度督导样例，失败不影响规则事实。"""
    if kind == "BLOCKED":
        action = "开始" if facts["status"] == "TODO" else "送审"
        return f"前置尚未通过，暂不能{action}。" + consult(facts["blocked_by"])
    if kind == "DUE":
        return "任务将在 24 小时内截止，目前仍未开始。请组长确认负责人和开工时间。"
    if facts["status"] == "PENDING_REVIEW":
        return "已过截止时间，提交仍待审查。请教师核对当前轮次。"
    return "已过截止时间且尚未通过。请负责人说明剩余工作，与组长确认补交安排。"


def scan(conn: Connection, pid: int, at: datetime) -> dict:
    """调用方已锁定开发阶段项目，与派发、转派和审查共用项目锁。"""
    args = {"p": pid, "at": at}
    active = {(r.task_id, r.kind): r for r in conn.execute(text(CURRENT), args).mappings()}
    rows = conn.execute(text("""
        SELECT * FROM tasks WHERE project_id=:p
        AND plan_version=(SELECT MAX(version) FROM plan_versions WHERE project_id=:p)
        ORDER BY task_id
    """), args).mappings().all()
    changes = []
    for task in rows:
        kinds = classify(task.status, task.due_at, at, dependencies(conn, task))
        for kind, blocked in kinds.items():
            old = active.pop((task.task_id, kind), None)
            facts = {"status": task.status, "due_at": iso(task.due_at),
                     "version": task.task_version, "assignee_id": task.assignee_id,
                     "blocked_by": blocked}
            if old and json.loads(old.facts) == facts:
                continue
            rid = old.id if old else conn.execute(text("""
                INSERT INTO risk_periods(project_id,task_id,kind,opened_at) VALUES (:p,:t,:k,:at)
            """), {**args, "t": task.task_id, "k": kind}).lastrowid
            changes.append((rid, "CHANGE" if old else "OPEN", kind, facts))
    for old in active.values():
        conn.execute(text("UPDATE risk_periods SET closed_at=:at WHERE id=:id"),
                     {**args, "id": old.id})
        changes.append((old.id, "CLOSE", old.kind, json.loads(old.facts)))
    for rid, action, kind, facts in changes:
        advice = None
        roles = ["progress_supervisor"]
        if action != "CLOSE":
            if kind == "BLOCKED":
                roles.append("arch_planner")
            try:
                advice = explain(kind, facts)
            except Exception as exc:
                log.warning("progress_explanation_error=%s", type(exc).__name__)
        conn.execute(text("""
            INSERT INTO risk_events(project_id,risk_id,action,facts,advice,role_versions,created_at)
            VALUES (:p,:r,:action,:facts,:advice,:roles,:at)
        """), {**args, "r": rid, "action": action, "facts": json.dumps(facts), "advice": advice,
               "roles": freeze(*roles) if action != "CLOSE" else "{}"})
    conn.execute(text("""
        INSERT INTO inspections(project_id,checked_at) VALUES (:p,:at)
        ON DUPLICATE KEY UPDATE checked_at=:at,failed_at=NULL
    """), args)
    return {"checked_at": iso(at), "changes": len(changes)}


def scheduled(engine: Engine) -> None:
    """重启后按上次成功时间续扫。单个项目失败仅标记该项目。"""
    with engine.connect() as conn:
        ids = conn.scalars(text("""
            SELECT p.id FROM projects p JOIN courses c ON c.id=p.course_id AND c.active
            LEFT JOIN inspections i ON i.project_id=p.id
            WHERE p.stage='DEVELOPMENT' AND (i.checked_at IS NULL OR i.checked_at<=:cut)
        """), {"cut": now() - INTERVAL}).all()
    for pid in ids:
        try:
            with engine.begin() as conn:
                stage = conn.scalar(text("""
                    SELECT p.stage FROM projects p JOIN courses c ON c.id=p.course_id AND c.active
                    WHERE p.id=:p FOR UPDATE
                """), {"p": pid})
                last = conn.scalar(text("SELECT checked_at FROM inspections WHERE project_id=:p"),
                                   {"p": pid})
                at = now()
                if stage == "DEVELOPMENT" and (not last or last <= at - INTERVAL):
                    scan(conn, pid, at)
        except Exception as exc:
            log.warning("inspection_error=%s", type(exc).__name__)
            with engine.begin() as conn:
                conn.execute(text("""
                    INSERT INTO inspections(project_id,failed_at) VALUES (:p,:at)
                    ON DUPLICATE KEY UPDATE failed_at=:at
                """), {"p": pid, "at": now()})
