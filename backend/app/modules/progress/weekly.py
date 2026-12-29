"""组长或教师按课程周签发一份冻结简报，重放不重复运行。"""
import json
from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request
from sqlalchemy import Connection, RowMapping, text

from app.agents.versions import freeze
from app.common.clock import now
from app.common.commands import Command
from app.common.schemas import StrictModel
from app.modules.collaboration.tasks import development
from app.modules.progress.inspections import iso, risks, scan
from app.modules.projects.repository import project


class WeeklyBrief(StrictModel):
    action: Literal["WEEKLY_BRIEF"]


def period(at: datetime, zone: str) -> tuple[str, datetime]:
    local = at.replace(tzinfo=UTC).astimezone(ZoneInfo(zone))
    start = (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.date().isoformat(), start.astimezone(UTC).replace(tzinfo=None)


def read(conn: Connection, user: RowMapping, pid: int, rid: int) -> dict | None:
    row = conn.execute(text("""
        SELECT a.result,d.id FROM agent_runs a JOIN documents d
            ON d.project_id=a.project_id AND d.run_id=a.id
        WHERE a.project_id=:p AND a.id=:id AND a.action='WEEKLY_BRIEF'
    """), {"p": pid, "id": rid}).mappings().first()
    if row:
        project(conn, user, pid)
        return {"run_id": rid, "document_id": row.id, "mode": "SAMPLE", "status": "SUCCEEDED",
                "action": "WEEKLY_BRIEF", "result": json.loads(row.result)}
    return None


def submit(conn: Connection, user: RowMapping, pid: int, request: Request) -> dict:
    p = project(conn, user, pid, lock=True)
    if p.project_role not in ("LEADER", "TEACHER"):
        raise HTTPException(403, "LEADER_REQUIRED")
    cmd = Command.of(request, user.id, f"weekly/{pid}", {"action": "WEEKLY_BRIEF"})
    if replay := cmd.replay(conn):
        return replay
    development(p)
    at = now()
    zone = conn.scalar(text("SELECT time_zone FROM courses WHERE id=:id"), {"id": p.course_id})
    week, start = period(at, zone)
    args = {"p": pid, "week": week, "at": at, "u": user.id, "start": start}
    prior = conn.execute(text("""
        SELECT id,run_id FROM documents WHERE project_id=:p AND kind='WEEKLY' AND source_ref=:week
    """), args).mappings().first()
    if prior:
        return cmd.save(conn, receipt(prior.run_id, prior.id))
    scan(conn, pid, at)
    current = risks(conn, pid)["risks"]
    rows = conn.execute(text("""
        SELECT t.task_id,t.status,t.task_version,t.plan_version,v.requirement_version,
            EXISTS(SELECT 1 FROM submissions s JOIN review_rounds r
                ON r.project_id=s.project_id AND r.submission_id=s.id
                WHERE s.project_id=t.project_id AND s.task_id=t.task_id AND NOT s.withdrawn
                AND r.verdict='PASS' AND r.decided_at BETWEEN :start AND :at) AS this_week
        FROM tasks t JOIN plan_versions v ON t.project_id=v.project_id AND t.plan_version=v.version
        WHERE t.project_id=:p ORDER BY t.task_id
    """), args).mappings().all()
    if not rows:
        raise HTTPException(409, "TASK_STATE")
    done = [r.task_id for r in rows if r.status == "DONE" and r.this_week]
    pending = [r.task_id for r in rows if r.status != "DONE"]
    actions = [{"risk_id": r["id"], "task_id": r["task_id"], "kind": r["kind"],
                "advice": r["advice"]} for r in current]
    result = {"period": week, "time_zone": zone, "at": iso(at), "done": done, "pending": pending,
              "risks": [r["id"] for r in current], "actions": actions,
              "task_versions": {r.task_id: r.task_version for r in rows}}
    lines = [f"# 项目周报 · {week}", f"课程时区 {zone} · 截至 {iso(at)} · 本地规则样例",
             "本周已通过：" + ("、".join(done) or "无"),
             "当前待处理：" + ("、".join(pending) or "无"),
             "未知事项：站外工作未统计。", "## 风险与建议" if actions else "本次巡检未发现风险。"]
    for item in actions:
        lines.append(f"- R{item['risk_id']} · {item['task_id']} · {item['kind']} · "
                     + (item["advice"] or "解释不可用，请组长核对任务事实。"))
    revision = conn.scalar(text("""
        SELECT COALESCE(MAX(input_revision),0)+1 FROM agent_runs
        WHERE project_id=:p AND role_code='progress_supervisor'
    """), args)
    args.update(rev=revision, srs=rows[0].requirement_version, plan=rows[0].plan_version,
                key=cmd.key, digest=cmd.digest, result=json.dumps(result),
                roles=freeze("progress_supervisor"), md="\n\n".join(lines) + "\n")
    rid = conn.execute(text("""
        INSERT INTO agent_runs(project_id,actor_id,action,role_code,mode,status,input_revision,
            result,request_key,body_hash,created_at,role_versions)
        VALUES (:p,:u,'WEEKLY_BRIEF','progress_supervisor','SAMPLE','SUCCEEDED',:rev,
            :result,:key,:digest,:at,:roles)
    """), args).lastrowid
    did = conn.execute(text("""
        INSERT INTO documents(project_id,kind,version,plan_version,markdown,created_at,
            source_ref,revision,issuer_id,run_id)
        VALUES (:p,'WEEKLY',:srs,:plan,:md,:at,:week,:rev,:u,:r)
    """), {**args, "r": rid}).lastrowid
    return cmd.save(conn, receipt(rid, did))


def receipt(rid: int, did: int) -> dict:
    return {"run_id": rid, "document_id": did, "mode": "SAMPLE", "status": "SUCCEEDED"}
