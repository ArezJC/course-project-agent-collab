"""仅显式启用的演示项目提供仓库管理与验证快照。"""
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from sqlalchemy import Engine, text

from app.integrations.rustfs import EvidenceMismatch, StorageError
from app.modules.auth.service import transaction
from app.modules.projects.repository import leader_project, project
from app.modules.snapshots import bindings, jobs, pushes
from app.modules.snapshots.bindings import Access, Bind, Target


def create_router(engine: Engine, access: Access) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{pid}")

    if access.hook:
        router.include_router(pushes.create_router(engine, access, access.hook))

    @router.get("/repository")
    def view(pid: int, request: Request, response: Response):
        with transaction(engine, request) as (conn, user):
            p = project(conn, user, pid)
            row = bindings.current(conn, pid)
            if row and not row.revoked:
                response.headers["ETag"] = bindings.etag(row)
            target = (access.source.repository if (pid, user.id) == (access.project, access.actor)
                      and p.project_role == "LEADER" and p.stage != "ARCHIVED" else None)
            return {"target": target, "target_platform": access.platform, "binding": None if not row or row.revoked else {
                "repository": row.repository, "version": row.version, "platform": row.platform,
                "pushes": pushes.summary(conn, pid, row.version),
                "read_only": True, "default_branch": row.default_branch,
                "resource_etag": bindings.etag(row)}, "jobs": jobs.listing(conn, pid)}

    @router.post("/repository/authorizations")
    def authorize(pid: int, request: Request, body: Target):
        with transaction(engine, request, write=True) as (conn, user):
            bindings.editable(conn, user, pid)
            access.check(pid, user.id, body.repository, body.platform)
            return {"authorization_id": bindings.authorize(conn, pid, user.id, body)}

    @router.put("/repository", status_code=204)
    def bind(pid: int, request: Request, body: Bind):
        with transaction(engine, request, write=True) as (conn, user):
            bindings.editable(conn, user, pid)
            access.check(pid, user.id, body.repository, body.platform)
            bindings.precondition(request, bindings.current(conn, pid))
            bindings.check_grant(conn, pid, user.id, body)
        branch, _ = access.refs()
        with transaction(engine, request, write=True) as (conn, user):
            bindings.editable(conn, user, pid)
            access.check(pid, user.id, body.repository, body.platform)
            bindings.precondition(request, bindings.current(conn, pid))
            bindings.check_grant(conn, pid, user.id, body)
            bindings.change(conn, pid, user.id, body.repository, branch, platform=body.platform, revoke=False)

    @router.delete("/repository", status_code=204)
    def revoke(pid: int, request: Request):
        with transaction(engine, request, write=True) as (conn, user):
            bindings.editable(conn, user, pid)
            row = bindings.current(conn, pid)
            if not row or row.revoked:
                raise HTTPException(404, "NOT_FOUND")
            bindings.precondition(request, row)
            bindings.change(conn, pid, user.id, row.repository, row.default_branch, platform=row.platform, revoke=True)

    @router.get("/repository/refs")
    def refs(pid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            leader_project(conn, user, pid)
            version = jobs.active(conn, pid, user.id, access).version
        default, heads = access.refs()
        with transaction(engine, request) as (conn, user):
            leader_project(conn, user, pid)
            if jobs.active(conn, pid, user.id, access).version != version:
                raise HTTPException(409, "BINDING_CHANGED")
        return {"version": version, "default_branch": default, "heads": heads}

    @router.post("/repository/captures", status_code=202)
    def capture(pid: int, body: jobs.Capture, request: Request, background: BackgroundTasks):
        with transaction(engine, request, write=True) as (conn, user):
            p = bindings.editable(conn, user, pid)
            jid, start = jobs.enqueue(conn, p, user.id, access, body,
                                      request.headers.get("idempotency-key"))
        if start:
            background.add_task(jobs.process, engine, access, jid)
        return {"job_id": jid}

    @router.get("/capture-jobs/{jid}")
    def job(pid: int, jid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            row = conn.execute(text(jobs.SELECT + " AND j.id=:j"),
                               {"p": pid, "j": jid}).mappings().first()
            if not row:
                raise HTTPException(404, "NOT_FOUND")
            return dict(row)

    @router.get("/snapshots/{jid}/download")
    def download(pid: int, jid: int, request: Request):
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
            row = conn.execute(text("""
                SELECT * FROM verification_snapshots WHERE project_id=:p AND job_id=:j
            """), {"p": pid, "j": jid}).mappings().first()
            if not row:
                raise HTTPException(404, "NOT_FOUND")
        try:
            raw = access.storage.read(pid, row.object_key, row.size_bytes, row.sha256)
        except EvidenceMismatch:
            raise HTTPException(409, "EVIDENCE_MISMATCH") from None
        except StorageError:
            raise HTTPException(503, "UNAVAILABLE") from None
        with transaction(engine, request) as (conn, user):
            project(conn, user, pid)
        return Response(raw, media_type="application/zip", headers={
            "Content-Disposition": f'attachment; filename="snapshot-{jid}.zip"',
            "X-Content-Type-Options": "nosniff"})

    return router
