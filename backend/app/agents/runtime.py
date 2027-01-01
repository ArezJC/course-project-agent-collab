"""演示库的单进程后台作业。网络调用期间不持有数据库连接。"""
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import timedelta
from threading import BoundedSemaphore

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import Connection, Engine, RowMapping, bindparam, text

from app.agents import delivery as model_delivery
from app.agents import requirements as model_srs
from app.agents import planning as model_plan
from app.agents import supervision as model_supervision
from app.agents import workflow
from app.agents.versions import freeze, parameters, pinned
from app.common.clock import now
from app.integrations.llm import metering, provider
from app.integrations.llm.metering import ModelStop, fail
from app.modules.delivery import advice
from app.modules.gates import service as gates
from app.modules.planning import repository as plans
from app.modules.progress import supervision
from app.modules.projects import repository as projects
from app.modules.requirements.schemas import SCHEMA, Draft


def enqueue(conn, cfg, project, rid, previous, prior, changes, result) -> None:
    context = {"version": 1, "ask": previous is None}
    if origin := projects.origin(conn, project.id):
        context["course"] = origin
    if previous and previous.status == "NEEDS_HUMAN":
        dispute = json.loads(previous.result).get("dispute")
        if dispute:
            last = dispute["rounds"][-1]
            context.update(version=last["candidate_version"] + 1,
                           reconsider={"draft": dispute["draft"], "review": last})
    if previous and previous.status == "FAILED":
        context = json.loads(conn.scalar(text("SELECT context FROM model_jobs WHERE run_id=:r"),
                                         {"r": previous.run_id}))
    # 用户明确重试会创建全新运行，不能继承旧节点和尝试。
    if not 1 <= cfg.review_batch_size <= len(SCHEMA) or cfg.review_parallelism not in (1, 2):
        raise HTTPException(409, "MODEL_SCOPE")
    context["flow"] = {
        "epoch": 0, "steps": {}, "pending": {}, "attempts": {}, "next": "start",
        "scope": scope(conn, project.id, rid), "round": 0,
        "batches": len(range(0, len(SCHEMA) + len(context.get("course", {}).get("criteria", [])),
                             cfg.review_batch_size)),
    }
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
            provider.payload(parameters(conn, rid, "arch_planner", cfg), model_srs.CHECK, data)
            if "reconsider" in context:
                provider.payload(parameters(conn, rid, "req_analyst", cfg), model_srs.WRITE,
                                 {**data, **context["reconsider"]})
        except ModelStop as exc:
            raise HTTPException(422, str(exc)) from None
    store_job(conn, cfg, project, rid, context)


def enqueue_plan(conn, cfg, project, rid, context) -> None:
    """受理与首次冻结输入在同一项目事务，外联由提交后的工作线程执行。"""
    context["flow"] = {
        "epoch": 0, "steps": {}, "pending": {}, "attempts": {}, "next": "start",
        "scope": scope(conn, project.id, rid), "round": 0,
        "batches": len(range(0, len(context["source"]["criteria"]), 8)),
    }
    context["pricing"] = {"version": cfg.price_version, "input": cfg.input_price,
                          "output": cfg.output_price}
    try:
        provider.payload(parameters(conn, rid, "arch_planner", cfg), model_plan.WRITE, {"srs": context["source"], "team": context["team"],
                                                 "edit": context["edit"], "feedback": context["feedback"]})
    except ModelStop as exc:
        raise HTTPException(422, str(exc)) from None
    store_job(conn, cfg, project, rid, context)


def enqueue_advice(conn, cfg, project, rid, context) -> None:
    """为建议类子图冻结角色、依据和计费版本。"""
    context["flow"] = {
        "epoch": 0, "steps": {}, "pending": {}, "attempts": {}, "next": "start",
        "scope": scope(conn, project.id, rid), "round": 0, "batches": 0,
    }
    context["pricing"] = {"version": cfg.price_version, "input": cfg.input_price,
                          "output": cfg.output_price}
    store_job(conn, cfg, project, rid, context)


