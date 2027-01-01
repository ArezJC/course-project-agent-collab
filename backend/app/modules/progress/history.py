"""按时间和稳定来源编号回放项目事实，不读取对话、辅助正文或对象地址。"""
import json
from collections import Counter, defaultdict
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import Connection, text

from app.common.clock import now
from app.modules.progress.inspections import iso
from app.modules.projects.repository import LOG_SELECT

ACTIVE = {"REQUIREMENT_ANSWERED", "SRS_REVISED", "SRS_ACCEPTED", "PLAN_REVISED",
          "PLAN_ACCEPTED", "TASK_STARTED", "SUBMITTED", "TRANSFER_REQUESTED", "LEADER_CHANGED"}
SYSTEM = {"RULE_REVIEW", "RUN_CANCELLED",
          "TRANSFER_CANCELLED", "SUBMISSION_WITHDRAWN", "BINDING_REVOKED"}


def events(conn: Connection, pid: int, at: datetime, *, teacher: bool = False,
           timeline: bool = False) -> list[dict]:
    """将冻结派发基线作为首次承接事实，后续只看增量事件。"""
    args = {"p": pid, "at": at}
    items = []

    def add(source, row, detail, system=False):
        items.append({"id": f"{source}-{row.id}", "actor_id": None if system else row.actor_id,
                      "track": "SYSTEM" if system else "USER", "action": row.action,
                      "detail": detail, "created_at": row.created_at, "order": (source, row.id)})

    for row in conn.execute(text(LOG_SELECT + " AND l.created_at<=:at"),
                            {"pid": pid, "at": at}).mappings():
        add("log", row, {"version": row.after_version})
    for row in conn.execute(text("""
        SELECT t.task_id AS id,'TASK_DISPATCHED' AS action,t.baseline,v.version AS plan_version,
            t.due_at,v.confirmed_at AS created_at FROM tasks t JOIN plan_versions v
            ON v.project_id=t.project_id AND v.version=(SELECT MIN(pv.version)
                FROM plan_versions pv JOIN task_requirements tr ON tr.project_id=pv.project_id
                AND tr.requirement_version=pv.requirement_version
                WHERE pv.project_id=t.project_id AND tr.task_id=t.task_id)
        WHERE t.project_id=:p AND v.confirmed_at<=:at
    """), args).mappings():
        task = json.loads(row.baseline)
        add("dispatch", row, {"task_id": row.id, "assignee_id": task["assignee_id"],
                              "hours": task["hours"], "version": row.plan_version,
                              "due_at": task["due_at"] + "T23:59:59Z"}, True)
    for row in conn.execute(text("""
        SELECT e.id,e.actor_id,e.action,e.detail,e.created_at,s.actor_id AS owner,t.due_at,
            m.user_id AS member_actor
        FROM team_events e LEFT JOIN project_members m
            ON m.project_id=e.project_id AND m.user_id=e.actor_id
        LEFT JOIN submissions s ON s.project_id=e.project_id
            AND s.id=JSON_EXTRACT(e.detail,'$.submission_id')
        LEFT JOIN tasks t ON t.project_id=s.project_id AND t.task_id=s.task_id
        WHERE e.project_id=:p AND e.created_at<=:at
    """), args).mappings():
        detail = json.loads(row.detail)
        if row.action in ("ASSIST_DENIED", "ASSIST_READY"):
            continue
        # 旧转派无标记。只有组长属于项目成员，退组仍保留成员记录，未知来源保守隐藏。
        emergency = row.action == "EMERGENCY_TRANSFER" or (
            row.action == "ASSIGNEE_CHANGED" and detail.get("emergency", row.member_actor is None)
        )
        if emergency and not teacher:
            detail.pop("reason", None)
        if row.action in ("RULE_REVIEW", "TEACHER_REVIEW"):
            # 旧事件仅在首次派发后截止不可编辑的 P0 版本补读。
            detail.setdefault("assignee_id", row.owner)
            detail.setdefault("due_at", iso(row.due_at))
            detail.setdefault("decided_at", iso(row.created_at))
        add("team", row, detail, row.action in SYSTEM)
    if timeline:
        for row in conn.execute(text("""
            SELECT e.id,CONCAT('RISK_',e.action) AS action,e.created_at,e.risk_id,r.task_id,
                r.kind,e.facts,e.advice,e.role_versions FROM risk_events e JOIN risk_periods r
                ON r.project_id=e.project_id AND r.id=e.risk_id
            WHERE e.project_id=:p AND e.created_at<=:at
        """), args).mappings():
            add("risk", row, {"risk_id": row.risk_id, "task_id": row.task_id, "kind": row.kind,
                              "facts": json.loads(row.facts), "advice": row.advice,
                              "role_versions": json.loads(row.role_versions)}, True)
        for row in conn.execute(text("""
            SELECT id,created_at,kind,task_id,source_ref,'DOCUMENT_PUBLISHED' AS action
            FROM documents WHERE project_id=:p AND created_at<=:at
        """), args).mappings():
            add("doc", row, {"document_id": row.id, "task_id": row.task_id,
                             "kind": row.kind, "source_ref": row.source_ref}, True)
        for row in conn.execute(text("""
            SELECT id,created_at,action,role_code,input_revision FROM agent_runs
            WHERE project_id=:p AND action<>'ASSIST' AND created_at<=:at
        """), args).mappings():
            add("run", row, {"run_id": row.id, "version": row.input_revision,
                             "role": row.role_code}, True)
    items.sort(key=lambda e: (e["created_at"], e["order"]))
    for item in items:
        item.pop("order")
    return items


