"""映射正式验收项与通过审查的交付，外部证据只在事务外读取。"""
import json

from fastapi import HTTPException
from sqlalchemy import Connection, RowMapping, text

from app.integrations.rustfs import Storage
from app.modules.delivery import review
from app.modules.planning.repository import source
from app.modules.projects.repository import origin


def freeze(conn: Connection, pid: int) -> tuple[dict, list[RowMapping]]:
    if conn.scalar(text("SELECT id FROM requirement_changes WHERE active_slot=:p"), {"p": pid}):
        raise HTTPException(409, "CHANGE_PENDING")
    srs = source(conn, pid)
    args = {"p": pid, "v": srs["version"]}
    approved = conn.execute(text("""
        SELECT v.version,g.draft FROM plan_versions v JOIN workflow_gates g
            ON g.project_id=v.project_id AND g.id=v.gate_id
        WHERE v.project_id=:p AND v.requirement_version=:v AND g.status='ACCEPTED'
    """), args).mappings().first()
    if not approved:
        raise HTTPException(409, "TASKS_INCOMPLETE")
    plan = approved.version
    planned = {t["id"]: t for t in json.loads(approved.draft)["tasks"]}
    tasks = conn.execute(text("""
        SELECT task_id,task_version,assignee_id,task_type,delivery,status,plan_version
        FROM tasks WHERE project_id=:p
            AND plan_version=(SELECT MAX(version) FROM plan_versions WHERE project_id=:p)
            ORDER BY task_id
    """), args).mappings().all()
    if (not tasks or set(planned) != {t.task_id for t in tasks}
            or any(t.status != "DONE" or t.plan_version != plan
                   or t.task_type != planned[t.task_id]["type"]
                   or t.delivery != planned[t.task_id]["delivery"] for t in tasks)):
        raise HTTPException(409, "TASKS_INCOMPLETE")
    files, versions = [], []
    for task in tasks:
        row = review.find(conn, pid, task.task_id)
        if (not row or row.withdrawn or row.verdict != "PASS" or not row.teacher_id
                or row.actor_id != task.assignee_id or row.active_version + 1 != task.task_version
                or (task.task_type == "SOURCE") != (row.format == "zip") or not json.loads(row.evidence)):
            raise HTTPException(409, "EVIDENCE_MISMATCH")
        files.append(row)
        versions.append({**task, "submission_id": row.id, "review_round": row.round_no,
                         "sha256": row.sha256, "sha": row.sha, "size_bytes": row.size_bytes,
                         "evidence_ids": [e["id"] for e in json.loads(row.evidence)]})
    items = {key: {"item_id": key, "text": body, "checks": []}
             for key, body in srs["criteria"].items()}
    required = {(tid, c["id"], c["item_id"], c["text"], c["contribution"])
                for tid, t in planned.items() for c in t["checks"]}
    mapped = set()
    for check in conn.execute(text("""
        SELECT item_id,task_id,check_id,check_text,contribution FROM task_requirements
        WHERE project_id=:p AND requirement_version=:v ORDER BY task_id,check_id
    """), args).mappings():
        if check.item_id not in items:
            raise HTTPException(409, "INVALID_COVERAGE")
        mapped.add((check.task_id, check.check_id, check.item_id, check.check_text, check.contribution))
        items[check.item_id]["checks"].append(dict(check))
    if mapped != required or not all(i["checks"] for i in items.values()):
        raise HTTPException(409, "INVALID_COVERAGE")
    edges = conn.execute(text("""
        SELECT task_id,predecessor,kind,contract_ref FROM task_dependencies
        WHERE project_id=:p ORDER BY task_id,predecessor
    """), args).mappings()
    course = origin(conn, pid)
    return {**({"origin": course} if course else {}), "requirement_version": srs["version"],
            "plan_version": plan, "tasks": versions,
            "items": list(items.values()), "dependencies": [dict(e) for e in edges]}, files


def verify(store: Storage, files: list[RowMapping], baseline: dict,
           integration: bytes | None = None) -> dict[str, str]:
    """路径缺失禁止通过，文件有变动时由教师核对合并后的行为。"""
    merged = review.manifest(integration) if integration is not None else {}
    paths = {}
    for row, task in zip(files, baseline["tasks"], strict=True):
        data = review.original(store, row)
        if task["task_type"] == "SOURCE":
            path = task["delivery"]
            original = review.manifest(data).get(path)
            if not original:
                raise HTTPException(409, "EVIDENCE_MISMATCH")
            paths[row.task_id] = ("MISSING" if path not in merged else
                                  "UNCHANGED" if merged[path] == original else "CHANGED")
    return paths