def store_job(conn, cfg, project, rid, context) -> None:
    context["flow"]["basis"] = basis(context)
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
    context = json.loads(job.context)
    pricing = context.get("pricing")
    flow = context.get("flow")
    attempts = metering.summary(conn, rid)
    for attempt in attempts:
        if flow:
            attempt["node_key"] = flow["attempts"].get(str(attempt["attempt_no"]))
        attempt["estimated_cny"] = metering.estimate(attempt, pricing)
        if flow and (sample := flow.get("comparison", {}).get(str(attempt["attempt_no"]))):
            attempt["comparison"] = sample
    return {"model": job.model, "error_code": job.error_code, "config_version": job.config_version,
            "price_version": pricing["version"] if pricing else None, "attempts": attempts,
            "progress": progress(flow, failed=bool(job.error_code)) if flow else None}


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
    if job.action in supervision.ROLES:
        actor = conn.execute(text("""
            SELECT id,role FROM users WHERE id=:uid AND active=1 AND demo=1 FOR SHARE
        """), {"uid": uid}).mappings().first()
        if not actor or not cfg or not cfg.supervision_enabled or cfg.version != job.config_version:
            raise ModelStop("CONTEXT_CHANGED")
        project = projects.project(conn, actor, job.project_id, lock=True)
        if not cfg.allows(project) or project.stage_version != job.stage_version:
            raise ModelStop("CONTEXT_CHANGED")
        return project
    active = conn.scalar(text("""
        SELECT id FROM users WHERE id=:uid AND active=1 AND role='STUDENT' AND demo=1 FOR SHARE
    """), {"uid": uid})
    project = projects.project(conn, {"id": uid, "role": "STUDENT"}, job.project_id, lock=True)
    if job.action in advice.ROLES:
        if (not active or not cfg or not cfg.delivery_enabled or not cfg.allows(project)
                or cfg.version != job.config_version or project.stage != "DEVELOPMENT"
                or project.stage_version != job.stage_version or now() >= job.expires_at):
            raise ModelStop("CONTEXT_CHANGED")
        return project
    planning = job.action == "GENERATE_PLAN"
    latest = conn.execute(text("""
        SELECT id,status FROM agent_runs WHERE project_id=:pid AND role_code=:role
        ORDER BY input_revision DESC LIMIT 1 FOR UPDATE
    """), {"pid": job.project_id, "role": job.role_code}).one()
    if (not active or project.project_role != "LEADER" or project.stage != ("DESIGN_PLANNING" if planning else "REQUIREMENT")
            or project.stage_version != job.stage_version or latest.id != job.run_id
            or latest.status != "RUNNING" or not cfg or cfg.version != job.config_version
            or not cfg.requirements_enabled or not cfg.allows(project) or (planning and not cfg.planning_enabled)):
        raise ModelStop("CONTEXT_CHANGED")
    if now() >= job.expires_at:
        raise ModelStop("DEADLINE_EXCEEDED")
    return project


# 既有作业表的 context 保存业务步骤。它不包含运行器对象、供应商凭据或原始响应。
SLOTS = BoundedSemaphore(2)
JOB = """
    SELECT j.*,r.actor_id,r.result,r.status,r.input_revision,r.role_code,r.action FROM model_jobs j
    JOIN agent_runs r ON j.run_id=r.id AND j.project_id=r.project_id
    WHERE j.run_id=:r AND r.mode='REAL' AND (
        (r.role_code='req_analyst' AND r.action IN ('GENERATE_SRS','REVISE_SRS'))
        OR (r.role_code='arch_planner' AND r.action='GENERATE_PLAN')
        OR (r.role_code='quality_reviewer' AND r.action='REVIEW_REPORT')
        OR (r.role_code='quality_reviewer' AND r.action='ASSESS_ACCEPTANCE')
        OR (r.role_code='progress_supervisor' AND r.action IN ('EXPLAIN_RISKS','WEEKLY_BRIEF'))
        OR (r.role_code='dev_assistant' AND r.action='ASSIST'))
"""


