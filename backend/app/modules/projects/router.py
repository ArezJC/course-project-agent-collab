"""项目检索、成员与立项。"""
from fastapi import APIRouter, Query, Request
from sqlalchemy import Engine

from app.core.config import Settings
from app.integrations.llm.provider import Provider
from app.modules.auth import service as auth
from app.modules.projects import repository, service
from app.modules.projects.schemas import ProjectInput


def create_router(engine: Engine, settings: Settings, cfg: Provider | None,
                  snapshot_project: int | None = None, delivery: bool = False) -> APIRouter:
    router = APIRouter()

    @router.get("/api/projects")
    def list_projects(request: Request, course_id: int | None = Query(None, gt=0)):
        with engine.connect() as conn:
            return repository.projects(conn, auth.identity(conn, request), course_id)

    @router.get("/api/projects/{project_id}")
    def get_project(project_id: int, request: Request):
        with auth.transaction(engine, request) as (conn, user):
            detail = service.overview(conn, user, project_id, settings.demo, cfg)
            if project_id == snapshot_project:
                detail["actions"].append("VIEW_REPOSITORY")
            if delivery:
                detail["actions"].append("VIEW_DELIVERY")
            return detail

    @router.get("/api/projects/{project_id}/members")
    def list_members(project_id: int, request: Request):
        with auth.transaction(engine, request) as (conn, user):
            row = repository.project(conn, user, project_id)
            return repository.members(conn, row)

    @router.post("/api/projects", status_code=201)
    def create(body: ProjectInput, request: Request):
        with auth.transaction(engine, request, write=True) as (conn, user):
            result = service.create_project(conn, user, body, request.headers.get("idempotency-key"))
        request.state.project_id = result["id"]
        return result

    return router
