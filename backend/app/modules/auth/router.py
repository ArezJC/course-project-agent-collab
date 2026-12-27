"""账号登录、会话与退出。"""
from fastapi import APIRouter, Request, Response
from sqlalchemy import Engine

from app.core.config import Settings
from app.modules.auth import service as auth
from app.modules.auth.schemas import Login


def create_router(engine: Engine, settings: Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/api/auth/config")
    def config():
        return {"demo": settings.demo}

    @router.post("/api/auth/login")
    def login(body: Login, request: Request, response: Response):
        return auth.login(engine, body, request, response, settings.demo)

    if settings.demo:
        @router.post("/api/auth/demo/{username}")
        def demo_login(username: str, request: Request, response: Response):
            return auth.demo_login(engine, username, request, response)

    @router.get("/api/auth/me")
    def me(request: Request):
        with engine.connect() as conn:
            user = auth.identity(conn, request)
            return auth.public_session(user, auth.token_of(request), settings.demo)

    @router.post("/api/auth/logout", status_code=204)
    def logout(request: Request, response: Response):
        with auth.transaction(engine, request, write=True) as (conn, _):
            auth.revoke(conn, request)
        response.delete_cookie(auth.COOKIE, path="/api", secure=not settings.demo,
                               httponly=True, samesite="strict")

    return router