def statistics(conn: Connection, pid: int, at: datetime) -> dict:
    names = dict(conn.execute(text("""
        SELECT u.id,u.display_name FROM project_members m JOIN users u ON u.id=m.user_id
        WHERE m.project_id=:p ORDER BY u.id
    """), {"p": pid}).all())
    # 演示种子成员随项目建立，早期没有 MEMBER_ADDED。仅在立项后补入这批人。
    people = set(conn.scalars(text("""
        SELECT m.user_id FROM project_members m JOIN projects p ON p.id=m.project_id
        WHERE m.project_id=:p AND p.created_at<=:at AND COALESCE((
            SELECT e.action='MEMBER_REMOVED' FROM team_events e
            WHERE e.project_id=m.project_id AND e.action IN ('MEMBER_ADDED','MEMBER_REMOVED')
            AND JSON_EXTRACT(e.detail,'$.user_id')=m.user_id
            ORDER BY e.created_at,e.id LIMIT 1
        ),m.active)
    """), {"p": pid, "at": at}))
    work = defaultdict(dict)
    team = {}
    assists = defaultdict(set)
    active = Counter()
    passed = {}
    for item in events(conn, pid, at):
        d, action, uid = item["detail"], item["action"], item["actor_id"]
        tid = d.get("task_id")
        if action == "MEMBER_ADDED":
            people.add(d["user_id"])
        if action == "MEMBER_REMOVED":
            people.discard(d["user_id"])
        if action == "PROJECT_CREATED":
            people.add(uid)
        if action in ACTIVE and uid in names:
            active[uid] += 1
        if action in ("TASK_DISPATCHED", "ASSIGNEE_CHANGED", "TASK_STARTED"):
            team[tid] = d["hours"]
            if d["assignee_id"]:
                work[d["assignee_id"]][tid] = d["hours"]
        if action == "ASSIST_DELIVERED":
            assists[uid].add(tid)
        if action in ("ASSIGNEE_CHANGED", "TASK_STARTED", "SUBMITTED", "SUBMISSION_WITHDRAWN",
                      "RULE_REVIEW", "TEACHER_REVIEW", "TASK_REOPENED"):
            passed.pop(tid, None)
            if (d.get("verdict") == "PASS" and d.get("due_at") and
                    datetime.fromisoformat(d["decided_at"]) <= datetime.fromisoformat(d["due_at"])):
                passed[tid] = d["assignee_id"]
    rows = []
    for uid in sorted(people | work.keys() | active.keys()):
        tasks = work[uid]
        assisted = len(assists[uid].intersection(tasks))
        rows.append({"id": uid, "display_name": names.get(uid, f"#{uid}"),
                     "accepted": len(tasks), "hours": sum(tasks.values()),
                     "on_time": sum(owner == uid for owner in passed.values()),
                     "assisted": assisted, "assist_rate": assisted / len(tasks) if tasks else None,
                     "active_events": active[uid],
                     "tasks": [{"task_id": tid, "hours": hours, "assisted": tid in assists[uid],
                                "on_time": passed.get(tid) == uid} for tid, hours in sorted(tasks.items())]})
    return {"at": iso(at), "members": rows, "task_count": len(team),
            "hours": sum(team.values()), "on_time": len(passed)}


def cutoff(at: datetime | None) -> datetime:
    """拒绝无时区与未来时间，回放使用 UTC 闭区间截止点。"""
    if at is None:
        return now()
    if not at.tzinfo or at.year < 1001 or at.year > 9998:
        raise HTTPException(422, "INVALID_INPUT")
    value = at.astimezone(UTC).replace(tzinfo=None)
    if value > now():
        raise HTTPException(422, "INVALID_INPUT")
    return value
