"""项目协作接口，读写均重新校验项目可见性。"""
import json

from fastapi import APIRouter, Request, Response
from sqlalchemy import Engine, text

from app.modules.auth.service import transaction
from app.modules.collaboration import members, tasks
from app.modules.collaboration.schemas import Assignment, Start, Transfer
from app.modules.projects.repository import project
from app.modules.snapshots.bindings import Access


def create_router(engine: Engine, access: Access | None) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{pid}")

    @router.get("/transfers")
    def handover(pid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            row = members.pending(conn, pid)
            return dict(row) if row else None

    @router.post("/transfers", status_code=201)
    def transfer(pid: int, request: Request, body: Transfer):
        with transaction(engine, request, write=True) as (conn, user):
            return members.transfer(conn, request, user, pid, body)

    @router.post("/transfers/{tid}/accept")
    def accept(pid: int, tid: int, request: Request):
        with transaction(engine, request, write=True) as (conn, user):
            return members.accept(conn, request, user, pid, tid)

    @router.put("/members/{uid}", status_code=204)
    def add(pid: int, uid: int, request: Request):
        with transaction(engine, request, write=True) as (conn, user):
            members.edit(conn, request, user, pid, uid, add=True)

    @router.delete("/members/{uid}", status_code=204)
    def remove(pid: int, uid: int, request: Request):
        with transaction(engine, request, write=True) as (conn, user):
            members.edit(conn, request, user, pid, uid, add=False)

    @router.get("/tasks")
    def listing(pid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            rows = conn.execute(text("""
                SELECT * FROM tasks WHERE project_id=:p ORDER BY LENGTH(task_id),task_id
            """), {"p": pid}).mappings().all()
            return [tasks.view(conn, row) for row in rows]

    @router.get("/tasks/{tid}")
    def detail(pid: int, tid: str, request: Request, response: Response):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            task = tasks.load(conn, pid, tid)
            response.headers["ETag"] = tasks.etag(task)
            return tasks.view(conn, task)

    @router.put("/tasks/{tid}/assignee", status_code=204)
    def assign(pid: int, tid: str, request: Request, body: Assignment):
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid, lock=True)
            tasks.assign(conn, request, p, user.id, tid, body)

    @router.post("/tasks/{tid}/start")
    def start(pid: int, tid: str, request: Request, body: Start):
        return tasks.start(engine, request, pid, tid, body, access)

    @router.get("/timeline")
    def timeline(pid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            p = project(conn, user, pid)
            rows = conn.execute(text("""
                SELECT actor_id,action,detail,created_at FROM team_events
                WHERE project_id=:p ORDER BY id DESC LIMIT 100
            """), {"p": pid}).mappings()
            history = []
            for row in rows:
                detail = json.loads(row.detail)
                if p.project_role != "TEACHER" and row.action == "EMERGENCY_TRANSFER":
                    detail.pop("reason", None)
                history.append({**row, "created_at": row.created_at.isoformat() + "Z", "detail": detail})
            return history

    return router
