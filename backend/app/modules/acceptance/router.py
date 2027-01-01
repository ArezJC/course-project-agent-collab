"""验收命令二次鉴权，外部 I/O 前后核对相同的冻结版本。"""
import json
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from sqlalchemy import Engine, text

from app.common.commands import Command
from app.integrations.rustfs import Storage
from app.modules.acceptance import capture, evidence, service
from app.modules.auth.service import transaction
from app.modules.delivery.review import original
from app.modules.planning.rules import fingerprint
from app.modules.progress import supervision
from app.modules.projects.repository import leader_project, project
from app.modules.snapshots import jobs
from app.modules.snapshots.bindings import Access


def create_router(engine: Engine, store: Storage, access: Access | None) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{pid}/acceptance-rounds")

    @router.get("")
    def listing(pid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            return [dict(r) for r in conn.execute(text("""
                SELECT id AS acceptance_round_id,stage_version,decision,document_id
                FROM acceptance_rounds WHERE project_id=:p ORDER BY id DESC
            """), {"p": pid}).mappings()]

    @router.get("/{rid}")
    def detail(pid: int, rid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            p = project(conn, user, pid)
            result = service.detail(service.load(conn, pid, rid))
            if model := supervision.latest(conn, p, rid):
                result["quality_review"] = model
            return result

    @router.get("/{rid}/download")
    def download(pid: int, rid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            row = service.load(conn, pid, rid)
            if not row.job_id:
                raise HTTPException(404, "NOT_FOUND")
        data = original(store, row)
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
        return Response(data, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="integration-{rid}.zip"',
            "X-Content-Type-Options": "nosniff"})

    @router.post("", status_code=201, responses={202: {"description": "集成取件已受理"}})
    def start(pid: int, body: service.StartQA, request: Request,
              response: Response, background: BackgroundTasks):
        if body.integration:
            response.status_code = 202
        for checked in (False, True):
            with transaction(engine, request, write=True) as (conn, user):
                p = leader_project(conn, user, pid, lock=True)
                cmd = Command.of(request, user.id, f"qa/{pid}", body.model_dump())
                if result := cmd.replay(conn):
                    return result
                if p.stage != "DEVELOPMENT" or p.stage_version != body.stage_version:
                    raise HTTPException(409, "STAGE_CHANGED")
                base, files = evidence.freeze(conn, pid)
                if any(t["task_type"] == "SOURCE" for t in base["tasks"]):
                    if not access or not body.integration:
                        raise HTTPException(409, "INTEGRATION_REQUIRED")
                    jid, _ = jobs.enqueue(conn, p, user.id, access, body.integration, uuid4().hex)
                    conn.execute(text("UPDATE snapshot_jobs SET acceptance_hash=:h WHERE id=:j"),
                                 {"h": fingerprint(base), "j": jid})
                    background.add_task(capture.process, engine, access, jid)
                    return cmd.save(conn, {"job_id": jid})
                if body.integration:
                    raise HTTPException(422, "REPORT_ONLY")
                if checked:
                    if base != frozen:
                        raise HTTPException(409, "TASK_STATE")
                    return cmd.save(conn, service.publish(conn, pid, user.id, p.stage_version, base))
                frozen = base
            evidence.verify(store, files, frozen)

    @router.post("/{rid}/decision")
    def decision(pid: int, rid: int, body: service.Decision, request: Request):
        for checked in (False, True):
            with transaction(engine, request, write=True) as (conn, user):
                p = project(conn, user, pid, lock=True)
                if p.project_role != "TEACHER":
                    raise HTTPException(403, "TEACHER_REQUIRED")
                cmd = Command.of(request, user.id, f"acceptance/{pid}", [rid, body.model_dump()])
                if result := cmd.replay(conn):
                    return result
                row = service.load(conn, pid, rid)
                if (p.stage != "QA_ACCEPTANCE" or row.decision or row.stage_version != p.stage_version
                        or p.stage_version != body.stage_version):
                    raise HTTPException(409, "STAGE_CHANGED")
                base = json.loads(row.baseline)
                service.validate(body, base)
                current, files = evidence.freeze(conn, pid)
                integration = base.pop("integration")
                if current != base:
                    raise HTTPException(409, "TASK_STATE")
                if checked or body.decision == "RETURN_FOR_REWORK":
                    return cmd.save(conn, service.decide(conn, row, user.id, body))
            raw = original(store, row) if integration else None
            paths = evidence.verify(store, files, base, raw)
            if integration and paths != integration["paths"]:
                raise HTTPException(409, "EVIDENCE_MISMATCH")

    return router
