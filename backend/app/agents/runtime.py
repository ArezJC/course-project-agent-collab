"""演示库的单进程后台作业。网络调用期间不持有数据库连接。"""
import json
import time
from datetime import timedelta

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import RowMapping, text

from app.agents import requirements as model_srs
from app.common.clock import now
from app.integrations.llm import metering, provider
from app.integrations.llm.metering import ModelStop
from app.modules.gates import service as gates
from app.modules.projects import repository as projects
from app.modules.requirements.schemas import Draft


def enqueue(conn, cfg, project, rid, previous, prior, changes, result) -> None:
    context = {"version": 1, "ask": previous is None}
    if previous and previous.status == "NEEDS_HUMAN":
        dispute = json.loads(previous.result).get("dispute")
        if dispute:
            last = dispute["rounds"][-1]
            context.update(version=last["candidate_version"] + 1,
                           reconsider={"draft": dispute["draft"], "review": last})
    if previous and previous.status == "FAILED":
        context = json.loads(conn.scalar(text("SELECT context FROM model_jobs WHERE run_id=:r"),
                                         {"r": previous.run_id}))
    context["pricing"] = {"version": cfg.price_version, "input": cfg.input_price,
                          "output": cfg.output_price}
    if prior:
        draft = Draft.model_validate(prior["draft"])
        for item in draft.items:
            if item.id in changes:
                item.text = changes[item.id]
        if draft.model_dump() == prior["draft"]:
            raise HTTPException(422, "NO_CHANGE")
        context.update(version=prior["draft_version"] + 1, draft=draft.model_dump(),
                       feedback=prior["feedback"])
        conn.execute(text("""
            UPDATE workflow_gates SET status='SUPERSEDED'
            WHERE project_id=:pid AND id=:gid AND status='PENDING_CONFIRM'
        """), {"pid": project.id, "gid": prior["gate_id"]})
    if not context["ask"]:
        data = model_srs.material(project, result["answers"], context)
        if "draft" in context:
            data["draft"] = context["draft"]
        try:
            # 在接受补答或替换旧草案的事务内预检，超限则整笔回滚。
            provider.payload(cfg, model_srs.CHECK, data)
            if "reconsider" in context:
                provider.payload(cfg, model_srs.WRITE, {**data, **context["reconsider"]})
        except ModelStop as exc:
            raise HTTPException(422, str(exc)) from None
    conn.execute(text("""
        INSERT INTO model_jobs(run_id,project_id,config_version,model,stage_version,context,expires_at)
        VALUES (:rid,:pid,:v,:model,:stage,:context,:expires)
    """), {"rid": rid, "pid": project.id, "v": cfg.version, "model": cfg.model,
           "stage": project.stage_version, "context": json.dumps(context),
           "expires": now() + timedelta(seconds=cfg.deadline)})


def details(conn, rid) -> dict:
    job = conn.execute(text("""
        SELECT model,error_code,config_version,context FROM model_jobs WHERE run_id=:r
    """), {"r": rid}).mappings().one()
    pricing = json.loads(job.context).get("pricing")
    attempts = metering.summary(conn, rid)
    for attempt in attempts:
        attempt["estimated_cny"] = metering.estimate(attempt, pricing)
    return {"model": job.model, "error_code": job.error_code, "config_version": job.config_version,
            "price_version": pricing["version"] if pricing else None, "attempts": attempts}


def fail(conn, rid, code) -> None:
    changed = conn.execute(text("""
        UPDATE agent_runs SET status='FAILED'
        WHERE id=:r AND mode='REAL' AND status IN ('QUEUED','RUNNING')
    """), {"r": rid})
    if changed.rowcount:
        conn.execute(text("UPDATE model_jobs SET error_code=:code WHERE run_id=:r"),
                     {"code": code, "r": rid})
        for a in metering.summary(conn, rid):
            if a["state"] in ("RESERVED", "SENT"):
                metering.settle(conn, rid, a["attempt_no"], None, 0, code,
                                unsent=a["state"] == "RESERVED")


def expire(engine) -> None:
    with engine.begin() as conn:
        ids = conn.scalars(text("""
            SELECT j.run_id FROM model_jobs j JOIN agent_runs r ON r.id=j.run_id
            WHERE j.expires_at<=:now AND r.status IN ('RUNNING','QUEUED')
        """), {"now": now()}).all()
        for rid in ids:
            fail(conn, rid, "DEADLINE_EXCEEDED")