def scope(conn: Connection, pid: int, rid: int) -> dict:
    """冻结并复查课程策略、成员资格、角色版本及输入引用。"""
    row = conn.execute(text("""
        SELECT m.version AS membership,e.version AS enrollment,c.policy_version,
               r.input_revision,r.role_versions,r.result,r.action
        FROM agent_runs r JOIN projects p ON p.id=r.project_id
        JOIN courses c ON c.id=p.course_id
        JOIN users u ON u.id=r.actor_id
        LEFT JOIN project_members m ON m.project_id=p.id AND m.user_id=r.actor_id
        LEFT JOIN course_enrollments e ON e.course_id=c.id AND e.user_id=r.actor_id
        WHERE p.id=:p AND r.id=:r AND u.active AND r.actor_auth_version=u.auth_version
            AND ((e.active AND m.active AND u.role='STUDENT')
            OR (u.role='TEACHER' AND c.teacher_id=u.id AND r.action IN
                ('ASSESS_ACCEPTANCE','EXPLAIN_RISKS','WEEKLY_BRIEF'))) FOR SHARE
    """), {"p": pid, "r": rid}).mappings().first()
    roles = (advice.ROLES[row.action],) if row and row.action in advice.ROLES else ("req_analyst", "arch_planner")
    if row and row.action in supervision.ROLES:
        roles = (supervision.ROLES[row.action],)
        if row.action == "EXPLAIN_RISKS" and "arch_planner" in json.loads(row.role_versions):
            roles += ("arch_planner",)
    if not row or not row.role_versions or json.loads(row.role_versions) != json.loads(freeze(*roles)):
        raise ModelStop("CONTEXT_CHANGED")
    return {"configs": pinned(conn, rid), "member": row.membership, "enrollment": row.enrollment, "policy": None if row.action == "REVIEW_REPORT" else row.policy_version,
            "revision": row.input_revision, "roles": json.loads(row.role_versions),
            "input": workflow.fingerprint(json.loads(row.result))}


def basis(context: dict) -> str:
    """执行记录以外的受理材料在整次运行中保持不变。"""
    return workflow.fingerprint({k: v for k, v in context.items() if k != "flow"})


def progress(flow: dict, *, failed: bool = False) -> dict:
    """公开节点索引，不返回中间稿和输入正文。"""
    public = ("node", "role", "round", "batch", "attempt", "elapsed_ms", "input")
    done = [{k: item[k] for k in public} for item in flow["steps"].values()]
    number = flow["round"]
    batches = flow["batches"] if number else 0
    covered = {v["batch"] for v in done if v["node"] == "check" and v["round"] == number}
    return {"next": "failed" if failed else flow["next"], "revision": flow["scope"]["revision"],
            "round": number, "batches": batches, "checked": len(covered),
            "completed": sorted(done, key=lambda item: item["attempt"]),
            "pending": [] if failed else sorted(flow["pending"])}


def save(conn: Connection, rid: int, context: dict, seconds: int) -> None:
    context["flow"]["lease"] = (now()+timedelta(seconds=seconds)).isoformat()
    conn.execute(text("UPDATE model_jobs SET context=:data WHERE run_id=:r"),
                 {"r": rid, "data": json.dumps(context)})


def claim(engine: Engine, rid: int, *, resume: bool) -> tuple[RowMapping, int] | None:
    """只有排队或失去租约的运行可以领取。无法证明安全的发送状态终止续跑。"""
    with engine.begin() as conn:
        job = conn.execute(text(JOB+" FOR UPDATE"), {"r": rid}).mappings().first()
        if not job or job.status not in ("QUEUED", "RUNNING"):
            return None
        context = json.loads(job.context)
        flow = context.get("flow")
        if job.status == "RUNNING" and (not resume or not flow or flow["lease"] > now().isoformat()):
            return None
        if now() >= job.expires_at:
            fail(conn, rid, "DEADLINE_EXCEEDED")
            return None
        if not flow:
            fail(conn, rid, "CONTEXT_CHANGED")
            return None
        attempts = metering.summary(conn, rid)
        settled = {a["attempt_no"]: a["role_code"] for a in attempts if a["state"] == "SETTLED"}
        done = {v["attempt"]: v["role"] for v in flow["steps"].values()}
        for a in attempts:
            if a["state"] in ("SENT", "UNKNOWN"):
                fail(conn, rid, "CONNECTION_UNKNOWN")
                return None
            if a["state"] == "RESERVED":
                metering.settle(conn, rid, a["attempt_no"], None, 0, "NOT_SENT", unsent=True)
        if (settled != done or len(done) != len(flow["steps"])
                or any(flow["attempts"].get(str(v["attempt"])) != key
                       for key, v in flow["steps"].items())):
            fail(conn, rid, "INCOMPLETE_OUTPUT")
            return None
        flow["pending"] = {}
        flow["epoch"] += 1
        conn.execute(text("UPDATE agent_runs SET status='RUNNING' WHERE id=:r"), {"r": rid})
        save(conn, rid, context, 15)
        return job, flow["epoch"]


