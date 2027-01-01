"""统一处理请求来源、正文格式、请求编号与访问日志。"""
import asyncio
import logging
import re
from uuid import uuid4

from fastapi import FastAPI, Request
from sqlalchemy import Engine

from app.core.config import Settings
from app.core.exceptions import failure
from app.modules.admin import guard, records

log = logging.getLogger("uvicorn.error")


def register_middleware(app: FastAPI, settings: Settings, engine: Engine, *, hooks: bool = False) -> None:
    @app.middleware("http")
    async def protect(request: Request, call_next):
        request.state.rid = uuid4().hex
        admin = request.url.path.startswith("/api/admin/")
        try:
            denial = await asyncio.to_thread(guard.check, engine, request) if admin else None
            callback = hooks and request.method == "POST" and re.fullmatch(
                r"/api/projects/[1-9][0-9]*/repository/hooks/[1-9][0-9]*", request.url.path)
            if denial:
                response = failure(request, *denial)
            elif not callback and request.method not in ("GET", "HEAD") and (
                request.headers.get("origin") != settings.origin
                or request.headers.get("x-requested-with") != "cpac"
            ):
                response = failure(request, 403, "ORIGIN_DENIED")
            elif (request.method in ("POST", "PUT", "PATCH") and (admin or
                  request.url.path in ("/api/auth/login", "/api/projects", "/api/courses", "/api/me/profile")
                  or request.url.path.endswith(("/topics", "/proposals", "/claim"))
                  or "/proposals/" in request.url.path
                  or "/enrollments/" in request.url.path
                  or request.url.path.endswith(("/policy", "/transfers", "/assignee", "/start"))
                  or (settings.demo and request.url.path.endswith(("/agent-runs", "/decision", "/revisions",
                      "/requirement-changes", "/appeals", "/acceptance-rounds", "/repository", "/repository/authorizations", "/repository/captures", "/review-decisions"))))
                  and request.headers.get("content-type", "").partition(";")[0].strip().lower()
                  != "application/json"):
                response = failure(request, 415, "UNSUPPORTED_MEDIA_TYPE")
            else:
                response = await call_next(request)
        except Exception as exc:
            log.error("request=%s error=%s", request.state.rid, type(exc).__name__)
            response = failure(request, 500, "UNAVAILABLE")
        if admin and response.status_code >= 400:
            if not await asyncio.to_thread(records.rejected, engine, request, response.status_code):
                response = failure(request, 503, "UNAVAILABLE")
        if response.status_code >= 500:
            await asyncio.to_thread(records.fault, engine, "HTTP",
                                    getattr(request.state, "error_code", "UNAVAILABLE"), request.state.rid)
        response.headers["X-Request-ID"] = request.state.rid
        response.headers["Cache-Control"] = "no-store"
        route = request.scope.get("route")
        log.info("request=%s %s %s result=%d project_id=%s", request.state.rid, request.method,
                 getattr(route, "path", "-"), response.status_code,
                 getattr(request.state, "project_id", "-"))
        return response
