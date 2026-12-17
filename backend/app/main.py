import hashlib
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import uuid4

import sqlalchemy as sa
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.engine import Connection
from sqlalchemy.exc import SQLAlchemyError

from .config import Settings
from .schema_v1 import courses, enrollments, events, members, projects, receipts, sessions, users
from .security import constant_match, digest, good_token, password_hash, session_token, verify_password

LOG = logging.getLogger(__name__)
CREATE = "PROJECT_CREATE"
FIRST_STAGE = "REQUIREMENT"
KEY_RE = re.compile(r"[A-Za-z0-9._:-]{1,128}", re.ASCII)
DUMMY_HASH = password_hash("dummy-only-not-an-account")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=96)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=512)]


class NewProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: Annotated[int, Field(strict=True, gt=0, le=9_007_199_254_740_991)]
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    raw_requirement: Annotated[str, StringConstraints(strip_whitespace=True, max_length=12000)] = ""


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def no_object() -> ApiError:
    return ApiError(404, "NOT_FOUND", "Object not found")


def require_origin(req: Request, settings: Settings) -> None:
    if req.headers.get("origin") != settings.origin:
        raise ApiError(403, "CSRF_FAILED", "Origin is not permitted")


def read_actor(conn: Connection, req: Request, settings: Settings, lock: bool = False):
    token = req.cookies.get(settings.session_cookie_name)
    if not good_token(token):
        raise ApiError(401, "SIGN_IN_REQUIRED", "Please sign in")
    query = (sa.select(users.c.id, users.c.username, users.c.real_name, users.c.account_kind)
             .select_from(sessions.join(users))
             .where(sessions.c.token_hash == digest(settings.secret, "session", token),
                    sessions.c.expires_at > now(), users.c.is_active.is_(True)))
    if lock:
        query = query.with_for_update()
    actor = conn.execute(query).mappings().first()
    if actor is None:
        raise ApiError(401, "SIGN_IN_REQUIRED", "Please sign in")
    return actor, token


def csrf_check(req: Request, settings: Settings, token: str) -> None:
    require_origin(req, settings)
    if not constant_match(req.headers.get("x-csrf-token"), digest(settings.secret, "csrf", token)):
        raise ApiError(403, "CSRF_FAILED", "Missing or invalid CSRF token")


def actor_dto(actor, token: str, settings: Settings) -> dict:
    return {"id": actor["id"], "username": actor["username"], "display_name": actor["real_name"],
            "role": actor["account_kind"], "csrf_token": digest(settings.secret, "csrf", token)}


def project_query(actor):
    cols = (projects.c.id, projects.c.course_id, projects.c.title, projects.c.raw_requirement,
            projects.c.current_stage, projects.c.stage_version, projects.c.srs_locked_at)
    if actor["account_kind"] == "TEACHER":
        return (sa.select(*cols, sa.literal("TEACHER").label("my_role"))
                .select_from(projects.join(courses))
                .where(courses.c.teacher_id == actor["id"]))
    if actor["account_kind"] == "STUDENT":
        active = sa.exists(sa.select(1).where(
            enrollments.c.course_id == projects.c.course_id,
            enrollments.c.user_id == actor["id"], enrollments.c.status == "ACTIVE",
        )).correlate(projects)
        return (sa.select(*cols, members.c.project_role.label("my_role"))
                .select_from(projects.join(members))
                .where(members.c.user_id == actor["id"], members.c.is_active.is_(True), active))
    return sa.select(*cols, sa.null().label("my_role")).where(sa.false())


