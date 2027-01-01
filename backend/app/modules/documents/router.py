"""在项目授权范围内查看、下载文档。"""
from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import Engine

from app.integrations.rustfs import Storage, StorageError
from app.modules.auth import service as auth
from app.modules.documents import repository, word
from app.modules.projects import repository as projects


def create_router(engine: Engine, storage: Storage | None) -> APIRouter:
    router = APIRouter()

    def read_documents(request, project_id, document_id=None):
        with auth.transaction(engine, request) as (conn, user):
            projects.project(conn, user, project_id)
            result = repository.documents(conn, project_id, document_id)

            def public(doc):
                return {**doc, "word_available": bool(storage and doc.kind in word.KINDS),
                        "created_at": doc.created_at.isoformat() + "Z",
                        "is_current": bool(doc.is_current)}

            return public(result) if document_id is not None else [public(d) for d in result]

    @router.get("/api/projects/{project_id}/documents")
    def documents(project_id: int, request: Request):
        return read_documents(request, project_id)

    @router.get("/api/projects/{project_id}/documents/{document_id}")
    def document(project_id: int, document_id: int, request: Request):
        return read_documents(request, project_id, document_id)

    @router.get("/api/projects/{project_id}/documents/{document_id}/download")
    def download(project_id: int, document_id: int, request: Request,
                 format: str = Query("md", pattern="^(md|docx)$")):
        doc = read_documents(request, project_id, document_id)
        if format == "docx" and (not storage or doc["kind"] not in word.KINDS):
            raise HTTPException(422, "INVALID_INPUT")
        data = word.render(doc["markdown"]) if format == "docx" else doc["markdown"].encode()
        if storage:
            try:
                if format == "docx":
                    data = storage.export(project_id, document_id, doc["version"], data, format)
                else:
                    data = storage.markdown(project_id, document_id, doc["version"], data)
            except StorageError:
                raise HTTPException(503, "UNAVAILABLE") from None
            if read_documents(request, project_id, document_id)["markdown"] != doc["markdown"]:
                raise HTTPException(409, "EVIDENCE_MISMATCH")
        return Response(data, media_type=word.MIME if format == "docx" else "text/markdown", headers={
            "Content-Disposition": f'attachment; filename="{doc["kind"]}-{document_id}-v{doc["version"]}.{format}"',
            "X-Content-Type-Options": "nosniff",
        })

    return router
