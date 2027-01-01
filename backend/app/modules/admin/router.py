"""后台路由。入口鉴权后仍在业务事务内复验管理员身份。"""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import Connection, Engine, text

from app.agents.versions import VERSIONS
from app.modules.admin import configs, directory, monitor, records
from app.modules.admin.schemas import Access, NewOrg, NewUser, OrgPatch, Publish, Role, UserPatch
from app.modules.auth.service import transaction
from app.modules.progress.router import usage

Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[int, Query(ge=0, le=2**63-1)]
Start = Annotated[datetime | None, Query(alias="from")]


def tagged(response: Response, data: dict) -> dict:
    response.headers["ETag"] = data["resource_etag"]
    return data


@contextmanager
def authorized(engine: Engine, request: Request) -> Iterator[Connection]:
    with transaction(engine, request, write=request.method != "GET") as (conn, user):
        if user.role != "ADMIN" or user.id != request.state.actor:
            raise HTTPException(403, "ADMIN_REQUIRED")
        yield conn


def organizations(router: APIRouter, engine: Engine, kind: str) -> None:
    """分别注册三种合法路径，保留其他路由的 404 与只读限制。"""
    path = "/" + kind

    @router.get(path)
    def listing(request: Request, cursor: Cursor = 0, limit: Limit = 40, name: str | None = None,
                college_id: int | None = None, major_id: int | None = None, active: bool | None = None):
        with authorized(engine, request) as conn:
            return directory.listing(conn, kind, cursor, limit, name=name, college_id=college_id,
                                     major_id=major_id, active=active)

    @router.post(path, status_code=201)
    def create(request: Request, response: Response, body: NewOrg):
        with authorized(engine, request) as conn:
            return tagged(response, directory.create(conn, request, kind, body))

    @router.get(path + "/{id}")
    def detail(id: int, request: Request, response: Response):
        with authorized(engine, request) as conn:
            return tagged(response, directory.detail(conn, kind, id))

    @router.patch(path + "/{id}")
    def patch(id: int, request: Request, response: Response, body: OrgPatch):
        with authorized(engine, request) as conn:
            return tagged(response, directory.update_org(conn, request, kind, id, body))


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter(prefix="/api/admin")
    for kind in directory.PARENTS:
        organizations(router, engine, kind)

    @router.get("/users")
    def users(request: Request, cursor: Cursor = 0, limit: Limit = 40, username: str | None = None,
              display_name: str | None = None, role: Role | None = None, active: bool | None = None,
              college_id: int | None = None, class_id: int | None = None):
        with authorized(engine, request) as conn:
            return directory.listing(conn, "users", cursor, limit, username=username, display_name=display_name,
                                     role=role, active=active, college_id=college_id, class_id=class_id)

    @router.post("/users", status_code=201)
    def create_user(request: Request, response: Response, body: NewUser):
        with authorized(engine, request) as conn:
            return tagged(response, directory.create(conn, request, "users", body))

    @router.get("/users/{id}")
    @router.get("/users/{id}/access")
    def user(id: int, request: Request, response: Response):
        with authorized(engine, request) as conn:
            return tagged(response, directory.detail(conn, "users", id))

    @router.patch("/users/{id}")
    def edit(id: int, request: Request, response: Response, body: UserPatch):
        with authorized(engine, request) as conn:
            return tagged(response, directory.update_user(conn, request, id, body))

    @router.put("/users/{id}/access")
    def grant(id: int, request: Request, response: Response, body: Access):
        with authorized(engine, request) as conn:
            return tagged(response, directory.update_user(conn, request, id, body))

    @router.get("/agents")
    def agents(request: Request, cursor: Cursor = 0, limit: Limit = 40):
        with authorized(engine, request) as conn:
            roles = sorted(VERSIONS)
            end = cursor+limit
            return {"items": [configs.head(conn, r) for r in roles[cursor:end]],
                    "next_cursor": end if end < len(roles) else None}

    @router.get("/agents/{role_code}")
    def agent(role_code: str, request: Request, response: Response):
        with authorized(engine, request) as conn:
            return tagged(response, configs.head(conn, role_code))

    @router.get("/agents/{role_code}/versions")
    def history(role_code: str, request: Request, cursor: Cursor | None = None, limit: Limit = 40):
        with authorized(engine, request) as conn:
            configs.validate(role_code)
            rows = conn.execute(text("""
                SELECT * FROM agent_config_versions WHERE role_code=:r
                AND (:c IS NULL OR version<:c) ORDER BY version DESC LIMIT :n
            """), {"r": role_code, "c": cursor, "n": limit+1}).mappings()
            return records.page(rows, limit, "version")

    @router.post("/agents/{role_code}/versions", status_code=201)
    def publish(role_code: str, request: Request, response: Response, body: Publish):
        with authorized(engine, request) as conn:
            return tagged(response, configs.publish(conn, request, role_code, body))

    @router.get("/usage")
    def platform_usage(request: Request, start: Start = None, to: datetime | None = None,
                       model_id: str | None = None, role_code: str | None = None):
        with authorized(engine, request) as conn:
            return usage(conn, None, start, to, model_id, role_code)

    @router.get("/health")
    def health(request: Request, start: Start = None, to: datetime | None = None):
        with authorized(engine, request) as conn:
            return monitor.health(conn, request.app.state.heartbeat, start, to)

    @router.get("/logs")
    def logs(request: Request, start: Start = None, to: datetime | None = None,
             cursor: Cursor | None = None, limit: Limit = 40, request_id: str | None = None,
             component: str | None = None, level: str | None = None, error_code: str | None = None):
        with authorized(engine, request) as conn:
            return monitor.events(conn, False, start, to, cursor, limit, request_id=request_id,
                                  component=component, level=level, error_code=error_code)

    @router.get("/audit-events")
    def audits(request: Request, start: Start = None, to: datetime | None = None,
               cursor: Cursor | None = None, limit: Limit = 40, request_id: str | None = None,
               actor_id: int | None = None, action: str | None = None, result: str | None = None):
        with authorized(engine, request) as conn:
            return monitor.events(conn, True, start, to, cursor, limit, request_id=request_id,
                                  actor_id=actor_id, action=action, result=result)

    return router
