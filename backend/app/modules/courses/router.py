"""当前账号可见的课程。"""
from fastapi import APIRouter, Request
from sqlalchemy import Engine

from app.modules.auth import service as auth
from app.modules.courses import repository


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/api/courses")
    def list_courses(request: Request):
        with engine.connect() as conn:
            return repository.courses(conn, auth.identity(conn, request))

    return router
