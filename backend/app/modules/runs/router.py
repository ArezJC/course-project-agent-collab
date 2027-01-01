"""演示模式下的需求、规划运行与草案修订。"""
import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import Engine, text

from app.agents import runtime
from app.agents.versions import pinned
from app.integrations.llm.provider import Provider
from app.modules.auth import service as auth
from app.integrations.rustfs import Storage
from app.modules.delivery import advice, assistance
from app.modules.planning.schemas import GeneratePlan
from app.modules.progress import supervision, weekly
from app.modules.requirements.schemas import GenerateSRS, Revision
from app.modules.runs import service


def create_router(engine: Engine, cfg: Provider | None, storage: Storage | None = None) -> APIRouter:
    router = APIRouter()

    def submit_run(project_id, body, request, tasks, gate_id=None):
        request.state.project_id = project_id
        with auth.transaction(engine, request, write=True) as (conn, user):
            receipt = service.submit(conn, user, project_id, body,
                                     request.headers.get("idempotency-key"), cfg, gate_id)
        # 先提交排队回执，再将运行编号交给后台任务。
        if receipt["status"] == "QUEUED":
            tasks.add_task(runtime.run, engine, receipt["run_id"], cfg)
        return receipt

    def read_advice(conn, user, pid, rid, *, deliver=True):
        item = (supervision.read(conn, user, pid, rid)
                or advice.read(conn, user, pid, rid, deliver=deliver))
        if item:
            item.update(runtime.details(conn, rid))
        return item

    @router.post("/api/projects/{project_id}/agent-runs", status_code=202)
    def generate(project_id: int, request: Request,
                 body: GenerateSRS | GeneratePlan | assistance.Assistance | weekly.WeeklyBrief
                 | advice.ReviewRequest | advice.HelpRequest
                 | supervision.SupervisionRequest | supervision.AssessmentRequest,
                 tasks: BackgroundTasks):
        if isinstance(body, (advice.Target, supervision.SupervisionRequest, supervision.AssessmentRequest)):
            submit = advice.submit if isinstance(body, advice.Target) else supervision.submit
            receipt = submit(engine, request, project_id, body, cfg, storage, runtime.enqueue_advice)
            if receipt["status"] == "QUEUED":
                tasks.add_task(runtime.run, engine, receipt["run_id"], cfg)
            return receipt
        if isinstance(body, weekly.WeeklyBrief):
            with auth.transaction(engine, request, write=True) as (conn, user):
                return weekly.submit(conn, user, project_id, request)
        if isinstance(body, assistance.Assistance):
            return assistance.submit(engine, request, project_id, body)
        return submit_run(project_id, body, request, tasks)

    @router.get("/api/projects/{project_id}/agent-runs/{run_id}")
    def read_run(project_id: int, run_id: int, request: Request):
        request.state.project_id = project_id
        with auth.transaction(engine, request) as (conn, user):
            result = (weekly.read(conn, user, project_id, run_id)
                      or read_advice(conn, user, project_id, run_id)
                      or assistance.read(conn, user, project_id, run_id)
                      or service.read(conn, user, project_id, run_id))
            roles = conn.scalar(text("""
                SELECT role_versions FROM agent_runs WHERE project_id=:p AND id=:r
            """), {"p": project_id, "r": run_id})
            return {**result, "config_versions": pinned(conn, run_id) or None,
                    "role_versions": json.loads(roles) if roles else None}

    @router.get("/api/projects/{project_id}/agent-runs/{run_id}/events")
    async def events(project_id: int, run_id: int, request: Request):
        """重连读取当前事实。等待期间不持有数据库连接，通知不含输出正文。"""
        def status() -> tuple[str, dict | None]:
            with auth.transaction(engine, request) as (conn, user):
                result = (weekly.read(conn, user, project_id, run_id)
                          or read_advice(conn, user, project_id, run_id, deliver=False)
                          or assistance.read(conn, user, project_id, run_id, deliver=False)
                          or service.read(conn, user, project_id, run_id))
                return result["status"], result.get("progress")

        initial = await asyncio.to_thread(status)

        async def stream():
            current, previous = initial, request.headers.get("last-event-id")
            for _ in range(120):
                phase, progress = current
                event_id = f"{run_id}-{phase}"
                running = phase in ("QUEUED", "RUNNING")
                data = {"run_id": run_id, "status": phase}
                if progress:
                    data["progress"] = {"next": progress["next"], "completed": len(progress["completed"]),
                                        "pending": len(progress["pending"])}
                    if running:
                        event_id += f'-{progress["next"]}-{len(progress["completed"])}-{len(progress["pending"])}'

                if previous != event_id:
                    kind = "progress" if running else "needs_human" if phase == "NEEDS_HUMAN" else "end"
                    payload = json.dumps(data)
                    yield f"id: {event_id}\nevent: {kind}\ndata: {payload}\n\n"
                    previous = event_id
                if not running or await request.is_disconnected():
                    return
                await asyncio.sleep(0.5)
                try:
                    current = await asyncio.to_thread(status)
                except HTTPException:
                    return

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @router.post("/api/projects/{project_id}/gates/{gate_id}/revisions", status_code=202)
    def revise(project_id: int, gate_id: int, body: Revision, request: Request,
               tasks: BackgroundTasks):
        return submit_run(project_id, body, request, tasks, gate_id)

    return router
