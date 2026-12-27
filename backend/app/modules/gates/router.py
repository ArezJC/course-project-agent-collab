"""项目待决事项与组长裁决。"""
from fastapi import APIRouter, Request
from sqlalchemy import Engine

from app.modules.auth import service as auth
from app.modules.gates import service
from app.modules.projects import repository as projects
from app.modules.requirements import service as requirements
from app.modules.requirements.schemas import Decision


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/api/projects/{project_id}/gates")
    def pending(project_id: int, request: Request):
        with auth.transaction(engine, request) as (conn, user):
            row = projects.project(conn, user, project_id)
            return service.pending(conn, row)

    @router.post("/api/projects/{project_id}/gates/{gate_id}/decision")
    def decide(project_id: int, gate_id: int, body: Decision, request: Request):
        request.state.project_id = project_id
        with auth.transaction(engine, request, write=True) as (conn, user):
            return requirements.decide(conn, user, project_id, gate_id, body,
                                       request.headers.get("idempotency-key"))

    return router
