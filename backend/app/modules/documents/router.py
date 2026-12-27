"""在项目授权范围内查看、下载文档。"""
from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import Engine

from app.modules.auth import service as auth
from app.modules.documents import repository
from app.modules.projects import repository as projects


def create_router(engine: Engine) -> APIRouter:
    router = APIRouter()

    def read_documents(request, project_id, document_id=None):
        with auth.transaction(engine, request) as (conn, user):
            projects.project(conn, user, project_id)
            return repository.documents(conn, project_id, document_id)

    @router.get("/api/projects/{project_id}/documents")
    def documents(project_id: int, request: Request):
        return read_documents(request, project_id)

    @router.get("/api/projects/{project_id}/documents/{document_id}")
    def document(project_id: int, document_id: int, request: Request):
        return read_documents(request, project_id, document_id)

    @router.get("/api/projects/{project_id}/documents/{document_id}/download")
    def download(project_id: int, document_id: int, request: Request,
                 format: str = Query("md", pattern="^md$")):
        doc = read_documents(request, project_id, document_id)
        return Response(doc.markdown, media_type="text/markdown", headers={
            "Content-Disposition": f'attachment; filename="{doc.kind}-v{doc.version}.md"',
            "X-Content-Type-Options": "nosniff",
        })

    return router
