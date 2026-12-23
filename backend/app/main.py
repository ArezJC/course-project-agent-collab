import logging
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteError

from . import auth, projects
from .config import Settings, database

log = logging.getLogger("uvicorn.error")
MESSAGES = {
    "INVALID_LOGIN": "账号或密码不正确", "LOGIN_REQUIRED": "请重新登录",
    "NOT_FOUND": "资源不存在或不可见", "CSRF_FAILED": "请刷新页面后重试",
    "ORIGIN_DENIED": "请求来源无效", "INVALID_INPUT": "请检查输入内容",
    "CREATE_FORBIDDEN": "当前账号无立项权限", "INVALID_IDEMPOTENCY_KEY": "请提供有效请求键",
    "IDEMPOTENCY_MISMATCH": "该请求键已用于其他内容", "UNAVAILABLE": "服务暂时不可用",
    "UNSUPPORTED_MEDIA_TYPE": "请求正文请使用 application/json",
    "INVALID_JSON": "请求正文不是有效的 JSON",
}


def failure(request, status, code):
    return JSONResponse({"code": code, "message": MESSAGES.get(code, "请求未完成"),
                         "request_id": request.state.rid, "details": {}}, status_code=status)


def create_app():
    settings = Settings.load()
    engine = database()

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings

    @app.middleware("http")
    async def protect(request: Request, call_next):
        request.state.rid = uuid4().hex
        try:
            if request.method not in ("GET", "HEAD") and (
                request.headers.get("origin") != settings.origin
                or request.headers.get("x-requested-with") != "cpac"
            ):
                response = failure(request, 403, "ORIGIN_DENIED")
            elif (request.method == "POST" and request.url.path in ("/api/auth/login", "/api/projects")
                  and request.headers.get("content-type", "").partition(";")[0].strip().lower()
                  != "application/json"):
                response = failure(request, 415, "UNSUPPORTED_MEDIA_TYPE")
            else:
                response = await call_next(request)
        except Exception as exc:
            log.error("request=%s error=%s", request.state.rid, type(exc).__name__)
            response = failure(request, 500, "UNAVAILABLE")
        response.headers["X-Request-ID"] = request.state.rid
        response.headers["Cache-Control"] = "no-store"
        route = request.scope.get("route")
        log.info("request=%s %s %s result=%d project_id=%s", request.state.rid, request.method,
                 getattr(route, "path", "-"), response.status_code,
                 getattr(request.state, "project_id", "-"))
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        if any(error["type"] == "json_invalid" for error in exc.errors()):
            return failure(request, 400, "INVALID_JSON")
        return failure(request, 422, "INVALID_INPUT")

    @app.exception_handler(StarletteError)
    async def denied(request, exc):
        code = exc.detail if exc.detail in MESSAGES else (
            "NOT_FOUND" if exc.status_code == 404 else "REQUEST_FAILED")
        return failure(request, exc.status_code, code)

    @app.get("/api/auth/config")
    def config():
        return {"demo": settings.demo}

    @app.post("/api/auth/login")
    def login(body: auth.Login, request: Request, response: Response):
        with engine.connect() as conn:
            user = auth.account(conn, body.username, settings.demo)
        auth.verify_password(user, body.password)
        with engine.begin() as conn:
            current = auth.account(conn, body.username, settings.demo)
            if not current or current != user:
                raise HTTPException(401, "INVALID_LOGIN")
            return auth.start_session(conn, request, response, current, settings.demo)

    if settings.demo:
        @app.post("/api/auth/demo/{username}")
        def demo_login(username: str, request: Request, response: Response):
            with engine.begin() as conn:
                user = auth.account(conn, username, True)
                if not user:
                    raise HTTPException(404, "NOT_FOUND")
                return auth.start_session(conn, request, response, user, True)

    @app.get("/api/auth/me")
    def me(request: Request):
        with engine.connect() as conn:
            user = auth.identity(conn, request)
            return auth.public_session(user, auth.token_of(request), settings.demo)

    @app.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        with engine.begin() as conn:
            auth.identity(conn, request, write=True)
            auth.revoke(conn, request)
        response.delete_cookie(auth.COOKIE, path="/api", secure=not settings.demo,
                               httponly=True, samesite="strict")

    @app.get("/api/courses")
    def list_courses(request: Request):
        with engine.connect() as conn:
            return projects.courses(conn, auth.identity(conn, request))

    @app.get("/api/projects")
    def list_projects(request: Request, course_id: int | None = Query(None, gt=0)):
        with engine.connect() as conn:
            return projects.projects(conn, auth.identity(conn, request), course_id)

    @app.get("/api/projects/{project_id}")
    def get_project(project_id: int, request: Request):
        with engine.begin() as conn:
            row = projects.project(conn, auth.identity(conn, request), project_id)
            return projects.detail(conn, row)

    @app.get("/api/projects/{project_id}/members")
    def list_members(project_id: int, request: Request):
        with engine.begin() as conn:
            row = projects.project(conn, auth.identity(conn, request), project_id)
            return projects.members(conn, row)

    @app.post("/api/projects", status_code=201)
    def create(body: projects.ProjectInput, request: Request):
        with engine.begin() as conn:
            result = projects.create_project(conn, auth.identity(conn, request, write=True),
                                             body, request.headers.get("idempotency-key"))
        request.state.project_id = result["id"]
        return result

    return app
