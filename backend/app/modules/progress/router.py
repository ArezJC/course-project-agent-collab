"""进度与只读部署信息。按当前会话限定项目和平台的可见范围。"""
import json
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import Connection, Engine, text

from app.agents.versions import VERSIONS
from app.common.clock import now
from app.common.commands import Command, event
from app.common.schemas import StrictModel
from app.integrations.llm.metering import estimate
from app.modules.auth.service import transaction
from app.modules.collaboration.tasks import development
from app.modules.progress import history, inspections, supervision
from app.modules.projects.repository import project


class Inspection(StrictModel):
    """手动命令不接受客户端指定巡检时间或状态。"""


def window(start: datetime | None, end: datetime | None) -> tuple[datetime, datetime]:
    """统一解析带时区的半开时间窗。"""
    if any(v and (not v.tzinfo or not 1001 <= v.year <= 9998) for v in (start, end)):
        raise HTTPException(422, "INVALID_INPUT")
    lower = start.astimezone(UTC).replace(tzinfo=None) if start else datetime(1000, 1, 1)
    upper = end.astimezone(UTC).replace(tzinfo=None) if end else now()
    if lower >= upper:
        raise HTTPException(422, "INVALID_INPUT")
    return lower, upper


def usage(conn: Connection, pid: int | None, start: datetime | None, end: datetime | None,
          model_id: str | None = None, role_code: str | None = None) -> dict:
    """仅累加已知计量，未知、未结算和无样本分别保留。"""
    lower, upper = window(start, end)
    rows = conn.execute(text("""
        SELECT a.role_code,a.state,a.reserved,a.input_tokens,a.output_tokens,
            JSON_EXTRACT(j.context,'$.pricing') AS pricing
        FROM model_attempts a JOIN model_jobs j ON a.run_id=j.run_id AND a.project_id=j.project_id
        WHERE (:p IS NULL OR a.project_id=:p) AND a.created_at>=:lo AND a.created_at<:hi
          AND (:model IS NULL OR j.model=:model) AND (:role IS NULL OR a.role_code=:role)
        ORDER BY a.role_code
    """), {"p": pid, "lo": lower, "hi": upper, "model": model_id, "role": role_code}).mappings()
    groups = {}
    for row in rows:
        g = groups.setdefault(row.role_code, {"role": row.role_code, "attempts": 0, "unknown": 0,
            "reserved": 0, "input_tokens": None, "output_tokens": None, "estimated_cny": None,
            "unpriced": 0})
        g["attempts"] += 1
        if row.state == "SETTLED":
            for key in ("input_tokens", "output_tokens"):
                g[key] = (g[key] or 0) + row[key]
            cost = estimate(row, json.loads(row.pricing) if row.pricing else None)
            if cost is None:
                g["unpriced"] += 1
            else:
                g["estimated_cny"] = f'{Decimal(g["estimated_cny"] or 0) + Decimal(cost):.6f}'
        elif row.state != "RELEASED":
            g["reserved"] += row.reserved
            g["unknown"] += int(row.state == "UNKNOWN")
    return {"from": inspections.iso(lower), "to": inspections.iso(upper), "roles": list(groups.values())}


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/projects/{pid}/risks")
    def risks(pid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            p = project(conn, user, pid)
            result = inspections.risks(conn, pid)
            if model := supervision.latest(conn, p):
                result["supervision"] = model
            return result

    @router.post("/projects/{pid}/inspections")
    def inspect(pid: int, request: Request, body: Inspection):
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid, lock=True)
            if p.project_role != "TEACHER":
                raise HTTPException(403, "TEACHER_REQUIRED")
            cmd = Command.of(request, user.id, f"inspect/{pid}", body.model_dump())
            if replay := cmd.replay(conn):
                return replay
            development(p)
            result = inspections.scan(conn, pid, now())
            event(conn, user.id, "INSPECTED", pid=pid, **result)
            return cmd.save(conn, result)

    @router.get("/projects/{pid}/statistics")
    def stats(pid: int, request: Request, at: datetime | None = None):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            return history.statistics(conn, pid, history.cutoff(at))

    @router.get("/projects/{pid}/usage")
    def project_usage(pid: int, request: Request, start: datetime | None = Query(None, alias="from"),
                      to: datetime | None = None):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            return usage(conn, pid, start, to)

    @router.get("/agents")
    def agents(request: Request):
        with transaction(engine, request):
            return {"versions": VERSIONS}

    return router
