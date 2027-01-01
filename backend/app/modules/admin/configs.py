"""按角色串行发布。历史版本不可更新，恢复也追加新版本。"""
from fastapi import HTTPException, Request
from sqlalchemy import Connection, text

from app.agents.versions import VERSIONS
from app.common.clock import now
from app.common.commands import condition
from app.modules.admin import records
from app.modules.admin.schemas import Publish

MODEL = "deepseek-flash"


def validate(role: str) -> None:
    if role not in VERSIONS:
        raise HTTPException(404, "NOT_FOUND")


def version(conn: Connection, role: str, number: int) -> dict:
    data = dict(conn.execute(text("""
        SELECT * FROM agent_config_versions WHERE role_code=:role AND version=:v
    """), {"role": role, "v": number}).mappings().one())
    data["published_at"] = data["published_at"].isoformat()+"Z"
    data["resource_etag"] = f'"agent-{role}-{number}"'
    data["allowed"] = {"instruction_versions": [VERSIONS[role]], "model_ids": [MODEL],
                       "max_input_tokens": [1, 16000], "max_output_tokens": [1, 2048],
                       "timeout_ms": [1, 40000]}
    return data


def head(conn: Connection, role: str, lock: bool = False) -> dict:
    validate(role)
    number = conn.scalar(text("SELECT version FROM agent_config_heads WHERE role_code=:role" +
                              (" FOR UPDATE" if lock else "")), {"role": role})
    return version(conn, role, number)


def publish(conn: Connection, request: Request, role: str, body: Publish) -> dict:
    current = head(conn, role, True)
    request.state.before = current["version"]
    if old := records.replay(conn, request, body.model_dump()):
        return version(conn, role, old.version)
    condition(request, current["resource_etag"])
    if body.instruction_version != VERSIONS[role] or body.model_id != MODEL:
        raise HTTPException(422, "INVALID_INPUT")
    number = current["version"]+1
    args = {**body.model_dump(exclude={"reason"}), "role": role, "v": number,
            "u": request.state.actor, "at": now()}
    conn.execute(text("""
        INSERT INTO agent_config_versions VALUES (:role,:v,:instruction_version,:model_id,
            :max_input_tokens,:max_output_tokens,:timeout_ms,:u,:at)
    """), args)
    conn.execute(text("UPDATE agent_config_heads SET version=:v WHERE role_code=:role"), args)
    records.succeeded(conn, request, role, number)
    return version(conn, role, number)