@dataclass(frozen=True)
class Worker:
    engine: Engine
    job: RowMapping
    epoch: int
    cfg: provider.Provider

    def locked(self, conn: Connection) -> tuple[RowMapping, dict]:
        """调用前、节点落库前和发布前都要持项目锁复验，旧领取者无权写结果。"""
        project = current(conn, self.job, self.cfg)
        live = conn.execute(text(JOB+" FOR UPDATE"), {"r": self.job.run_id}).mappings().one()
        context = json.loads(live.context)
        flow = context["flow"]
        if (live.status != "RUNNING" or live.action != self.job.action
                or flow["epoch"] != self.epoch or flow["lease"] <= now().isoformat()
                or live.expires_at <= now() or live.config_version != self.cfg.version
                or live.model != self.cfg.model or live.actor_id != self.job.actor_id
                or live.stage_version != project.stage_version or flow["basis"] != basis(context)
                or flow["scope"] != scope(conn, project.id, live.run_id)):
            raise ModelStop("CONTEXT_CHANGED")
        if self.job.action in supervision.ROLES:
            fresh, _ = supervision.snapshot(conn, project, context["request"])
            expected = supervision.roles(live.action, fresh["material"])
            if fresh != context["frozen"] or flow["scope"]["roles"] != json.loads(freeze(*expected)):
                raise ModelStop("CONTEXT_CHANGED")
        elif self.job.action in advice.ROLES:
            fresh, _ = advice.snapshot(conn, project, live.actor_id, context["frozen"]["request"])
            if fresh != context["frozen"] or json.loads(live.result) != fresh["request"]:
                raise ModelStop("CONTEXT_CHANGED")
        elif self.job.action == "GENERATE_PLAN":
            if (plans.source(conn, project.id, include_function=True) != context["source"]
                    or plans.team(conn, project) != context["team"]):
                raise ModelStop("CONTEXT_CHANGED")
        elif projects.origin(conn, project.id) != context.get("course"):
            raise ModelStop("CONTEXT_CHANGED")
        return project, context

    def call(self, step: workflow.Step, prompt: str, data: dict, schema, check):
        """按节点和完整输入摘要复用结果。仅确定未发送且显式允许时再试一次。"""
        with self.engine.connect() as conn:
            cfg = parameters(conn, self.job.run_id, step.role, self.cfg)
        body = provider.payload(cfg, prompt, data)
        digest = workflow.fingerprint({"prompt": prompt, "data": data, "version": self.cfg.version})
        rid = self.job.run_id
        for retry in range(2):
            with self.engine.begin() as conn:
                project, context = self.locked(conn)
                flow = context["flow"]
                previous = flow["steps"].get(step.key)
                if previous:
                    if (previous["input"] != digest or previous["role"] != step.role
                            or workflow.fingerprint(previous["output"]) != previous["output_hash"]):
                        raise ModelStop("CONTEXT_CHANGED")
                    output = schema.model_validate(previous["output"])
                    if check:
                        check(output)
                    return output
                number = 1 + conn.scalar(text("""
                    SELECT COALESCE(MAX(attempt_no),0) FROM model_attempts WHERE run_id=:r
                """), {"r": rid})
                if number > self.cfg.max_calls:
                    raise ModelStop("CALL_LIMIT")
                metering.reserve(conn, rid, project.id, number, step.role,
                                 len(body)+512+cfg.max_output, self.cfg.limits)
                metering.mark_sent(conn, rid, number)
                flow["attempts"][str(number)] = step.key
                if (self.job.action == "REVISE_SRS" and step.name == "check"
                        and self.cfg.planning_enabled and self.cfg.supervision_enabled):
                    # 对比真实发送的同一批材料。恢复仍使用含配置版本的独立摘要。
                    flow.setdefault("comparison", {})[str(number)] = {
                        "payload_sha256": hashlib.sha256(body).hexdigest(),
                        "workers": self.cfg.review_parallelism,
                        "batch_size": self.cfg.review_batch_size,
                    }
                if step.name == "check":
                    flow["round"] = step.round
                flow["pending"][step.key] = number
                flow["next"] = step.name
                save(conn, rid, context, self.cfg.timeout+15)
            start = time.monotonic()
            timeout = min(cfg.timeout, (self.job.expires_at-now()).total_seconds())
            reply = (provider.send(cfg, body, timeout) if timeout > 0
                     else provider.Reply(error="NOT_SENT"))
            ms = int((time.monotonic()-start)*1000)
            # 迟到回包只允许幂等结算。即使权限变化、校验失败也不可丢掉真实用量。
            with self.engine.begin() as conn:
                over = metering.settle(conn, rid, number, reply.usage, ms,
                                       reply.error or "RECEIVED", unsent=reply.error == "NOT_SENT")
            if over:
                raise ModelStop("USAGE_OVERRUN")
            if reply.error == "NOT_SENT" and self.cfg.retry_unsent and not retry:
                continue
            if reply.error or reply.usage is None:
                raise ModelStop(reply.error or "USAGE_UNKNOWN")
            if ms >= timeout*1000:
                raise ModelStop("PROVIDER_TIMEOUT")
            output = schema.model_validate_json(reply.content)
            material = output.model_dump_json()
            if provider.SENSITIVE.search(material) or (self.cfg.secret and self.cfg.secret in material):
                raise ModelStop("INVALID_OUTPUT")
            if check:
                check(output)
            with self.engine.begin() as conn:
                _, context = self.locked(conn)
                flow = context["flow"]
                if flow["pending"].pop(step.key, None) != number:
                    raise ModelStop("ATTEMPT_CONFLICT")
                flow["steps"][step.key] = {
                    "node": step.name, "role": step.role, "round": step.round, "batch": step.batch,
                    "attempt": number, "elapsed_ms": ms, "input": digest, "output": output.model_dump(),
                    "output_hash": workflow.fingerprint(output.model_dump())}
                flow["next"] = ("check" if flow["pending"] or step.name in ("draft", "revise")
                                else "aggregate" if step.name == "check" else "publish")
                save(conn, rid, context, self.cfg.timeout+15)
            return output

    def execute_plan(self, context: dict, result: dict) -> None:
        result.update(model_plan.execute(self.call, context))
        rid = self.job.run_id
        with self.engine.begin() as conn:
            project, context = self.locked(conn)
            if context["flow"]["pending"]:
                raise ModelStop("INCOMPLETE_OUTPUT")
            status = "NEEDS_HUMAN" if result["errors"] else "SUCCEEDED"
            if status == "SUCCEEDED":
                conn.execute(text("""
                    INSERT INTO workflow_gates(project_id,run_id,gate_kind,draft_version,draft,review,status,created_at)
                    VALUES (:p,:r,'PLAN',:v,:draft,:proof,'PENDING_CONFIRM',:t)
                """), {"p": project.id, "r": rid, "v": context["version"], "t": now(),
                       "draft": json.dumps(result["draft"]), "proof": json.dumps(result["review"])})
            context["flow"]["next"] = "end"
            save(conn, rid, context, 0)
            conn.execute(text("UPDATE agent_runs SET status=:status,result=:result WHERE id=:r"),
                         {"r": rid, "status": status, "result": json.dumps(result)})

    def execute(self) -> None:
        with self.engine.begin() as conn:
            project, context = self.locked(conn)
        if self.job.action in advice.ROLES or self.job.action in supervision.ROLES:
            if self.job.action in supervision.ROLES:
                output = model_supervision.execute(self.call, self.job.action, context["frozen"]["material"])
                publish = supervision.publish
            else:
                output = model_delivery.execute(self.call, self.job.action, context["material"])
                publish = advice.publish
            with self.engine.begin() as conn:
                _, context = self.locked(conn)
                if context["flow"]["pending"]:
                    raise ModelStop("INCOMPLETE_OUTPUT")
                context["flow"]["next"] = "end"
                save(conn, self.job.run_id, context, 0)
                publish(conn, self.job, context, output)
            return
        result = json.loads(self.job.result)
        if self.job.action == "GENERATE_PLAN":
            self.execute_plan(context, result)
            return
        state = workflow.execute(self.call, project, result["answers"], context,
                                 size=self.cfg.review_batch_size, parallelism=self.cfg.review_parallelism)
        status = state["status"]
        if "questions" in state:
            result["missing_questions"] = state["questions"]
        else:
            draft = state["draft"].model_dump()
            evidence = {"mode": "REAL", "author": "req_analyst", "before": state["before"].model_dump(),
                        "rounds": state["rounds"], "feedback": context.get("feedback")}
            if status == "SUCCEEDED":
                model_srs.validate(state["draft"], context["version"], evidence)
            else:
                result["dispute"] = {"before": evidence["before"], "draft": draft, "rounds": state["rounds"]}
                result["missing_questions"] = [
                    f"第 {context['version']} 版复核仍有分歧，请说明取舍理由和需要修订的具体规则。"]
        rid = self.job.run_id
        with self.engine.begin() as conn:
            project, context = self.locked(conn)
            if context["flow"]["pending"]:
                raise ModelStop("INCOMPLETE_OUTPUT")
            if status == "SUCCEEDED":
                gates.store(conn, project, rid, context["version"], draft, evidence)
            context["flow"]["next"] = "end"
            save(conn, rid, context, 0)
            conn.execute(text("UPDATE agent_runs SET status=:status,result=:result WHERE id=:rid"),
                         {"rid": rid, "status": status, "result": json.dumps(result)})


