"""在一个事务中校验项目权限并按运行类型处理请求。"""
from app.agents import runtime
from app.modules.planning import repository as plans
from app.modules.planning import service as plan_service
from app.modules.planning.schemas import GeneratePlan
from app.modules.projects.repository import leader_project
from app.modules.requirements import service as requirements
from app.modules.requirements.schemas import GenerateSRS, Revision


def submit(conn, user, project_id: int, body: GenerateSRS | GeneratePlan | Revision,
           key: str | None, cfg, gate_id: int | None = None) -> dict:
    if isinstance(body, GeneratePlan):
        return plan_service.submit(conn, user, project_id, body, key, cfg, runtime.enqueue_plan)
    return requirements.submit(conn, user, project_id, body, key, gate_id, cfg)


def read(conn, user, project_id: int, run_id: int) -> dict:
    leader_project(conn, user, project_id)
    plan = plans.latest(conn, project_id, run_id)
    if plan:
        info = runtime.details(conn, run_id) if plan["mode"] == "REAL" else {}
        return {**plan, **info, "action": "GENERATE_PLAN"}
    return requirements.read_run(conn, user, project_id, run_id)
