"""只读平台统计，不读取项目正文和原始日志。"""
from datetime import datetime

from sqlalchemy import Connection, text

from app.common.clock import now
from app.modules.admin.records import page
from app.modules.progress.inspections import iso
from app.modules.progress.router import window

AUDIT = "id,occurred_at,request_id,actor_id,action,target_type,target_id,result,reason_code,before_version,after_version"
FAULT = "id,occurred_at,request_id,component,level,error_code"


def events(conn: Connection, audit: bool, start: datetime | None, end: datetime | None,
           cursor: int | None, limit: int, **filters) -> dict:
    lo, hi = window(start, end)
    fields, table = (AUDIT, "admin_audit_events") if audit else (FAULT, "system_faults")
    sql = f"SELECT {fields} FROM {table} WHERE occurred_at>=:lo AND occurred_at<:hi"
    for key, value in filters.items():
        if value is not None and key in fields.split(","):
            sql += f" AND {key}=:{key}"
    rows = conn.execute(text(sql + " AND (:c IS NULL OR id<:c) ORDER BY id DESC LIMIT :n"),
                        {**filters, "lo": lo, "hi": hi, "c": cursor, "n": limit+1}).mappings()
    return page(rows, limit)


def health(conn: Connection, heartbeat: datetime | None, start: datetime | None, end: datetime | None) -> dict:
    lo, hi = window(start, end)
    sampled = now()
    row = conn.execute(text("""
        SELECT COUNT(IF(r.status='QUEUED',1,NULL)) AS queued,
               COUNT(IF(r.status='RUNNING',1,NULL)) AS running,
               COUNT(IF(r.status='FAILED' AND r.created_at>=:lo AND r.created_at<:hi,1,NULL)) AS failed,
               COUNT(IF(r.status='FAILED' AND r.created_at>=:lo AND r.created_at<:hi
                    AND j.error_code IN ('PROVIDER_TIMEOUT','TIMEOUT','DEADLINE_EXCEEDED'),1,NULL)) AS timed_out
        FROM agent_runs r LEFT JOIN model_jobs j ON j.run_id=r.id
    """), {"lo": lo, "hi": hi}).mappings().one()
    worker = "UNKNOWN" if heartbeat is None else (
        "HEALTHY" if 0 <= (sampled-heartbeat).total_seconds() <= 15 else "STALE")
    return {"sampled_at": iso(sampled), "heartbeat_at": iso(heartbeat), "worker": worker,
            "service": "HEALTHY" if worker == "HEALTHY" else worker,
            "from": iso(lo), "to": iso(hi), **row}
