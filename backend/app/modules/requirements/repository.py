"""仅查询需求分析与修订运行，所有查询按项目隔离。"""
from sqlalchemy import RowMapping, text

RUN_SCOPE = """
    FROM agent_runs WHERE project_id=:pid AND role_code='req_analyst'
    AND action IN ('GENERATE_SRS','REVISE_SRS') AND mode IN ('SAMPLE','REAL')
"""
SELECT_RUN = "SELECT id AS run_id,mode,status,input_revision,context_run_id,result " + RUN_SCOPE


def latest(conn, pid) -> RowMapping | None:
    return conn.execute(text(SELECT_RUN + " ORDER BY input_revision DESC LIMIT 1"),
                        {"pid": pid}).mappings().first()


def by_id(conn, pid, run_id) -> RowMapping | None:
    return conn.execute(text(SELECT_RUN + " AND id=:rid"),
                        {"pid": pid, "rid": run_id}).mappings().first()


def exists(conn, pid, run_id) -> bool:
    return conn.scalar(text("SELECT id " + RUN_SCOPE + " AND id=:rid"),
                       {"pid": pid, "rid": run_id}) is not None
