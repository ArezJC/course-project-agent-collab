"""组装应用、注册路由并管理数据库与后台任务生命周期。"""
import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.agents import runtime
from app.core.config import Settings
from app.core.exceptions import register_handlers
from app.core.middleware import register_middleware
from app.db.engine import database
from app.integrations.llm.provider import Provider
from app.integrations.rustfs import Storage
from app.modules.acceptance import router as acceptance
from app.modules.auth import router as auth
from app.modules.collaboration import courses as management
from app.modules.collaboration import router as collaboration
from app.modules.courses import router as courses
from app.modules.delivery import review, router as delivery
from app.modules.documents import router as documents
from app.modules.gates import router as gates
from app.modules.progress import inspections, router as progress
from app.modules.projects import router as projects
from app.modules.runs import router as runs
from app.modules.snapshots import jobs, router as snapshots
from app.modules.snapshots.bindings import Access

log = logging.getLogger("uvicorn.error")


def create_app(*, access: Access | None = None, storage: Storage | None = None) -> FastAPI:
    settings = Settings.load()
    cfg = Provider.load() if settings.demo else None
    engine = database()
    store = access.storage if access else storage

    async def watchdog() -> None:
        while True:
            try:
                await asyncio.to_thread(runtime.expire, engine)
                # 恢复后即使当前没有仓库授权，也要释放旧的过期取件槽。
                await asyncio.to_thread(jobs.expire, engine)
                if store:
                    await asyncio.to_thread(review.recover, engine, store)
            except Exception as exc:
                log.error("model_watchdog_error=%s", type(exc).__name__)
            await asyncio.sleep(5)

    async def supervise() -> None:
        while True:
            try:
                await asyncio.to_thread(inspections.scheduled, engine)
            except Exception as exc:
                log.error("inspection_scheduler_error=%s", type(exc).__name__)
            await asyncio.sleep(60)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        workers = [asyncio.create_task(job()) for job in (watchdog, supervise)] if settings.demo else []
        try:
            yield
        finally:
            for task in workers:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    register_middleware(app, settings)
    register_handlers(app)
    app.include_router(auth.create_router(engine, settings))
    app.include_router(courses.create_router(engine))
    app.include_router(management.create_router(engine))
    app.include_router(collaboration.create_router(engine, access if settings.demo else None))
    scope = access.project if settings.demo and access else None
    app.include_router(projects.create_router(engine, settings, cfg, scope, settings.demo and bool(store)))
    if settings.demo:
        if store:
            app.include_router(acceptance.create_router(engine, store, access))
            app.include_router(delivery.create_router(engine, store, access))
        if access:
            app.include_router(snapshots.create_router(engine, access))
        app.include_router(progress.create_router(engine))
        app.include_router(runs.create_router(engine, cfg))
        app.include_router(gates.create_router(engine))
        app.include_router(documents.create_router(engine, store))
    return app
