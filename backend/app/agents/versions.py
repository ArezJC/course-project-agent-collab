"""部署许可与各次运行的配置快照。"""
import json
from dataclasses import replace

from fastapi import HTTPException
from sqlalchemy import Connection, text

from app.integrations.llm.metering import ModelStop
from app.integrations.llm.provider import Provider

VERSIONS = {
    "req_analyst": "srs-v1",
    "arch_planner": "plan-v1",
    "dev_assistant": "assistance-v2",
    "quality_reviewer": "review-v2",
    "progress_supervisor": "progress-v1",
}


def freeze(*roles: str) -> str:
    """仅保存当次参与者，避免回放时引用当前部署。"""
    return json.dumps({role: VERSIONS[role] for role in roles})


def pin(conn: Connection, rid: int, retry: int | None = None) -> None:
    """在受理事务内记录发起人授权代次和全部参与者的版本。"""
    row = conn.execute(text("""
        SELECT actor_id,role_versions FROM agent_runs WHERE id=:r
    """), {"r": rid}).one()
    roles = tuple(sorted(json.loads(row.role_versions)))
    auth = conn.scalar(text("SELECT auth_version FROM users WHERE id=:u AND active FOR SHARE"),
                       {"u": row.actor_id})
    if retry:
        versions = conn.execute(text("""
            SELECT role_code,version FROM run_agent_configs WHERE run_id=:r
            ORDER BY role_code
        """), {"r": retry}).all()
    else:
        versions = conn.execute(text("""
            SELECT role_code,version FROM agent_config_heads WHERE role_code IN :roles
            ORDER BY role_code FOR SHARE
        """), {"roles": roles}).all()
    if not auth or tuple(item.role_code for item in versions) != roles:
        raise HTTPException(409, "CONTEXT_CHANGED")
    conn.execute(text("UPDATE agent_runs SET actor_auth_version=:auth WHERE id=:r"),
                 {"auth": auth, "r": rid})
    conn.execute(text("INSERT INTO run_agent_configs VALUES (:r,:role,:v)"),
                 [{"r": rid, "role": role, "v": v} for role, v in versions])


def pinned(conn: Connection, rid: int) -> dict:
    return {row.role_code: row.version for row in conn.execute(text("""
        SELECT role_code,version FROM run_agent_configs WHERE run_id=:r
    """), {"r": rid})}


def parameters(conn: Connection, rid: int, role: str, cfg: Provider) -> Provider:
    """部署许可和历史配置取交集，模型或说明不可用时停止。"""
    row = conn.execute(text("""
        SELECT v.* FROM run_agent_configs c JOIN agent_config_versions v USING(role_code,version)
        WHERE c.run_id=:r AND c.role_code=:role
    """), {"r": rid, "role": role}).mappings().first()
    if not row or row.model_id != cfg.model or row.instruction_version != VERSIONS.get(role):
        raise ModelStop("MODEL_SCOPE")
    return replace(cfg, max_input=min(cfg.max_input, row.max_input_tokens),
                   max_output=min(cfg.max_output, row.max_output_tokens),
                   timeout=min(cfg.timeout, row.timeout_ms / 1000))
