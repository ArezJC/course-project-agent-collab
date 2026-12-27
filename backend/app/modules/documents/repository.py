from fastapi import HTTPException
from sqlalchemy import text


def documents(conn, pid, doc_id=None):
    sql = """
        SELECT d.id,d.kind,COALESCE(d.plan_version,d.version) AS version,v.title FROM documents d
        JOIN requirement_versions v ON v.project_id=d.project_id AND v.version=d.version
        WHERE d.project_id=:pid AND d.kind IN ('SRS','ARCHITECTURE','WBS')
    """
    if doc_id is None:
        return conn.execute(text(sql + " ORDER BY d.version DESC"), {"pid": pid}).mappings().all()
    row = conn.execute(text("""
        SELECT d.id,d.kind,COALESCE(d.plan_version,d.version) AS version,d.markdown,v.title FROM documents d
        JOIN requirement_versions v ON v.project_id=d.project_id AND v.version=d.version
        WHERE d.project_id=:pid AND d.id=:did AND d.kind IN ('SRS','ARCHITECTURE','WBS')
    """), {"pid": pid, "did": doc_id}).mappings().first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return row