def run(engine: Engine, rid: int, cfg: provider.Provider | None, *, resume: bool = False) -> None:
    if not SLOTS.acquire(blocking=False):
        return
    try:
        claimed = claim(engine, rid, resume=resume)
        if not claimed:
            return
        job, epoch = claimed
        try:
            if cfg is None:
                raise ModelStop("CONTEXT_CHANGED")
            Worker(engine, job, epoch, cfg).execute()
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
            live = conn.execute(text(JOB+" FOR UPDATE"), {"r": rid}).mappings().one()
            if json.loads(live.context)["flow"]["epoch"] == epoch:
                fail(conn, rid, code)
    finally:
        SLOTS.release()


def recover(engine: Engine, cfg: provider.Provider) -> None:
    """单机守护任务，租约到期才接管运行，未获外发许可时不启动。"""
    if not cfg.projects:
        return
    with engine.connect() as conn:
        ids = conn.scalars(text("""
            SELECT j.run_id FROM model_jobs j JOIN agent_runs r ON r.id=j.run_id
            WHERE r.mode='REAL' AND j.expires_at>:now AND j.project_id IN :projects
              AND ((:supervision AND ((r.role_code='quality_reviewer' AND r.action='ASSESS_ACCEPTANCE')
                    OR (r.role_code='progress_supervisor' AND r.action IN ('EXPLAIN_RISKS','WEEKLY_BRIEF'))))
                OR (:requirements AND r.role_code='req_analyst' AND r.action IN ('GENERATE_SRS','REVISE_SRS'))
                OR (:planning AND r.role_code='arch_planner' AND r.action='GENERATE_PLAN')
                OR (:delivery AND r.role_code='quality_reviewer' AND r.action='REVIEW_REPORT')
                OR (:delivery AND r.role_code='dev_assistant' AND r.action='ASSIST'))
              AND (r.status='QUEUED' OR (r.status='RUNNING'
                AND JSON_UNQUOTE(JSON_EXTRACT(j.context,'$.flow.lease'))<=:stamp))
            ORDER BY j.run_id LIMIT 8
        """).bindparams(bindparam("projects", expanding=True)),
            {"now": now(), "stamp": now().isoformat(), "projects": cfg.projects,
             "requirements": cfg.requirements_enabled, "supervision": cfg.supervision_enabled,
             "delivery": cfg.delivery_enabled, "planning": cfg.planning_enabled}).all()
    for rid in ids:
        run(engine, rid, cfg, resume=True)