def current(conn, job, cfg) -> RowMapping:
    uid = job.actor_id
    active = conn.scalar(text("""
        SELECT id FROM users WHERE id=:uid AND active=1 AND role='STUDENT' AND demo=1 FOR SHARE
    """), {"uid": uid})
    project = projects.project(conn, {"id": uid, "role": "STUDENT"}, job.project_id, lock=True)
    latest = conn.execute(text("""
        SELECT id,status FROM agent_runs WHERE project_id=:pid AND role_code='req_analyst'
        ORDER BY input_revision DESC LIMIT 1 FOR UPDATE
    """), {"pid": job.project_id}).one()
    if (not active or project.project_role != "LEADER" or project.stage != "REQUIREMENT"
            or project.stage_version != job.stage_version or latest.id != job.run_id
            or latest.status != "RUNNING" or not cfg or cfg.version != job.config_version
            or not cfg.allows(project)):
        raise ModelStop("CONTEXT_CHANGED")
    if now() >= job.expires_at:
        raise ModelStop("DEADLINE_EXCEEDED")
    return project


def process(engine, rid, cfg) -> None:
    with engine.begin() as conn:
        claimed = conn.execute(text("""
            UPDATE agent_runs SET status='RUNNING'
            WHERE id=:r AND status='QUEUED' AND mode='REAL'
        """), {"r": rid})
        if claimed.rowcount != 1:
            return
        job = conn.execute(text("""
            SELECT j.*,r.actor_id,r.result FROM model_jobs j JOIN agent_runs r ON j.run_id=r.id
            WHERE j.run_id=:r
        """), {"r": rid}).mappings().one()
    with engine.begin() as conn:
        project = current(conn, job, cfg)
    number = 0

    def call(role, prompt, data, schema):
        nonlocal number
        number += 1
        if number > cfg.max_calls:
            raise ModelStop("CALL_LIMIT")
        body = provider.payload(cfg, prompt, data)
        with engine.begin() as conn:
            current(conn, job, cfg)
            metering.reserve(conn, rid, project.id, number, role,
                             len(body) + 512 + cfg.max_output, cfg.limits)
            metering.mark_sent(conn, rid, number)
        start = time.monotonic()
        timeout = min(cfg.timeout, (job.expires_at - now()).total_seconds())
        if timeout <= 0:
            reply = provider.Reply(error="NOT_SENT")
        else:
            reply = provider.send(cfg, body, timeout)
        ms = int((time.monotonic() - start) * 1000)
        with engine.begin() as conn:
            over = metering.settle(conn, rid, number, reply.usage, ms, reply.error or "RECEIVED",
                                   unsent=reply.error == "NOT_SENT")
        if over:
            raise ModelStop("USAGE_OVERRUN")
        if reply.error or reply.usage is None:
            raise ModelStop(reply.error or "USAGE_UNKNOWN")
        if ms >= timeout * 1000:
            raise ModelStop("PROVIDER_TIMEOUT")
        return schema.model_validate_json(reply.content)

    context = json.loads(job.context)
    result = json.loads(job.result)
    if context["ask"]:
        questions = call("req_analyst", model_srs.ASK,
                         {"requirement": project.initial_requirement}, model_srs.Questions)
        result["missing_questions"] = questions.questions
        status = "NEEDS_HUMAN"
    else:
        draft, evidence = model_srs.generate(call, project, result["answers"], context)
        if evidence["rounds"][-1]["verdict"] == "AGREE":
            status = "SUCCEEDED"
        else:
            dispute = {"before": evidence["before"], "draft": draft, "rounds": evidence["rounds"]}
            material = json.dumps(dispute, ensure_ascii=False)
            if provider.SENSITIVE.search(material) or cfg.secret in material:
                raise ModelStop("INVALID_OUTPUT")
            result["dispute"] = dispute
            result["missing_questions"] = [
                f"第 {context['version']} 版复核仍有分歧，请说明取舍理由和需要修订的具体规则。"]
            status = "NEEDS_HUMAN"
    with engine.begin() as conn:
        current(conn, job, cfg)
        if status == "SUCCEEDED":
            gates.store(conn, project, rid, context["version"], draft, evidence)
        conn.execute(text("UPDATE agent_runs SET status=:status,result=:result WHERE id=:rid"),
                     {"rid": rid, "status": status, "result": json.dumps(result)})


def run(engine, rid, cfg) -> None:
    try:
        process(engine, rid, cfg)
        return
    except ModelStop as exc:
        code = str(exc)
    except HTTPException:
        code = "CONTEXT_CHANGED"
    except ValidationError:
        code = "INVALID_OUTPUT"
    except Exception:
        code = "MODEL_UNAVAILABLE"
    with engine.begin() as conn:
        fail(conn, rid, code)