def project_dto(row) -> dict:
    return {"id": row["id"], "course_id": row["course_id"], "title": row["title"],
            "raw_requirement": row["raw_requirement"], "current_stage": row["current_stage"],
            "stage_version": row["stage_version"], "my_role": row["my_role"],
            "srs_locked": row["srs_locked_at"] is not None}


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    engine = sa.create_engine(cfg.database, pool_pre_ping=True, isolation_level="READ COMMITTED",
                              hide_parameters=True, connect_args={"connect_timeout": 5})

    @asynccontextmanager
    async def lifespan(_app):
        yield
        engine.dispose()

    app = FastAPI(title="课程项目智能体协作台", docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)

    def failure(request: Request, status: int, code: str, message: str) -> JSONResponse:
        request_id = request.state.request_id
        return JSONResponse(
            {"code": code, "message": message, "request_id": request_id}, status_code=status,
            headers={"Cache-Control": "no-store", "X-Request-ID": request_id},
        )

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        request.state.request_id = uuid4().hex
        try:
            response = await call_next(request)
        except SQLAlchemyError:
            LOG.warning("database request failed: request_id=%s", request.state.request_id)
            return failure(request, 503, "SERVICE_UNAVAILABLE", "The service is temporarily unavailable")
        except Exception:
            LOG.error("request failed: request_id=%s", request.state.request_id)
            return failure(request, 500, "INTERNAL_ERROR", "The request could not be completed")
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError):
        return failure(request, exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def on_validation(request: Request, _exc: RequestValidationError):
        return failure(request, 422, "VALIDATION_ERROR", "An input is missing or invalid")

    @app.get("/health/ready")
    def ready():
        with engine.connect() as conn:
            conn.execute(sa.select(users.c.id).limit(1))
        return {"status": "ready"}

    @app.post("/api/auth/login")
    def login(body: Login, request: Request, response: Response):
        require_origin(request, cfg)
        with engine.begin() as conn:
            actor = conn.execute(sa.select(users).where(
                users.c.username == body.username,
            )).mappings().first()
            encoded = actor["password_hash"] if actor and actor["is_active"] else DUMMY_HASH
            matches = verify_password(body.password, encoded)
            if not matches or actor is None or not actor["is_active"]:
                raise ApiError(401, "INVALID_CREDENTIALS", "Invalid username or password")
            token = session_token()
            old = request.cookies.get(cfg.session_cookie_name)
            if good_token(old):
                conn.execute(sessions.delete().where(
                    sessions.c.token_hash == digest(cfg.secret, "session", old),
                ))
            current = now()
            conn.execute(sessions.insert().values(token_hash=digest(cfg.secret, "session", token),
                         user_id=actor["id"], created_at=current,
                         expires_at=current + timedelta(seconds=cfg.ttl)))
        response.set_cookie(cfg.session_cookie_name, token, path="/", max_age=cfg.ttl, httponly=True,
                            secure=cfg.secure_cookie, samesite="lax")
        return actor_dto(actor, token, cfg)

    @app.get("/api/auth/me")
    def me(request: Request):
        with engine.connect() as conn:
            actor, token = read_actor(conn, request, cfg)
            return actor_dto(actor, token, cfg)

    @app.post("/api/auth/logout", status_code=204, response_class=Response)
    def logout(request: Request):
        with engine.begin() as conn:
            _, token = read_actor(conn, request, cfg, lock=True)
            csrf_check(request, cfg, token)
            conn.execute(sessions.delete().where(
                sessions.c.token_hash == digest(cfg.secret, "session", token),
            ))
        response = Response(status_code=204)
        response.delete_cookie(cfg.session_cookie_name, path="/", secure=cfg.secure_cookie, httponly=True,
                               samesite="lax")
        return response

    @app.get("/api/courses")
    def list_courses(request: Request):
        with engine.connect() as conn:
            actor, _ = read_actor(conn, request, cfg)
            columns = (courses.c.id, courses.c.course_code, courses.c.course_name, courses.c.semester)
            if actor["account_kind"] == "TEACHER":
                query = (sa.select(*columns, sa.literal(False).label("can_create_project"))
                         .where(courses.c.teacher_id == actor["id"]))
            elif actor["account_kind"] == "STUDENT":
                query = (sa.select(*columns, enrollments.c.can_create_project)
                         .select_from(courses.join(enrollments))
                         .where(enrollments.c.user_id == actor["id"], enrollments.c.status == "ACTIVE"))
            else:
                return []
            return [dict(row) for row in conn.execute(query.order_by(courses.c.id)).mappings()]

    @app.get("/api/projects")
    def list_projects(request: Request):
        with engine.connect() as conn:
            actor, _ = read_actor(conn, request, cfg)
            query = project_query(actor).order_by(projects.c.id.desc())
            return [project_dto(row) for row in conn.execute(query).mappings()]

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: int, request: Request):
        with engine.connect() as conn:
            actor, _ = read_actor(conn, request, cfg)
            row = conn.execute(project_query(actor).where(projects.c.id == project_id)).mappings().first()
            if row is None:
                raise no_object()
            return project_dto(row)

    @app.post("/api/projects", status_code=201)
    def add_project(body: NewProject, request: Request):
        with engine.begin() as conn:
            # Lock the current account/credential and then the current course qualification.
            # The enrollment lock serializes same-scope submissions before the receipt lookup.
            actor, token = read_actor(conn, request, cfg, lock=True)
            csrf_check(request, cfg, token)
            if actor["account_kind"] == "TEACHER":
                own = conn.scalar(sa.select(courses.c.id).where(
                    courses.c.id == body.course_id, courses.c.teacher_id == actor["id"],
                ))
                if own is not None:
                    raise ApiError(403, "PROJECT_CREATE_FORBIDDEN", "Only eligible students can create projects")
            if actor["account_kind"] != "STUDENT":
                raise no_object()
            qualification = conn.execute(sa.select(enrollments).where(
                enrollments.c.course_id == body.course_id, enrollments.c.user_id == actor["id"],
            ).with_for_update()).mappings().first()
            if qualification is None or qualification["status"] != "ACTIVE":
                raise no_object()
            if not qualification["can_create_project"]:
                raise ApiError(403, "PROJECT_CREATE_FORBIDDEN", "This course does not allow you to create projects")
            key = request.headers.get("idempotency-key", "")
            if not KEY_RE.fullmatch(key):
                raise ApiError(422, "IDEMPOTENCY_KEY_REQUIRED", "A valid Idempotency-Key is required")
            key_hash = hashlib.sha256(key.encode()).hexdigest()
            canonical = json.dumps(body.model_dump(), sort_keys=True, separators=(",", ":"),
                                   ensure_ascii=False).encode()
            request_hash = hashlib.sha256(canonical).hexdigest()
            target = f"COURSE:{body.course_id}"
            receipt_key = (receipts.c.actor_user_id == actor["id"], receipts.c.action == CREATE,
                           receipts.c.target_scope == target, receipts.c.idempotency_key == key_hash)
            old = conn.execute(sa.select(receipts).where(*receipt_key)).mappings().first()
            if old is not None:
                visible = conn.execute(project_query(actor).where(
                    projects.c.id == old["response_json"]["id"],
                )).mappings().first()
                if visible is None:
                    raise no_object()
                if visible["my_role"] != "LEADER":
                    raise ApiError(403, "PROJECT_CREATE_FORBIDDEN", "Only the current project leader can replay this receipt")
                if not constant_match(request_hash, old["request_hash"]):
                    raise ApiError(409, "IDEMPOTENCY_MISMATCH", "This key was used for another input")
                return old["response_json"]
            current = now()
            result = conn.execute(projects.insert().values(
                course_id=body.course_id, title=body.title, raw_requirement=body.raw_requirement,
                current_stage=FIRST_STAGE, stage_version=1, created_at=current,
            ))
            project_id = result.inserted_primary_key[0]
            conn.execute(members.insert().values(
                project_id=project_id, user_id=actor["id"], project_role="LEADER",
                is_active=True, joined_at=current,
            ))
            conn.execute(events.insert().values(
                scope="PROJECT", course_id=body.course_id, project_id=project_id,
                actor_type="HUMAN", actor_user_id=actor["id"], actor_label=actor["real_name"],
                action_type="PROJECT_CREATED", stage=FIRST_STAGE, event_key=uuid4().hex,
                summary="项目已立项", payload_json={"stage_version": 1}, created_at=current,
            ))
            payload = {"id": project_id, "course_id": body.course_id, "title": body.title,
                       "raw_requirement": body.raw_requirement, "current_stage": FIRST_STAGE,
                       "stage_version": 1, "my_role": "LEADER", "srs_locked": False}
            conn.execute(receipts.insert().values(actor_user_id=actor["id"], action=CREATE,
                         target_scope=target, idempotency_key=key_hash, request_hash=request_hash,
                         response_json=payload, created_at=current))
            return payload

    return app
