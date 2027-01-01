"""只接受当前绑定的签名推送。仅保存活动索引，绝不据此创建交付或归因提交作者。"""
import asyncio
import hashlib
import hmac
import json
import re
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import Connection, Engine, text

from app.common.clock import now
from app.integrations.github import SHA, RemoteError, valid_branch
from app.modules.projects.repository import leader_project, members
from app.modules.snapshots import bindings
from app.modules.snapshots.hooks import Hook


def summary(conn: Connection, pid: int, version: int) -> dict:
    row = conn.execute(text("""
        SELECT COUNT(*) AS total,COUNT(member_id) AS verified FROM repository_pushes
        WHERE project_id=:p AND binding_version=:v
    """), {"p": pid, "v": version}).one()
    return {"verified": row.verified, "unknown": row.total - row.verified}


def record(engine: Engine, access: bindings.Access, hook: Hook, delivery: str,
           raw: bytes) -> None:
    try:
        data = json.loads(raw.decode())
        repo = data["repository"]
        sender = data["sender"]["id"]
        ref, sha = data["ref"], data["after"]
        if (type(sender) is not int or not 0 < sender < 2**63 or type(repo["id"]) is not int
                or repo["id"] != hook.repository_id or repo["full_name"] != access.source.repository
                or not ref.startswith("refs/heads/") or not valid_branch(ref[11:])
                or not SHA.fullmatch(sha)):
            raise ValueError
        if access.platform == "GITEE" and data["delivery"] != delivery:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise HTTPException(422, "INVALID_INPUT") from None
    uid = hook.api.member(sender) if hook.api else hook.verified.get(sender)
    with engine.begin() as conn:
        user = conn.execute(text("""
            SELECT id,role FROM users WHERE id=:u AND active=1 AND demo=1 FOR SHARE
        """), {"u": access.actor}).mappings().first()
        if not user:
            raise HTTPException(403, "REPOSITORY_DENIED")
        p = leader_project(conn, user, hook.project, lock=True)
        row = bindings.current(conn, p.id)
        if (not row or row.revoked or row.version != hook.version or p.stage == "ARCHIVED"):
            raise HTTPException(409, "BINDING_CHANGED")
        access.check(p.id, row.actor_id, row.repository, row.platform)
        args = {"p": p.id, "v": row.version, "delivery": delivery,
                "digest": hashlib.sha256(raw).digest(), "ref": ref[11:], "sha": sha,
                "sender": sender, "user": uid if uid in {m["id"] for m in members(conn, p)} else None,
                "t": now()}
        prior = conn.execute(text("""
            SELECT digest FROM repository_pushes WHERE project_id=:p AND binding_version=:v
            AND (delivery=:delivery OR digest=:digest) FOR UPDATE
        """), args).all()
        if prior:
            if any(r.digest != args["digest"] for r in prior):
                raise HTTPException(409, "IDEMPOTENCY_MISMATCH")
            return
        conn.execute(text("""
            INSERT INTO repository_pushes
            (project_id,binding_version,delivery,digest,branch,sha,sender,member_id,received_at)
            VALUES (:p,:v,:delivery,:digest,:ref,:sha,:sender,:user,:t)
        """), args)


def create_router(engine: Engine, access: bindings.Access, hook: Hook) -> APIRouter:
    """GitHub 原生推送或 Gitee 可信网关规范化后的签名 JSON。每版独立配置。"""
    if hook.api and hook.api.repository != access.source.repository:
        raise ValueError("平台仓库不匹配")
    if (hook.platform, hook.project) != (access.platform, access.project):
        raise ValueError("回调范围不符")
    router = APIRouter()
    start, count = monotonic(), 0

    @router.post("/repository/hooks/{version}", status_code=204)
    async def receive(pid: int, version: int, request: Request):
        nonlocal start, count
        if (pid, version) != (hook.project, hook.version):
            raise HTTPException(404, "NOT_FOUND")
        if monotonic() - start >= 60:
            start, count = monotonic(), 0
        count += 1
        if count > 120:
            raise HTTPException(429, "RATE_LIMITED")
        prefix = "x-github" if access.platform == "GITHUB" else "x-cpac"
        headers = request.headers
        if len(headers.getlist("content-type")) != 1 or headers["content-type"].split(";")[0].strip() != "application/json":
            raise HTTPException(400, "INVALID_INPUT")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > 1024 * 1024:
                raise HTTPException(413, "INPUT_LIMIT")
            raw.extend(chunk)
        if hook.native_secret and hook.api:
            if (headers.getlist("x-gitee-event") != ["Push Hook"]
                    or len(headers.getlist("x-gitee-timestamp")) != 1
                    or len(headers.getlist("x-gitee-token")) != 1):
                raise HTTPException(400, "INVALID_INPUT")
            try:
                delivery, raw = await asyncio.to_thread(
                    hook.api.push, bytes(raw), headers["x-gitee-timestamp"],
                    headers["x-gitee-token"], hook.native_secret)
            except RemoteError:
                raise HTTPException(403, "REPOSITORY_DENIED") from None
        else:
            if headers.getlist(prefix + "-event") != ["push"] or len(headers.getlist(prefix + "-delivery")) != 1:
                raise HTTPException(400, "INVALID_INPUT")
            try:
                delivery = str(UUID(headers[prefix + "-delivery"]))
            except ValueError:
                raise HTTPException(400, "INVALID_INPUT") from None
            signature = headers.getlist("x-hub-signature-256")
            expected = "sha256=" + hmac.digest(hook.secret, raw, "sha256").hex()
            if (len(signature) != 1 or not re.fullmatch("sha256=[a-f0-9]{64}", signature[0])
                    or not hmac.compare_digest(signature[0], expected)):
                raise HTTPException(403, "REPOSITORY_DENIED")
        await asyncio.to_thread(record, engine, access, hook, delivery, bytes(raw))

    return router
