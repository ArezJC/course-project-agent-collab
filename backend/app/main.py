import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from uuid import uuid4

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteError

from . import auth, gates, model_runs, plan_service, planning, projects, provider, requirements, srs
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
    "LEADER_REQUIRED": "只有当前组长可以处理需求追问",
    "STAGE_CONFLICT": "项目已离开需求分析阶段",
    "RUN_CONFLICT": "问题已更新，请读取最新进度",
    "DRAFT_VERSION_CONFLICT": "草案版本已变化，请刷新后再操作",
    "INCOMPLETE_DRAFT": "草案未通过完整复核",
    "SENSITIVE_INPUT": "请去除可能的凭据",
    "INPUT_LIMIT": "请缩短模型输入",
    "MODEL_SCOPE": "真实模型授权范围或运行模式不匹配",
    "PLAN_CHANGED": "成员、容量或期限已变化，请重新复核",
    "SRS_REQUIRED": "请先锁定包含验收条目的需求",
    "NO_CHANGE": "请先修改草案内容",
}


def failure(request, status, code):
    return JSONResponse({"code": code, "message": MESSAGES.get(code, "请求未完成"),
                         "request_id": request.state.rid, "details": {}}, status_code=status)


def create_app():
    settings = Settings.load()
    cfg = provider.Provider.load() if settings.demo else None
    engine = database()

    async def watchdog():
        while True:
            try:
                await asyncio.to_thread(model_runs.expire, engine)
            except Exception as exc:
                log.error("model_watchdog_error=%s", type(exc).__name__)
            await asyncio.sleep(5)

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(watchdog()) if settings.demo else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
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
            elif (request.method == "POST" and (
                  request.url.path in ("/api/auth/login", "/api/projects")
                  or (settings.demo and request.url.path.endswith(("/agent-runs", "/decision", "/revisions"))))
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
            data = projects.detail(conn, row)
            if settings.demo and row.project_role == "TEACHER" and row.stage == "REQUIREMENT":
                data["actions"].append("VIEW_GATE_SUMMARY")
            if settings.demo and row.stage != "REQUIREMENT":
                docs = [d for d in gates.documents(conn, project_id) if d.kind == "SRS"]
                if docs:
                    data["requirement_version"] = docs[0].version
                    data["requirement_document_id"] = docs[0].id
                    data["planning"] = plan_service.view(conn, row)
                    if row.stage == "DESIGN_PLANNING" and row.project_role == "LEADER":
                        data["actions"].append("GENERATE_PLAN")
            if settings.demo and row.project_role == "LEADER" and row.stage == "REQUIREMENT":
                current = requirements.latest(conn, project_id)
                if cfg and cfg.allows(row) and (not current or current.mode == "REAL"):
                    data["requirement_model"] = cfg.model
                data["requirement_run_id"] = current.run_id if current else None
                data["actions"].append("GENERATE_SRS")
            return data

    if settings.demo:
        def submit_run(project_id, body, request, tasks, gate_id=None):
            request.state.project_id = project_id
            with engine.begin() as conn:
                user = auth.identity(conn, request, write=True)
                if isinstance(body, planning.GeneratePlan):
                    return plan_service.submit(conn, user, project_id, body, request.headers.get("idempotency-key"))
                receipt = requirements.submit(conn, user, project_id, body,
                                              request.headers.get("idempotency-key"), gate_id, cfg)
            if receipt["status"] == "QUEUED":
                tasks.add_task(model_runs.run, engine, receipt["run_id"], cfg)
            return receipt

        @app.post("/api/projects/{project_id}/agent-runs", status_code=202)
        def generate(project_id: int, body: requirements.GenerateSRS | planning.GeneratePlan, request: Request,
                     tasks: BackgroundTasks):
            return submit_run(project_id, body, request, tasks)

        @app.get("/api/projects/{project_id}/agent-runs/{run_id}")
        def read_run(project_id: int, run_id: int, request: Request):
            request.state.project_id = project_id
            with engine.begin() as conn:
                user = auth.identity(conn, request)
                requirements.leader_project(conn, user, project_id)
                plan = plan_service.latest(conn, project_id, run_id)
                if plan:
                    return {**plan, "mode": "SAMPLE", "action": "GENERATE_PLAN"}
                return requirements.read_run(conn, user, project_id, run_id)

        @app.get("/api/projects/{project_id}/gates")
        def pending(project_id: int, request: Request):
            with engine.begin() as conn:
                row = projects.project(conn, auth.identity(conn, request), project_id)
                return gates.pending(conn, row)

        @app.post("/api/projects/{project_id}/gates/{gate_id}/revisions", status_code=202)
        def revise(project_id: int, gate_id: int, body: srs.Revision, request: Request,
                   tasks: BackgroundTasks):
            return submit_run(project_id, body, request, tasks, gate_id)

        @app.post("/api/projects/{project_id}/gates/{gate_id}/decision")
        def decide(project_id: int, gate_id: int, body: srs.Decision, request: Request):
            request.state.project_id = project_id
            with engine.begin() as conn:
                user = auth.identity(conn, request, write=True)
                return requirements.decide(conn, user, project_id, gate_id, body,
                                           request.headers.get("idempotency-key"))

        def read_documents(request, project_id, document_id=None):
            with engine.begin() as conn:
                projects.project(conn, auth.identity(conn, request), project_id)
                return gates.documents(conn, project_id, document_id)

        @app.get("/api/projects/{project_id}/documents")
        def documents(project_id: int, request: Request):
            return read_documents(request, project_id)

        @app.get("/api/projects/{project_id}/documents/{document_id}")
        def document(project_id: int, document_id: int, request: Request):
            return read_documents(request, project_id, document_id)

        @app.get("/api/projects/{project_id}/documents/{document_id}/download")
        def download(project_id: int, document_id: int, request: Request,
                     format: str = Query("md", pattern="^md$")):
            doc = read_documents(request, project_id, document_id)
            return Response(doc.markdown, media_type="text/markdown", headers={
                "Content-Disposition": f'attachment; filename="{doc.kind}-v{doc.version}.md"',
                "X-Content-Type-Options": "nosniff",
            })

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
