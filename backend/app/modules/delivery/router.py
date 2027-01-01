"""演示模式的正式交付、历史原件和教师复核。"""
import hashlib
import re

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from pydantic import ValidationError
from sqlalchemy import Engine, text
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.common.commands import Command
from app.integrations.rustfs import MAX_BYTES, Storage, StorageError
from app.modules.auth.service import transaction
from app.modules.collaboration import tasks
from app.modules.delivery import reports, review, source
from app.modules.projects.repository import project
from app.modules.snapshots.bindings import Access, member_version

TASK = "/tasks/{tid}"
SUB = TASK + "/submissions"


async def parse(request: Request) -> source.Selection | tuple[int, str, bytes]:
    """在 multipart 解析前限制整个请求，拒绝重复字段与不支持的附件。"""
    kind = request.headers.get("content-type", "").partition(";")[0].lower().strip()

    async def bounded(limit: int):
        async for block in request.stream():
            limit -= len(block)
            if limit < 0:
                raise MultiPartException("请求体超限")
            yield block

    if kind == "application/json":
        try:
            raw = b"".join([part async for part in bounded(4096)])
            return source.Selection.model_validate_json(raw)
        except (ValidationError, MultiPartException):
            raise HTTPException(422, "INVALID_INPUT") from None
    if kind != "multipart/form-data":
        raise HTTPException(415, "INVALID_REPORT")
    try:
        parser = MultiPartParser(request.headers, bounded(MAX_BYTES+16384), max_files=1,
                                 max_fields=1, max_part_size=128)
        form = await parser.parse()
        try:
            file, version = form.get("file"), form.get("task_version")
            if (isinstance(file, UploadFile) and file.filename and "." in file.filename
                    and isinstance(version, str) and re.fullmatch("[1-9][0-9]{0,9}", version)):
                fmt = file.filename.rsplit(".", 1)[1].lower()
                if (fmt in ("docx", "pdf") and file.content_type == reports.TYPES[fmt]
                        and file.size and file.size <= MAX_BYTES):
                    return int(version), fmt, await file.read()
        finally:
            await form.close()
    except (MultiPartException, ValueError, KeyError):
        pass
    raise HTTPException(422, "INVALID_REPORT")


def create_router(engine: Engine, storage: Storage, access: Access | None) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{pid}")

    def preflight(request: Request, pid: int, tid: str) -> None:
        with transaction(engine, request, write=True) as (conn, user):
            p = project(conn, user, pid)
            source.owner(p, tasks.load(conn, pid, tid), user.id)

    @router.get(TASK + "/refs")
    def refs(request: Request, pid: int, tid: str):
        if not access:
            raise HTTPException(409, "BINDING_CHANGED")
        for publish in (False, True):
            with transaction(engine, request) as (conn, user):
                p = project(conn, user, pid)
                task = tasks.load(conn, pid, tid)
                source.owner(p, task, user.id)
                source.ready(conn, p, task, task.task_version, "SOURCE")
                version = source.binding(conn, p, access)
                current = (version, user.id, member_version(conn, pid, user.id), task.task_version)
                if publish:
                    if current != previous:
                        raise HTTPException(409, "BINDING_CHANGED")
                    return {"repo_binding_version": version, "heads": heads,
                            "repository": access.source.repository}
                previous = current
            _, heads = access.refs()

    def accept(request: Request, pid: int, tid: str, body, background: BackgroundTasks) -> dict:
        selection = isinstance(body, source.Selection)
        if selection:
            payload = body.model_dump()
        else:
            version, fmt, raw = body
            payload = {"task_version": version, "sha256": hashlib.sha256(raw).hexdigest(), "format": fmt}
        for publish in (False, True):
            with transaction(engine, request, write=True) as (conn, user):
                p = project(conn, user, pid, lock=True)
                task = tasks.load(conn, pid, tid)
                source.owner(p, task, user.id)
                cmd = Command.of(request, user.id, f"submit/{pid}", [tid, payload])
                if replay := cmd.replay(conn):
                    return replay
                if selection:
                    result = source.enqueue(conn, p, task, user.id, access, body, cmd)
                    background.add_task(source.process, engine, access, result["job_id"])
                    return result
                source.ready(conn, p, task, version, "REPORT")
                current = (p.stage_version, user.id, member_version(conn, pid, user.id))
                if publish:
                    if previous != current:
                        raise HTTPException(409, "TASK_STATE")
                    sid = review.record(conn, task, user.id, evidence, fmt)
                    background.add_task(review.evaluate, engine, storage, pid, tid, sid, 1)
                    return cmd.save(conn, {"submission_id": sid})
                previous = current
            try:
                reports.inspect_isolated(fmt, raw, task.delivery)
                evidence = storage.write(pid, raw)
            except reports.InvalidReport:
                raise HTTPException(422, "INVALID_REPORT") from None
            except StorageError:
                raise HTTPException(503, "UNAVAILABLE") from None
        raise RuntimeError("交付状态异常")

    @router.post(SUB, status_code=201)
    async def submit(request: Request, pid: int, tid: str, background: BackgroundTasks, response: Response):
        await run_in_threadpool(preflight, request, pid, tid)
        body = await parse(request)
        if isinstance(body, source.Selection):
            response.status_code = 202
        return await run_in_threadpool(accept, request, pid, tid, body, background)

    @router.get(SUB)
    def history(request: Request, pid: int, tid: str):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            tasks.load(conn, pid, tid, historical=True)
            args = {"p": pid, "t": tid}
            rows = conn.execute(text(review.SELECT + " ORDER BY s.id DESC,r.round_no DESC"), args)
            job = conn.execute(text("""
                SELECT id AS job_id,status,error_code FROM snapshot_jobs
                WHERE project_id=:p AND task_id=:t ORDER BY id DESC LIMIT 1
            """), args).mappings().first()
            return {"rounds": [review.public(row) for row in rows.mappings()], "job": dict(job) if job else None}

    @router.get(SUB + "/{sid}")
    def submission(request: Request, pid: int, tid: str, sid: int):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            tasks.load(conn, pid, tid, historical=True)
            row = review.find(conn, pid, tid, sid)
            if not row:
                raise HTTPException(404, "NOT_FOUND")
            return review.public(row)

    @router.post(SUB + "/{sid}/review-decisions")
    def decide(request: Request, pid: int, tid: str, sid: int, body: review.Decision, background: BackgroundTasks):
        result, retry = review.decide(engine, storage, request, pid, tid, sid, body)
        if retry:
            background.add_task(review.evaluate, engine, storage, pid, tid, sid, result["review_round"])
        return result

    @router.get("/artifacts/{sid}")
    def artifact(request: Request, pid: int, sid: int):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            row = conn.execute(text("SELECT * FROM submissions WHERE project_id=:p AND id=:s"),
                               {"p": pid, "s": sid}).mappings().first()
            if not row:
                raise HTTPException(404, "NOT_FOUND")
        raw = review.original(storage, row)
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
        return Response(raw, media_type=reports.TYPES[row.format], headers={
            "Content-Disposition": f'attachment; filename="submission-{sid}.{row.format}"',
            "X-Content-Type-Options": "nosniff", "X-Content-SHA256": row.sha256})

    return router
